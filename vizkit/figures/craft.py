"""Reusable visual craft primitives, layout presets, panel letters, the marks of a case of interest, and deterministic layout QA linter.

Keep matplotlib imports inside functions so importing ``vizkit.figures`` stays fast and lazy.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple, Union

from .. import style

_LOC_COORDS = {
    "upper left": (0.022, 0.965, "left", "top"),
    "upper right": (0.978, 0.965, "right", "top"),
    "lower left": (0.022, 0.035, "left", "bottom"),
    "lower right": (0.978, 0.035, "right", "bottom"),
}


def stat_box(
    ax,
    lines: Union[str, Sequence[str]],
    *,
    loc: str = "upper left",
    kind: str = "info",
    fontsize: float = 8.2,
    alpha: float = 0.92,
    pad: float = 0.35,
    bold_first: bool = False,
    zorder: int = 8,
):
    """Draw a rounded summary statistics card in axes-fraction coordinates."""
    if loc not in _LOC_COORDS:
        raise ValueError(f"unknown stat_box loc {loc!r}; expected one of {tuple(_LOC_COORDS)}")
    st = style.CALLOUT_STYLES.get(kind, style.CALLOUT_STYLES["info"])
    x, y, ha, va = _LOC_COORDS[loc]
    text = lines if isinstance(lines, str) else "\n".join(str(ln) for ln in lines)
    return ax.text(
        x,
        y,
        text,
        transform=ax.transAxes,
        ha=ha,
        va=va,
        fontsize=fontsize,
        fontweight="bold" if bold_first and "\n" not in text else "normal",
        color=st["textcolor"],
        linespacing=1.25,
        bbox={"boxstyle": f"round,pad={pad}", "facecolor": st["facecolor"], "edgecolor": st["edgecolor"], "linewidth": 0.9, "alpha": alpha},
        zorder=zorder,
    )


def callout(
    ax,
    text: str,
    xy: Tuple[float, float],
    xytext: Tuple[float, float],
    *,
    kind: str = "insight",
    fontsize: float = 8.0,
    bold: bool = False,
    ha: str = "left",
    va: str = "center",
    arrow_lw: float = 1.15,
    rad: float = 0.0,
    alpha: float = 0.95,
    zorder: int = 8,
    xycoords: str = "data",
    textcoords: str = "data",
):
    """Draw a semantic-tinted callout box with a crisp pointing arrow."""
    st = style.CALLOUT_STYLES.get(kind, style.CALLOUT_STYLES["insight"])
    arrowprops: dict = {"arrowstyle": "->", "color": st["arrowcolor"], "lw": arrow_lw, "shrinkA": 2, "shrinkB": 3}
    if rad:
        arrowprops["connectionstyle"] = f"arc3,rad={rad}"
    return ax.annotate(
        text,
        xy=xy,
        xytext=xytext,
        xycoords=xycoords,
        textcoords=textcoords,
        ha=ha,
        va=va,
        fontsize=fontsize,
        fontweight="bold" if bold else "normal",
        color=st["textcolor"],
        linespacing=1.2,
        bbox={"boxstyle": "round,pad=0.28", "facecolor": st["facecolor"], "edgecolor": st["edgecolor"], "linewidth": 1.0, "alpha": alpha},
        arrowprops=arrowprops,
        zorder=zorder,
    )


def stagger_event_positions(xs: Sequence[float], base_y: float, step_y: float, min_dx: float) -> List[float]:
    """Return staggered y-positions so event badges closer than ``min_dx`` alternate tiers instead of colliding."""
    if not xs:
        return []
    order = sorted(range(len(xs)), key=lambda i: float(xs[i]))
    ys = [float(base_y)] * len(xs)
    prev_x: Optional[float] = None
    tier = 0
    for idx in order:
        x = float(xs[idx])
        if prev_x is not None and abs(x - prev_x) < min_dx:
            tier = (tier + 1) % 3
        else:
            tier = 0
        ys[idx] = float(base_y) + tier * float(step_y)
        prev_x = x
    return ys


def event_badge(
    ax,
    x: float,
    y_top: float,
    label: str,
    *,
    y_base: Optional[float] = None,
    text_y: Optional[float] = None,
    kind: str = "badge",
    fontsize: float = 7.5,
    bold: bool = True,
    arrow_lw: float = 1.2,
    zorder: int = 7,
):
    """Draw a vertical event arrow from ``y_base`` to ``y_top`` with a framed badge."""
    st = style.CALLOUT_STYLES.get(kind, style.CALLOUT_STYLES["badge"])
    yb = ax.get_ylim()[0] if y_base is None else float(y_base)
    ty = float(y_top) if text_y is None else float(text_y)
    arrow = ax.annotate(
        "",
        xy=(x, y_top),
        xytext=(x, yb),
        arrowprops={"arrowstyle": "-|>", "color": st["arrowcolor"], "lw": arrow_lw},
        zorder=zorder,
    )
    badge = ax.text(
        x,
        ty,
        label,
        ha="center",
        va="center",
        fontsize=fontsize,
        fontweight="bold" if bold else "normal",
        color=st["textcolor"],
        bbox={"boxstyle": "round,pad=0.22", "facecolor": st["facecolor"], "edgecolor": st["edgecolor"], "linewidth": 0.9, "alpha": 0.95},
        zorder=zorder + 1,
    )
    return arrow, badge


def halo_scatter(
    ax,
    x,
    y,
    *,
    facecolor: str = "#222222",
    edgecolor: str = "white",
    marker: str = "o",
    size: float = 44.0,
    edgewidth: float = 0.9,
    zorder: int = 7,
    label: Optional[str] = None,
):
    """Scatter markers with a crisp halo edge so focal points stay legible over dense trajectories."""
    return ax.scatter(
        x,
        y,
        s=size,
        c=facecolor,
        marker=marker,
        edgecolors=edgecolor,
        linewidths=edgewidth,
        zorder=zorder,
        label=label,
    )


def phase_band(
    ax,
    x0: float,
    x1: float,
    label: Optional[str] = None,
    *,
    index: int = 0,
    color: Optional[str] = None,
    alpha: float = 0.62,
    label_y_frac: float = 0.94,
    sublabel: Optional[str] = None,
    tail_window: Optional[Tuple[float, float]] = None,
    tail_color: Optional[str] = None,
    tail_alpha: float = 0.72,
    fontsize: float = 8.0,
):
    """Shade a pastel vertical regime/phase window with an optional tail highlight and top centered label."""
    fill = color or style.PASTEL_BANDS[index % len(style.PASTEL_BANDS)]
    span = ax.axvspan(x0, x1, color=fill, alpha=alpha, zorder=0, linewidth=0)
    if tail_window is not None:
        t0, t1 = tail_window
        ax.axvspan(t0, t1, color=tail_color or style.TAIL_TINT, alpha=tail_alpha, zorder=0.5, linewidth=0)
    if label:
        txt = f"{label}\n({sublabel})" if sublabel else label
        ax.text(
            (float(x0) + float(x1)) / 2.0,
            label_y_frac,
            txt,
            transform=ax.get_xaxis_transform(),
            ha="center",
            va="top",
            fontsize=fontsize,
            fontweight="bold",
            color="#2b303a",
            linespacing=1.15,
            zorder=4,
        )
    return span


def ensure_headroom(ax, top_val: Optional[float] = None, *, factor: float = 1.25, bottom: Optional[float] = None) -> Tuple[float, float]:
    """Ensure the y-axis upper limit is at least ``top_val * factor`` on linear axes."""
    ymin, ymax = ax.get_ylim()
    if ax.get_yscale() == "log":
        return ymin, ymax
    ref = ymax if top_val is None else float(top_val)
    if not math.isfinite(ref):
        return ymin, ymax
    lo = ymin if bottom is None else float(bottom)
    target = ref * factor if ref > 0 else (ymax + abs(ymax - lo) * (factor - 1.0))
    hi = max(ymax, target)
    ax.set_ylim(lo, hi)
    return lo, hi


def label_bars(
    ax,
    xs: Sequence[float],
    heights: Sequence[float],
    *,
    sublabels: Optional[Sequence[Optional[str]]] = None,
    fmt: str = "{:.0f}",
    offset_frac: float = 0.015,
    fontsize: float = 7.5,
    bold: bool = True,
    color: str = "#222222",
    sub_color: Optional[str] = None,
    headroom: float = 1.26,
) -> None:
    """Place direct value (and optional second-line percentage/ratio) labels above vertical bars."""
    finite_h = [float(h) for h in heights if h is not None and math.isfinite(float(h))]
    top = max(finite_h) if finite_h else 1.0
    offset = max(top * offset_frac, 1e-6)
    for i, (x, h) in enumerate(zip(xs, heights)):
        if h is None or not math.isfinite(float(h)):
            continue
        hv = float(h)
        main = fmt.format(hv)
        sub = sublabels[i] if sublabels is not None and i < len(sublabels) else None
        if sub and sub_color:
            ax.text(x, hv + offset, main, ha="center", va="bottom", fontsize=fontsize, fontweight="bold" if bold else "normal", color=color, zorder=6)
            ax.annotate(
                sub,
                xy=(x, hv + offset),
                xytext=(0, fontsize + 3.2),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontsize=max(6.8, fontsize - 0.3),
                fontweight="bold",
                color=sub_color,
                zorder=6,
            )
        else:
            txt = f"{main}\n{sub}" if sub else main
            ax.text(x, hv + offset, txt, ha="center", va="bottom", fontsize=fontsize, fontweight="bold" if bold else "normal", color=color, linespacing=1.1, zorder=6)
    if headroom and headroom > 1.0:
        ensure_headroom(ax, top, factor=headroom)


def styled_legend(
    ax,
    handles=None,
    labels=None,
    *,
    loc: str = "best",
    ncol: int = 1,
    bbox_to_anchor=None,
    fontsize: float = 8.0,
    framealpha: float = 0.93,
):
    """Attach a framed, crisp, semi-opaque legend."""
    kw: dict = {
        "loc": loc,
        "ncol": ncol,
        "fontsize": fontsize,
        "frameon": True,
        "fancybox": True,
        "framealpha": framealpha,
        "edgecolor": "#cccccc",
        "facecolor": "white",
    }
    if bbox_to_anchor is not None:
        kw["bbox_to_anchor"] = bbox_to_anchor
    if handles is not None and labels is not None:
        return ax.legend(handles, labels, **kw)
    if handles is not None:
        return ax.legend(handles=handles, **kw)
    return ax.legend(**kw)


def panel_title(
    ax,
    text: str,
    *,
    prefix: Optional[str] = None,
    subtitle: Optional[str] = None,
    loc: str = "left",
    fontsize: float = 10.5,
    right_text: Optional[str] = None,
    right_fontsize: float = 8.2,
    right_color: str = "#444851",
) -> None:
    """Set a bold panel title with optional structured prefix, subtitle, and right-aligned context."""
    head = f"{prefix} {text}" if prefix else text
    full = f"{head}\n{subtitle}" if subtitle else head
    ax.set_title(full, loc=loc, fontsize=fontsize, fontweight="bold")
    if right_text:
        ax.set_title(right_text, loc="right", fontsize=right_fontsize, fontweight="normal", color=right_color)


def twin_axis(
    ax,
    ylabel: str,
    *,
    color: Optional[str] = None,
    fontsize: float = 9.5,
    tick_fontsize: float = 8.5,
):
    """Create a grid-free, color-synced secondary y-axis on the right."""
    col = color or style.ACCENTS["teal"]
    ax2 = ax.twinx()
    ax2.grid(False)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(True)
    ax2.spines["right"].set_color(col)
    ax2.set_ylabel(ylabel, color=col, fontsize=fontsize)
    ax2.tick_params(axis="y", colors=col, labelsize=tick_fontsize)
    return ax2


def make_canvas(
    fig,
    layout: str = "1x3",
    *,
    suptitle: Optional[str] = None,
    height_ratios: Optional[Sequence[float]] = None,
    width_ratios: Optional[Sequence[float]] = None,
    hspace: Optional[float] = None,
    wspace: Optional[float] = None,
):
    """Configure ``constrained_layout`` and build a named multi-panel GridSpec canvas."""
    fig.set_layout_engine("constrained")
    engine = fig.get_layout_engine()
    if hspace is not None or wspace is not None:
        kw = {}
        if hspace is not None:
            kw["hspace"] = hspace
        if wspace is not None:
            kw["wspace"] = wspace
        engine.set(**kw)

    if suptitle:
        fig.suptitle(suptitle, fontsize=12.5, fontweight="bold")

    if layout == "1x2":
        gs = fig.add_gridspec(1, 2, width_ratios=width_ratios or [1.0, 1.0])
        return [fig.add_subplot(gs[0, 0]), fig.add_subplot(gs[0, 1])]
    if layout == "1x3":
        gs = fig.add_gridspec(1, 3, width_ratios=width_ratios or [1.0, 1.0, 1.0])
        return [fig.add_subplot(gs[0, 0]), fig.add_subplot(gs[0, 1]), fig.add_subplot(gs[0, 2])]
    if layout == "2x2":
        gs = fig.add_gridspec(2, 2, height_ratios=height_ratios or [1.0, 1.0], width_ratios=width_ratios or [1.0, 1.0])
        return [fig.add_subplot(gs[0, 0]), fig.add_subplot(gs[0, 1]), fig.add_subplot(gs[1, 0]), fig.add_subplot(gs[1, 1])]
    if layout == "timeline+2":
        gs = fig.add_gridspec(2, 2, height_ratios=height_ratios or [1.25, 1.0], width_ratios=width_ratios or [1.45, 1.0])
        return {"top": fig.add_subplot(gs[0, :]), "bottom_left": fig.add_subplot(gs[1, 0]), "bottom_right": fig.add_subplot(gs[1, 1])}
    if layout == "2timelines+2":
        gs = fig.add_gridspec(3, 2, height_ratios=height_ratios or [1.2, 1.15, 1.05], width_ratios=width_ratios or [1.45, 1.0])
        return {
            "top": fig.add_subplot(gs[0, :]),
            "middle": fig.add_subplot(gs[1, :]),
            "bottom_left": fig.add_subplot(gs[2, 0]),
            "bottom_right": fig.add_subplot(gs[2, 1]),
        }
    raise ValueError(f"unknown canvas layout {layout!r}")


# --------------------------------------------------------------------------------------------------------------
# deterministic layout QA linter

def _artist_bbox(artist, renderer):
    patch = artist.get_bbox_patch() if hasattr(artist, "get_bbox_patch") else None
    if patch is not None:
        return patch.get_window_extent(renderer)
    return artist.get_window_extent(renderer)


def _overlap_px(b1, b2) -> Tuple[float, float]:
    ix = min(b1.x1, b2.x1) - max(b1.x0, b2.x0)
    iy = min(b1.y1, b2.y1) - max(b1.y0, b2.y0)
    return ix, iy


def check_layout(fig, *, min_overlap_px: float = 6.0, edge_margin_px: float = 2.0) -> List[dict]:
    """Render ``fig`` with Agg and inspect bounding boxes for text/legend overlaps, clipping, and crowded ticks."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    if fig.canvas is None or not hasattr(fig.canvas, "get_renderer"):
        FigureCanvasAgg(fig)
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    fig_box = fig.bbox
    findings: List[dict] = []

    def check_clip(bbox, where: str, desc: str) -> None:
        if (
            bbox.x0 < -edge_margin_px
            or bbox.y0 < -edge_margin_px
            or bbox.x1 > fig_box.x1 + edge_margin_px
            or bbox.y1 > fig_box.y1 + edge_margin_px
        ):
            findings.append({"kind": "clipped_outside_figure", "severity": "warn", "where": where, "what": f"{desc} extends outside figure bounds"})

    for ax_idx, ax in enumerate(fig.axes):
        if not ax.get_visible():
            continue
        ax_name = ax.get_title(loc="left") or ax.get_title() or f"axes[{ax_idx}]"
        tick_ids = {id(t) for t in ax.get_xticklabels() + ax.get_yticklabels()}
        interior = []
        for t in ax.texts:
            if id(t) in tick_ids or not t.get_visible() or not t.get_text().strip():
                continue
            bb = _artist_bbox(t, renderer)
            if bb.width <= 0 or bb.height <= 0:
                continue
            interior.append((t, bb))
            if not t.get_clip_on():
                check_clip(bb, ax_name, f"text {t.get_text()[:28]!r}")

        for i in range(len(interior)):
            t1, b1 = interior[i]
            for j in range(i + 1, len(interior)):
                t2, b2 = interior[j]
                ix, iy = _overlap_px(b1, b2)
                if ix > min_overlap_px and iy > min_overlap_px:
                    findings.append({
                        "kind": "text_overlap",
                        "severity": "warn",
                        "where": ax_name,
                        "what": f"{t1.get_text()[:24]!r} overlaps {t2.get_text()[:24]!r} ({ix:.0f}x{iy:.0f} px)",
                    })

        structural = []
        for role, artist in (("title", ax.title), ("left_title", getattr(ax, "_left_title", None)), ("right_title", getattr(ax, "_right_title", None)),
                             ("xlabel", ax.xaxis.label), ("ylabel", ax.yaxis.label)):
            if artist is not None and artist.get_visible() and artist.get_text().strip():
                bb = _artist_bbox(artist, renderer)
                structural.append((role, artist, bb))
                check_clip(bb, ax_name, f"{role} {artist.get_text()[:24]!r}")

        leg = ax.get_legend()
        if leg is not None and leg.get_visible():
            lbox = leg.get_window_extent(renderer)
            check_clip(lbox, ax_name, "legend")
            for t, tb in interior:
                ix, iy = _overlap_px(lbox, tb)
                if ix > min_overlap_px and iy > min_overlap_px:
                    findings.append({
                        "kind": "legend_overlap",
                        "severity": "warn",
                        "where": ax_name,
                        "what": f"legend overlaps text {t.get_text()[:24]!r} ({ix:.0f}x{iy:.0f} px)",
                    })
            for role, artist, sb in structural:
                if role.endswith("title"):
                    ix, iy = _overlap_px(lbox, sb)
                    if ix > min_overlap_px and iy > min_overlap_px:
                        findings.append({
                            "kind": "legend_overlap",
                            "severity": "warn",
                            "where": ax_name,
                            "what": f"legend overlaps {role} ({ix:.0f}x{iy:.0f} px)",
                        })

        for axis_name, ticks, sort_key in (
            ("x-ticks", [t for t in ax.get_xticklabels() if t.get_visible() and t.get_text().strip()], lambda item: item[1].x0),
            ("y-ticks", [t for t in ax.get_yticklabels() if t.get_visible() and t.get_text().strip()], lambda item: item[1].y0),
        ):
            boxes = sorted(((t, t.get_window_extent(renderer)) for t in ticks), key=sort_key)
            for k in range(len(boxes) - 1):
                t1, b1 = boxes[k]
                t2, b2 = boxes[k + 1]
                ix, iy = _overlap_px(b1, b2)
                if ix > 2.0 and iy > 2.0:
                    findings.append({
                        "kind": "tick_overlap",
                        "severity": "warn",
                        "where": ax_name,
                        "what": f"{axis_name} {t1.get_text()!r} and {t2.get_text()!r} overlap ({ix:.0f}x{iy:.0f} px)",
                    })

    for t in fig.texts:
        if t.get_visible() and t.get_text().strip():
            check_clip(_artist_bbox(t, renderer), "figure", f"figure text {t.get_text()[:28]!r}")
    for leg in fig.legends:
        if leg.get_visible():
            check_clip(leg.get_window_extent(renderer), "figure", "figure legend")
    return findings


