"""``yoda``: a curve from a YODA 2 text file (``.yoda`` or ``.yoda.gz``), in pure python.

    yoda  source, object (the path of the object in the file); for a histogram density: true|false (required);
          optional errors: [source names] (combined in quadrature)                                      -> curve

It reads the YODA 2 text objects ``HISTO1D_V3``, ``ESTIMATE1D_V3`` and ``SCATTER2D_V3`` and names any other type it meets
(``COUNTER_V3``, ``BINNEDESTIMATE<S>_V3``, ...) in the error it raises, without crashing on it. Where the ``yoda`` Python
module is available the tests cross-check this reader against it on files the module writes.

* **Histo1D:** the bins are the declared edges (the underflow and overflow rows are dropped); the value is ``sumW`` (with
  ``density: true``, divided by the bin width) and the uncertainty ``sqrt(sumW2)`` (likewise). Its only error source is
  ``stat``; ``errors``, if given, may only name it.
* **Estimate1D:** the bins are the declared edges; the value is the first column; each error source named in ``ErrorLabels`` has
  a downward and an upward magnitude (``errDn``, ``errUp``). ``errors`` picks the sources to combine in quadrature (default:
  all); ``unc_hi`` and ``unc_lo`` are the quadrature sums of the upward and downward parts and ``unc`` is their mean.
* **Scatter2D:** the points are ``(val1, val2)``; the uncertainty is that of the second coordinate (``err2-``, ``err2+``).
"""

from __future__ import annotations

import gzip
import json
import math
import re
from typing import Dict, List, Optional, Tuple

from .. import io
from ..errors import ReaderError, SpecError
from ..registry import register_extractor
from .basic import _check_how, _need_form
from .hepdata import combine

_BEGIN = re.compile(r"^BEGIN YODA_(.+?)_V(\d+)\s+(.*?)\s*$")
_KEY_LINE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*:")
READS = {"HISTO1D": "Histo1D", "ESTIMATE1D": "Estimate1D", "SCATTER2D": "Scatter2D"}


def _v_yoda(spec, form):
    _check_how(spec, "yoda", required=("source", "object"), optional=("density", "errors"))
    _need_form("yoda", form, ("curve",))
    if "density" in spec and not isinstance(spec["density"], bool):
        raise SpecError("reader 'yoda': density is true or false")
    errors = spec.get("errors")
    if errors is not None and not (isinstance(errors, list) and errors and all(isinstance(e, str) and e for e in errors)):
        raise SpecError("reader 'yoda': errors is a non-empty list of error source names")


def _file_text(ctx, path) -> str:
    raw = ctx._read(path)  # guarded input read
    if str(path).endswith(".gz"):
        try:
            raw = gzip.decompress(raw)
        except (OSError, EOFError) as exc:
            raise ReaderError(f"{ctx.show(path)}: not a valid gzip file: {exc}") from None
    return raw.decode("utf-8", "replace")


def _index(ctx, path) -> tuple:
    """(lines, {object path: (type, version, first line, last line)}) of a YODA file, cached for the build."""
    key = ("yoda", str(path))
    if key not in ctx._cache:
        lines = _file_text(ctx, path).split("\n")
        entries: Dict[str, tuple] = {}
        start = None
        for i, line in enumerate(lines):
            if line.startswith("BEGIN YODA_"):
                m = _BEGIN.match(line)
                start = (m.group(1), int(m.group(2)), m.group(3), i) if m else None
            elif line.startswith("END YODA_") and start is not None:
                entries.setdefault(start[2], (start[0], start[1], start[3], i))
                start = None
        ctx._cache[key] = (lines, entries)
    return ctx._cache[key]


def object_types(ctx, path) -> Dict[str, str]:
    """{object path: type name} of every object in a YODA file (``HISTO1D``, ``BINNEDESTIMATE<S>``, ...)."""
    return {p: e[0] for p, e in _index(ctx, path)[1].items()}


def _parse_object(lines: List[str], first: int, last: int) -> dict:
    headers: Dict[str, str] = {}
    edges: Dict[str, List[float]] = {}
    columns: List[str] = []
    rows: List[List[str]] = []
    in_body = False
    for line in lines[first + 1:last]:
        s = line.strip()
        if not in_body:
            if s == "---":
                in_body = True
            elif s:
                key, _, value = line.partition(":")
                headers[key.strip()] = value.strip()
            continue
        if not s:
            continue
        if s.startswith("Edges("):
            axis, _, rest = s.partition(":")
            edges[axis[len("Edges("):-1]] = json.loads(rest)
        elif _KEY_LINE.match(s):  # "ErrorLabels: [...]" and the like come after the separator too: not a data row
            key, _, value = s.partition(":")
            headers[key.strip()] = value.strip()
        elif s.startswith("#"):
            if not rows:
                tokens = s[1:].split()
                if tokens and not tokens[0].endswith(":"):  # "# Mean: 5.08" is a statistics comment, not the column names
                    columns = tokens
        else:
            rows.append(s.split())
    return {"headers": headers, "edges": edges, "columns": columns, "rows": rows}


def _cell(token: str) -> Optional[float]:
    if token == "---":
        return None
    try:
        return float(token)
    except ValueError:
        raise ReaderError(f"{token!r} is not a number") from None


def _drop_flow(rows: List[list], nbins: int, what: str) -> List[list]:
    if len(rows) == nbins + 2:
        return rows[1:-1]
    if len(rows) == nbins:
        return rows
    raise ReaderError(f"{what}: {len(rows)} data rows for {nbins} bins (expected {nbins + 2} with the underflow and overflow rows)")


