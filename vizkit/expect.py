"""Expectation kinds (an open registry): what a parameter should be and how far it may stray.

A kind is a function registered with ``@register_kind(name, forms=[...])``::

    evaluate(form, value, spec, ctx) -> Expect(within, d, detail, ref_display)

Convention: ``d >= 0`` and ``within <=> d <= 1``; ``d`` may be ``inf`` (stored as the string "inf" in JSON). A kind
that gives no distance (``direction``, ``watch``) returns ``within = d = None``. Using a kind on a form it does not
support is a validation error at load time (``validate_expectation``).

The context ``ctx`` (``ExpectCtx``) gives ``V`` (current values: float for scalars, numpy array otherwise), ``U``
(their uncertainties) and ``P`` (product properties) as read-only namespaces, the parameter's ``history`` and the
means to read a reference given as ``{reader, source, ...}``.

Kinds shipped here: reference, band, direction, watch, relation, equality, shape, null, bound, ordering, closure,
stage_consistency. A project adds kinds of its own in ``viz/local/*.py``; a kind needed by a second project moves
into this module.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Optional, Set

import numpy as np

from . import registry
from .errors import FormError, SpecError
from .expr import evaluate_scalar, names_used, parse
from .forms.base import ArrayForm, Elements, changed, chi2_ndf, chi2_sf, float_array, fmt, number, pull_note
from .registry import register_kind

ALL = ("scalar", "vector", "curve", "matrix", "sample")
ARRAYS = ("vector", "curve", "matrix")
COMMON = ("kind", "source", "set_by", "approved_by", "set_on", "note")


@dataclass
class Expect:
    within: Optional[bool]
    d: Optional[float]
    detail: str
    ref_display: str
    #: What a figure draws of the expectation, or None (a kind may leave it out; the card then says so). Arrays are flat, in
    #: element order. Keys: ``kind``; ``ref`` (the reference as a value dict of the parameter's form); ``lo``/``hi`` (the allowed
    #: interval per element, or the limits of a bound); ``halfwidth`` (a reference's tolerance per element); ``outside`` (a bool
    #: per element, or None when the expectation is not per element); ``d_elements`` (the distance per element); ``selected``
    #: (the elements a band or bound looks at); ``abs`` (a bound on |x|).
    geometry: Optional[dict] = None


@dataclass
class ExpectCtx:
    pid: str = ""
    V: Mapping = field(default_factory=dict)
    U: Mapping = field(default_factory=dict)
    P: Mapping = field(default_factory=dict)
    history: list = field(default_factory=list)
    reader: Optional[Callable] = None  # reader(spec, form) -> value dict, for {reader: ...} references
    forms: Optional[Callable] = None  # forms(name) -> form object (project scope); default: the global registry
    symbol: Optional[str] = None  # the parameter's symbol for its elements in messages, e.g. "ρ" for a correlation matrix

    def form(self, name: str):
        return self.forms(name) if self.forms else registry.get_form(name)

    def read_ref(self, spec: Any, form) -> dict:
        """A reference value of ``form``: an inline value (see Form.coerce) or a ``{reader, source, ...}`` spec."""
        if isinstance(spec, dict) and "reader" in spec:
            if self.reader is None:
                raise SpecError("a reference given by a reader cannot be read in this context")
            return form.normalize(self.reader(spec, form))
        return form.coerce(spec)

    def read_bound(self, spec: Any):
        """A band/bound edge: a number, a list of numbers or a vector read by a reader."""
        if isinstance(spec, dict) and "reader" in spec:
            return np.array(self.read_ref(spec, self.form("vector"))["value"], dtype=float)
        if isinstance(spec, (list, tuple)):
            return float_array(spec, "bound", 1)
        return number(spec, "bound")


# --------------------------------------------------------------------------------------------------------------
# helpers

def _expect(d: float, detail: str, ref_display: str) -> Expect:
    if d != d:
        raise FormError("the distance to the expectation is NaN")
    return Expect(within=bool(d <= 1.0), d=float(d), detail=detail, ref_display=ref_display)


def _check_keys(spec: Mapping, kind: str, required=(), optional=()) -> None:
    allowed = set(required) | set(optional) | set(COMMON)
    extra = sorted(set(spec) - allowed)
    if extra:
        raise SpecError(f"expectation kind '{kind}': unknown field(s) {extra}; allowed: {sorted(allowed - set(COMMON))}")
    missing = [k for k in required if k not in spec]
    if missing:
        raise SpecError(f"expectation kind '{kind}' needs {missing}")


def _non_negative(spec: Mapping, key: str, kind: str, default: Optional[float] = None) -> float:
    if key not in spec:
        if default is None:
            raise SpecError(f"expectation kind '{kind}' needs '{key}'")
        return default
    v = spec[key]
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 or not math.isfinite(v):
        raise SpecError(f"expectation kind '{kind}': '{key}' must be a number >= 0, got {v!r}")
    return float(v)


def _tolerance(spec: Mapping, kind: str, form_name: str) -> tuple:
    """(tolerance kind, value) from ``{abs: a}``, ``{rel: r}`` or ``{nsigma: k}`` (and ``{chi2ndf_max: c}`` for arrays)."""
    allowed = ("abs", "rel", "nsigma") + (("chi2ndf_max",) if form_name in ARRAYS else ())
    tol = spec.get("tolerance")
    names = ", ".join("{" + k + ": x}" for k in allowed)
    if not isinstance(tol, dict) or len(tol) != 1 or next(iter(tol)) not in allowed:
        raise SpecError(f"expectation kind '{kind}': tolerance must be exactly one of {names}, got {tol!r}")
    ((key, val),) = tol.items()
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
        raise SpecError(f"expectation kind '{kind}': tolerance {key} must be a number, got {val!r}")
    if val < 0 or (key in ("nsigma", "chi2ndf_max") and val == 0):
        raise SpecError(f"expectation kind '{kind}': tolerance {key} must be positive, got {val!r}")
    return key, float(val)


def _tol_text(kind: str, val: float) -> str:
    return f"chi2/ndf<{fmt(val)}" if kind == "chi2ndf_max" else f"±{fmt(val)} {kind}"


def _ratio(delta, den, moved):
    """|delta| / den element-wise; a zero denominator gives 0 where nothing moved and inf where something did."""
    delta = np.abs(np.asarray(delta, dtype=float))
    den = np.asarray(den, dtype=float)
    zero = den == 0
    safe = np.where(zero, 1.0, den)
    return np.where(zero, np.where(moved, np.inf, 0.0), delta / safe)


def _d_from_p(p: float, p_min: float) -> float:
    """d = log(p)/log(p_min): p = 1 gives 0, p = p_min gives 1, p = 0 gives inf."""
    if p >= 1.0:
        return 0.0
    if p <= 0.0:
        return math.inf
    return math.log(p) / math.log(p_min)


def _unc(e) -> np.ndarray:
    return np.zeros_like(e.val) if e.unc is None else e.unc


def _namer(form, value, ctx):
    """index -> how a message names that element of the value (``bin 7 [7, 8)``, ``ρ[0,1]``); None where there is nothing to
    point at (a scalar, a sample)."""
    if form.name in ("scalar", "sample"):
        return None
    symbol = getattr(ctx, "symbol", None)
    return lambda i: form.element_label(value, i, symbol)


def _distance(ex, er, tol_kind: str, tol_val: float, label: str, namer=None) -> tuple:
    """(d, detail) of the elements ``ex`` against the reference elements ``er`` under one tolerance. For several elements the
    detail names the worst one (the largest distance, or for chi-square the largest |pull|) and its value against its limit."""
    d, detail, _ = _distance_elements(ex, er, tol_kind, tol_val, label, namer)
    return d, detail


def _distance_elements(ex, er, tol_kind: str, tol_val: float, label: str, namer=None) -> tuple:
    """(d, detail, d_i): as ``_distance``, with the distance of every element (None for chi-square, which is not per element)."""
    if ex.val.shape != er.val.shape:
        raise FormError(f"the value has {ex.val.size} element(s) but the reference has {er.val.size}")
    delta = ex.val - er.val
    if tol_kind == "chi2ndf_max":
        scale = np.maximum(np.abs(ex.val), np.abs(er.val))
        kind, var = ArrayForm._variance_pair(ex.unc, ex.cov, er.unc, er.cov, delta.size)
        chi2, ndf = chi2_ndf(delta, var=var, scale=scale) if kind == "diag" else chi2_ndf(delta, cov=var, scale=scale)
        if math.isinf(chi2):
            d = math.inf
        elif ndf == 0:
            d = 0.0
        else:
            d = (chi2 / ndf) / tol_val
        note = pull_note(delta, kind, var, namer)
        return d, f"chi2/ndf = {fmt(chi2)}/{ndf} against the {label}; tolerance chi2/ndf < {fmt(tol_val)}; {note}", None
    if tol_kind == "abs":
        den = np.full_like(delta, tol_val)
    elif tol_kind == "rel":
        den = tol_val * np.abs(er.val)
    else:  # nsigma
        den = tol_val * np.sqrt(_unc(ex) ** 2 + _unc(er) ** 2)
    d_i = _ratio(delta, den, changed(ex.val, er.val))
    worst = int(np.argmax(d_i))
    name = namer(worst) if namer and d_i.size > 1 else ""
    head = f"{name}: x = {fmt(float(ex.val[worst]))}, ref = {fmt(float(er.val[worst]))}; " if name else ""
    return float(d_i[worst]), f"{head}|x - ref| = {fmt(float(abs(delta[worst])))} against {_tol_text(tol_kind, tol_val)} gives d = {fmt(float(d_i[worst]))} ({label})", d_i


def _mask(selection: str, shape: tuple) -> np.ndarray:
    if len(shape) != 2:
        return np.ones(int(np.prod(shape)) if shape else 1, dtype=bool)
    r, c = shape
    diag = np.eye(r, c, dtype=bool)
    chosen = {"all": np.ones((r, c), dtype=bool), "diag": diag, "offdiag": ~diag}[selection]
    return chosen.ravel()


def _check_elements(spec: Mapping, kind: str, form_name: str) -> None:
    sel = spec.get("elements", "all")
    if sel not in ("all", "diag", "offdiag"):
        raise SpecError(f"expectation kind '{kind}': elements must be all, diag or offdiag, got {sel!r}")
    if sel != "all" and form_name != "matrix":
        raise SpecError(f"expectation kind '{kind}': elements: {sel} applies to matrices only")


def _broadcast(b, n: int, what: str) -> np.ndarray:
    arr = np.asarray(b, dtype=float).ravel()
    if arr.size == 1:
        return np.full(n, float(arr[0]))
    if arr.size != n:
        raise FormError(f"{what} has {arr.size} element(s) but the value has {n}")
    return arr


def _other_view(ctx: ExpectCtx, spec: Mapping):
    other = spec["other"]
    return np.asarray(ctx.V[other], dtype=float).ravel(), np.asarray(ctx.U[other], dtype=float).ravel()


def _elements_of(vals: np.ndarray, uncs: np.ndarray) -> Elements:
    return Elements(val=vals, unc=uncs, cov=None, shape=(vals.size,))


# --------------------------------------------------------------------------------------------------------------
# reference

def _v_reference(spec, form):
    _check_keys(spec, "reference", required=("ref", "tolerance"), optional=("stat",))
    if form.name == "sample":
        if spec.get("stat") not in ("mean", "median"):
            raise SpecError("expectation kind 'reference' on a sample needs stat: mean or median")
    elif "stat" in spec:
        raise SpecError("expectation kind 'reference': stat applies to samples only")
    _tolerance(spec, "reference", form.name)


def _sample_stat(values: np.ndarray, stat: str) -> dict:
    n = values.size
    sd = float(np.std(values, ddof=1)) if n > 1 else 0.0
    if stat == "mean":
        return {"value": float(np.mean(values)), "unc": sd / math.sqrt(n)}
    return {"value": float(np.median(values)), "unc": 1.2533141373155001 * sd / math.sqrt(n)}


@register_kind("reference", forms=ALL, validate=_v_reference)
def reference(form, value, spec, ctx):
    tol_kind, tol_val = _tolerance(spec, "reference", form.name)
    if form.name == "sample":
        sform = ctx.form("scalar")
        x = sform.normalize(_sample_stat(value["values"], spec["stat"]))
        ref = ctx.read_ref(spec["ref"], sform)
        d, detail = _distance(sform.elements(x), sform.elements(ref), tol_kind, tol_val, f"reference {spec['stat']}")
        return _expect(d, detail, f"ref {spec['stat']} {fmt(ref['value'])} {_tol_text(tol_kind, tol_val)}")
    ref = ctx.read_ref(spec["ref"], form)
    if isinstance(form, ArrayForm):
        form.check_compatible(value, ref)
    ex, er = form.elements(value), form.elements(ref)
    d, detail, d_i = _distance_elements(ex, er, tol_kind, tol_val, "reference", _namer(form, value, ctx))
    shown = fmt(ref["value"]) if form.name == "scalar" else form.display(ref)
    out = _expect(d, detail, f"ref {shown} {_tol_text(tol_kind, tol_val)}")
    lo = hi = halfwidth = None
    if tol_kind != "chi2ndf_max":  # the tolerance is a width around the reference
        halfwidth = {"abs": np.full_like(er.val, tol_val), "rel": tol_val * np.abs(er.val),
                     "nsigma": tol_val * np.sqrt(_unc(ex) ** 2 + _unc(er) ** 2)}[tol_kind]
        lo, hi = er.val - halfwidth, er.val + halfwidth
    out.geometry = {"kind": "reference", "ref": ref, "lo": lo, "hi": hi, "halfwidth": halfwidth,
                    "outside": None if d_i is None else d_i > 1.0, "d_elements": d_i}
    return out


# --------------------------------------------------------------------------------------------------------------
# band

def _v_band(spec, form):
    _check_keys(spec, "band", required=("lo", "hi"), optional=("elements",))
    _check_elements(spec, "band", form.name)
    lo, hi = spec["lo"], spec["hi"]
    if all(isinstance(b, (int, float)) and not isinstance(b, bool) for b in (lo, hi)) and lo > hi:
        raise SpecError(f"expectation kind 'band': lo ({lo}) is above hi ({hi})")


@register_kind("band", forms=("scalar", "vector", "curve", "matrix"), validate=_v_band)
def band(form, value, spec, ctx):
    e = form.elements(value)
    n = e.val.size
    lo_raw, hi_raw = ctx.read_bound(spec["lo"]), ctx.read_bound(spec["hi"])
    lo, hi = _broadcast(lo_raw, n, "lo"), _broadcast(hi_raw, n, "hi")
    if np.any(lo > hi):
        raise FormError("a band has lo above hi")
    x = e.val
    width = hi - lo
    h = width / 2.0
    c = (lo + hi) / 2.0
    inside = (x >= lo) & (x <= hi)
    d_in = np.where(h > 0, np.minimum(np.abs(x - c) / np.where(h > 0, h, 1.0), 1.0), 0.0)
    dist = np.where(x < lo, lo - x, x - hi)
    d_out = np.where(width > 0, 1.0 + dist / np.where(width > 0, width, 1.0), np.inf)
    d_i = np.where(inside, d_in, d_out)
    mask = _mask(spec.get("elements", "all"), e.shape)
    if not mask.any():
        out = _expect(0.0, "no elements selected", "band (nothing selected)")
        out.geometry = {"kind": "band", "ref": None, "lo": lo, "hi": hi, "halfwidth": None, "outside": np.zeros(n, dtype=bool),
                        "d_elements": d_i, "selected": mask}
        return out
    sel = np.where(mask)[0]
    worst = int(sel[np.argmax(d_i[sel])])
    d = float(d_i[worst])
    shown = f"[{fmt(lo_raw)}, {fmt(hi_raw)}]" if np.ndim(lo_raw) == 0 and np.ndim(hi_raw) == 0 else f"per element ({n})"
    namer = _namer(form, value, ctx)
    name = namer(worst) if namer else ""
    body = f"{fmt(float(x[worst]))} {'inside' if inside[worst] else 'outside'} [{fmt(float(lo[worst]))}, {fmt(float(hi[worst]))}]"
    if not name:
        detail = body
    else:  # the worst element: the one farthest outside, or when all are inside the one closest to an edge
        detail = f"{name}: {body}" if not inside[worst] else f"closest to an edge, {name}: {body}"
    out = _expect(d, detail, f"band {shown}")
    out.geometry = {"kind": "band", "ref": None, "lo": lo, "hi": hi, "halfwidth": None, "outside": (~inside) & mask,
                    "d_elements": d_i, "selected": mask}
    return out


# --------------------------------------------------------------------------------------------------------------
# direction and watch

def _v_direction(spec, form):
    _check_keys(spec, "direction", required=("better",))
    if spec["better"] not in ("higher", "lower"):
        raise SpecError(f"expectation kind 'direction': better must be higher or lower, got {spec['better']!r}")


@register_kind("direction", forms=("scalar",), validate=_v_direction)
def direction(form, value, spec, ctx):
    return Expect(None, None, f"{spec['better']} is better; no absolute target yet", f"{spec['better']} is better")


def _v_watch(spec, form):
    _check_keys(spec, "watch")


@register_kind("watch", forms=ALL, validate=_v_watch)
def watch(form, value, spec, ctx):
    return Expect(None, None, "no expectation yet; the trend is shown", "watch")


# --------------------------------------------------------------------------------------------------------------
# relation and equality

def _v_relation(spec, form):
    _check_keys(spec, "relation", required=("expr", "tolerance"), optional=("unc_expr",))
    parse(spec["expr"])
    if "unc_expr" in spec:
        parse(spec["unc_expr"])
    _tolerance(spec, "relation", form.name)


@register_kind("relation", forms=("scalar",), validate=_v_relation)
def relation(form, value, spec, ctx):
    tol_kind, tol_val = _tolerance(spec, "relation", form.name)
    r = evaluate_scalar(spec["expr"], ctx.P, ctx.V, ctx.U)
    ur = evaluate_scalar(spec["unc_expr"], ctx.P, ctx.V, ctx.U) if "unc_expr" in spec else 0.0
    ref = {"value": r, "unc": max(ur, 0.0)}
    d, detail = _distance(form.elements(value), form.elements(ref), tol_kind, tol_val, f"relation {spec['expr']} = {fmt(r)}")
    return _expect(d, detail, f"relation {spec['expr']} {_tol_text(tol_kind, tol_val)}")


def _v_equality(spec, form):
    _check_keys(spec, "equality", required=("other", "tolerance"))
    _tolerance(spec, "equality", form.name)
    if not isinstance(spec["other"], str):
        raise SpecError("expectation kind 'equality': other must be a parameter id")


@register_kind("equality", forms=("scalar", "vector", "curve"), validate=_v_equality)
def equality(form, value, spec, ctx):
    tol_kind, tol_val = _tolerance(spec, "equality", form.name)
    ov, ou = _other_view(ctx, spec)
    e = form.elements(value)
    d, detail = _distance(e, _elements_of(ov, ou), tol_kind, tol_val, f"parameter {spec['other']}", _namer(form, value, ctx))
    return _expect(d, detail, f"equal to {spec['other']} {_tol_text(tol_kind, tol_val)}")


# --------------------------------------------------------------------------------------------------------------
# shape and null (tests that give a p-value)

def _v_shape(spec, form):
    _check_keys(spec, "shape", required=("ref", "p_min"), optional=("test", "normalise"))
    p_min = spec["p_min"]
    if isinstance(p_min, bool) or not isinstance(p_min, (int, float)) or not 0 < p_min < 1:
        raise SpecError(f"expectation kind 'shape': p_min must be a number in (0, 1), got {p_min!r}")
    if form.name == "curve":
        if spec.get("test", "chi2") != "chi2":
            raise SpecError("expectation kind 'shape' on a curve uses test: chi2")
        if not isinstance(spec.get("normalise", False), bool):
            raise SpecError("expectation kind 'shape': normalise must be true or false")
    else:
        if spec.get("test", "ks") not in ("ks", "ad"):
            raise SpecError("expectation kind 'shape' on a sample uses test: ks or ad")
        if "normalise" in spec:
            raise SpecError("expectation kind 'shape': normalise applies to curves only")


def _unit_area(e, curve_value):
    """Scale a curve's values, uncertainties and covariance to unit area (bin widths for bins, 1 for points)."""
    if "x_lo" in curve_value:
        w = np.array(curve_value["x_hi"], dtype=float) - np.array(curve_value["x_lo"], dtype=float)
    else:
        w = np.ones_like(e.val)
    area = float(np.sum(e.val * w))
    if area == 0:
        raise FormError("a curve with zero area cannot be normalised")
    unc = None if e.unc is None else e.unc / area
    cov = None if e.cov is None else e.cov / area**2
    return e.val / area, unc, cov