# --------------------------------------------------------------------------------------------------------------
# panel letters, the case of interest, and the two fills of a comparison (docs/DESIGN.md, sections 2, 5 and 6)

PANEL_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def panel_prefix(index: int) -> str:
    """``A.``, ``B.``, ``C.`` ... for the panel at ``index`` (from 0) in reading order: the rows from the top, each row from the left.

    Panels are lettered, never named by their position: a reader cites "Fig. 2 C", and a position changes with the layout."""
    if not 0 <= int(index) < len(PANEL_LETTERS):
        raise ValueError(f"a figure has at most {len(PANEL_LETTERS)} lettered panels, got index {index!r}")
    return f"{PANEL_LETTERS[int(index)]}."


def _focus_gid(case: str) -> str:
    if not str(case).strip():
        raise ValueError("a case of interest needs its name: the one the set's declaration gives it")
    return f"{style.FOCUS['gid']}:{case}"


def focus_points(ax, x, y, case: str, *, label: Optional[str] = None, size: float = 150.0, zorder: int = 9):
    """Mark the points of the case of interest ``case``: the focus colour and marker with a white halo, the same in every figure."""
    sc = ax.scatter(x, y, s=size, c=style.FOCUS["color"], marker=style.FOCUS["marker"], edgecolors="white", linewidths=0.9, zorder=zorder, label=label)
    sc.set_gid(_focus_gid(case))
    return sc


