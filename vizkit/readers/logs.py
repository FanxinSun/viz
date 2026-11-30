"""``regex``: numbers pulled out of text files (logs) with a regular expression.

    regex  source (a glob); pattern with a named group ``value``; reduce: sum|last|count|mean|max|all  -> scalar, sample (all)

The pattern is applied with ``re.finditer`` (MULTILINE) to every file that the glob matches, in sorted order; ``value`` is the number
each match captured. ``reduce`` combines them: ``sum``, ``last`` (the last match of the last file that has one), ``mean`` (with its
standard error), ``max``, ``count`` (the number of matches; the pattern needs no ``value`` group) or ``all`` (a sample of every
value). At most 50 MB of a file is read (``max_bytes`` changes that); when a file is longer the reader says so, beside the
parameter on the scorecard, and uses what it read.
"""

from __future__ import annotations

import glob
import math
import os
import re
from pathlib import Path

import numpy as np

from .. import io
from ..errors import ReaderError, SpecError
from ..products import _static_prefix
from ..registry import register_extractor
from .basic import _check_how, _need_form

REDUCERS = ("sum", "last", "count", "mean", "max", "all")
MAX_BYTES = 50 * 1024 * 1024


def _v_regex(spec, form):
    _check_how(spec, "regex", required=("source", "pattern", "reduce"), optional=("max_bytes",))
    _need_form("regex", form, ("scalar", "sample"))
    reduce = spec["reduce"]
    if reduce not in REDUCERS:
        raise SpecError(f"reader 'regex': reduce is one of {', '.join(REDUCERS)}, got {reduce!r}")
    if (reduce == "all") != (form.name == "sample"):
        raise SpecError(f"reader 'regex': reduce {reduce} gives a {'sample' if reduce == 'all' else 'scalar'}; the parameter's form is '{form.name}'")
    if not isinstance(spec["pattern"], str):
        raise SpecError("reader 'regex': pattern is a regular expression (a string)")
    try:
        rx = re.compile(spec["pattern"], re.MULTILINE)
    except re.error as exc:
        raise SpecError(f"reader 'regex': pattern is not a valid regular expression: {exc}") from None
    if reduce != "count" and "value" not in rx.groupindex:
        raise SpecError("reader 'regex': the pattern needs a named group (?P<value>...) that captures the number")
    mb = spec.get("max_bytes")
    if mb is not None and (isinstance(mb, bool) or not isinstance(mb, int) or mb <= 0):
        raise SpecError("reader 'regex': max_bytes is a positive integer")


@register_extractor("regex", validate=_v_regex)
def read_regex(spec, form, ctx):
    """Numbers from the text files a glob matches. See the module docstring."""
    base = spec.get("base", ctx.default_base)
    root = ctx.project.root if base == "project" else ctx.products.root
    source = spec["source"]
    pattern_path = source if os.path.isabs(source) else os.path.join(glob.escape(str(root)), source)
    io.guard_input_path(_static_prefix(pattern_path))
    files = sorted(Path(h) for h in glob.glob(pattern_path, recursive=True) if os.path.isfile(h))
    if not files:
        raise ReaderError(f"no file matches {source!r} under {ctx.show(root) if str(root) != str(ctx.project.root) else 'the project'}")
    rx = re.compile(spec["pattern"], re.MULTILINE)
    cap = spec.get("max_bytes", MAX_BYTES)
    values = []
    last = None
    count = 0
    for f in files:
        io.guard_input_path(f)
        ctx.tracker.note(f)
        text, truncated = ctx.text(f, cap)
        if truncated:
            ctx.note(f"{ctx.show(f)} is longer than {cap // (1024 * 1024) if cap >= 1024 * 1024 else cap} {'MB' if cap >= 1024 * 1024 else 'bytes'}: only its first part was read")
        for m in rx.finditer(text):
            count += 1
            if "value" not in rx.groupindex:
                continue
            raw = m.group("value")
            try:
                x = float(raw)
            except (TypeError, ValueError):
                raise ReaderError(f"{ctx.show(f)}: the value group captured {raw!r}, which is not a number") from None
            if not math.isfinite(x):
                raise ReaderError(f"{ctx.show(f)}: the value group captured {raw!r}, which is not finite")
            values.append(x)
    reduce = spec["reduce"]
    if reduce == "count":
        return {"value": float(count), "unc": 0.0}
    if not values:
        raise ReaderError(f"the pattern matches nothing in {len(files)} file{'s' if len(files) != 1 else ''} ({', '.join(ctx.show(f) for f in files[:3])}{', ...' if len(files) > 3 else ''})")
    arr = np.array(values)
    if reduce == "all":
        return {"values": arr}
    if reduce == "mean":
        return {"value": float(arr.mean()), "unc": float(arr.std(ddof=1) / math.sqrt(arr.size)) if arr.size > 1 else 0.0}
    return {"value": float({"sum": arr.sum(), "last": arr[-1], "max": arr.max()}[reduce]), "unc": 0.0}