@register_kind("shape", forms=("curve", "sample"), validate=_v_shape)
def shape(form, value, spec, ctx):
    p_min = float(spec["p_min"])
    ref = ctx.read_ref(spec["ref"], form)
    if form.name == "sample":
        from .forms.sample import two_sample_p

        test = spec.get("test", "ks")
        p = two_sample_p(test, value["values"], ref["values"])
        d = _d_from_p(p, p_min)
        out = _expect(d, f"{test.upper()} p = {p:.3g} against the reference sample; p_min = {fmt(p_min)}", f"shape {test} p>{fmt(p_min)}")
        out.geometry = {"kind": "shape", "ref": ref, "lo": None, "hi": None, "halfwidth": None, "outside": None, "d_elements": None}
        return out
    form.check_compatible(value, ref)
    ex, er = form.elements(value), form.elements(ref)
    normalise = bool(spec.get("normalise", False))
    y1, u1, c1 = ex.val, ex.unc, ex.cov
    y2, u2, c2 = er.val, er.unc, er.cov
    if normalise:
        y1, u1, c1 = _unit_area(ex, value)
        y2, u2, c2 = _unit_area(er, ref)
    delta = y1 - y2
    kind, var = ArrayForm._variance_pair(u1, c1, u2, c2, delta.size)
    scale = np.maximum(np.abs(y1), np.abs(y2))
    chi2, ndf = chi2_ndf(delta, var=var, scale=scale) if kind == "diag" else chi2_ndf(delta, cov=var, scale=scale)
    if normalise:
        ndf = max(ndf - 1, 0)
    p = chi2_sf(chi2, ndf)
    d = _d_from_p(p, p_min)
    norm_text = ", unit-area normalised" if normalise else ""
    note = pull_note(delta, kind, var, _namer(form, value, ctx))
    out = _expect(d, f"chi2 = {fmt(chi2)} for ndf {ndf} (p = {p:.3g}){norm_text}; p_min = {fmt(p_min)}; {note}", f"shape chi2 p>{fmt(p_min)}")
    out.geometry = {"kind": "shape", "ref": ref, "lo": None, "hi": None, "halfwidth": None, "outside": None, "d_elements": None}
    return out


