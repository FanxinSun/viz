"""F4: progress and process (plan section 6, F4; step 3-2): the steps ledger as figures.

* ``F4-board``: the step tree (by ``parent``, siblings by id: a layout, never an order of execution). Every status has its own marker
  and colour, always with its word; a blocked step says what blocks it.
* ``F4-burnup``: steps known (first dated) and steps closed over time, from ``opened`` and ``closed``; the dashed line is the number of
  steps now, so a plan that grew shows in the gap.
* ``F4-passes``: round-trips (``passes``) per step.
* ``F4-compute``: compute used against approved per step; an overrun is hatched, labelled and listed in ``marked``.
* ``F4-blockers``: the blocker board as a table (the user's first, the oldest first); what needs the user is listed in ``marked``.

They are drawn from the ledgers, not from an iteration: the card has no iteration, no verdict, and the files live in
``viz/out/process/`` (every build redraws them; ``viz show F4-board`` finds them). A figure serves the ``proc.<stat>`` parameters the
watch list declares for what it shows, if any.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from typing import Dict, List, Optional

import numpy as np

from .. import steps as steps_mod
from .. import style
from ..registry import register_view
from ..text import cut_words, wrap_ids
from . import craft
from .base import FigureSpec, Rendered
from .common import BAND_FILL
from .context import FigureContext
from .render import RenderReport, render_figures

#: status -> (colour, marker, filled): colours here are not the verdict colours, which are reserved for verdicts
STEP_STYLE = {
    "planned": ("#9c9ca1", "o", False),
    "open": (style.PETROFF6[0], "o", True),
    "running": (style.PETROFF6[0], ">", True),
    "sent_back": (style.PETROFF6[1], "<", True),
    "closed": ("#333333", "s", True),
    "retired": ("#9c9ca1", "x", True),
    "blocked": (style.PETROFF6[3], "D", True),
}
STATUS_WORDS = {"planned": "planned", "open": "open", "running": "running", "sent_back": "sent back", "closed": "closed", "retired": "retired",
                "blocked": "blocked"}
#: which process statistics each figure shows (the parameters it serves, when the project declares them)
SERVES = {
    "F4-board": ("steps_total", "steps_closed", "steps_open", "steps_blocked", "steps_sent_back"),
    "F4-burnup": ("steps_total", "steps_closed"),
    "F4-passes": ("passes_total",),
    "F4-compute": ("compute_used_s", "compute_over_approved_s"),
    "F4-blockers": ("blockers_open", "blockers_open_user"),
}


@dataclass
class ProcessContext(FigureContext):
    """The context of an F4 figure: the ledgers (there is no iteration and no verdict)."""

    steps: list = None
    blockers: list = None
    questions: list = None


def served(ctx, fid: str) -> List[str]:
    """The ``proc.<stat>`` parameters of the watch list that this figure shows."""
    want = set(SERVES[fid])
    return [p.id for p in ctx.watch if p.how.get("reader") == "process" and p.how.get("stat") in want]


def _date(text: Optional[str]) -> Optional[datetime.date]:
    if not text:
        return None
    try:
        return datetime.date.fromisoformat(text[:10])
    except ValueError:
        return None


def _blocked_by(ctx, rec: dict) -> Optional[str]:
    """What blocks a step: every open blocker that lists it, whatever the step's state (C17: an open step waiting for a decision shows it
    too), else, for a blocked or sent-back step, what its notes say (kind=, owner=)."""
    named = [b for b in (ctx.blockers or []) if not b.get("resolved") and rec["id"] in b["blocks"]["steps"]]
    if named:
        # the build's own blocker for this very state says only who and what kind; a blocker entered by hand says what it is
        return "; ".join(f"{b['kind']}, owner {b['owner']} ({b['id']})" if b["auto"] and b["id"].startswith("auto-step-")
                         else f"{b['id']}: {b['what']} ({b['kind']}, {b['owner']})" for b in named)
    if rec["status"] not in ("blocked", "sent_back"):
        return None
    tokens = steps_mod.note_tokens(rec)
    if tokens:
        return " ".join(f"{k}={v}" for k, v in tokens.items())
    return None


# --------------------------------------------------------------------------------------------------------------
# F4-board

@register_view("f4_board", family="F4")
def f4_board(ctx, spec) -> Rendered:
    rows_tree = steps_mod.tree(ctx.steps)
    columns = ["id", "title", "parent", "status", "depth", "opened", "closed", "passes", "blocked_by"]
    rows, marked = [], []
    for rec, depth in rows_tree:
        by = _blocked_by(ctx, rec)
        rows.append({"id": rec["id"], "title": rec["title"], "parent": rec["parent"], "status": rec["status"], "depth": depth, "opened": rec["opened"],
                     "closed": rec["closed"], "passes": rec["passes"], "blocked_by": by})
        if rec["status"] in ("blocked", "sent_back"):
            marked.append({"element": rec["id"], "label": STATUS_WORDS[rec["status"]], "reason": by or f"the step is {STATUS_WORDS[rec['status']]}; no blocker names it"})
    counts: Dict[str, int] = {}
    for rec, _ in rows_tree:
        counts[rec["status"]] = counts.get(rec["status"], 0) + 1

    def draw(fig):
        from matplotlib.lines import Line2D

        ax = fig.add_subplot(1, 1, 1)
        n = len(rows)
        ax.set_xlim(0, 1)
        ax.set_ylim(n + 0.4, -0.9)
        ax.axis("off")
        for i, row in enumerate(rows):
            if i % 2 == 0:
                ax.axhspan(i - 0.45, i + 0.45, color="#f7f9fc", zorder=0, linewidth=0)
            color, marker, filled = STEP_STYLE[row["status"]]
            x = 0.02 + 0.035 * row["depth"]
            ax.plot([x], [i], marker=marker, color=color, markerfacecolor=color if filled else "none", markersize=8, markeredgewidth=1.6, linestyle="none", clip_on=False)
            label = cut_words(f"{row['id']}  {row['title']}", 78)  # C39: cut at the end of a word, not inside an identifier
            ax.text(x + 0.025, i, label, va="center", ha="left", fontsize=8.5)
            ax.text(0.99, i, STATUS_WORDS[row["status"]], va="center", ha="right", fontsize=8.5, color="#444444")
            if row["blocked_by"]:
                ax.text(x + 0.025, i + 0.42, "↳ " + cut_words(row["blocked_by"], 100), va="center", ha="left", fontsize=7, color="#555555")
        handles = [Line2D([], [], marker=m, color=c, markerfacecolor=c if f else "none", markersize=7, markeredgewidth=1.4, linestyle="none", label=f"{STATUS_WORDS[s]} ({counts[s]})")
                   for s, (c, m, f) in STEP_STYLE.items() if s in counts]
        ax.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.5, -0.02), ncol=min(len(handles), 4), fontsize=8, frameon=False)
        ax.set_title("the steps and their states", loc="left", fontsize=10.5, fontweight="bold")

    return Rendered(title="the step board", caption="Every step of the steps ledger as a tree by parent, with its state as a marker and a word; a blocked step names what blocks it. "
                    "The tree is a layout: it does not say which step comes first.",
                    what_to_look_for="Which steps are blocked or sent back, and what each waits for; which sub-steps are done under an open step.",
                    params_served=served(ctx, "F4-board"), columns=columns, rows=rows, marked=marked, draw=draw, own_inputs=True,
                    inputs=[ctx.rel(ctx.project.steps_path)] + ([ctx.rel(ctx.project.blockers_path)] if ctx.blockers else []),  # it names the blockers too
                    figsize=(9.0, max(2.6, 0.34 * len(rows) + 1.3)))


# --------------------------------------------------------------------------------------------------------------
# F4-burnup

@register_view("f4_burnup", family="F4")
def f4_burnup(ctx, spec) -> Rendered:
    recs = [r for r in ctx.steps if r["status"] != "retired"]
    dated = []
    for r in recs:
        first, closed = _date(r["opened"]) or _date(r["closed"]), _date(r["closed"])
        if first is not None:
            dated.append((first, closed))
    days = sorted({d for first, closed in dated for d in (first, closed) if d is not None})
    rows = []
    for day in days:
        rows.append({"date": day.isoformat(), "steps_known": sum(1 for first, _ in dated if first <= day),
                     "steps_closed": sum(1 for _, closed in dated if closed is not None and closed <= day), "steps_total_now": len(recs)})

    def draw(fig):
        import matplotlib.dates as mdates

        fig.set_layout_engine("constrained")
        ax = fig.add_subplot(1, 1, 1)
        xs = [mdates.date2num(d) for d in days]
        known = [r["steps_known"] for r in rows]
        closed = [r["steps_closed"] for r in rows]
        ax.step(xs, known, where="post", color=style.PETROFF6[1], linewidth=1.7, label="steps known (first dated)")
        ax.step(xs, closed, where="post", color=style.PETROFF6[0], linewidth=1.8, label="steps closed")
        ax.fill_between(xs, closed, step="post", color=style.PETROFF6[0], alpha=0.14)
        ax.axhline(len(recs), color=style.REFERENCE_LINE, linestyle="--", linewidth=1.1, label=f"steps in the ledger now ({len(recs)})")
        ax.set_ylim(0, max(len(recs), max(known or [0])) * 1.22 + 0.5)
        ax.set_xlim(xs[0] - 0.5, xs[-1] + 0.5)
        ax.xaxis.set_major_locator(mdates.AutoDateLocator(minticks=2, maxticks=7))
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m-%d"))
        ax.set_ylabel("steps")
        ax.set_title("burn-up of the steps", loc="left", fontweight="bold")
        total_now = len(recs)
        closed_now = closed[-1] if closed else 0
        pct_closed = (100.0 * closed_now / total_now) if total_now > 0 else 0.0
        craft.stat_box(ax, [f"closed: {closed_now}/{total_now} ({pct_closed:.0f}%)"], loc="upper right", kind="info", fontsize=7.8)
        craft.styled_legend(ax, loc="upper left", fontsize=8.0)

    if not rows:
        return Rendered(title="the burn-up: no dated step", caption="No step has an opened or closed date yet, so there is nothing to plot over time.", what_to_look_for="",
                        params_served=served(ctx, "F4-burnup"), columns=["date", "steps_known", "steps_closed", "steps_total_now"], rows=[],
                        notes=["no step has a date"], inputs=[ctx.rel(ctx.project.steps_path)], own_inputs=True)
    return Rendered(title="the burn-up of the steps", caption="Steps closed and steps known (first dated, by opened or closed) over time; the dashed line is the number of steps in the "
                    "ledger now, so a plan that grew shows in the gap between the lines and the dashed one.",
                    what_to_look_for="Whether closed steps catch up with the known ones, and whether the plan keeps growing.", params_served=served(ctx, "F4-burnup"),
                    columns=["date", "steps_known", "steps_closed", "steps_total_now"], rows=rows, draw=draw, inputs=[ctx.rel(ctx.project.steps_path)], own_inputs=True,
                    figsize=(7.5, 4.0))


# --------------------------------------------------------------------------------------------------------------
# F4-passes and F4-compute

def _bars(ctx, spec, fid: str, title: str, caption: str, look: str, columns: List[str], rows: List[dict], marked: List[dict], draw) -> Rendered:
    return Rendered(title=title, caption=caption, what_to_look_for=look, params_served=served(ctx, fid), columns=columns, rows=rows, marked=marked, draw=draw,
                    inputs=[ctx.rel(ctx.project.steps_path)], own_inputs=True, figsize=(7.5, max(2.4, 0.32 * len(rows) + 1.2)))


@register_view("f4_passes", family="F4")
def f4_passes(ctx, spec) -> Rendered:
    recs = [r for r in steps_mod.ledgers.by_id(ctx.steps) if r["passes"] is not None]
    rows = [{"step": r["id"], "title": r["title"], "passes": r["passes"], "status": r["status"]} for r in recs]
    marked = [{"element": r["id"], "label": "more than one pass", "reason": f"{r['passes']} round-trips"} for r in recs if r["passes"] > 1]

    def draw(fig):
        from matplotlib.ticker import MaxNLocator

        fig.set_layout_engine("constrained")
        ax = fig.add_subplot(1, 1, 1)
        ys = np.arange(len(rows))
        colors = [style.PETROFF6[1] if r["passes"] > 1 else style.PETROFF6[0] for r in rows]
        ax.barh(ys, [r["passes"] for r in rows], color=colors, height=0.6, zorder=3)
        for y, r in zip(ys, rows):
            ax.text(r["passes"] + 0.06, y, str(r["passes"]), va="center", fontsize=8.2, fontweight="bold")
        ax.set_yticks(ys, [r["step"] for r in rows])
        ax.invert_yaxis()
        ax.set_xlabel("passes (round-trips)")
        ax.set_xlim(0, max(r["passes"] for r in rows) * 1.18 + 0.5)
        ax.xaxis.set_major_locator(MaxNLocator(integer=True))
        ax.set_title("round-trips per step", loc="left", fontweight="bold")

    return _bars(ctx, spec, "F4-passes", "round-trips per step", "How many times each step was done (passes); orange where it was done more than once.",
                 "Steps that went round more than once: a step that keeps coming back is one whose acceptance is not clear.", ["step", "title", "passes", "status"], rows, marked, draw)


@register_view("f4_compute", family="F4")
def f4_compute(ctx, spec) -> Rendered:
    recs = [r for r in steps_mod.ledgers.by_id(ctx.steps) if r["compute_s"]["used"] is not None or r["compute_s"]["approved"] is not None]
    rows, marked = [], []
    for r in recs:
        a, u = r["compute_s"]["approved"], r["compute_s"]["used"]
        over = max(0.0, u - a) if a is not None and u is not None else None
        rows.append({"step": r["id"], "approved_s": a, "used_s": u, "over_s": over})
        if over:
            marked.append({"element": r["id"], "label": "over budget", "reason": f"used {u:g} s of {a:g} s approved: {over:g} s over"})

    def draw(fig):
        fig.set_layout_engine("constrained")
        ax = fig.add_subplot(1, 1, 1)
        ys = np.arange(len(rows))
        h = 0.34
        ax.barh(ys - h / 2, [r["approved_s"] or 0 for r in rows], height=h, color=BAND_FILL, edgecolor="#9c9ca1", label="approved", zorder=2)
        bars = ax.barh(ys + h / 2, [r["used_s"] or 0 for r in rows], height=h, color=style.PETROFF6[0], label="used", zorder=3)
        top = max([v for r in rows for v in (r["approved_s"], r["used_s"]) if v is not None] + [1.0])
        for bar, r in zip(bars, rows):
            u, a = r["used_s"], r["approved_s"]
            if r["over_s"]:
                bar.set_hatch("///")
                bar.set_edgecolor(style.PETROFF6[1])
                ax.text((u or 0) + 0.015 * top, bar.get_y() + h / 2, f"{u:g} s (over by {r['over_s']:g} s)", va="center", fontsize=7.8,
                        fontweight="bold", color="#8b0000")
            elif u is not None:
                pct = f" ({100.0 * u / a:.0f}%)" if a and a > 0 else ""
                ax.text(u + 0.015 * top, bar.get_y() + h / 2, f"{u:g} s{pct}", va="center", fontsize=7.6, color="#2b303a")
        ax.set_yticks(ys, [r["step"] for r in rows])
        ax.invert_yaxis()
        ax.set_xlim(0, top * 1.42)  # room for the value and "over by" labels
        ax.set_xlabel("compute (s)")
        ax.set_title("compute used against approved", loc="left", fontweight="bold")
        craft.styled_legend(ax, loc="upper right", fontsize=8.0)

    return _bars(ctx, spec, "F4-compute", "compute used against approved", "Compute used and compute approved for each step (seconds); a step that used more than was approved is hatched and labelled.",
                 "Overruns: steps that spent more than the user approved.", ["step", "approved_s", "used_s", "over_s"], rows, marked, draw)


# --------------------------------------------------------------------------------------------------------------
# F4-blockers

#: the width of the id column and of the "what it blocks" column in characters, and how much of "what" is shown (C39)
ID_CHARS, BLOCKS_CHARS, WHAT_CHARS = 25, 19, 40
#: the columns, left to right, and the gap kept between two of them, in inches (C44)
BLOCKER_COLUMNS = ["id", "owner", "kind", "age", "what it blocks", "what"]
GAP_IN = 0.2
MIN_WIDTH_IN = 10.0


def measure_in(cells):
    """``({(text, size, weight): width in inches}, share of the figure's width that the axes take)``: each text measured as the figure draws it, with
    the house style's font, so that a column can be made as wide as its longest text (C44). Hinting makes a text a little wider or narrower at one
    resolution than at another, so each is measured at the figure's resolution and at the one the files are saved at, and the wider is kept."""
    import matplotlib
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.font_manager import FontProperties

    widths = {}
    with matplotlib.rc_context(style.rc()):
        for dpi in {float(matplotlib.rcParams["figure.dpi"]), float(matplotlib.rcParams["savefig.dpi"])}:
            fig = Figure(dpi=dpi)
            FigureCanvasAgg(fig)
            renderer = fig.canvas.get_renderer()
            for c in set(cells):
                w = renderer.get_text_width_height_descent(c[0], FontProperties(size=c[1], weight=c[2]), False)[0] / dpi
                widths[c] = max(widths.get(c, 0.0), w)
        share = matplotlib.rcParams["figure.subplot.right"] - matplotlib.rcParams["figure.subplot.left"]
    return widths, share


@register_view("f4_blockers", family="F4")
def f4_blockers(ctx, spec) -> Rendered:
    from .. import blockers as blockers_mod

    today = blockers_mod.today_date()
    shown = blockers_mod.board(ctx.blockers, today)
    columns = ["id", "what", "blocks", "kind", "owner", "age_days", "unblocks_by", "since", "auto"]
    rows = []
    for r in shown:
        blocks = "; ".join(f"{k}: {', '.join(v)}" for k, v in r["blocks"].items() if v)
        rows.append({"id": r["id"], "what": r["what"], "blocks": blocks or None, "kind": r["kind"], "owner": r["owner"], "age_days": blockers_mod.age_days(r, today),
                     "unblocks_by": r["unblocks_by"], "since": r["since"], "auto": r["auto"]})
    marked = [{"element": r["id"], "label": "needs the user", "reason": r["what"]} for r in shown if r["owner"] == "user"]

    # C39: an identifier is wrapped inside its column and breaks only after '-', '_' or '.', never inside a word (a long id used to run into the
    # owner column, and a cut at a fixed character count could end an id in the middle); a row is as tall as its tallest cell
    id_lines = [wrap_ids(row["id"], ID_CHARS) for row in rows]
    blocks_lines = [wrap_ids(row["blocks"] or "\u2014", BLOCKS_CHARS) for row in rows]
    heights = [1.0 + 0.8 * (max(len(a), len(b)) - 1) for a, b in zip(id_lines, blocks_lines)]
    tops = [sum(heights[:i]) for i in range(len(rows))]
    total = sum(heights)

    # C44: each column is as wide as its longest text, and two columns are a fixed gap apart; the figure is as wide as that needs, at least 10 inches
    weights = ["bold" if row["owner"] == "user" else "normal" for row in rows]
    cells = [[(h, 8.5, "bold")] for h in BLOCKER_COLUMNS]
    for i, row in enumerate(rows):
        cells[0] += [(line, 8, weights[i]) for line in id_lines[i]]
        cells[1].append((row["owner"], 8, weights[i]))
        cells[2].append((row["kind"], 8, "normal"))
        cells[3].append((f"{row['age_days']} d", 8, "normal"))
        cells[4] += [(line, 8, "normal") for line in blocks_lines[i]]
        cells[5].append((cut_words(row["what"], WHAT_CHARS), 8, "normal"))
    widths, share = measure_in([c for column in cells for c in column]) if rows else ({}, 0.775)
    column_in = [max(widths[c] for c in column) for column in cells] if rows else [0.0] * len(cells)
    x_in = [sum(column_in[:j]) + GAP_IN * j for j in range(len(cells))]
    needed_in = x_in[-1] + column_in[-1]  # to the end of the last column
    width_in = max(MIN_WIDTH_IN, needed_in / share)  # the axes take `share` of the figure's width
    x = [v / (width_in * share) for v in x_in]  # the columns' x in axes units

    def draw(fig):
        ax = fig.add_subplot(1, 1, 1)
        ax.axis("off")
        ax.set_xlim(0, 1)
        ax.set_ylim(total + 0.6, -0.9)
        for text, xj in zip(BLOCKER_COLUMNS, x):
            ax.text(xj, -0.55, text, fontsize=8.5, weight="bold", va="center")
        ax.plot([0, 1], [-0.25, -0.25], color="#999999", linewidth=0.8)
        for i, row in enumerate(rows):
            weight = weights[i]
            y = tops[i] + (heights[i] - 1.0) / 2  # the middle of the row
            ax.text(x[0], y, "\n".join(id_lines[i]), fontsize=8, va="center", weight=weight, linespacing=1.15)
            ax.text(x[1], y, row["owner"], fontsize=8, va="center", weight=weight)
            ax.text(x[2], y, row["kind"], fontsize=8, va="center")
            ax.text(x[3], y, f"{row['age_days']} d", fontsize=8, va="center")
            ax.text(x[4], y, "\n".join(blocks_lines[i]), fontsize=8, va="center", linespacing=1.15)
            ax.text(x[5], y, cut_words(row["what"], WHAT_CHARS), fontsize=8, va="center")
        ax.set_title("the blocker board: the user's first, the oldest first", loc="left", fontsize=10)

    return Rendered(title="the blocker board", caption="Every open blocker: what it blocks, its kind, who owns it, and its age in days; the ones that need the user come first (bold), "
                    "the oldest first within each group.", what_to_look_for="What waits for the user, and for how long; what has waited longest.",
                    params_served=served(ctx, "F4-blockers"), columns=columns, rows=rows, marked=marked, draw=draw if rows else None,
                    text="no open blocker" if not rows else "", inputs=[ctx.rel(ctx.project.blockers_path)], own_inputs=True, figsize=(width_in, max(2.4, 0.3 * total + 1.2)))


# --------------------------------------------------------------------------------------------------------------

def draw_process(project, products, watch, *, blockers=None, questions=None) -> RenderReport:
    """Draw the F4 figures that have something to show (the steps ledger holds records; for passes and compute, a value) into
    ``viz/out/process/``. An empty ledger draws none."""
    from ..style import Series

    records = steps_mod.load_steps(project)
    if not records:
        return RenderReport()
    ctx = ProcessContext(project=project, products=None, watch=watch, iteration=None, blind=False, data={}, iterations=[], baseline_id=None,
                         code_digest=project.code_digest(products), series=Series.load(project), checks=[], steps=records,
                         blockers=blockers or [], questions=questions or [])
    specs = [FigureSpec("F4-board", "F4", "f4_board", served(ctx, "F4-board"), overview=True),
             FigureSpec("F4-burnup", "F4", "f4_burnup", served(ctx, "F4-burnup"), overview=True)]
    if any(r["passes"] is not None for r in records):
        specs.append(FigureSpec("F4-passes", "F4", "f4_passes", served(ctx, "F4-passes"), overview=True))
    if any(r["compute_s"]["used"] is not None or r["compute_s"]["approved"] is not None for r in records):
        specs.append(FigureSpec("F4-compute", "F4", "f4_compute", served(ctx, "F4-compute"), overview=True))
    if ctx.blockers:
        specs.append(FigureSpec("F4-blockers", "F4", "f4_blockers", served(ctx, "F4-blockers"), overview=True))
    return render_figures(ctx, specs, project.process_dir, jobs=1)
