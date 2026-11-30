"""HEPData readers: ``hepdata_json`` (a table as HEPData serves it) and ``hepdata_csv`` (the tidy CSV made from it in a project).

    hepdata_json  source; y_header or y_index; qualifiers; errors {use: [labels], combine: quad}   -> curve
    hepdata_csv   source; series; errors {use: [labels], combine: quad}                          -> curve

Both give a curve: bins (``x_lo``, ``x_hi``) when every point has a low and a high edge, else points (``x``). The uncertainty
is the quadrature sum of the error sources named in ``errors.use``. A source may be asymmetric (``asymerror`` in the JSON,
the dict string ``"{'minus': '-0.0014', 'plus': '0.0013'}"`` in the CSV); then ``unc_hi`` and ``unc_lo`` are the quadrature
sums of the upward and downward parts (a symmetric source counts in both), ``unc`` is their mean, (plus + |minus|)/2, and
``unc_lo``/``unc_hi`` are kept for drawing. A percentage (``"5%"``) is a fraction of |y|.

**hepdata_json.** ``y_header`` (the name of the dependent variable) or ``y_index`` (0, 1, ... among the dependent variables)
picks the column of a table that has several; ``qualifiers: {type: value}`` picks it by the qualifiers of its group (for
example ``{"SQRT(S)": "9620 GEV"}``). With one dependent variable none is needed. The error labels are those of the
table (``stat``, ``sys``, ...). Only tables with one independent variable are read.

**hepdata_csv.** The first lines may be ``#`` comments; the columns are ``x_low, x_high, x_mid, series, y`` and one ``err_<label>``
column per error source (so ``use: [stat, sys]`` reads ``err_stat`` and ``err_sys``). ``series`` is the exact string of the
``series`` column to read; it may be left out when the file has only one.
"""

from __future__ import annotations

import ast
import math
import re
from typing import List, Mapping, Optional, Tuple

import numpy as np

from ..errors import ReaderError, SpecError
from ..registry import register_extractor
from .basic import _check_how, _is_number, _need_form

#: a dict of numeric strings, nothing else: ``{'minus': '-0.0014', 'plus': '0.0013'}``
_NUMBER = r"""['"]?[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?['"]?"""
_ASYM_DICT = re.compile(rf"""^\{{\s*['"](?:plus|minus)['"]\s*:\s*{_NUMBER}\s*(?:,\s*['"](?:plus|minus)['"]\s*:\s*{_NUMBER}\s*)?,?\s*\}}$""")


def number(value, what: str) -> float:
    """A finite float from a number or a numeric string."""
    try:
        x = float(value)
    except (TypeError, ValueError):
        raise ReaderError(f"{what}: {value!r} is not a number") from None
    if not math.isfinite(x):
        raise ReaderError(f"{what}: {value!r} is not finite")
    return x


def parse_asymmetric(text: str, what: str) -> Tuple[float, float]:
    """(plus, minus) magnitudes of an asymmetric error written as a dict string. ``ast.literal_eval`` only runs after the text has
    been checked to be a dict of numeric strings with the keys plus and minus."""
    s = text.strip()
    if not _ASYM_DICT.match(s):
        raise ReaderError(f"{what}: {text!r} is neither a number nor a dict of numeric strings with the keys plus and minus")
    parsed = ast.literal_eval(s)
    if not isinstance(parsed, dict) or not set(parsed) <= {"plus", "minus"}:
        raise ReaderError(f"{what}: {text!r} must be a dict with the keys plus and minus")
    return abs(number(parsed.get("plus", 0.0), what)), abs(number(parsed.get("minus", 0.0), what))


def symmetric_magnitude(value, y: float, what: str) -> float:
    """A symmetric error: a number, or a percentage of |y|."""
    if isinstance(value, str) and value.strip().endswith("%"):
        return abs(number(value.strip()[:-1], what)) / 100.0 * abs(y)
    return abs(number(value, what))


def check_errors(spec: Mapping, reader: str) -> None:
    """``errors: {use: [labels], combine: quad}``: the sources to combine, and how (only quadrature)."""
    err = spec.get("errors")
    if not isinstance(err, dict):
        raise SpecError(f"reader '{reader}': errors is {{use: [labels], combine: quad}}")
    extra = sorted(set(err) - {"use", "combine"})
    if extra:
        raise SpecError(f"reader '{reader}': errors has unknown field(s) {extra}; allowed: use, combine")
    use = err.get("use")
    if not isinstance(use, list) or not use or not all(isinstance(u, str) for u in use):
        raise SpecError(f"reader '{reader}': errors.use must be a non-empty list of error labels")
    if err.get("combine", "quad") != "quad":
        raise SpecError(f"reader '{reader}': errors.combine must be quad (the sources are added in quadrature), got {err['combine']!r}")


