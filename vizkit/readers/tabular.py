"""``manifest``: one number, or a sample, out of a run manifest (a csv or tsv with one row per job, file or run).

    manifest  source (csv, or tsv by its suffix; delimiter overrides); optional filter: {column: value};
              aggregate: count|sum|mean|max|min|values; column (not needed for count)             -> scalar, sample

``filter`` keeps the rows whose cell, as text, equals the given value (all the pairs must hold). ``count`` is the number of
rows kept; ``sum``, ``mean``, ``max`` and ``min`` aggregate the numeric ``column`` into a scalar and ``values`` gives it as a
sample. A scalar has no uncertainty except the mean, which has its standard error (the sample standard deviation over sqrt(n)).
"""

from __future__ import annotations

import math

import numpy as np

from ..errors import ReaderError, SpecError
from ..registry import register_extractor
from .basic import _check_how, _need_form

AGGREGATES = ("count", "sum", "mean", "max", "min", "values")


def _v_manifest(spec, form):
    _check_how(spec, "manifest", required=("source", "aggregate"), optional=("column", "filter", "delimiter"))
    _need_form("manifest", form, ("scalar", "sample"))
    agg = spec["aggregate"]
    if agg not in AGGREGATES:
        raise SpecError(f"reader 'manifest': aggregate is one of {', '.join(AGGREGATES)}, got {agg!r}")
    if (agg == "values") != (form.name == "sample"):
        raise SpecError(f"reader 'manifest': aggregate {agg} gives a {'sample' if agg == 'values' else 'scalar'}; the parameter's form is '{form.name}'")
    if agg != "count" and "column" not in spec:
        raise SpecError(f"reader 'manifest': aggregate {agg} needs a column")
    f = spec.get("filter")
    if f is not None and not (isinstance(f, dict) and f and all(isinstance(k, str) for k in f)):
        raise SpecError("reader 'manifest': filter is a mapping of column name to value")
    d = spec.get("delimiter")
    if d is not None and (not isinstance(d, str) or len(d) != 1):
        raise SpecError("reader 'manifest': delimiter is one character")


@register_extractor("manifest", validate=_v_manifest)
def read_manifest(spec, form, ctx):
    """An aggregate of a column of a manifest. See the module docstring."""
    path = ctx.path_for(spec)
    delimiter = spec.get("delimiter") or ("\t" if str(path).endswith((".tsv", ".tab")) else ",")
    header, rows = ctx.csv_table(path, delimiter)
    where = ctx.show(path)
    for column, want in (spec.get("filter") or {}).items():
        if column not in header:
            raise ReaderError(f"{where}: no column '{column}' to filter on (columns: {', '.join(header)})")
        j = header.index(column)
        rows = [r for r in rows if r[j] == str(want)]
    agg = spec["aggregate"]
    if agg == "count":
        return {"value": float(len(rows)), "unc": 0.0}
    column = spec["column"]
    if column not in header:
        raise ReaderError(f"{where}: no column '{column}' (columns: {', '.join(header)})")
    if not rows:
        raise ReaderError(f"{where}: no row is left after the filter, so there is nothing to take the {agg} of")
    j = header.index(column)
    try:
        values = np.array([float(r[j]) for r in rows], dtype=float)
    except ValueError as exc:
        raise ReaderError(f"{where}: column '{column}' is not numeric ({exc})") from None
    if not np.all(np.isfinite(values)):
        raise ReaderError(f"{where}: column '{column}' has NaN or infinite entries")
    if agg == "values":
        return {"values": values}
    if agg == "mean":
        return {"value": float(values.mean()), "unc": float(values.std(ddof=1) / math.sqrt(values.size)) if values.size > 1 else 0.0}
    return {"value": float({"sum": values.sum, "max": values.max, "min": values.min}[agg]()), "unc": 0.0}