def _v_null(spec, form):
    if form.name == "scalar":
        _check_keys(spec, "null", required=("nsigma",))
        k = spec["nsigma"]
        if isinstance(k, bool) or not isinstance(k, (int, float)) or not k > 0:
            raise SpecError(f"expectation kind 'null': nsigma must be positive, got {k!r}")
        return
    _check_keys(spec, "null", required=("p_min",), optional=("flat",))
    p_min = spec["p_min"]
    if isinstance(p_min, bool) or not isinstance(p_min, (int, float)) or not 0 < p_min < 1:
        raise SpecError(f"expectation kind 'null': p_min must be a number in (0, 1), got {p_min!r}")
    if not isinstance(spec.get("flat", False), bool):
        raise SpecError("expectation kind 'null': flat must be true or false")
    if spec.get("flat") and form.name != "curve":
        raise SpecError("expectation kind 'null': flat applies to curves only")


@register_kind("null", forms=("scalar", "vector", "curve"), validate=_v_null)
def null(form, value, spec, ctx):
    e = form.elements(value)
    if form.name == "scalar":
        k = float(spec["nsigma"])
        sigma = float(_unc(e)[0])
        hw = np.array([k * sigma], dtype=float)
        d = float(_ratio(e.val, hw, changed(e.val, np.zeros(1)))[0])
        out = _expect(d, f"|x| = {fmt(float(abs(e.val[0])))} against {fmt(k)} x {fmt(sigma)}", f"null ±{fmt(k)} sigma")
        if sigma > 0:
            out.geometry = {"kind": "null", "ref": {"value": 0.0, "unc": 0.0}, "lo": -hw, "hi": hw, "halfwidth": hw,
                            "outside": np.array([d > 1.0]), "d_elements": np.array([d])}
        return out
    p_min = float(spec["p_min"])
    flat = bool(spec.get("flat", False))
    n = e.val.size
    kind, var = ArrayForm._variance_pair(e.unc, e.cov, None, None, n)
    y = e.val
    if flat:
        if kind == "diag":
            if np.any(var <= 0):
                raise FormError("a flat test needs a positive uncertainty in every bin")
            w = 1.0 / var
            mu = float(np.sum(w * y) / np.sum(w))
        else:
            inv = np.linalg.pinv(var)
            ones = np.ones(n)
            mu = float(ones @ inv @ y / (ones @ inv @ ones))
        delta = y - mu
    else:
        delta = y
    scale = np.abs(y)
    chi2, ndf = chi2_ndf(delta, var=var, scale=scale) if kind == "diag" else chi2_ndf(delta, cov=var, scale=scale)
    if flat:
        ndf = max(ndf - 1, 0)
    p = chi2_sf(chi2, ndf)
    d = _d_from_p(p, p_min)
    what = "flat" if flat else "zero"
    note = pull_note(delta, kind, var, _namer(form, value, ctx))
    return _expect(d, f"chi2 = {fmt(chi2)} for ndf {ndf} (p = {p:.3g}) against {what}; p_min = {fmt(p_min)}; {note}", f"null ({what}) p>{fmt(p_min)}")


