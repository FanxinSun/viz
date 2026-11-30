"""The built-in extractors: json, csv, npz, product, expr, residual.

An extractor is ``extract(spec, form, ctx) -> value dict`` of the parameter's form, registered with
``@register_extractor(name, validate=...)`` (``validate(spec, form)`` runs at load time). The keys ``reader``, ``base``
and ``uses`` of a spec belong to the framework; the other keys belong to the extractor.

    json     source, value (dotted key path), unc (key path or number), cov (key path)      -> scalar, vector, matrix
    csv      source, delimiter (default ","); curve: x_lo + x_hi or x, y, unc (column or number); vector: column, unc;
             sample: column
    tsv      as csv, tab-separated
    npz      source, value (key), unc (key or number)                                         -> vector, matrix, sample
    product  product, field (dotted path in the product's properties, e.g. data.events, rows) -> scalar
    expr     expr, unc (expression)                                                           -> scalar
    residual of, stat (default: from the id res.<param>.<stat>)                                -> scalar
"""

from __future__ import annotations

import json
import math
from typing import Any, Mapping

import numpy as np

from ..errors import FormError, ReaderError, SpecError
from ..expr import evaluate_scalar, parse
from ..registry import register_extractor

FRAMEWORK_KEYS = ("reader", "base", "uses")


def _check_how(spec: Mapping, reader: str, required=(), optional=()) -> None:
    allowed = set(required) | set(optional) | set(FRAMEWORK_KEYS)
    extra = sorted(set(spec) - allowed)
    if extra:
        raise SpecError(f"reader '{reader}': unknown field(s) {extra}; allowed: {sorted(allowed - set(FRAMEWORK_KEYS))}")
    missing = [k for k in required if k not in spec]
    if missing:
        raise SpecError(f"reader '{reader}' needs {missing}")
    if spec.get("base", "products") not in ("products", "project"):
        raise SpecError(f"reader '{reader}': base must be products or project, got {spec['base']!r}")
    for key in required + tuple(optional):
        if key in ("source", "value", "column", "x", "x_lo", "x_hi", "y", "cov", "product", "field", "expr") and key in spec:
            if reader == "json" and key in ("value", "cov") and is_key_list(spec[key]):
                continue  # C35: a list of keys, for a key that contains a dot
            if not isinstance(spec[key], str) or not spec[key]:
                what = "a non-empty string (a dotted path), or a list of keys" if reader == "json" and key in ("value", "cov") else "a non-empty string"
                raise SpecError(f"reader '{reader}': {key} must be {what}, got {spec[key]!r}")


def _is_number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _need_form(reader: str, form, allowed) -> None:
    if form.name not in allowed:
        raise SpecError(f"reader '{reader}' gives {', '.join(allowed)}; the parameter's form is '{form.name}'")


def is_key_list(x) -> bool:
    """C35: a non-empty list of keys, each a non-empty string: the path of a key that contains a dot, which a dotted string cannot address
    (``["0.000125.R.c9", "value"]``). A list is indexed by a key that reads as an integer (``["rows", "6", "n_sel"]``), as in a dotted path."""
    return isinstance(x, (list, tuple)) and len(x) > 0 and all(isinstance(k, str) and k != "" for k in x)


def dig(doc: Any, path: Any, what: str, where: str) -> Any:
    """Follow a key path into dicts and lists. ``path`` is a dotted string (a list is indexed by an integer segment), or, since step 5-6, a
    list of keys: each is taken whole, so a key such as ``0.000125.R.c9`` can be addressed (a key that reads as an integer indexes a list)."""
    segments = list(path) if is_key_list(path) else str(path).split(".")
    shown = json.dumps(list(path)) if is_key_list(path) else path
    cur = doc
    for seg in segments:
        if isinstance(cur, dict):
            if seg not in cur:
                raise ReaderError(f"{where}: {what} key path {shown if is_key_list(path) else repr(path)}: there is no key '{seg}' (keys: {', '.join(map(str, cur)) or 'none'})")
            cur = cur[seg]
        elif isinstance(cur, list):
            try:
                cur = cur[int(seg)]
            except (ValueError, IndexError):
                raise ReaderError(f"{where}: {what} key path {shown if is_key_list(path) else repr(path)}: '{seg}' is not an index into a list of {len(cur)}") from None
        else:
            raise ReaderError(f"{where}: {what} key path {shown if is_key_list(path) else repr(path)}: cannot go into a {type(cur).__name__} with '{seg}'")
    return cur


# --------------------------------------------------------------------------------------------------------------
# json