def focus_line(ax, x, y, case: str, *, label: Optional[str] = None, linewidth: float = 2.2, linestyle: str = "-", zorder: int = 6):
    """Draw the trace of the case of interest ``case`` in the focus colour, above the other series."""
    ln, = ax.plot(x, y, color=style.FOCUS["color"], linewidth=linewidth, linestyle=linestyle, zorder=zorder, label=label)
    ln.set_gid(_focus_gid(case))
    return ln


def focus_band(ax, lo: float, hi: float, case: str, *, axis: str = "x", alpha: float = 0.85):
    """Tint the span of the case of interest ``case`` along ``axis`` (the column of its bar, the window of its run)."""
    if axis not in ("x", "y"):
        raise ValueError(f"axis is 'x' or 'y', got {axis!r}")
    span = (ax.axvspan if axis == "x" else ax.axhspan)(lo, hi, color=style.FOCUS["tint"], alpha=alpha, zorder=0.2, linewidth=0)
    span.set_gid(_focus_gid(case))
    return span


def focus_tick(ax, which: Union[int, str], case: str, *, axis: str = "x"):
    """Set the tick label of the case of interest ``case`` in bold and in the focus colour.

    ``which`` is the label's position among the axis's tick labels, or its text. The ticks must be fixed first
    (``ax.set_xticks(positions, labels)``): a tick label that a locator makes is made again at every draw."""
    if axis not in ("x", "y"):
        raise ValueError(f"axis is 'x' or 'y', got {axis!r}")
    labels = ax.get_xticklabels() if axis == "x" else ax.get_yticklabels()
    if isinstance(which, int):
        if not -len(labels) <= which < len(labels):
            raise ValueError(f"the {axis} axis has {len(labels)} tick labels, got position {which}")
        target = labels[which]
    else:
        target = next((t for t in labels if t.get_text() == which), None)
        if target is None:
            raise ValueError(f"the {axis} axis has no tick label {which!r} (has: {', '.join(t.get_text() for t in labels)})")
    target.set_color(style.FOCUS["color"])
    target.set_fontweight("bold")
    target.set_gid(_focus_gid(case))
    return target