# --------------------------------------------------------------------------------------------------------------
# bound

def _v_bound(spec, form):
    _check_keys(spec, "bound", optional=("lo", "hi", "abs", "elements"))
    if "lo" not in spec and "hi" not in spec:
        raise SpecError("expectation kind 'bound' needs lo and/or hi")
    for key in ("lo", "hi"):
        if key in spec and (isinstance(spec[key], bool) or not isinstance(spec[key], (int, float)) or not math.isfinite(spec[key])):
            raise SpecError(f"expectation kind 'bound': {key} must be a number, got {spec[key]!r}")
    if "lo" in spec and "hi" in spec and spec["lo"] > spec["hi"]:
        raise SpecError(f"expectation kind 'bound': lo ({spec['lo']}) is above hi ({spec['hi']})")
    if not isinstance(spec.get("abs", False), bool):
        raise SpecError("expectation kind 'bound': abs must be true or false")
    _check_elements(spec, "bound", form.name)


@register_kind("bound", forms=("scalar", "vector", "curve", "matrix"), validate=_v_bound)
def bound(form, value, spec, ctx):
    e = form.elements(value)
    x = np.abs(e.val) if spec.get("abs") else e.val
    mask = _mask(spec.get("elements", "all"), e.shape)
    lo, hi = spec.get("lo"), spec.get("hi")
    over_lo = np.zeros_like(x) if lo is None else np.maximum(lo - x, 0.0)
    over_hi = np.zeros_like(x) if hi is None else np.maximum(x - hi, 0.0)
    violation = np.maximum(over_lo, over_hi)
    used = np.where(over_lo >= over_hi, 0.0 if lo is None else lo, 0.0 if hi is None else hi)
    rel = violation / np.maximum(np.abs(used), 1e-12)
    parts = []
    if lo is not None:
        parts.append(f"{fmt(lo)} <=")
    parts.append("|x|" if spec.get("abs") else "x")
    if hi is not None:
        parts.append(f"<= {fmt(hi)}")
    text = " ".join(parts) + (f" ({spec['elements']})" if spec.get("elements", "all") != "all" else "")
    sel = np.where(mask & (violation > 0))[0]
    geometry = {"kind": "bound", "ref": None, "lo": lo, "hi": hi, "halfwidth": None, "abs": bool(spec.get("abs")),
                "outside": mask & (violation > 0), "d_elements": None, "selected": mask}
    if sel.size == 0:
        out = _expect(0.0, f"every selected element satisfies {text}", f"bound {text}")
        out.geometry = geometry
        return out
    worst = int(sel[np.argmax(rel[sel])])
    d = 1.0 + float(rel[worst])
    namer = _namer(form, value, ctx)
    name = (namer(worst) if namer else "") or "x"
    raw, xv = float(e.val[worst]), float(x[worst])
    below = lo is not None and over_lo[worst] >= over_hi[worst]
    head = f"{name} = {fmt(raw)}" + (f" (|x| = {fmt(xv)})" if spec.get("abs") and raw < 0 else "")
    scope = {"offdiag": "off-diagonal bound", "diag": "diagonal bound"}.get(spec.get("elements", "all"), "bound")
    detail = f"{head} {'<' if below else '>'} {fmt(lo if below else hi)} ({scope})"
    out = _expect(d, detail, f"bound {text}")
    out.geometry = geometry
    return out


