"""F2: a parameter across the iterations, and the instrument panel (plan section 6, F2; sub-plan 2-3).

* ``F2-<param>``: x is the iterations, oldest to newest (every closed iteration and this one). A scalar plots its value with
  its uncertainty; any other form plots its distance ``d`` to the expectation, with the line d = 1. An infinite d is an arrow at
  the top of the axis. The expectation is shaded (a reference ± its tolerance, a band) or drawn as a line (a bound); other
  kinds are not drawn, and the card says so. Each point has the colour and marker of its computed verdict; an iteration whose
  eye verdict disagrees has an open black ring; the locked baseline is a vertical line; an iteration without a value is a gap
  with a × on the axis.
* ``F2-panel``: small multiples of every parameter's F2, four columns, in the watch-list order, each titled with the parameter
  id and its current verdict label, with one shared legend.

A blind figure draws the same points in a neutral style, with no verdict colour, label, ring or mark.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional

import numpy as np

from .. import style
from ..forms.base import plots_value
from ..registry import register_view
from . import craft
from .base import Rendered
from .common import BAND_FILL, axis_label, band_geometry, padded_limits, set_header

NEUTRAL = style.BLIND_POINT["color"]
SCATTER_RING = 170
REACH = 25.0  # how many data spans away an edge of the expectation may be and still set the axis limits
D_LABEL = "distance to expectation d"
MAX_TICK_LABELS = 12


def _band_of(d, scalar: bool) -> tuple:
    """(lo, hi, kind, note) of what is shaded or drawn: kind is "band" (a filled range), "limits" (lines) or None."""
    return band_geometry(d.param, d.expect, scalar)


def _series(ctx, d) -> List[dict]:
    """One entry per iteration, oldest to newest: the plotted quantity and everything the card records about the point."""
    scalar = plots_value(d.param)
    out = []
    for i, h in enumerate(d.history + [d.now]):
        y = (h.value if scalar else h.d) if h.known else None
        key = None if h.verdict is None else style.verdict_key(h.verdict, h.within)
        out.append({"i": i, "iteration": h.iteration, "known": h.known, "y": y, "unc": h.unc if scalar else None, "d": h.d,
                    "key": key, "verdict": h.verdict, "reason": h.reason, "within": h.within,
                    "eye": ",".join(e["verdict"] for e in h.eye), "disagrees": h.eye_disagrees, "baseline": h.iteration == ctx.baseline_id,
                    "detail": h.detail, "eye_records": h.eye})
    return out


def _legend_entries(ctx, pts: List[dict], band_kind: Optional[str], d, scalar: bool) -> Dict[str, object]:
    """label -> a proxy artist, in the order of the legend."""
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch

    def mark(color, marker, filled=True, ls="none"):
        edge = "#2f3542" if (not filled and color == style.STATUS["neutral"]) else color
        face = color if filled else ("#e8eef7" if color == style.STATUS["neutral"] else "white")
        return Line2D([], [], color=color, marker=marker, linestyle=ls, markersize=7.0,
                      markerfacecolor=face, markeredgecolor=edge, markeredgewidth=1.9)

    entries: Dict[str, object] = {}
    keys = {p["key"] for p in pts if p["key"] is not None}
    if ctx.blind:
        if any(p["known"] for p in pts):
            entries["value" if scalar else "distance d"] = mark(NEUTRAL, "o")
        if any(not p["known"] for p in pts):
            entries["no value"] = mark(NEUTRAL, "x")
    else:
        for k in style.VERDICT_ORDER:
            if k in keys:
                st = style.verdict_style(k)
                entries[st["label"]] = mark(st["color"], st["marker"], st["filled"])
        if any(p["disagrees"] for p in pts):
            entries["eye disagrees"] = Line2D([], [], color="black", marker="o", linestyle="none", markersize=9, markerfacecolor="none")
    if band_kind == "band" or band_kind == "tolerance":
        entries[style.EXPECTATION_LABEL] = Patch(facecolor=BAND_FILL, alpha=0.55, edgecolor="#b5b5b5", linewidth=0.8)  # one swatch: a band, a reference with its tolerance, d <= 1
    elif band_kind == "limits":
        entries["bound"] = Line2D([], [], color="#333333", linestyle="--", linewidth=1.35)
    if any(p["baseline"] for p in pts):
        entries["baseline"] = Line2D([], [], color=style.REFERENCE_LINE, linestyle=":")
    return entries


def _values(pts: List[dict]) -> tuple:
    """(y, uncertainty) of the points as arrays: a missing or non-finite y is NaN, a missing uncertainty 0."""
    ys = np.array([np.nan if (q["y"] is None or not math.isfinite(q["y"])) else q["y"] for q in pts])
    unc = np.array([0.0 if q["unc"] is None else q["unc"] for q in pts])
    return ys, unc


def _limits(d, pts: List[dict], scalar: bool) -> tuple:
    """((ymin, ymax) or None, use_log): the window of a trend plot and whether its axis is logarithmic. The window holds the data with
    their uncertainties and the edges of the expectation that lie within REACH data spans of them."""
    ys, unc = _values(pts)
    lo, hi, band_kind, _ = _band_of(d, scalar)
    use_log = False
    if scalar:
        use_log, _ = style.wants_log([q["y"] for q in pts if q["y"] is not None], d.param.view)
    data_lo, data_hi = (ys - unc), (ys + unc)
    finite = ys[np.isfinite(ys)]
    if scalar:
        arrays = [data_lo, data_hi]
        if band_kind in ("band", "limits") and finite.size:
            # An edge of the expectation is shown when it lies within REACH data spans of the data: zooming in on jitter that is
            # small against the band would make it look larger than it is (the eye is misled by the axis).
            d_lo, d_hi = float(np.nanmin(data_lo)), float(np.nanmax(data_hi))
            scale = max(d_hi - d_lo, 0.20 * max(abs(d_lo), abs(d_hi)), 1e-12)
            for edge in (lo, hi):
                if edge is not None and d_lo - REACH * scale <= edge <= d_hi + REACH * scale:
                    arrays.append(np.array([edge]))
            if band_kind == "limits" and lo is None and hi is not None and hi > 0 and d_lo >= 0 and d_lo - REACH * scale <= hi <= d_hi + REACH * scale:
                arrays.append(np.array([0.0]))
        lim = padded_limits(arrays, log=use_log, pad=0.10, top_pad=0.20)
    else:
        top = max([1.0] + [float(v) for v in finite]) * 1.28
        lim = (-0.05 * top, top)
    return lim, use_log


def _far_expectation(d, pts: List[dict], scalar: bool) -> Optional[tuple]:
    """(where, how it reads) when the expectation of a plotted value lies outside the window of the plot, so that nothing of it can be
    drawn: ``where`` is "above", "below" or "around" (the bounds are on both sides of the window). None when part of it shows."""
    lo, hi, kind, _ = _band_of(d, scalar)
    if not scalar or kind not in ("band", "limits") or d.expect is None:
        return None
    lim, _ = _limits(d, pts, scalar)
    edges = [e for e in (lo, hi) if e is not None]
    if not lim or not edges:
        return None
    ymin, ymax = lim
    if kind == "band":
        visible = lo <= ymax and hi >= ymin  # the shaded range overlaps the window
    else:
        visible = any(ymin <= e <= ymax for e in edges)
    if visible:
        return None
    where = "above" if min(edges) > ymax else "below" if max(edges) < ymin else "around"
    return where, d.expect.ref_display


def _far_text(far: tuple, short_form: bool) -> str:
    where, shown = far
    if short_form:
        return f"{shown}: {where} the plot" if where != "around" else f"{shown}: around the plot"
    return f"expectation {shown} lies {where} the plotted range" if where != "around" else f"expectation {shown} lies on both sides of the plotted range"


def _draw_trend(ax, ctx, d, pts: List[dict], compact: bool, ywrap: int = 38, show_summary: bool = True) -> Dict[str, object]:
    """Draw one parameter's trend on ``ax``; returns the legend entries it needs."""
    p = d.param
    scalar = plots_value(p)
    n = len(pts)
    xs = np.arange(n, dtype=float)
    ys, unc = _values(pts)
    inf_idx = [q["i"] for q in pts if q["known"] and q["y"] is not None and math.isinf(q["y"])]
    unknown_idx = [q["i"] for q in pts if not q["known"]]
    lo, hi, band_kind, _ = _band_of(d, scalar)
    ref_val = None
    if scalar and d.expect is not None and isinstance((d.expect.geometry or {}).get("ref"), dict):
        rv = d.expect.geometry["ref"].get("value")
        if isinstance(rv, (int, float)) and math.isfinite(float(rv)):
            ref_val = float(rv)
    # ---- limits
    lim, use_log = _limits(d, pts, scalar)
    if lim:
        ax.set_ylim(*lim)
    if use_log:
        ax.set_yscale("log")
    # ---- the expectation: drawn when part of it is in the window, else said in words (and left out of the legend)
    far = _far_expectation(d, pts, scalar)
    if far is not None:
        where = far[0]
        ax.text(0.012, 0.985 if where == "above" else 0.015, _far_text(far, compact), transform=ax.transAxes, ha="left",
                va="top" if where == "above" else "bottom", fontsize=6 if compact else 7.5, color="#555555", zorder=8,
                bbox={"facecolor": "white", "edgecolor": "none", "alpha": 0.85, "pad": 1.5})
        band_kind = None
    if band_kind in ("band", "tolerance"):
        ax.axhspan(lo, hi, color=BAND_FILL, alpha=0.55, zorder=0, linewidth=0)
        if scalar and ref_val is not None:
            ax.axhline(ref_val, color="#8a8a90", linestyle=(0, (4, 2.5)), linewidth=0.9, zorder=1)
        if not scalar:
            ax.axhline(1.0, color="#666666", linestyle="--", linewidth=1.0, zorder=1)
    elif band_kind == "limits":
        ymin, ymax = ax.get_ylim()
        for is_hi, edge in ((False, lo), (True, hi)):
            if edge is not None:
                ax.axhline(edge, color="#333333", linestyle="--", linewidth=1.35, zorder=1)
                if not compact:
                    if is_hi and edge < ymax:
                        ax.axhspan(edge, ymax, color=style.EXCLUDED_TINT, alpha=0.58, zorder=0, linewidth=0)
                    elif (not is_hi) and edge > ymin:
                        ax.axhspan(ymin, edge, color=style.EXCLUDED_TINT, alpha=0.58, zorder=0, linewidth=0)
                    sym = "≤" if is_hi else "≥"
                    va = "top" if is_hi else "bottom"
                    dy = -0.025 * (ymax - ymin) if is_hi else 0.025 * (ymax - ymin)
                    ax.text(n - 0.54, edge + dy, f"bound {sym} {edge:g}", ha="right", va=va, fontsize=7.2, fontweight="bold", color="#8b0000",
                            bbox={"facecolor": "#fff5f5", "edgecolor": "#c41e3a", "boxstyle": "round,pad=0.22", "alpha": 0.92}, zorder=5)
    # ---- the baseline
    base = [q["i"] for q in pts if q["baseline"]]
    for i in base:
        ax.axvline(i, color=style.REFERENCE_LINE, linestyle=":", linewidth=1.4, zorder=1)  # a reference line, not a series: neutral dark grey (C7)
        if not compact:  # at the top, unless the note about an expectation above the window is there
            low = far is not None and far[0] == "above"
            ax.text(i, 0.01 if low else 0.99, " baseline", transform=ax.get_xaxis_transform(), rotation=90, va="bottom" if low else "top", ha="right",
                    fontsize=7, color=style.REFERENCE_LINE)
    # ---- the points
    ax.plot(xs, ys, color="#c9c9c9", linewidth=1.0, zorder=2)  # a NaN breaks the line at a gap
    groups: Dict[str, List[int]] = {}
    for q in pts:
        if q["known"] and q["i"] not in inf_idx and q["y"] is not None:
            groups.setdefault(NEUTRAL if (ctx.blind or q["key"] is None) else q["key"], []).append(q["i"])
    for key, idx in groups.items():
        st = {"color": NEUTRAL, "marker": "o", "filled": True} if key == NEUTRAL else style.verdict_style(key)
        edge = "#2f3542" if key == "watch" else ("#333333" if key == "still_outside" else ("white" if (not ctx.blind and key != NEUTRAL and st["filled"]) else st["color"]))
        face = st["color"] if st["filled"] else ("#e8eef7" if key == "watch" else "white")
        ew = 0.85 if (not ctx.blind and key != NEUTRAL and st["filled"] and key != "still_outside") else (1.5 if compact else 2.0)
        idx = np.array(idx)
        ax.errorbar(xs[idx], ys[idx], yerr=unc[idx] if scalar and unc[idx].any() else None, linestyle="none", marker=st["marker"],
                    color=st["color"], ecolor=st["color"], markeredgecolor=edge,
                    markerfacecolor=face, markersize=5.4 if compact else 7.6,
                    markeredgewidth=ew, elinewidth=1.1 if compact else 1.4, capsize=1.5 if compact else 3.0, zorder=4)
    if scalar and not compact and n == 1 and len(ys) == 1 and math.isfinite(ys[0]):
        ymin, ymax = ax.get_ylim()
        val_txt = f"{ys[0]:.4g}" if unc[0] == 0 else f"{ys[0]:.4g} ± {unc[0]:.2g}"
        ax.text(0.08, ys[0] + (0.04 * (ymax - ymin) if unc[0] == 0 else 0.0), val_txt, ha="left", va="center",
                fontsize=7.5, fontweight="bold", color="#22262e",
                bbox={"facecolor": "white", "edgecolor": "#bbbbbb", "boxstyle": "round,pad=0.22", "alpha": 0.90}, zorder=6)
    elif scalar and not compact and not ctx.blind and show_summary and n >= 2:
        fin_pts = [(q["i"], float(q["y"])) for q in pts if q["known"] and q["y"] is not None and math.isfinite(q["y"])]
        if len(fin_pts) >= 2:
            last_y, prev_y = fin_pts[-1][1], fin_pts[-2][1]
            delta = last_y - prev_y
            sum_loc = "lower left" if (far is None or far[0] != "below") else "upper left"
            craft.stat_box(ax, [f"latest = {last_y:.4g}", f"Δ prev = {delta:+.3g}"], loc=sum_loc, kind="info", fontsize=7.4)
    for i in inf_idx:  # an infinite distance: an arrow at the top of the axis
        key = pts[i]["key"]
        color = NEUTRAL if ctx.blind or key is None else style.verdict_style(key)["color"]
        ax.annotate("", xy=(i, 1.0), xytext=(i, 0.86), xycoords=ax.get_xaxis_transform(), textcoords=ax.get_xaxis_transform(),
                    arrowprops={"arrowstyle": "-|>", "color": color, "linewidth": 1.6}, annotation_clip=False, zorder=5)
    if unknown_idx:  # no value: a gap in the line and a × on the axis
        color = NEUTRAL if ctx.blind else style.STATUS["neutral"]
        ax.plot(xs[unknown_idx], np.zeros(len(unknown_idx)), transform=ax.get_xaxis_transform(), marker="x", linestyle="none",
                color=color, markersize=7, markeredgewidth=1.6, clip_on=False, zorder=5)
    ring = [q["i"] for q in pts if q["disagrees"] and np.isfinite(ys[q["i"]])]
    if ring and not ctx.blind:
        ax.scatter(xs[ring], ys[ring], s=SCATTER_RING if not compact else 110, facecolors="none", edgecolors="black", linewidths=1.3, zorder=6)
    # ---- axes
    step = max(1, math.ceil(n / MAX_TICK_LABELS))
    ticks = list(range(0, n, step))
    ax.set_xticks(ticks, [pts[i]["iteration"] for i in ticks], rotation=45 if (n > 6 and not compact) or n > 9 else 0, ha="right" if n > 6 else "center")
    ax.set_xlim(-0.5, n - 0.5)
    if not compact:
        ax.set_ylabel(axis_label(p, wrap=ywrap) if scalar else D_LABEL)
        ax.set_xlabel("iteration")
    else:
        ax.tick_params(labelsize=7)
    return _legend_entries(ctx, pts, band_kind, d, scalar)