def _v_json(spec, form):
    _check_how(spec, "json", required=("source", "value"), optional=("unc", "cov"))
    _need_form("json", form, ("scalar", "vector", "matrix"))
    if "unc" in spec and not (_is_number(spec["unc"]) or isinstance(spec["unc"], str) or is_key_list(spec["unc"])):
        raise SpecError("reader 'json': unc is a key path (a dotted string or a list of keys) or a number")
    if "cov" in spec and form.name != "vector":
        raise SpecError("reader 'json': cov applies to vectors only")


@register_extractor("json", validate=_v_json)
def read_json(spec, form, ctx):
    path = ctx.path_for(spec)
    doc = ctx.json_doc(path)
    where = ctx.show(path)
    raw = dig(doc, spec["value"], "value", where)
    unc_spec = spec.get("unc")
    if form.name == "scalar":
        unc = 0.0
        if unc_spec is not None:
            unc = unc_spec if _is_number(unc_spec) else dig(doc, unc_spec, "unc", where)
        return {"value": raw, "unc": unc}
    val = np.asarray(raw)
    unc = None
    if unc_spec is not None:
        unc = np.full(val.shape, float(unc_spec)).tolist() if _is_number(unc_spec) else dig(doc, unc_spec, "unc", where)
    out = {"value": raw, "unc": unc}
    if form.name == "vector" and "cov" in spec:
        out["cov"] = dig(doc, spec["cov"], "cov", where)
    return out


# --------------------------------------------------------------------------------------------------------------
# csv

def _check_delimiter(spec, reader: str) -> None:
    d = spec.get("delimiter")
    if d is not None and (not isinstance(d, str) or len(d) != 1):
        raise SpecError(f"reader '{reader}': delimiter must be one character, got {d!r}")


def _v_csv(spec, form, reader: str = "csv"):
    _check_delimiter(spec, reader)
    if form.name == "curve":
        _check_how(spec, reader, required=("source", "y"), optional=("x", "x_lo", "x_hi", "unc", "delimiter"))
        if "x" in spec and ("x_lo" in spec or "x_hi" in spec):
            raise SpecError("reader 'csv': a curve has either x or x_lo and x_hi, not both")
        if "x" not in spec and not ("x_lo" in spec and "x_hi" in spec):
            raise SpecError("reader 'csv': a curve needs x, or x_lo and x_hi")
    elif form.name == "vector":
        _check_how(spec, reader, required=("source", "column"), optional=("unc", "delimiter"))
    elif form.name == "sample":
        _check_how(spec, reader, required=("source", "column"), optional=("delimiter",))
    else:
        raise SpecError(f"reader '{reader}' gives curve, vector or sample; the parameter's form is '{form.name}'")
    if "unc" in spec and not (_is_number(spec["unc"]) or isinstance(spec["unc"], str)):
        raise SpecError(f"reader '{reader}': unc is a column name or a number")


def _column(header, rows, name: str, where: str) -> list:
    if name not in header:
        raise ReaderError(f"{where}: no column '{name}' (columns: {', '.join(header)})")
    j = header.index(name)
    out = []
    for i, row in enumerate(rows, start=1):
        try:
            out.append(float(row[j]))
        except ValueError:
            raise ReaderError(f"{where}: column '{name}', data row {i}: not a number: {row[j]!r}") from None
    return out


def _v_tsv(spec, form):
    if "delimiter" in spec:
        raise SpecError("reader 'tsv': the delimiter is a tab; use reader 'csv' with a delimiter for another one")
    _v_csv(spec, form, "tsv")


def _read_table(spec, form, ctx, delimiter: str):
    path = ctx.path_for(spec)
    header, rows = ctx.csv_table(path, delimiter)
    return _table_value(spec, form, ctx, path, header, rows)


@register_extractor("csv", validate=_v_csv)
def read_csv(spec, form, ctx):
    return _read_table(spec, form, ctx, spec.get("delimiter", ","))


@register_extractor("tsv", validate=_v_tsv)
def read_tsv(spec, form, ctx):
    """As ``csv``, tab-separated: ``source``; a curve (x or x_lo + x_hi, y, unc), a vector (column, unc) or a sample (column)."""
    return _read_table(spec, form, ctx, "\t")