# --------------------------------------------------------------------------------------------------------------
# ordering, closure, stage consistency

def _v_ordering(spec, form):
    _check_keys(spec, "ordering", required=("other", "better", "margin_nsigma"))
    if spec["better"] not in ("lower", "higher"):
        raise SpecError(f"expectation kind 'ordering': better must be lower or higher, got {spec['better']!r}")
    _non_negative(spec, "margin_nsigma", "ordering")
    if not isinstance(spec["other"], str):
        raise SpecError("expectation kind 'ordering': other must be a parameter id")


@register_kind("ordering", forms=("scalar",), validate=_v_ordering)
def ordering(form, value, spec, ctx):
    e = form.elements(value)
    ov, ou = _other_view(ctx, spec)
    if ov.size != 1:
        raise FormError("an ordering compares scalars")
    x, o = float(e.val[0]), float(ov[0])
    s = math.sqrt(float(_unc(e)[0]) ** 2 + float(ou[0]) ** 2)
    gap = (o - x) if spec["better"] == "lower" else (x - o)  # >= 0 when this one is the better one
    if s > 0:
        z = gap / s
    else:
        z = 0.0 if not changed(x, o) else (math.inf if gap > 0 else -math.inf)
    m = float(spec["margin_nsigma"])
    if z >= 0:
        d = 0.0
    else:
        d = math.inf if m == 0 else abs(z) / m
    text = f"{spec['better']} than {spec['other']}"
    return _expect(d, f"z = {fmt(z)} for being {text}; margin {fmt(m)} sigma", f"ordering: {text}, margin {fmt(m)} sigma")