def combine(parts: List[Tuple[float, float]]) -> Tuple[float, float, float, bool]:
    """(unc, unc_lo, unc_hi, asymmetric) of error sources given as (hi, lo) magnitudes: quadrature sums, ``unc`` their mean."""
    hi = math.sqrt(sum(h * h for h, _ in parts))
    lo = math.sqrt(sum(l * l for _, l in parts))
    return (hi + lo) / 2.0, lo, hi, any(h != l for h, l in parts)


def _curve(xs_lo, xs_hi, xs, ys, uncs, los, his, any_asym) -> dict:
    out: dict = {"value": ys, "unc": uncs}
    if xs_lo is not None:
        out["x_lo"], out["x_hi"] = xs_lo, xs_hi
    else:
        out["x"] = xs
    if any_asym:
        out["unc_lo"], out["unc_hi"] = los, his
    return out


# --------------------------------------------------------------------------------------------------------------
# hepdata_json

def _v_hepdata_json(spec, form):
    _check_how(spec, "hepdata_json", required=("source", "errors"), optional=("y_header", "y_index", "qualifiers"))
    _need_form("hepdata_json", form, ("curve",))
    check_errors(spec, "hepdata_json")
    if "y_header" in spec and not isinstance(spec["y_header"], str):
        raise SpecError("reader 'hepdata_json': y_header is the name of a dependent variable")
    if "y_index" in spec and (isinstance(spec["y_index"], bool) or not isinstance(spec["y_index"], int) or spec["y_index"] < 0):
        raise SpecError("reader 'hepdata_json': y_index is a non-negative integer")
    q = spec.get("qualifiers")
    if q is not None and not (isinstance(q, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in q.items())):
        raise SpecError("reader 'hepdata_json': qualifiers is a mapping of qualifier type to value, both strings")


def _dependent_names(doc: dict, x_count: int) -> List[str]:
    names: List[str] = []
    for h in doc["headers"][x_count:]:
        names += [str(h.get("name", ""))] * int(h.get("colspan", 1))
    return names


def _choose_column(doc: dict, names: List[str], n_dep: int, spec: Mapping, where: str) -> int:
    first = doc["values"][0]["y"]
    groups = [int(first[j].get("group", 0)) for j in range(n_dep)]
    candidates = list(range(n_dep))
    if "y_index" in spec:
        candidates = [j for j in candidates if j == spec["y_index"]]
    if "y_header" in spec:
        candidates = [j for j in candidates if names[j] == spec["y_header"]]
    for qtype, qvalue in (spec.get("qualifiers") or {}).items():
        entries = (doc.get("qualifiers") or {}).get(qtype, [])
        ok_groups = {int(e.get("group", 0)) for e in entries if str(e.get("value")) == qvalue}
        candidates = [j for j in candidates if groups[j] in ok_groups]
    if len(candidates) == 1:
        return candidates[0]
    listing = "; ".join(f"index {j}: {names[j]!r} (group {groups[j]})" for j in range(n_dep))
    if not candidates:
        raise ReaderError(f"{where}: no dependent variable matches the selection; the table has {listing}")
    raise ReaderError(f"{where}: the selection leaves {len(candidates)} dependent variables ({listing}); choose one with y_header, y_index or qualifiers")


@register_extractor("hepdata_json", validate=_v_hepdata_json)
def read_hepdata_json(spec, form, ctx):
    """A HEPData table (JSON) as a curve. See the module docstring."""
    path = ctx.path_for(spec)
    doc = ctx.json_doc(path)
    where = ctx.show(path)
    if not isinstance(doc, dict) or not isinstance(doc.get("values"), list) or not isinstance(doc.get("headers"), list):
        raise ReaderError(f"{where}: not a HEPData table (it has no 'headers' and 'values')")
    x_count = int(doc.get("x_count", 1))
    if x_count != 1:
        raise ReaderError(f"{where}: the table has {x_count} independent variables; only one is supported")
    if not doc["values"]:
        raise ReaderError(f"{where}: the table has no values")
    names = _dependent_names(doc, x_count)
    n_dep = len(doc["values"][0]["y"])
    if len(names) != n_dep:
        raise ReaderError(f"{where}: {len(names)} dependent headers but {n_dep} dependent values per point")
    j = _choose_column(doc, names, n_dep, spec, where) if (n_dep > 1 or any(k in spec for k in ("y_header", "y_index", "qualifiers"))) else 0
    use = spec["errors"]["use"]
    seen_labels = set()
    lows, highs, mids, ys, uncs, los, his, asym = [], [], [], [], [], [], [], False
    def has_edges(r) -> bool:
        return "low" in r["x"][0] and "high" in r["x"][0]

    binned = has_edges(doc["values"][0])
    for i, row in enumerate(doc["values"]):
        at = f"{where}: point {i}"
        x = row["x"][0]
        if has_edges(row) != binned:
            raise ReaderError(f"{at}: the x values mix bins (low, high) and points (value): the first point {'has' if binned else 'has no'} edges and this one "
                              f"{'has none' if binned else 'has'}")
        if binned:
            lows.append(number(x["low"], f"{at} x.low"))
            highs.append(number(x["high"], f"{at} x.high"))
        elif "value" in x:
            mids.append(number(x["value"], f"{at} x.value"))
        else:
            raise ReaderError(f"{at}: the x entry has neither low and high nor value")
        entry = row["y"][j]
        y = number(entry.get("value"), f"{at} y.value")
        parts = []
        for e in entry.get("errors", []):
            label = str(e.get("label", ""))
            seen_labels.add(label)
            if label not in use:
                continue
            if "asymerror" in e:
                a = e["asymerror"]
                parts.append((abs(number(a.get("plus", 0.0), f"{at} error '{label}' plus")), abs(number(a.get("minus", 0.0), f"{at} error '{label}' minus"))))
            elif "symerror" in e:
                m = symmetric_magnitude(e["symerror"], y, f"{at} error '{label}'")
                parts.append((m, m))
            else:
                raise ReaderError(f"{at}: error '{label}' has neither symerror nor asymerror")
        ys.append(y)
        unc, lo, hi, a = combine(parts)
        uncs.append(unc)
        los.append(lo)
        his.append(hi)
        asym = asym or a
    missing = [u for u in use if u not in seen_labels]
    if missing:
        raise ReaderError(f"{where}: no error source labelled {missing} (the labels in the table: {sorted(seen_labels) or 'none'})")
    return _curve(lows if binned else None, highs if binned else None, mids, ys, uncs, los, his, asym)