def focus_handle(label: str, *, kind: str = "marker"):
    """The legend handle of the case of interest, of the ``kind`` the panel draws: its ``marker``, its ``line``, or its ``band``."""
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch

    if kind == "line":
        return Line2D([], [], color=style.FOCUS["color"], linewidth=2.2, label=label)
    if kind == "band":
        return Patch(facecolor=style.FOCUS["tint"], edgecolor=style.FOCUS["color"], linewidth=1.0, label=label)
    if kind != "marker":
        raise ValueError(f"kind is 'marker', 'line' or 'band', got {kind!r}")
    return Line2D([], [], color=style.FOCUS["color"], marker=style.FOCUS["marker"], linestyle="none", markersize=11, markeredgecolor="white", label=label)


def step_box(
    ax,
    x: float,
    y: float,
    w: float,
    h: float,
    lines: Sequence[Union[str, Tuple[str, bool]]],
    *,
    fontsize: float = 8.0,
    ha: str = "left",
    pad: float = 0.04,
    linewidth: float = 1.1,
    zorder: int = 3,
):
    """Draw one step of a diagram that compares two versions: a rounded box at ``(x, y)`` (its lower left corner, in data
    coordinates) of width ``w`` and height ``h``, with its lines of text.

    A line is its text, or ``(text, changed)``. One flag sets everything: the box takes the fill of ``style.CHANGE_FILLS['changed']``
    when any of its lines changed and the unchanged fill otherwise, and exactly the changed lines are bold. Every box has the
    same border width, so that nothing but the fill and the bold says "changed". Returns ``(patch, texts)``."""
    from matplotlib.patches import FancyBboxPatch

    items = [(ln, False) if isinstance(ln, str) else (str(ln[0]), bool(ln[1])) for ln in lines]
    if not items:
        raise ValueError("a step box needs at least one line of text")
    if ha not in ("left", "center"):
        raise ValueError(f"ha is 'left' or 'center', got {ha!r}")
    changed = any(flag for _, flag in items)
    fill = style.CHANGE_FILLS["changed" if changed else "unchanged"]
    rounding = 0.08 * min(w, h)
    patch = FancyBboxPatch((x + rounding, y + rounding), w - 2 * rounding, h - 2 * rounding, boxstyle=f"round,pad={rounding}",
                           facecolor=fill["facecolor"], edgecolor=fill["edgecolor"], linewidth=linewidth, zorder=zorder)
    patch.set_gid("viz-step:changed" if changed else "viz-step:unchanged")
    ax.add_patch(patch)
    slot = h / len(items)
    tx = x + pad * w if ha == "left" else x + w / 2.0
    texts = []
    for i, (text, flag) in enumerate(items):
        texts.append(ax.text(tx, y + h - (i + 0.5) * slot, text, ha=ha, va="center", fontsize=fontsize, fontweight="bold" if flag else "normal",
                             color="#1f2933", zorder=zorder + 1, clip_on=False))
    return patch, texts


def change_legend(ax, *, unchanged: str = "unchanged", changed: str = "changed (the changed lines are bold)", loc: str = "upper right", **kw):
    """The legend of a comparison diagram: two swatches, and the rule of the bold in words."""
    from matplotlib.patches import Patch

    handles = [Patch(facecolor=style.CHANGE_FILLS[key]["facecolor"], edgecolor=style.CHANGE_FILLS[key]["edgecolor"], linewidth=1.1, label=label)
               for key, label in (("unchanged", unchanged), ("changed", changed))]
    return styled_legend(ax, handles=handles, loc=loc, **kw)
