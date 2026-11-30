"""The contract of a form, and the machinery shared by the array-like forms.

A form is a registered object with

* ``validate(v)``                      check a value dict, raise FormError with a clear message
* ``change(prev, now, rule)``          compare two values of the same parameter -> Change (raises if incomparable)
* ``summary(v)``                       one float for sparklines (scalars: the value; other forms: None)
* ``display(v)``                       a short text: ``1.02 ± 0.05``, ``vector[3]``, ``curve[10 bins]``, ...
* ``to_json(v, sidecar_dir, pid)`` and ``from_json(obj, sidecar_dir)``   serialisation for snapshots

plus a few helpers the engine and the expectation kinds use: ``normalize`` (validate and canonicalise),
``check_rule`` (is this significance rule valid for the form), ``numeric``/``uncertainty`` (the ``V`` and ``U`` views
of a value in expressions) and ``elements`` (a flat view for the expectation kinds).

Significance rules (exactly one per parameter, no default):  see ``Form.rule_sets``.  ``p_n = erfc(k/sqrt 2)``.
Zero variance: a component with sigma^2 = 0 and a change makes the statistic infinite (significant); no change there
contributes nothing (and no degree of freedom).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

import numpy as np

from ..errors import FormError, SpecError

REL = 1e-12  # "no change" means |delta| <= REL * max(|a|, |b|)


@dataclass(frozen=True)
class Change:
    significant: bool
    statistic: float
    stat_kind: str
    direction: Optional[int]  # sign of now - prev for a scalar, None for every other form
    detail: str


@dataclass
class Elements:
    """A flat view of a value for the expectation kinds."""

    val: np.ndarray  # flattened values
    unc: Optional[np.ndarray]  # flattened uncertainties (from unc, else sqrt(diag(cov))), or None
    cov: Optional[np.ndarray]  # covariance of the flattened values, or None
    shape: tuple  # () for a scalar, (n,) or (rows, cols)


# --------------------------------------------------------------------------------------------------------------
# small numeric helpers

def fmt(x: float) -> str:
    """Four significant digits, no trailing noise."""
    if isinstance(x, (int, np.integer)):
        return str(int(x))
    if math.isinf(x):
        return "inf" if x > 0 else "-inf"
    return format(float(x), ".4g")


def p_from_nsigma(k: float) -> float:
    """Two-sided normal tail probability of k sigma."""
    return math.erfc(k / math.sqrt(2.0))


def changed(a, b):
    """Element-wise: do a and b differ beyond the relative tolerance REL?"""
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    return np.abs(b - a) > REL * np.maximum(np.abs(a), np.abs(b))


def sign_of_change(prev: float, now: float) -> int:
    if not bool(changed(prev, now)):
        return 0
    return 1 if now > prev else -1


def chi2_sf(chi2: float, ndf: int) -> float:
    if math.isinf(chi2):
        return 0.0
    if ndf <= 0:
        return 1.0
    from scipy.special import chdtrc

    return float(chdtrc(ndf, chi2))


def number(x, what: str) -> float:
    """A real, finite number (not a bool, not a string)."""
    if isinstance(x, (bool, np.bool_)) or not isinstance(x, (int, float, np.integer, np.floating)):
        raise FormError(f"{what} must be a number, got {x!r}")
    f = float(x)
    if not math.isfinite(f):
        raise FormError(f"{what} must be finite, got {f}")
    return f


def float_array(x, what: str, ndim: int, shape: Optional[tuple] = None) -> np.ndarray:
    try:
        arr = np.asarray(x, dtype=float)
    except (TypeError, ValueError) as exc:
        raise FormError(f"{what} must be numeric: {exc}") from None
    if arr.ndim != ndim:
        raise FormError(f"{what} must be {ndim}-dimensional, got {arr.ndim}-dimensional")
    if arr.size == 0:
        raise FormError(f"{what} is empty")
    if shape is not None and arr.shape != shape:
        raise FormError(f"{what} has shape {arr.shape}, expected {shape}")
    if not np.all(np.isfinite(arr)):
        raise FormError(f"{what} contains NaN or infinite entries")
    return arr


def chi2_ndf(delta, var=None, cov=None, scale=None) -> tuple:
    """chi^2 and degrees of freedom of ``delta`` for diagonal ``var`` or a full ``cov``.

    A component with zero variance and a change makes chi^2 infinite; without a change it contributes neither to
    chi^2 nor to the degrees of freedom. ``scale`` (per component) sets what "no change" means (default |delta|).
    """
    delta = np.asarray(delta, dtype=float).ravel()
    scale = np.abs(delta) if scale is None else np.asarray(scale, dtype=float).ravel()
    if cov is None:
        var = np.zeros_like(delta) if var is None else np.asarray(var, dtype=float).ravel()
        zero = var <= 0.0
        moved = np.abs(delta) > REL * scale
        ok = ~zero
        ndf = int(ok.sum())
        if np.any(zero & moved):
            return math.inf, ndf
        return float(np.sum(delta[ok] ** 2 / var[ok])), ndf
    cov = np.asarray(cov, dtype=float)
    cov = 0.5 * (cov + cov.T)
    w, u = np.linalg.eigh(cov)
    wmax = float(w.max()) if w.size else 0.0
    pos = w > max(wmax, 0.0) * 1e-12 * w.size
    proj = u.T @ delta
    ndf = int(pos.sum())
    null = proj[~pos]
    if null.size and float(np.max(np.abs(null))) > REL * float(max(np.max(scale), 1e-300)):
        return math.inf, ndf
    return float(np.sum(proj[pos] ** 2 / w[pos])), ndf


def pull_note(delta, kind: str, var, namer=None) -> str:
    """``largest |pull| at bin 7 [7, 8): +11.30``: the element where a difference is largest in units of its own sigma
    (``var`` is the diagonal variance, or the covariance when ``kind`` is "full"; ``namer(i)`` names element i)."""
    var_diag = np.asarray(var if kind == "diag" else np.diag(var), dtype=float)
    delta = np.asarray(delta, dtype=float)
    ok = var_diag > 0
    with np.errstate(divide="ignore", invalid="ignore"):
        pulls = np.where(ok, delta / np.sqrt(np.where(ok, var_diag, 1.0)), np.where(delta != 0, np.inf * np.sign(delta), 0.0))
    i = int(np.argmax(np.abs(pulls)))
    name = namer(i) if namer else ""
    return f"largest |pull|{' at ' + name if name else ''}: {pulls[i]:+.2f}"


def plots_value(param) -> bool:
    """True when a trend of this parameter plots its value (its form gives a one-number summary), else its distance d."""
    return type(param.form).summary is not Form.summary


# --------------------------------------------------------------------------------------------------------------
# the base class

class Form:
    """Base of all forms. Subclasses register with ``@register_form(name)``."""

    name = "?"
    #: the significance rules this form supports, as sets of keys (exactly one set per parameter)
    rule_sets: list = [{"nsigma"}, {"abs"}, {"rel"}, {"any_change"}]
    rule_hint = "exactly one of {nsigma: k}, {abs: a}, {rel: r}, {any_change: true}"

    # ---- contract -------------------------------------------------------------------------------------

    def normalize(self, v) -> dict:
        raise NotImplementedError

    def validate(self, v) -> None:
        self.normalize(v)

    def change(self, prev, now, rule) -> Change:
        raise NotImplementedError

    def summary(self, v) -> Optional[float]:
        return None

    def display(self, v) -> str:
        raise NotImplementedError

    def to_json(self, v, sidecar_dir, pid):
        raise NotImplementedError

    def from_json(self, obj, sidecar_dir):
        raise NotImplementedError

    # ---- helpers --------------------------------------------------------------------------------------

    def check_rule(self, rule) -> None:
        """Raise SpecError unless ``rule`` is a valid significance rule for this form."""
        if not isinstance(rule, dict) or not rule:
            raise SpecError(f"significance must be a non-empty mapping; {self.rule_hint}")
        keys = set(rule)
        if keys not in self.rule_sets:
            raise SpecError(f"significance {dict(rule)} is not valid for form '{self.name}': {self.rule_hint}")
        for key, val in rule.items():
            if key in ("nsigma", "abs", "rel"):
                if isinstance(val, bool) or not isinstance(val, (int, float)) or not val > 0:
                    raise SpecError(f"significance {key} must be a positive number, got {val!r}")
            elif key == "any_change":
                if val is not True:
                    raise SpecError("significance any_change must be true (to follow no change rule, omit significance)")
            elif key == "test":
                if val not in ("ks", "ad"):
                    raise SpecError(f"significance test must be ks or ad, got {val!r}")

    def coerce(self, obj) -> dict:
        """Build a value from an inline YAML object (used for inline references); default: the value dict itself."""
        return self.normalize(obj)

    def numeric(self, v):
        """The view of a value in expressions (``V[...]``): a float for scalars, a numpy array otherwise."""
        e = self.elements(v)
        return e.val.reshape(e.shape) if e.shape else float(e.val[0])

    def uncertainty(self, v):
        """The view of the uncertainty in expressions (``U[...]``); zeros where none is given."""
        e = self.elements(v)
        unc = np.zeros_like(e.val) if e.unc is None else e.unc
        return unc.reshape(e.shape) if e.shape else float(unc[0])

    def elements(self, v) -> Elements:
        raise FormError(f"form '{self.name}' has no numeric elements")

    def element_label(self, v, index: int, symbol: Optional[str] = None) -> str:
        """How a message names one element (flat ``index``) of a value: ``bin 7 [7, 8)``, ``ρ[0,1]``, ``element 2``.
        ``symbol`` is the parameter's optional symbol for its elements (for example ρ for a correlation matrix)."""
        return f"{symbol}[{index}]" if symbol else f"element {index}"


