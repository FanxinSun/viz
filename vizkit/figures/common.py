"""Helpers shared by the views: axis labels, the positions of a curve's elements, the outline of an element that is outside its
expectation, and the figure that says why there is nothing to draw."""

from __future__ import annotations

import math
import textwrap
from typing import List, Optional

import numpy as np

from .. import style
from .base import Rendered

CRITICAL = style.STATUS["critical"]
BAND_FILL = "#e3e3e3"


def band_geometry(param, expect, scalar: bool) -> tuple:
    """(lo, hi, kind, note) of what is shaded or drawn for a parameter's expectation: kind is "band" (a filled range), "limits"
    (lines), "tolerance" (the distance d <= 1 of a non-scalar) or None, with a note saying why nothing is drawn. ``expect`` is the
    evaluated ``expect.Expect`` of one value (or None)."""
    if not scalar:
        return 0.0, 1.0, "tolerance", None
    geom = None if expect is None else expect.geometry
    kind = param.expectation["kind"]
    if geom is None:
        why = "no expectation yet" if kind == "watch" else f"the expectation kind '{kind}' has no drawing geometry"
        return None, None, None, f"{why}: nothing is shaded"
    if geom["kind"] in ("reference", "band", "null") and geom.get("lo") is not None:
        return float(np.asarray(geom["lo"], dtype=float).ravel()[0]), float(np.asarray(geom["hi"], dtype=float).ravel()[0]), "band", None
    if geom["kind"] == "bound":
        lo, hi = geom.get("lo"), geom.get("hi")
        if geom.get("abs"):
            lo, hi = (-hi if hi is not None else None), hi
        return lo, hi, "limits", None
    return None, None, None, f"the expectation kind '{kind}' is not drawn as a band: nothing is shaded"


def axis_label(param, wrap: int = 0) -> str:
    """The parameter's name, then its unit in parentheses (wrapped onto multiple lines when ``wrap > 0``)."""
    full = f"{param.name} ({param.unit})" if param.unit else param.name
    if wrap > 0 and len(full) > wrap:
        return "\n".join(textwrap.wrap(full, width=wrap, break_long_words=False, break_on_hyphens=False))
    return full


def set_header(ax, main_text: str, tag_text: str, right_text: Optional[str], max_chars: int = 58, right_size: float = 8.2, right_color: str = "#444851") -> None:
    """Place left and right axes titles without horizontal collision: when ``main_text   tag_text`` plus ``right_text`` exceeds
    ``max_chars``, move ``tag_text`` onto the baseline across from ``right_text`` and wrap ``main_text`` above it."""
    single = f"{main_text}   {tag_text}" if tag_text else main_text
    right_len = (len(right_text) + 4) if right_text else 0
    if tag_text and len(single) + right_len > max_chars:
        top = "\n".join(textwrap.wrap(main_text, width=max_chars, break_long_words=False, break_on_hyphens=False))
        left = f"{top}\n{tag_text}"
    elif len(single) > max_chars:
        left = "\n".join(textwrap.wrap(single, width=max_chars, break_long_words=False, break_on_hyphens=False))
    else:
        left = single
    ax.set_title(left, loc="left", fontweight="bold")
    if right_text:
        ax.set_title(right_text, loc="right", fontsize=right_size, fontweight="normal", color=right_color)


def positions(param, value: dict) -> tuple:
    """(xc, half-width or None, x_lo or None, x_hi or None, kind) of every element of a curve or vector value: the bin centres
    and half widths of a binned curve, the x of a curve of points, or the index of a vector element."""
    if param.form_name == "curve":
        if "x_lo" in value:
            lo, hi = np.asarray(value["x_lo"], dtype=float), np.asarray(value["x_hi"], dtype=float)
            return (lo + hi) / 2.0, (hi - lo) / 2.0, lo, hi, "bins"
        x = np.asarray(value["x"], dtype=float)
        return x, None, None, None, "points"
    n = len(value["value"])
    return np.arange(n, dtype=float), None, None, None, "index"


def element_id(param, value: dict, index: int) -> str:
    """The short identifier of an element in a card's ``marked``: ``7`` for a bin, a point or a vector element, ``[0,1]`` for a
    matrix cell."""
    if param.form_name == "matrix":
        cols = np.asarray(value["value"]).shape[1]
        i, j = divmod(index, cols)
        return f"[{i},{j}]"
    return str(index)