def _verdict_label(ctx, d) -> Optional[str]:
    if ctx.blind or d.now.verdict is None:
        return None
    return style.VERDICT_STYLE[style.verdict_key(d.now.verdict, d.now.within)][2]


def _rows(ctx, d, pts: List[dict]) -> tuple:
    """(columns, rows, marked, notes) of one parameter's trend."""
    scalar = plots_value(d.param)
    lo, hi, band_kind, note = _band_of(d, scalar)
    columns = ["iteration", "x", "known", "y", "unc", "d", "expect_lo", "expect_hi", "baseline"]
    if not ctx.blind:
        columns += ["verdict", "reason", "within", "eye", "eye_disagrees"]
    rows, marked = [], []
    for q in pts:
        row = {"iteration": q["iteration"], "x": q["i"], "known": q["known"], "y": q["y"], "unc": q["unc"], "d": q["d"],
               "expect_lo": lo, "expect_hi": hi, "baseline": q["baseline"]}
        if not ctx.blind:
            row.update(verdict=q["verdict"], reason=q["reason"], within=q["within"], eye=q["eye"], eye_disagrees=q["disagrees"])
            if not q["known"]:
                marked.append({"element": q["iteration"], "label": "unknown", "reason": q["detail"] or "no value"})
            elif q["y"] is not None and math.isinf(q["y"]):
                marked.append({"element": q["iteration"], "label": "infinite distance", "reason": "d = inf: no tolerance is left to measure against"})
            if q["disagrees"]:
                said = "; ".join(f"{e['verdict']} by {e['by']}" for e in q["eye_records"] if e["verdict"] != q["verdict"])
                marked.append({"element": q["iteration"], "label": "eye disagrees", "reason": f"the eye said {said}; computed {q['verdict']}"})
        rows.append(row)
    notes = [note] if note else []
    far = _far_expectation(d, pts, scalar)
    if far is not None:
        notes.append(_far_text(far, False) + ", so it is not drawn")
    if not scalar and all(q["y"] is None for q in pts):
        notes.append("the expectation gives no distance, so there is nothing to plot")
    if scalar:
        _, log_note = style.wants_log([q["y"] for q in pts if q["y"] is not None], d.param.view)
        if log_note:
            notes.append(log_note)
    return columns, rows, marked, notes