# --------------------------------------------------------------------------------------------------------------
# hepdata_csv

def _v_hepdata_csv(spec, form):
    _check_how(spec, "hepdata_csv", required=("source", "errors"), optional=("series",))
    _need_form("hepdata_csv", form, ("curve",))
    check_errors(spec, "hepdata_csv")
    if "series" in spec and not isinstance(spec["series"], str):
        raise SpecError("reader 'hepdata_csv': series is the exact string of the series column")


def _cell(row, header, name: str) -> Optional[str]:
    return row[header.index(name)] if name in header else None


@register_extractor("hepdata_csv", validate=_v_hepdata_csv)
def read_hepdata_csv(spec, form, ctx):
    """The tidy CSV made from a HEPData table (in a project): a curve. See the module docstring."""
    path = ctx.path_for(spec)
    header, rows = ctx.csv_table(path)
    where = ctx.show(path)
    if "y" not in header:
        raise ReaderError(f"{where}: no column 'y' (columns: {', '.join(header)})")
    if "series" in header:
        series = sorted({r[header.index("series")] for r in rows})
        if "series" in spec:
            rows = [r for r in rows if r[header.index("series")] == spec["series"]]
            if not rows:
                raise ReaderError(f"{where}: no rows with series {spec['series']!r} (the series in the file: {', '.join(map(repr, series))})")
        elif len(series) > 1:
            raise ReaderError(f"{where}: the file has {len(series)} series ({', '.join(map(repr, series))}); name one with series")
    elif "series" in spec:
        raise ReaderError(f"{where}: no column 'series' to select {spec['series']!r} from (columns: {', '.join(header)})")
    if not rows:
        raise ReaderError(f"{where}: no data rows")
    use = spec["errors"]["use"]
    cols = [f"err_{u}" for u in use]
    missing = [c for c in cols if c not in header]
    if missing:
        available = [h for h in header if h.startswith("err_")]
        raise ReaderError(f"{where}: no column {missing} (error columns in the file: {', '.join(available) or 'none'})")
    has_bins = "x_low" in header and "x_high" in header and all(_cell(r, header, "x_low") and _cell(r, header, "x_high") for r in rows)
    if not has_bins and "x_mid" not in header:
        raise ReaderError(f"{where}: needs x_low and x_high on every row, or an x_mid column (columns: {', '.join(header)})")
    lows, highs, mids, ys, uncs, los, his, asym = [], [], [], [], [], [], [], False
    for i, r in enumerate(rows):
        at = f"{where}: data row {i + 1}"
        if has_bins:
            lows.append(number(_cell(r, header, "x_low"), f"{at} x_low"))
            highs.append(number(_cell(r, header, "x_high"), f"{at} x_high"))
        else:
            mids.append(number(_cell(r, header, "x_mid"), f"{at} x_mid"))
        y = number(_cell(r, header, "y"), f"{at} y")
        parts = []
        for c in cols:
            text = (_cell(r, header, c) or "").strip()
            if text == "":
                parts.append((0.0, 0.0))
            elif text.startswith("{"):
                parts.append(parse_asymmetric(text, f"{at} {c}"))
            else:
                m = symmetric_magnitude(text, y, f"{at} {c}")
                parts.append((m, m))
        ys.append(y)
        unc, lo, hi, a = combine(parts)
        uncs.append(unc)
        los.append(lo)
        his.append(hi)
        asym = asym or a
    return _curve(lows if has_bins else None, highs if has_bins else None, mids, ys, uncs, los, his, asym)