def critical_outline(ax, x, y, size: float = 120.0) -> None:
    """Outline points in the critical colour (an element outside its expectation)."""
    if len(x):
        ax.scatter(x, y, s=size, facecolors="none", edgecolors=CRITICAL, linewidths=1.6, zorder=6, label="outside the expectation")


def no_value(ctx, spec, family_what: str, d) -> Rendered:
    """A figure that says there is nothing to draw, and why (an extraction that failed)."""
    why = d.error or "the parameter has no value in this iteration"
    return Rendered(title=f"{d.param.name} [{d.param.id}]: no value", caption=f"{family_what} of {d.param.id} could not be drawn: {why}",
                    what_to_look_for="the reason in the note; fix the input and build again", params_served=[d.param.id],
                    columns=["note"], rows=[{"note": why}], notes=[why])


def finite_or_nan(a) -> np.ndarray:
    """An array with the infinities replaced by NaN, for drawing (the CSV keeps the true values)."""
    a = np.asarray(a, dtype=float)
    return np.where(np.isfinite(a), a, np.nan)


def short(x, digits: int = 4) -> str:
    if x is None:
        return "—"
    if isinstance(x, float) and math.isinf(x):
        return "inf" if x > 0 else "-inf"
    return format(float(x), f".{digits}g")


LEGEND_RANK = (("now", 0), ("reference", 1), ("tolerance band", 2), ("band", 2), ("bound", 2), ("previous", 3), ("baseline", 4), ("outside", 5))


def legend_if_any(ax, **kw) -> None:
    """The legend, in a fixed order: now, the reference, the band, the previous, the baseline, the outlined elements."""
    handles, labels = ax.get_legend_handles_labels()
    if not handles:
        return
    rank = lambda lab: next((r for key, r in LEGEND_RANK if lab.startswith(key)), 9)  # noqa: E731
    order = sorted(range(len(labels)), key=lambda i: (rank(labels[i]), i))
    ax.legend([handles[i] for i in order], [labels[i] for i in order], **kw)


def padded_limits(arrays, log: bool = False, pad: float = 0.06, top_pad: Optional[float] = None) -> Optional[tuple]:
    """y limits that include every finite value of ``arrays`` with a margin; None when there is none."""
    vals = np.concatenate([np.asarray(a, dtype=float).ravel() for a in arrays if a is not None]) if arrays else np.array([])
    vals = vals[np.isfinite(vals)]
    if log:
        vals = vals[vals > 0]
    if vals.size == 0:
        return None
    lo, hi = float(vals.min()), float(vals.max())
    hi_pad = pad if top_pad is None else top_pad
    if log:
        return lo / (1.0 + 4 * pad) ** 2, hi * (1.0 + 4 * hi_pad) ** 2
    span = hi - lo
    margin_lo = pad * span if span > 0 else (abs(lo) * pad or 1.0)
    margin_hi = hi_pad * span if span > 0 else (abs(hi) * hi_pad or 1.0)
    return lo - margin_lo, hi + margin_hi


def verdict_note(d) -> Optional[str]:
    """``unexpected · d = 1.10`` for an ordinary figure; None when blind (no verdict in the context)."""
    if d.now.verdict is None:
        return None
    key = style.verdict_key(d.now.verdict, d.now.within)
    label = style.VERDICT_STYLE[key][2]
    return label + (f" · d = {d.now.d:.2f}" if d.now.d is not None and math.isfinite(d.now.d) else (" · d = inf" if d.now.d is not None else ""))


def rows_for_layer(layer: str, element_ids: List[str], xc, lo_x, hi_x, kind: str, y, unc=None, **extra) -> List[dict]:
    """CSV rows of one layer of a curve or vector figure."""
    rows = []
    for i in range(len(y)):
        row = {"layer": layer, "element": element_ids[i], "y": float(y[i]), "unc": None if unc is None else float(unc[i])}
        if kind == "bins":
            row["x_lo"], row["x_hi"] = float(lo_x[i]), float(hi_x[i])
        else:
            row["x"] = float(xc[i])
        for key, arr in extra.items():
            row[key] = None if arr is None else (arr[i].item() if hasattr(arr[i], "item") else arr[i])
        rows.append(row)
    return rows