# --------------------------------------------------------------------------------------------------------------
# the array-like forms: vector, curve, matrix

class ArrayForm(Form):
    """A value that is a flat set of numbers with optional uncertainties (and covariance), compared as a whole."""

    def _flat(self, v):
        """(values, unc or None, cov or None), flattened."""
        e = self.elements(v)
        return e.val, e.unc, e.cov

    def check_compatible(self, prev, now) -> None:
        """Raise FormError unless the two values describe the same quantity (same length/shape/binning)."""
        a, b = self.elements(prev), self.elements(now)
        if a.shape != b.shape:
            raise FormError(f"{self.name} shapes differ: {a.shape} vs {b.shape}")

    @staticmethod
    def _variance_pair(pu, pc, nu, nc, n):
        """Return ("diag", var) or ("full", cov) for the sum of the two covariances."""
        if pc is None and nc is None:
            var = np.zeros(n)
            if pu is not None:
                var = var + pu**2
            if nu is not None:
                var = var + nu**2
            return "diag", var
        total = np.zeros((n, n))
        for u, c in ((pu, pc), (nu, nc)):
            if c is not None:
                total = total + np.asarray(c, dtype=float)
            elif u is not None:
                total = total + np.diag(u**2)
        return "full", total

    def change(self, prev, now, rule) -> Change:
        self.check_compatible(prev, now)
        self.check_rule(rule)
        pv, pu, pc = self._flat(prev)
        nv, nu, nc = self._flat(now)
        delta = nv - pv
        n = delta.size
        if "nsigma" in rule:
            k = float(rule["nsigma"])
            kind, var = self._variance_pair(pu, pc, nu, nc, n)
            scale = np.maximum(np.abs(pv), np.abs(nv))
            chi2, ndf = chi2_ndf(delta, var=var, scale=scale) if kind == "diag" else chi2_ndf(delta, cov=var, scale=scale)
            p = chi2_sf(chi2, ndf)
            p_n = p_from_nsigma(k)
            sig = p < p_n
            detail = f"chi2 = {fmt(chi2)} for ndf {ndf} (p = {p:.3g}); significant if p < {p_n:.3g} ({fmt(k)} sigma)"
            if np.any(delta != 0):  # where it changed most, in units of its own sigma
                detail += "; " + pull_note(delta, kind, var, (lambda i: self.element_label(now, i)) if n > 1 else None)
            return Change(bool(sig), chi2, "chi2", None, detail)
        if "abs" in rule:
            a = float(rule["abs"])
            worst = float(np.max(np.abs(delta)))
            return Change(worst >= a, worst, "abs", None, f"max |delta| = {fmt(worst)}; significant if >= {fmt(a)}")
        if "rel" in rule:
            r = float(rule["rel"])
            mv = changed(pv, nv)
            with np.errstate(divide="ignore", invalid="ignore"):
                rel = np.where(mv, np.where(pv != 0, np.abs(delta) / np.abs(pv), math.inf), 0.0)
            worst = float(np.max(rel))
            return Change(worst >= r, worst, "rel", None, f"max |delta|/|prev| = {fmt(worst)}; significant if >= {fmt(r)}")
        # any_change
        count = int(np.sum(changed(pv, nv)))
        return Change(count > 0, float(count), "n_changed", None, f"{count} of {n} elements changed")