def _v_closure(spec, form):
    _check_keys(spec, "closure", required=("other",), optional=("atol", "rtol"))
    _non_negative(spec, "atol", "closure", 0.0)
    _non_negative(spec, "rtol", "closure", 0.0)
    if not isinstance(spec["other"], str):
        raise SpecError("expectation kind 'closure': other must be a parameter id")


@register_kind("closure", forms=("scalar", "vector", "curve", "matrix"), validate=_v_closure)
def closure(form, value, spec, ctx):
    e = form.elements(value)
    ov, _ = _other_view(ctx, spec)
    if ov.size != e.val.size:
        raise FormError(f"{spec['other']} has {ov.size} element(s) but the value has {e.val.size}")
    atol, rtol = _non_negative(spec, "atol", "closure", 0.0), _non_negative(spec, "rtol", "closure", 0.0)
    den = atol + rtol * np.abs(ov)
    d_i = _ratio(e.val - ov, den, changed(e.val, ov))
    worst = int(np.argmax(d_i))
    d = float(d_i[worst])
    namer = _namer(form, value, ctx)
    name = namer(worst) if namer and d_i.size > 1 else ""
    head = f"{name}: " if name else ""
    return _expect(d, f"{head}max |x - {spec['other']}| = {fmt(float(abs(e.val[worst] - ov[worst])))} against atol {fmt(atol)} + rtol {fmt(rtol)} x |y|", f"closure with {spec['other']} (atol {fmt(atol)}, rtol {fmt(rtol)})")