@register_view("f2_trend", family="F2")
def f2_trend(ctx, spec) -> Rendered:
    d = ctx.data[spec.params[0]]
    p = d.param
    scalar = plots_value(p)
    pts = _series(ctx, d)
    columns, rows, marked, notes = _rows(ctx, d, pts)
    label = _verdict_label(ctx, d)
    if all(q["y"] is None for q in pts):
        why = "; ".join(notes) or "no value in any iteration"
        return Rendered(title=f"{p.name} [{p.id}]: nothing to plot", caption=f"the trend of {p.id}: {why}", what_to_look_for="",
                        params_served=[p.id], columns=columns, rows=rows, marked=marked, notes=notes)

    def draw(fig):
        fig.set_layout_engine("constrained")
        ax = fig.add_subplot(1, 1, 1)
        entries = _draw_trend(ax, ctx, d, pts, compact=False)
        right = (label + (f" · d = {d.now.d:.2f}" if d.now.d is not None and math.isfinite(d.now.d) else "")) if label else None
        set_header(ax, p.name, f"[{p.id}]", right, max_chars=58, right_size=8.0)
        if entries:
            craft.styled_legend(ax, list(entries.values()), list(entries), loc="best", ncol=1, fontsize=8.0)

    quantity = "its value with its uncertainty" if scalar else f"its {D_LABEL} (the line is d = 1)"
    caption = (f"{p.name}: {quantity}, iteration by iteration, oldest to newest"
               + (", points coloured and shaped by the computed verdict" if not ctx.blind else "")
               + (", a ring where the eye disagreed" if not ctx.blind and any(q["disagrees"] for q in pts) else "")
               + (", the locked baseline dotted" if ctx.baseline_id else "") + ".")
    look = ("Which way the parameter moves, and whether it sits inside the shaded expectation. "
            + ("A ring is an eye verdict that differs from the computed one. " if not ctx.blind else "") + "A × on the axis is an iteration with no value.")
    return Rendered(title=f"{p.name} [{p.id}] across the iterations, {ctx.iteration}", caption=caption, what_to_look_for=look,
                    params_served=[p.id], columns=columns, rows=rows, marked=marked, draw=draw, notes=notes,
                    inputs=ctx.snapshot_files(), figsize=(7.0, 4.2))


