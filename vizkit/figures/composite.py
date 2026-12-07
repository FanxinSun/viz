"""Reusable multi-panel composite views (family F5):

* ``diagnostic_triptych``: Overview correlation -> Zoomed focal mechanism -> Bias/residual vs coordinate.
* ``timeline_summary``: Synchronized timeline(s) with phase windows & event badges -> Stacked breakdown -> Before/after benchmark.

Both letter their panels ``A.``, ``B.``, ``C.`` in reading order, and both take ``options.focus``, the case of interest of the
figure set (``docs/DESIGN.md``, section 6): ``{case, series: [...]}`` in the triptych (values of ``series_id``),
``{case, categories: [...]}`` in the timeline summary (categories of the breakdown and the benchmark), with an optional ``label``.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

import numpy as np

from .. import style
from ..errors import ProductError, VizError
from ..registry import register_view
from . import craft
from .base import Rendered

_MAX_TABLE_ROWS = 200_000
#: the slots of the breakdown's stacks: none is slot 1, which is the timeline's trace (one colour keeps one meaning in a figure)
_STACK_SLOTS = (2, 4, 6, 5, 3)


def _focus(opts: dict, view: str, key: str, known) -> Tuple[Optional[str], List[str], str]:
    """``(case, members, legend label)`` of ``options.focus``, or ``(None, [], "")``: ``key`` is ``series`` or ``categories``, and every
    member must be among ``known``, so that a case that the data does not hold is refused and never silently left unmarked."""
    focus = opts.get("focus")
    if not focus:
        return None, [], ""
    case = str(focus.get("case") or "").strip()
    members = [str(m) for m in focus.get(key) or []]
    if not case or not members:
        raise VizError(f"{view}: options.focus needs 'case' (the name of the case of interest) and '{key}' (where it is in the data)")
    missing = [m for m in members if m not in set(known)]
    if missing:
        raise VizError(f"{view}: options.focus.{key}: {', '.join(missing)} {'is' if len(missing) == 1 else 'are'} not in the data")
    return case, members, str(focus.get("label") or case)


def _read_table(ctx, pid: str) -> Tuple[Optional[List[str]], Optional[List[List[str]]], Optional[str]]:
    """Read a declared tabular product through ``ctx.products``, respecting sealed-product guards."""
    ps = ctx.products
    if ps is None:
        return None, None, "no product store in context"
    prod = ps.get(pid)
    if ps.is_sealed(pid):
        return None, None, f"product {pid} is sealed until step {ps.sealed_until(pid)}"
    try:
        if not ps.exists(pid):
            return None, None, f"product {pid} is missing"
        header, data, _ = ps.table_data(pid, _MAX_TABLE_ROWS)
        return header, data, None
    except ProductError as exc:
        return None, None, str(exc)


def _col_index(header: List[str], name: str, pid: str) -> int:
    if name not in header:
        raise VizError(f"product '{pid}' has no column '{name}' (has: {', '.join(header)})")
    return header.index(name)


def _float_col(data: List[List[str]], idx: int) -> np.ndarray:
    out = np.empty(len(data), dtype=float)
    for i, row in enumerate(data):
        v = row[idx].strip() if idx < len(row) else ""
        if v == "":
            out[i] = math.nan
        else:
            try:
                out[i] = float(v)
            except ValueError:
                out[i] = math.nan
    return out


def _str_col(data: List[List[str]], idx: int) -> List[str]:
    return [row[idx].strip() if idx < len(row) else "" for row in data]


def _stats_row(group: str, x: np.ndarray, y: np.ndarray, bias: np.ndarray) -> dict:
    ok = np.isfinite(x) & np.isfinite(y) & np.isfinite(bias)
    xv, yv, bv = x[ok], y[ok], bias[ok]
    n = int(xv.size)
    if n == 0:
        return {"group": group, "n": 0, "pearson_r": None, "r2": None, "ols_slope": None, "ols_intercept": None,
                "mean_bias": None, "std_bias": None, "max_abs_bias": None}
    if n >= 2 and float(np.std(xv)) > 0 and float(np.std(yv)) > 0:
        r = float(np.corrcoef(xv, yv)[0, 1])
        slope, intercept = (float(v) for v in np.polyfit(xv, yv, 1))
        r2 = r * r
    else:
        r = r2 = slope = intercept = None
    return {
        "group": group,
        "n": n,
        "pearson_r": r,
        "r2": r2,
        "ols_slope": slope,
        "ols_intercept": intercept,
        "mean_bias": float(np.mean(bv)),
        "std_bias": float(np.std(bv)),
        "max_abs_bias": float(np.max(np.abs(bv))),
    }


def _apply_callouts(ax, items: Optional[List[dict]]) -> None:
    for c in items or []:
        xy = tuple(c["xy"])
        xytext = tuple(c["xytext"])
        craft.callout(
            ax,
            str(c["text"]),
            xy,
            xytext,
            kind=c.get("kind", "insight"),
            fontsize=float(c.get("fontsize", 7.8)),
            bold=bool(c.get("bold", False)),
            ha=c.get("ha", "left"),
            va=c.get("va", "center"),
            rad=float(c.get("rad", 0.0)),
        )


def _sealed_or_missing_rendered(spec, title: str, pids: List[str], notes: List[str]) -> Rendered:
    return Rendered(
        title=title,
        caption=f"{title}: {'; '.join(notes)}",
        what_to_look_for="the reason in the note",
        params_served=list(spec.params),
        columns=["note"],
        rows=[{"note": n} for n in notes],
        notes=notes,
        inputs=pids,
        own_inputs=True,
    )


@register_view("diagnostic_triptych", family="F5")
def diagnostic_triptych(ctx, spec) -> Rendered:
    """Three-panel diagnostic canvas: A. Overview correlation -> B. Zoomed focal window -> C. Bias/residual vs coordinate."""
    opts = spec.options or {}
    pid = opts.get("product")
    if not pid:
        raise VizError("diagnostic_triptych requires options.product")
    x_col = opts.get("x")
    y_col = opts.get("y")
    if not x_col or not y_col:
        raise VizError("diagnostic_triptych requires options.x and options.y")

    header, data, err = _read_table(ctx, pid)
    if err is not None:
        return _sealed_or_missing_rendered(spec, f"{spec.id}: unavailable", [pid], [err])

    x = _float_col(data, _col_index(header, x_col, pid))
    y = _float_col(data, _col_index(header, y_col, pid))
    coord_col = opts.get("coord") or x_col
    coord = _float_col(data, _col_index(header, coord_col, pid))
    bias_col = opts.get("bias")
    bias = _float_col(data, _col_index(header, bias_col, pid)) if bias_col else (y - x)

    group_col = opts.get("group")
    groups = _str_col(data, _col_index(header, group_col, pid)) if group_col else ["all"] * len(data)
    style_col = opts.get("style_by")
    styles = _str_col(data, _col_index(header, style_col, pid)) if style_col else [""] * len(data)
    series_col = opts.get("series_id")
    series_ids = _str_col(data, _col_index(header, series_col, pid)) if series_col else [""] * len(data)

    focus_case, focus_series, focus_label = _focus(opts, "diagnostic_triptych", "series", series_ids)
    #: with a case of interest the focus colour is the case's alone, and a limit line is what the house style says of a reference line
    limit_color = style.REFERENCE_LINE if focus_case else style.ACCENTS["crimson"]

    uniq_groups = list(dict.fromkeys(groups))
    style.check_series_count(len(uniq_groups), "groups")
    uniq_styles = list(dict.fromkeys(styles))
    linestyles = ("-", "--", "-.", ":")
    # with a case of interest no group takes the palette's red (slot 3): it is too close to the focus colour to tell the case apart
    group_slots = [slot for slot in range(1, len(style.PETROFF6) + 1) if not (focus_case and slot == 3)]
    if len(uniq_groups) > len(group_slots):
        raise VizError(f"diagnostic_triptych: {len(uniq_groups)} groups with a case of interest is more than {len(group_slots)}: the palette's red is left to the case")
    group_color = {g: style.slot_color(group_slots[i]) for i, g in enumerate(uniq_groups)}
    style_ls = {s: linestyles[i % len(linestyles)] for i, s in enumerate(uniq_styles)}

    pooled = _stats_row("pooled", x, y, bias)
    rows = [pooled]
    if len(uniq_groups) > 1:
        for g in uniq_groups:
            mask = np.array([gv == g for gv in groups], dtype=bool)
            rows.append(_stats_row(g, x[mask], y[mask], bias[mask]))

    # Group row indices per trajectory so lines never jump across runs
    trajectories: Dict[Tuple[str, str, str], List[int]] = {}
    for idx in range(len(data)):
        trajectories.setdefault((groups[idx], styles[idx], series_ids[idx]), []).append(idx)

    suptitle = opts.get("title") or f"{x_col} vs {y_col} Diagnostic Summary ({ctx.iteration or 'current'})"
    xlabel = opts.get("xlabel") or x_col
    ylabel = opts.get("ylabel") or y_col
    coord_label = opts.get("coord_label") or coord_col
    bias_label = opts.get("bias_label") or (bias_col or f"{y_col} − {x_col}")
    ptitles = opts.get("panel_titles") or [
        f"Overview Correlation ({pooled['n']} samples)",
        "Zoomed Focal Window",
        f"{bias_label} vs {coord_label}",
    ]
    parity = opts.get("parity", True)
    show_ols = opts.get("ols", True)
    zoom = opts.get("zoom") or {}
    regimes = opts.get("regimes") or []
    callouts = opts.get("callouts") or {}

    def draw(fig):
        from matplotlib.lines import Line2D

        ax_a, ax_b, ax_c = craft.make_canvas(fig, "1x3", suptitle=suptitle)

        def plot_traces(ax, x_arr, y_arr, lw=1.35, alpha=0.82):
            for (g, st_val, sid), idxs in trajectories.items():
                ii = np.array(idxs, dtype=int)
                if sid in focus_series:  # the case of interest: the same mark in the three panels
                    craft.focus_line(ax, x_arr[ii], y_arr[ii], focus_case, linewidth=lw + 0.9, linestyle=style_ls[st_val])
                else:
                    ax.plot(x_arr[ii], y_arr[ii], color=group_color[g], linestyle=style_ls[st_val], linewidth=lw, alpha=alpha, zorder=3)

        # Panel A: Overview
        plot_traces(ax_a, x, y, lw=1.35, alpha=0.82)
        fin = np.isfinite(x) & np.isfinite(y)
        if fin.any():
            lo = float(min(np.min(x[fin]), np.min(y[fin])))
            hi = float(max(np.max(x[fin]), np.max(y[fin])))
            pad = 0.04 * (hi - lo) if hi > lo else 1.0
            if parity:
                ax_a.plot([lo - pad, hi + pad], [lo - pad, hi + pad], color="#444444", linestyle=":", linewidth=1.1, zorder=2, label="y = x parity")
            if show_ols and pooled["ols_slope"] is not None:
                xs_fit = np.array([lo, hi])
                ys_fit = pooled["ols_slope"] * xs_fit + pooled["ols_intercept"]
                ax_a.plot(xs_fit, ys_fit, color="#111111", linestyle="-.", linewidth=1.3, zorder=4, label="OLS fit")
            ax_a.set_xlim(lo - pad, hi + pad)
            ax_a.set_ylim(lo - pad, hi + pad)
        ax_a.set_aspect("equal", adjustable="box")
        ax_a.set_xlabel(xlabel)
        ax_a.set_ylabel(ylabel)
        craft.panel_title(ax_a, ptitles[0], prefix="A.")

        stat_lines = [f"Pooled n = {pooled['n']:,}"]
        if pooled["pearson_r"] is not None:
            stat_lines.append(f"r = {pooled['pearson_r']:.5f}, R² = {pooled['r2']:.5f}")
            stat_lines.append(f"y = {pooled['ols_slope']:.4f}·x {pooled['ols_intercept']:+.4g}")
        if pooled["mean_bias"] is not None:
            stat_lines.append(f"Mean bias = {pooled['mean_bias']:+.4g}")
        craft.stat_box(ax_a, stat_lines, loc="upper left", kind="info", fontsize=7.8)

        handles_a = [Line2D([], [], color=group_color[g], lw=2.0, label=g) for g in uniq_groups]
        if len(uniq_styles) > 1:
            handles_a += [Line2D([], [], color="#333333", linestyle=style_ls[s], lw=1.6, label=s) for s in uniq_styles if s]
        if show_ols and pooled["ols_slope"] is not None:
            handles_a.append(Line2D([], [], color="#111111", linestyle="-.", lw=1.3, label="OLS fit"))
        if parity:
            handles_a.append(Line2D([], [], color="#444444", linestyle=":", lw=1.1, label="y = x parity"))
        if focus_case:
            handles_a.append(craft.focus_handle(focus_label, kind="line"))
        craft.styled_legend(ax_a, handles=handles_a, loc="lower right", fontsize=7.6)
        _apply_callouts(ax_a, callouts.get("A"))

        # Panel B: Zoomed Focal Window
        for reg in zoom.get("shade_regions") or []:
            col = reg.get("color") or style.EXCLUDED_TINT
            if reg.get("kind") == "h":
                ax_b.axhspan(reg["lo"], reg["hi"], color=col, alpha=float(reg.get("alpha", 0.55)), zorder=0, linewidth=0)
            else:
                ax_b.axvspan(reg["lo"], reg["hi"], color=col, alpha=float(reg.get("alpha", 0.55)), zorder=0, linewidth=0)
        plot_traces(ax_b, x, y, lw=1.35, alpha=0.85)
        b_handles = []
        for hl in zoom.get("hlines") or []:
            ln = ax_b.axhline(hl["y"], color=hl.get("color", limit_color), linestyle=hl.get("ls", "--"), linewidth=1.25, zorder=5, label=hl.get("label"))
            if hl.get("label"):
                b_handles.append(ln)
        for vl in zoom.get("vlines") or []:
            ln = ax_b.axvline(vl["x"], color=vl.get("color", limit_color), linestyle=vl.get("ls", "--"), linewidth=1.25, zorder=5, label=vl.get("label"))
            if vl.get("label"):
                b_handles.append(ln)
        for dl in zoom.get("diag_lines") or []:
            ln, = ax_b.plot(dl["x"], dl["y"], color=dl.get("color", style.ACCENTS["emerald"]), linestyle=dl.get("ls", "-"), linewidth=1.5, zorder=5, label=dl.get("label"))
            if dl.get("label"):
                b_handles.append(ln)
        for mk in zoom.get("markers") or []:
            sc = craft.halo_scatter(
                ax_b,
                mk["x"],
                mk["y"],
                facecolor=mk.get("color", style.ACCENTS["charcoal"]),
                edgecolor=mk.get("edgecolor", "white"),
                marker=mk.get("marker", "o"),
                size=float(mk.get("size", 46.0)),
                zorder=7,
                label=mk.get("label"),
            )
            if mk.get("label"):
                b_handles.append(sc)
        if zoom.get("xlim"):
            ax_b.set_xlim(*zoom["xlim"])
        elif fin.any():
            q0, q1 = float(np.min(x[fin])), float(np.quantile(x[fin], 0.30))
            if q1 > q0:
                ax_b.set_xlim(q0, q1)
        if zoom.get("ylim"):
            ax_b.set_ylim(*zoom["ylim"])
        elif fin.any():
            qy0, qy1 = float(np.min(y[fin])), float(np.quantile(y[fin], 0.30))
            if qy1 > qy0:
                ax_b.set_ylim(qy0, qy1)
        ax_b.set_xlabel(xlabel)
        ax_b.set_ylabel(ylabel)
        craft.panel_title(ax_b, ptitles[1], prefix="B.")
        if b_handles:
            craft.styled_legend(ax_b, handles=b_handles, loc=zoom.get("legend_loc", "upper right"), fontsize=7.4)
        _apply_callouts(ax_b, callouts.get("B"))

        # Panel C: Bias / Residual vs Coordinate
        for k, reg in enumerate(regimes):
            craft.phase_band(ax_c, reg["x0"], reg["x1"], reg.get("label"), index=k, color=reg.get("color", style.NEUTRAL_TINT), alpha=float(reg.get("alpha", 0.65)))
        plot_traces(ax_c, coord, bias, lw=1.25, alpha=0.80)
        ax_c.axhline(0.0, color="#333333", linestyle=":", linewidth=1.0, zorder=2)
        craft.ensure_headroom(ax_c, factor=1.22)
        ax_c.set_xlabel(coord_label)
        ax_c.set_ylabel(bias_label)
        craft.panel_title(ax_c, ptitles[2], prefix="C.")
        _apply_callouts(ax_c, callouts.get("C"))

    return Rendered(
        title=suptitle,
        caption=f"{suptitle}: overview correlation ({pooled['n']} samples), zoomed focal window, and {bias_label} against {coord_label}.",
        what_to_look_for="Departure from parity or OLS slope in Panel A, threshold crossings in Panel B, and systematic bias structure in Panel C.",
        params_served=list(spec.params),
        columns=["group", "n", "pearson_r", "r2", "ols_slope", "ols_intercept", "mean_bias", "std_bias", "max_abs_bias"],
        rows=rows,
        draw=draw,
        inputs=[ctx.rel(f) for f in ctx.products.files(pid)],
        own_inputs=True,
        figsize=(16.5, 5.8),
    )


@register_view("timeline_summary", family="F5")
def timeline_summary(ctx, spec) -> Rendered:
    """Composite canvas: synchronized timeline(s) with phase windows & event badges + stacked breakdown + before/after benchmark."""
    opts = spec.options or {}
    timelines = opts.get("timelines") or []
    breakdown = opts.get("breakdown")
    benchmark = opts.get("benchmark")
    if not timelines and not breakdown and not benchmark:
        raise VizError("timeline_summary requires at least one of options.timelines, options.breakdown, options.benchmark")

    # Gather all referenced products upfront and check sealed/missing
    ref_pids = []
    for tl in timelines:
        ref_pids.append(tl["product"])
    if breakdown:
        ref_pids.append(breakdown["product"])
    if benchmark:
        ref_pids.append(benchmark["product"])
    ref_pids = list(dict.fromkeys(ref_pids))

    tables: Dict[str, Tuple[List[str], List[List[str]]]] = {}
    notes: List[str] = []
    for pid in ref_pids:
        header, data, err = _read_table(ctx, pid)
        if err is not None:
            notes.append(err)
        else:
            tables[pid] = (header, data)
    if notes:
        return _sealed_or_missing_rendered(spec, f"{spec.id}: unavailable", ref_pids, notes)

    suptitle = opts.get("title") or f"Execution Timeline & Summary ({ctx.iteration or 'current'})"
    summary_rows: List[dict] = []

    # Pre-extract numeric summaries for CSV so CSV matches rendered labels strictly
    tl_parsed = []
    for k, tl in enumerate(timelines):
        pid = tl["product"]
        header, data = tables[pid]
        t = _float_col(data, _col_index(header, tl["time"], pid))
        y = _float_col(data, _col_index(header, tl["y"], pid))
        y2 = _float_col(data, _col_index(header, tl["y2"], pid)) if tl.get("y2") else None
        tl_parsed.append((tl, t, y, y2))
        fin_y = y[np.isfinite(y)]
        summary_rows.append({"panel": f"timeline_{k + 1}", "item": tl["y"], "metric": "n_samples", "value": int(fin_y.size), "note": pid})
        for ev in tl.get("events") or []:
            summary_rows.append({"panel": f"timeline_{k + 1}", "item": ev["label"], "metric": "event_x", "value": float(ev["x"]), "note": "event"})

    bd_parsed = None
    if breakdown:
        pid = breakdown["product"]
        header, data = tables[pid]
        cats = _str_col(data, _col_index(header, breakdown["category"], pid))
        stacks = []
        for s in breakdown["stacks"]:
            vals = _float_col(data, _col_index(header, s["col"], pid))
            stacks.append((s, vals))
        pcts = _float_col(data, _col_index(header, breakdown["pct_col"], pid)) if breakdown.get("pct_col") else None
        totals = np.sum([vals for _, vals in stacks], axis=0)
        for i, c in enumerate(cats):
            summary_rows.append({"panel": "breakdown", "item": c, "metric": "total", "value": float(totals[i]),
                                 "note": f"{pcts[i]:.2f}%" if pcts is not None and math.isfinite(pcts[i]) else ""})
        bd_parsed = (breakdown, cats, stacks, pcts, totals)

    bm_parsed = None
    if benchmark:
        pid = benchmark["product"]
        header, data = tables[pid]
        cats = _str_col(data, _col_index(header, benchmark["category"], pid))
        before = _float_col(data, _col_index(header, benchmark["before_col"], pid))
        after = _float_col(data, _col_index(header, benchmark["after_col"], pid))
        ratios = [float(b / a) if (math.isfinite(b) and math.isfinite(a) and a > 0) else math.nan for b, a in zip(before, after)]
        for c, b, a, r in zip(cats, before, after, ratios):
            summary_rows.append({"panel": "benchmark", "item": c, "metric": "speedup_x", "value": None if math.isnan(r) else r,
                                 "note": f"before={b:g}, after={a:g}"})
        bm_parsed = (benchmark, cats, before, after, ratios)

    focus_case, focus_cats, focus_label = _focus(opts, "timeline_summary", "categories",
                                                 (bd_parsed[1] if bd_parsed else []) + (bm_parsed[1] if bm_parsed else []))

    def mark_focus(ax, xs, cats) -> bool:
        """Tint the column and set the tick label of each category of the case of interest; True when the panel shows one."""
        hits = [i for i, c in enumerate(cats) if c in focus_cats]
        for i in hits:
            craft.focus_band(ax, float(xs[i]) - 0.5, float(xs[i]) + 0.5, focus_case)
            craft.focus_tick(ax, i, focus_case)
        return bool(hits)

    has_bottom = bd_parsed is not None or bm_parsed is not None
    if len(timelines) == 2 and has_bottom:
        layout = "2timelines+2"
        figsize = (16.5, 11.4)
    elif len(timelines) == 1 and has_bottom:
        layout = "timeline+2"
        figsize = (16.5, 8.6)
    else:
        layout = None
        figsize = (15.5, 4.2 * max(len(timelines), 1) + 0.8)

    def draw(fig):
        from matplotlib.lines import Line2D
        from matplotlib.patches import Patch

        if layout:
            axes_map = craft.make_canvas(fig, layout, suptitle=suptitle)
            tl_axes = [axes_map["top"]] + ([axes_map["middle"]] if "middle" in axes_map else [])
            ax_bl = axes_map["bottom_left"]
            ax_br = axes_map["bottom_right"]
        else:
            fig.set_layout_engine("constrained")
            fig.suptitle(suptitle, fontsize=12.5, fontweight="bold")
            tl_axes = [fig.add_subplot(len(timelines), 1, i + 1) for i in range(len(timelines))]
            ax_bl = ax_br = None
        n_timelines = min(len(tl_axes), len(tl_parsed))
        has_breakdown = ax_bl is not None and bd_parsed is not None  # the panels are lettered in reading order, never named by position

        for idx, (ax, (tl, t, y, y2)) in enumerate(zip(tl_axes, tl_parsed)):
            prefix = craft.panel_prefix(idx)
            for p_idx, ph in enumerate(tl.get("phases") or []):
                tw = tuple(ph["tail_window"]) if ph.get("tail_window") else None
                craft.phase_band(ax, ph["x0"], ph["x1"], ph.get("label"), index=p_idx, sublabel=ph.get("sublabel"), tail_window=tw)

            ln1, = ax.plot(t, y, color=style.PETROFF6[0], linewidth=1.6, zorder=3, label=tl.get("y_label") or tl["y"])
            handles = [ln1]
            ax.set_ylabel(tl.get("ylabel") or tl["y"])
            fin_t = t[np.isfinite(t)]
            if fin_t.size:
                ax.set_xlim(float(np.min(fin_t)), float(np.max(fin_t)) * 1.015)
            craft.ensure_headroom(ax, factor=1.30)

            if y2 is not None:
                ax2 = craft.twin_axis(ax, tl.get("y2label") or tl["y2"], color=style.ACCENTS["teal"])
                ln2, = ax2.plot(t, y2, color=style.ACCENTS["teal"], linestyle="--", linewidth=1.4, zorder=2, label=tl.get("y2_label") or tl["y2"])
                handles.append(ln2)
                craft.ensure_headroom(ax2, factor=1.22, bottom=0.0)

            for vl in tl.get("vlines") or []:
                ax.axvline(vl["x"], color=vl.get("color", style.ACCENTS["amber"]), linestyle=vl.get("linestyle", ":"), linewidth=1.5, zorder=4)

            events = tl.get("events") or []
            if events:
                ymin, ymax = ax.get_ylim()
                span = ymax - ymin
                min_dx = 0.06 * (float(np.max(fin_t) - np.min(fin_t)) if fin_t.size else 1.0)
                auto_ys = craft.stagger_event_positions([ev["x"] for ev in events], ymin + 0.18 * span, 0.09 * span, min_dx)
                for ev, ay in zip(events, auto_ys):
                    craft.event_badge(
                        ax,
                        float(ev["x"]),
                        float(ev["y"]),
                        str(ev["label"]),
                        y_base=ymin,
                        text_y=float(ev["text_y"]) if ev.get("text_y") is not None else ay,
                        kind=ev.get("kind", "badge"),
                    )

            if tl.get("phases"):
                handles.append(Patch(facecolor=style.PASTEL_BANDS[0], alpha=0.65, label="phase window"))
            if events:
                handles.append(Line2D([], [], color=style.ACCENTS["purple"], marker="^", linestyle="none", markersize=6, label="event"))
            craft.panel_title(ax, tl.get("title") or tl["y"], prefix=prefix)
            craft.styled_legend(ax, handles=handles, loc="upper left", ncol=min(len(handles), 4), fontsize=7.6)
            if not has_bottom and idx == len(tl_axes) - 1:
                ax.set_xlabel(tl.get("xlabel") or tl["time"])
            elif has_bottom and idx == len(tl_axes) - 1:
                ax.set_xlabel(tl.get("xlabel") or tl["time"])

        if ax_bl is not None and bd_parsed is not None:
            bd, cats, stacks, pcts, totals = bd_parsed
            xs = np.arange(len(cats), dtype=float)
            bottom = np.zeros(len(cats), dtype=float)
            for k, (st_spec, vals) in enumerate(stacks):
                col = st_spec.get("color") or style.slot_color(_STACK_SLOTS[k % len(_STACK_SLOTS)])
                ax_bl.bar(xs, vals, bottom=bottom, width=0.65, color=col, alpha=0.88, label=st_spec.get("label") or st_spec["col"], zorder=3)
                bottom = bottom + vals
            sublabels = [f"({pcts[i]:.2f}%)" if pcts is not None and math.isfinite(pcts[i]) else None for i in range(len(cats))]
            craft.label_bars(ax_bl, xs, totals, sublabels=sublabels, fmt=bd.get("fmt", "{:.0f}"), fontsize=7.4, headroom=1.28)
            ax_bl.set_xticks(xs, cats, rotation=28 if len(cats) > 6 else 0, ha="right" if len(cats) > 6 else "center", fontsize=8.0)
            ax_bl.set_ylabel(bd.get("ylabel") or "value")
            craft.panel_title(ax_bl, bd.get("title") or "Per-Item Breakdown", prefix=craft.panel_prefix(n_timelines))
            handles_bl, _ = ax_bl.get_legend_handles_labels()
            if focus_case and mark_focus(ax_bl, xs, cats):
                handles_bl.append(craft.focus_handle(focus_label, kind="band"))
            craft.styled_legend(ax_bl, handles=handles_bl, loc="upper right", fontsize=7.6)
        elif ax_bl is not None:
            ax_bl.set_visible(False)

        if ax_br is not None and bm_parsed is not None:
            bm, cats, before, after, ratios = bm_parsed
            xs = np.arange(len(cats), dtype=float)
            w = 0.36
            ax_br.bar(xs - w / 2, before, width=w, color="#7f858d", alpha=0.88, label=bm.get("before_label") or bm["before_col"], zorder=3)
            ax_br.bar(xs + w / 2, after, width=w, color=style.ACCENTS["emerald"], alpha=0.90, label=bm.get("after_label") or bm["after_col"], zorder=3)
            fmt = bm.get("fmt", "{:.1f}")
            craft.label_bars(ax_br, xs - w / 2, before, fmt=fmt, fontsize=7.4, color="#333333", headroom=1.28)
            sub_r = [f"({r:.2f}×)" if (bm.get("show_ratio", True) and not math.isnan(r)) else None for r in ratios]
            craft.label_bars(ax_br, xs + w / 2, after, sublabels=sub_r, fmt=fmt, fontsize=7.4, color="#222222",
                             sub_color=style.ACCENTS["emerald"], headroom=1.28)
            ax_br.set_xticks(xs, cats, fontsize=8.2)
            ax_br.set_ylabel(bm.get("ylabel") or "wall time")
            craft.panel_title(ax_br, bm.get("title") or "Before vs After Comparison", prefix=craft.panel_prefix(n_timelines + (1 if has_breakdown else 0)))
            handles_br, _ = ax_br.get_legend_handles_labels()
            if focus_case and mark_focus(ax_br, xs, cats):
                handles_br.append(craft.focus_handle(focus_label, kind="band"))
            craft.styled_legend(ax_br, handles=handles_br, loc="upper left", fontsize=7.6)
        elif ax_br is not None:
            ax_br.set_visible(False)

    return Rendered(
        title=suptitle,
        caption=f"{suptitle}: synchronized execution timeline(s) and summary breakdowns.",
        what_to_look_for="Phase alignment, event timing relative to windows, and before/after speedup ratios.",
        params_served=list(spec.params),
        columns=["panel", "item", "metric", "value", "note"],
        rows=summary_rows,
        draw=draw,
        inputs=sorted({ctx.rel(f) for pid in ref_pids for f in ctx.products.files(pid)}),
        own_inputs=True,
        figsize=figsize,
    )