def _col(columns: List[str], name: str, what: str) -> int:
    if name not in columns:
        raise ReaderError(f"{what}: no column '{name}' (columns: {', '.join(columns)})")
    return columns.index(name)


@register_extractor("yoda", validate=_v_yoda)
def read_yoda(spec, form, ctx):
    """A curve from one object of a YODA file. See the module docstring."""
    path = ctx.path_for(spec)
    lines, entries = _index(ctx, path)
    where = ctx.show(path)
    name = spec["object"]
    if name not in entries:
        known = sorted(entries)
        raise ReaderError(f"{where}: no object '{name}' ({len(known)} objects" + (f", for example {', '.join(known[:3])}" if known else "") + ")")
    kind, version, first, last = entries[name]
    if kind not in READS or version != 3:
        raise ReaderError(f"{where}: object '{name}' is of type {kind} (YODA v{version}), which the yoda reader does not read "
                          f"(it reads {', '.join(f'{v} ({k}_V3)' for k, v in READS.items())})")
    obj = _parse_object(lines, first, last)
    at = f"{where}: object '{name}'"
    want = spec.get("errors")
    try:
        if kind == "HISTO1D":
            return _histo(obj, spec, want, at)
        if kind == "ESTIMATE1D":
            return _estimate(obj, want, at)
        return _scatter(obj, want, at)
    except ReaderError as exc:
        if str(exc).startswith(at):
            raise
        raise ReaderError(f"{at}: {exc}") from None


def _bins(obj: dict, at: str) -> Tuple[List[float], List[float]]:
    edges = obj["edges"].get("A1")
    if not edges or len(edges) < 2:
        raise ReaderError(f"{at}: no Edges(A1)")
    return edges[:-1], edges[1:]


def _histo(obj, spec, want, at) -> dict:
    if "density" not in spec:
        raise ReaderError(f"{at}: a histogram needs density: true or false (divide by the bin width, or not)")
    if want is not None and want != ["stat"]:
        raise ReaderError(f"{at}: a histogram has one error source, 'stat'; errors asks for {want}")
    lo, hi = _bins(obj, at)
    cols = obj["columns"]
    rows = _drop_flow(obj["rows"], len(lo), at)
    i_w, i_w2 = _col(cols, "sumW", at), _col(cols, "sumW2", at)
    vals, uncs = [], []
    for k, row in enumerate(rows):
        w, w2 = _cell(row[i_w]), _cell(row[i_w2])
        scale = 1.0 / (hi[k] - lo[k]) if spec["density"] else 1.0
        vals.append(w * scale)
        uncs.append(math.sqrt(max(w2, 0.0)) * scale)
    return {"x_lo": lo, "x_hi": hi, "value": vals, "unc": uncs}


def _estimate(obj, want, at) -> dict:
    lo, hi = _bins(obj, at)
    cols = obj["columns"]
    rows = _drop_flow(obj["rows"], len(lo), at)
    labels = json.loads(obj["headers"]["ErrorLabels"]) if "ErrorLabels" in obj["headers"] else []
    sources = []  # (label, column of errDn, column of errUp)
    k = 1
    while f"errDn({k})" in cols and f"errUp({k})" in cols:
        sources.append((labels[k - 1] if k - 1 < len(labels) else str(k), cols.index(f"errDn({k})"), cols.index(f"errUp({k})")))
        k += 1
    if want is not None:
        known = [s[0] for s in sources]
        missing = [w for w in want if w not in known]
        if missing:
            raise ReaderError(f"{at}: no error source {missing} (sources: {', '.join(known) or 'none'})")
        sources = [s for s in sources if s[0] in want]
    i_v = _col(cols, "value", at)
    vals, uncs, los, his, asym = [], [], [], [], False
    for b, row in enumerate(rows):
        v = _cell(row[i_v])
        if v is None or math.isnan(v):
            raise ReaderError(f"{at}: bin {b} has no value (nan): the estimate is not filled")
        parts = []
        for _, i_dn, i_up in sources:
            dn, up = _cell(row[i_dn]), _cell(row[i_up])
            parts.append((abs(up or 0.0), abs(dn or 0.0)))
        unc, l, h, a = combine(parts)
        vals.append(v)
        uncs.append(unc)
        los.append(l)
        his.append(h)
        asym = asym or a
    out = {"x_lo": lo, "x_hi": hi, "value": vals, "unc": uncs}
    if asym:
        out["unc_lo"], out["unc_hi"] = los, his
    return out


def _scatter(obj, want, at) -> dict:
    if want is not None:
        raise ReaderError(f"{at}: a scatter has no named error sources; leave errors out")
    cols = obj["columns"]
    i_x, i_y = _col(cols, "val1", at), _col(cols, "val2", at)
    i_dn, i_up = _col(cols, "err2-", at), _col(cols, "err2+", at)
    xs, ys, uncs, los, his, asym = [], [], [], [], [], False
    for row in obj["rows"]:
        xs.append(_cell(row[i_x]))
        ys.append(_cell(row[i_y]))
        unc, l, h, a = combine([(abs(_cell(row[i_up]) or 0.0), abs(_cell(row[i_dn]) or 0.0))])
        uncs.append(unc)
        los.append(l)
        his.append(h)
        asym = asym or a
    if not xs:
        raise ReaderError(f"{at}: the scatter has no points")
    out = {"x": xs, "value": ys, "unc": uncs}
    if asym:
        out["unc_lo"], out["unc_hi"] = los, his
    return out