def _table_value(spec, form, ctx, path, header, rows):
    where = ctx.show(path)

    def col(name):
        return _column(header, rows, name, where)

    def unc_of(n):
        u = spec.get("unc")
        if u is None:
            return None
        return [float(u)] * n if _is_number(u) else col(u)

    if form.name == "curve":
        y = col(spec["y"])
        out = {"value": y, "unc": unc_of(len(y))}
        if "x" in spec:
            out["x"] = col(spec["x"])
        else:
            out["x_lo"], out["x_hi"] = col(spec["x_lo"]), col(spec["x_hi"])
        return out
    if form.name == "vector":
        v = col(spec["column"])
        return {"value": v, "unc": unc_of(len(v))}
    return {"values": np.array(col(spec["column"]), dtype=float)}


# --------------------------------------------------------------------------------------------------------------
# npz

def _v_npz(spec, form):
    _check_how(spec, "npz", required=("source", "value"), optional=("unc",))
    _need_form("npz", form, ("vector", "matrix", "sample"))
    if "unc" in spec and form.name == "sample":
        raise SpecError("reader 'npz': a sample has no unc")
    if "unc" in spec and not (_is_number(spec["unc"]) or isinstance(spec["unc"], str)):
        raise SpecError("reader 'npz': unc is an array name or a number")


@register_extractor("npz", validate=_v_npz)
def read_npz(spec, form, ctx):
    path = ctx.path_for(spec)
    arrays = ctx.npz(path)

    def get(name: str, what: str):
        if name not in arrays.files:
            raise ReaderError(f"{ctx.show(path)}: no array '{name}' for {what} (arrays: {', '.join(sorted(arrays.files))})")
        return np.array(arrays[name], dtype=float)

    val = get(spec["value"], "value")
    if form.name == "sample":
        return {"values": val}
    unc = spec.get("unc")
    if unc is None:
        u = None
    elif _is_number(unc):
        u = np.full(val.shape, float(unc))
    else:
        u = get(unc, "unc")
    return {"value": val.tolist(), "unc": None if u is None else u.tolist()}


# --------------------------------------------------------------------------------------------------------------
# product

def _v_product(spec, form):
    _check_how(spec, "product", required=("product", "field"), optional=("unc",))
    _need_form("product", form, ("scalar",))
    if "unc" in spec and not _is_number(spec["unc"]):
        raise SpecError("reader 'product': unc is a number")


@register_extractor("product", validate=_v_product)
def read_product(spec, form, ctx):
    first, *rest = spec["field"].split(".")
    cur = ctx.P[spec["product"]][first]
    where = f"product '{spec['product']}'"
    if rest:
        cur = dig(cur, ".".join(rest), f"field {spec['field']}", where)
    return {"value": cur, "unc": spec.get("unc", 0.0)}


# --------------------------------------------------------------------------------------------------------------
# expr

def _v_expr(spec, form):
    _check_how(spec, "expr", required=("expr",), optional=("unc",))
    _need_form("expr", form, ("scalar",))
    parse(spec["expr"])
    if "unc" in spec:
        if not isinstance(spec["unc"], str):
            raise SpecError("reader 'expr': unc is an expression (a string)")
        parse(spec["unc"])


@register_extractor("expr", validate=_v_expr)
def read_expr(spec, form, ctx):
    value = evaluate_scalar(spec["expr"], ctx.P, ctx.V, ctx.U)
    unc = evaluate_scalar(spec["unc"], ctx.P, ctx.V, ctx.U) if "unc" in spec else 0.0
    if unc < 0:
        raise FormError(f"the uncertainty expression gave {unc}, which is negative")
    return {"value": value, "unc": unc}


# --------------------------------------------------------------------------------------------------------------
# residual

def _v_residual(spec, form):
    _check_how(spec, "residual", optional=("of", "stat"))
    _need_form("residual", form, ("scalar",))
    for key in ("of", "stat"):
        if key in spec and not isinstance(spec[key], str):
            raise SpecError(f"reader 'residual': {key} must be a string")


@register_extractor("residual", validate=_v_residual)
def read_residual(spec, form, ctx):
    """One statistic of the residuals of a curve (``of``), promoted to a parameter: res.<param>.<stat>. The watch list fills in
    ``of`` and ``stat`` from the id. The residuals are computed when the curve is read, so this parameter comes after it."""
    from ..residuals import parse_stat

    parent, stat = spec["of"], parse_stat(spec["stat"])
    if parent in ctx.residual_errors:
        raise ReaderError(f"the residuals of '{parent}' are not available: {ctx.residual_errors[parent]}")
    result = ctx.residuals.get(parent)
    if result is None:
        raise ReaderError(f"the parameter '{parent}' has no value, so it has no residuals")
    return {"value": result.stat(stat), "unc": 0.0}