PANEL_COLUMNS = 4


def panel_shape(n: int) -> tuple:
    """(rows, columns) of the panel for n parameters: four columns, fewer when there are fewer parameters."""
    cols = max(1, min(PANEL_COLUMNS, n))
    return math.ceil(max(n, 1) / cols), cols


@register_view("f2_panel", family="F2")
def f2_panel(ctx, spec) -> Rendered:
    pids = [pid for pid in spec.params if pid in ctx.data]
    n = len(pids)
    nrows, ncols = panel_shape(n)
    series = {pid: _series(ctx, ctx.data[pid]) for pid in pids}
    columns = ["parameter", "iteration", "x", "known", "y", "unc", "d"] + ([] if ctx.blind else ["verdict"])
    rows, marked = [], []
    for pid in pids:
        _, prow, pmarks, _ = _rows(ctx, ctx.data[pid], series[pid])
        for r in prow:
            row = {"parameter": pid, **{k: r[k] for k in ("iteration", "x", "known", "y", "unc", "d")}}
            if not ctx.blind:
                row["verdict"] = r["verdict"]
            rows.append(row)
        marked += [dict(m, element=f"{pid}@{m['element']}") for m in pmarks]

    def draw(fig):
        fig.set_layout_engine("constrained")
        axes = fig.subplots(nrows, ncols, squeeze=False)
        entries: Dict[str, object] = {}
        for k, pid in enumerate(pids):
            ax = axes[k // ncols][k % ncols]
            d = ctx.data[pid]
            if all(q["y"] is None for q in series[pid]):
                ax.text(0.5, 0.5, "nothing to plot", transform=ax.transAxes, ha="center", va="center", fontsize=8, color="#777777")
                ax.set_xticks([])
                ax.set_yticks([])
            else:
                for label, handle in _draw_trend(ax, ctx, d, series[pid], compact=True).items():
                    entries.setdefault(label, handle)
            label = _verdict_label(ctx, d)
            ax.set_title(f"{pid}: {label}" if label else pid, fontsize=8.5, fontweight="bold", loc="left")
        for k in range(n, nrows * ncols):
            axes[k // ncols][k % ncols].set_visible(False)
        if entries:
            fig.legend(list(entries.values()), list(entries), loc="outside lower center", ncol=min(len(entries), 6), fontsize=8,
                       frameon=True, framealpha=0.92, edgecolor="#cccccc", facecolor="white")

    return Rendered(title=f"instrument panel, {ctx.iteration}",
                    caption=("Small multiples of every parameter across the iterations (a scalar's value, any other form its distance d to the expectation), "
                             f"{ncols} columns in the watch-list order" + ("; each titled with the parameter and its current verdict" if not ctx.blind else "") + "."),
                    what_to_look_for="The whole watch list at a glance: which parameters moved, which sit outside their shaded expectation, which were never measured (×).",
                    params_served=pids, columns=columns, rows=rows, marked=marked, draw=draw, inputs=ctx.snapshot_files(),
                    figsize=(2.9 * ncols + 0.6, 2.3 * nrows + 1.0))


def _csv_float(cell: Optional[str]) -> Optional[float]:
    if cell is None or cell == "":
        return None
    if cell == "inf":
        return math.inf
    if cell == "-inf":
        return -math.inf
    return float(cell)


def draw_brief_f2(project, watch_by_id: dict, fig_name: str, w_mm: float, h_mm: float, out) -> bool:
    """Render a built ``F2-<param>`` figure at native ``(w_mm, h_mm)`` dimensions for ``viz brief`` using only viz's own
    built card and CSV (``viz/out/figures/<fig_name>.json`` and ``.csv``), never reading any product file. Returns False when
    the figure cannot be redrawn natively (e.g. text-only or missing CSV), in which case the caller copies the built PDF."""
    import csv
    import json
    import re
    from types import SimpleNamespace
    import matplotlib
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from .. import io

    card_path = project.figures_dir / f"{fig_name}.json"
    csv_path = project.figures_dir / f"{fig_name}.csv"
    if not card_path.is_file() or not csv_path.is_file():
        return False
    card = json.loads(io.read_text_input(card_path))
    pids = card.get("params_served") or []
    if len(pids) != 1 or pids[0] not in watch_by_id:
        return False
    p = watch_by_id[pids[0]]
    reader = csv.DictReader([ln for ln in io.read_text_input(csv_path).split("\n") if ln != ""])
    fieldnames = list(reader.fieldnames or [])
    raw_rows = list(reader)
    if not raw_rows or "iteration" not in fieldnames:
        return False
    blind = "verdict" not in fieldnames
    pts: List[dict] = []
    for idx, r in enumerate(raw_rows):
        verdict = (r.get("verdict") or None) if not blind else None
        within_s = r.get("within")
        within = True if within_s == "true" else (False if within_s == "false" else None)
        key = None if (blind or verdict is None) else style.verdict_key(verdict, within)
        pts.append({
            "i": int(r["x"]) if r.get("x") not in (None, "") else idx,
            "iteration": r["iteration"],
            "known": r.get("known") == "true",
            "y": _csv_float(r.get("y")),
            "unc": _csv_float(r.get("unc")),
            "d": _csv_float(r.get("d")),
            "key": key,
            "verdict": verdict,
            "within": within,
            "disagrees": r.get("eye_disagrees") == "true",
            "baseline": r.get("baseline") == "true",
        })
    if all(q["y"] is None for q in pts):
        return False

    scalar = plots_value(p)
    elo = _csv_float(raw_rows[0].get("expect_lo"))
    ehi = _csv_float(raw_rows[0].get("expect_hi"))
    ekind = p.expectation["kind"]
    geom = None
    if scalar:
        if ekind in ("reference", "band", "null") and elo is not None and ehi is not None:
            raw_ref = p.expectation.get("ref")
            if ekind == "null":
                rval = 0.0
            elif isinstance(raw_ref, dict) and isinstance(raw_ref.get("value"), (int, float)):
                rval = float(raw_ref["value"])
            elif isinstance(raw_ref, (int, float)) and not isinstance(raw_ref, bool):
                rval = float(raw_ref)
            else:
                rval = None
            geom = {"kind": ekind, "lo": np.array([elo]), "hi": np.array([ehi]),
                    "ref": {"value": rval} if rval is not None else None}
        elif ekind == "bound":
            geom = {"kind": "bound", "lo": p.expectation.get("lo"), "hi": p.expectation.get("hi"),
                    "abs": bool(p.expectation.get("abs", False))}
    ref_disp = ekind
    for note in card.get("notes") or []:
        m = re.match(r"^expectation (.+) lies (?:above|below|on both sides of) the plotted range", str(note))
        if m:
            ref_disp = m.group(1)
            break
    expect_obj = None if (geom is None and ekind in ("watch", "direction", "stage_consistency")) else SimpleNamespace(geometry=geom, ref_display=ref_disp)
    now_pt = pts[-1]
    ctx_shim = SimpleNamespace(blind=blind)
    d_shim = SimpleNamespace(param=p, expect=expect_obj, now=SimpleNamespace(verdict=now_pt["verdict"], within=now_pt["within"], d=now_pt["d"]))

    small = w_mm <= 60.0
    rc = {
        **style.rc(),
        "font.size": 6.8 if small else 7.8,
        "axes.titlesize": 7.2 if small else 8.0,
        "axes.titleweight": "bold",
        "axes.labelsize": 6.8 if small else 7.8,
        "xtick.labelsize": 6.5 if small else 7.3,
        "ytick.labelsize": 6.5 if small else 7.3,
        "legend.fontsize": 6.2 if small else 7.0,
        "legend.frameon": True,
        "legend.framealpha": 0.90,
    }
    label = _verdict_label(ctx_shim, d_shim)
    right = (label + (f" · d = {now_pt['d']:.2f}" if now_pt["d"] is not None and math.isfinite(now_pt["d"]) else "")) if label else None
    with matplotlib.rc_context(rc):
        fig = Figure(figsize=(w_mm / 25.4, h_mm / 25.4))
        FigureCanvasAgg(fig)
        fig.set_layout_engine("constrained")
        ax = fig.add_subplot(1, 1, 1)
        entries = _draw_trend(ax, ctx_shim, d_shim, pts, compact=False, ywrap=20 if small else 26, show_summary=not small)
        set_header(ax, p.name, f"[{p.id}]", right, max_chars=24 if small else 35, right_size=6.5 if small else 7.2)
        if entries:
            craft.styled_legend(ax, list(entries.values()), list(entries), loc="best", ncol=1, fontsize=6.2 if small else 7.0)
        fig.savefig(out, format="pdf", metadata={"Creator": None, "Producer": None, "CreationDate": None, "ModDate": None})
    return True