def _v_stage(spec, form):
    _check_keys(spec, "stage_consistency", required=("expect", "atol"), optional=("stages",))
    number(spec["expect"], "expect")
    _non_negative(spec, "atol", "stage_consistency")
    stages = spec.get("stages", [])
    if not isinstance(stages, list) or not all(isinstance(s, str) for s in stages):
        raise SpecError("expectation kind 'stage_consistency': stages must be a list of names")


@register_kind("stage_consistency", forms=("scalar",), validate=_v_stage)
def stage_consistency(form, value, spec, ctx):
    e = form.elements(value)
    x, want, atol = float(e.val[0]), float(spec["expect"]), float(spec["atol"])
    d = float(_ratio(np.array([x - want]), np.array([atol]), changed(np.array([x]), np.array([want])))[0])
    stages = " -> ".join(spec.get("stages", [])) or "the stages"
    return _expect(d, f"x = {fmt(x)} where {fmt(want)} is required across {stages} (atol {fmt(atol)})", f"consistent across {stages}: = {fmt(want)}")


# --------------------------------------------------------------------------------------------------------------
# loading helpers (used by watch.py)

def validate_expectation(spec: Mapping, kind_info, form) -> None:
    """Provenance fields and the kind's own checks; raise SpecError."""
    kind = kind_info.name
    if kind_info.forms and form.name not in kind_info.forms:
        raise SpecError(f"expectation kind '{kind}' does not support form '{form.name}' (it supports {', '.join(kind_info.forms)})")
    if kind != "watch":
        for key in ("source", "set_on"):
            if not isinstance(spec.get(key), str) or not spec[key].strip():
                raise SpecError(f"expectation of kind '{kind}' needs '{key}' (provenance)")
    if kind_info.validate is not None:
        kind_info.validate(spec, form)


def references(spec: Mapping) -> Set[str]:
    """Parameter ids an expectation reads: ``other`` and the V/U keys of ``expr`` / ``unc_expr``."""
    refs: Set[str] = set()
    if isinstance(spec.get("other"), str):
        refs.add(spec["other"])
    for key in ("expr", "unc_expr"):
        if isinstance(spec.get(key), str):
            used = names_used(spec[key])
            refs |= used["V"] | used["U"]
    return refs


def product_references(spec: Mapping) -> Set[str]:
    """Product ids an expectation reads through ``P[...]`` in ``expr`` / ``unc_expr``."""
    refs: Set[str] = set()
    for key in ("expr", "unc_expr"):
        if isinstance(spec.get(key), str):
            refs |= names_used(spec[key])["P"]
    return refs
