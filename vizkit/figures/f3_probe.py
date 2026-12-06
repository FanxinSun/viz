"""F3: the response of parameters to one knob (plan section 6, F3; step 3-1).

``F3-<probe id>`` has one panel per parameter, stacked, against the knob: the parameter's value with its uncertainty at every knob
value (a non-scalar parameter, its distance ``d`` to the expectation), the expectation shaded, the knob's current value dashed in
neutral grey, a red ring around every value that is outside the expectation, and a cross on the axis where a run failed. The card's
``marked`` lists the knob values where a parameter is outside its expectation (one entry per parameter and value, the element being
the knob value). It is drawn from the probe's ledger record, not from an iteration: the card has no iteration, and the figure lives
in ``viz/out/probes/<id>/`` beside the products of every value.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List

import numpy as np

from .. import io, style
from ..forms.base import plots_value
from ..registry import register_view
from . import craft
from .base import FigureSpec, Rendered
from .common import BAND_FILL, CRITICAL, axis_label, padded_limits
from .context import FigureContext
from .f2_trend import REACH, _far_text
from .render import RenderReport, render_figures


@dataclass
class ProbeContext(FigureContext):
    """The context of an F3 figure: the probe and the record of the run it shows (there is no iteration, no verdict)."""

    probe: object = None
    record: dict = None

    def input_entry(self, rel_path: str) -> dict:
        """The probe ledger is cited by the digest of the run shown, without any time (C19): two runs with the same values, the same card."""
        from .. import probes

        if self.probe is not None and self.record is not None and rel_path == self.rel(self.project.probe_ledger_dir / f"{self.probe.id}.yaml"):
            return {"path": rel_path, "values_sha256": probes.record_digest(self.record)}
        return super().input_entry(rel_path)


def _num(x):
    return None if x is None else io.dec_float(x)


def _knob_positions(values: List[object]) -> tuple:
    """(x positions, tick labels or None): the numbers themselves for a numeric knob, else 0, 1, 2 ... with the values as labels."""
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values):
        return np.array([float(v) for v in values]), None
    return np.arange(len(values), dtype=float), [str(v) for v in values]


def _window(scalar: bool, y_lo, y_hi, finite_y, lo, hi, kind) -> tuple:
    """The y window of one panel (like the trend's: an edge of the expectation sets it only within REACH data spans of the data)."""
    if not scalar:
        top = max([1.0] + [float(v) for v in finite_y]) * 1.25
        return -0.05 * top, top
    arrays = [y_lo, y_hi]
    if kind in ("band", "limits") and finite_y.size:
        d_lo, d_hi = float(np.nanmin(y_lo)), float(np.nanmax(y_hi))
        scale = max(d_hi - d_lo, 0.05 * max(abs(d_lo), abs(d_hi)), 1e-12)
        for edge in (lo, hi):
            if edge is not None and d_lo - REACH * scale <= edge <= d_hi + REACH * scale:
                arrays.append(np.array([edge]))
    return padded_limits(arrays, pad=0.10)


@register_view("f3_probe", family="F3")
def f3_probe(ctx, spec) -> Rendered:
    probe, rec, watch = ctx.probe, ctx.record, ctx.watch
    values = [v["value"] for v in rec["values"]]
    x, tick_labels = _knob_positions(values)
    n = len(values)
    panels = []  # one dict per parameter: everything its panel draws
    rows, marked, notes = [], [], []
    for pid in probe.params:
        p = watch.by_id[pid]
        scalar = plots_value(p)
        entries = [v["params"].get(pid) for v in rec["values"]]
        y = np.array([np.nan if (e is None or e["error"] or (_num(e["value"] if scalar else e["d"]) is None)) else _num(e["value"] if scalar else e["d"])
                      for e in entries], dtype=float)
        unc = np.array([0.0 if (e is None or not scalar or e["unc"] is None) else _num(e["unc"]) for e in entries], dtype=float)
        within = [None if e is None else e["within"] for e in entries]
        exp = rec["expectation"].get(pid) or {"draw": None, "lo": None, "hi": None, "expected": None}
        lo, hi = _num(exp["lo"]), _num(exp["hi"])
        panels.append({"p": p, "pid": pid, "scalar": scalar, "y": y, "unc": unc, "within": within, "draw": exp["draw"], "lo": lo, "hi": hi,
                       "expected": exp["expected"], "failed": [bool(np.isnan(v)) for v in y]})
        for i, v in enumerate(rec["values"]):
            e = entries[i]
            rows.append({"knob_value": v["value"], "param": pid, "y": None if np.isnan(y[i]) else float(y[i]), "unc": None if (not scalar or e is None or e["unc"] is None) else _num(e["unc"]),
                         "d": None if e is None else _num(e["d"]), "within": None if e is None else e["within"], "status": v["status"],
                         "error": v["error"] or (None if e is None else e["error"]), "expect_lo": lo, "expect_hi": hi})
            if e is not None and e["within"] is False:
                marked.append({"element": str(v["value"]), "label": "outside", "reason": f"{pid}: {e['detail']}"})
    for v in rec["values"]:
        if v["status"] != "ok":
            notes.append(f"{probe.knob} = {v['value']}: the run {v['status']}: {v['error']}")
        else:
            notes += [f"{probe.knob} = {v['value']}: {pid} has no value: {e['error']}" for pid, e in v["params"].items() if e["error"]]

    def draw(fig):
        from matplotlib.lines import Line2D
        from matplotlib.patches import Patch

        fig.set_layout_engine("constrained")
        axes = fig.subplots(len(panels), 1, sharex=True, squeeze=False)
        color = style.PETROFF6[0]
        current_x = None
        if probe.current is not None:
            if tick_labels is None:
                current_x = float(probe.current)
            elif str(probe.current) in tick_labels:
                current_x = float(tick_labels.index(str(probe.current)))
        for k, pn in enumerate(panels):
            ax = axes[k][0]
            y, unc = pn["y"], pn["unc"]
            ok = ~np.isnan(y)
            lo, hi, kind = pn["lo"], pn["hi"], pn["draw"]
            lim = _window(pn["scalar"], y - unc, y + unc, y[ok], lo, hi, kind)
            if lim:
                ax.set_ylim(*lim)
            far = None
            if pn["scalar"] and kind in ("band", "limits") and lim:
                edges = [e for e in (lo, hi) if e is not None]
                visible = (lo <= lim[1] and hi >= lim[0]) if kind == "band" else any(lim[0] <= e <= lim[1] for e in edges)
                if edges and not visible:
                    far = "above" if min(edges) > lim[1] else "below" if max(edges) < lim[0] else "around"
            if far is not None:
                ax.text(0.012, 0.985 if far == "above" else 0.015, _far_text((far, pn["expected"] or "the expectation"), True), transform=ax.transAxes,
                        ha="left", va="top" if far == "above" else "bottom", fontsize=7, color="#555555", zorder=8,
                        bbox={"facecolor": "white", "edgecolor": "none", "alpha": 0.85, "pad": 1.5})
            elif kind in ("band", "tolerance"):
                ax.axhspan(lo, hi, color=BAND_FILL, zorder=0, linewidth=0)
                if kind == "tolerance":
                    ax.axhline(1.0, color="#666666", linestyle="--", linewidth=1.0, zorder=1)
            elif kind == "limits":
                ymin, ymax = ax.get_ylim()
                if lo is not None:
                    ax.axhline(lo, color="#666666", linestyle="--", linewidth=1.1, zorder=1)
                    if lo > ymin:
                        ax.axhspan(ymin, lo, color=style.EXCLUDED_TINT, alpha=0.50, zorder=0, linewidth=0)
                if hi is not None:
                    ax.axhline(hi, color="#666666", linestyle="--", linewidth=1.1, zorder=1)
                    if hi < ymax:
                        ax.axhspan(hi, ymax, color=style.EXCLUDED_TINT, alpha=0.50, zorder=0, linewidth=0)
            if current_x is not None:
                ax.axvline(current_x, color=style.REFERENCE_LINE, linestyle="--", linewidth=1.2, zorder=1)
            ax.plot(x[ok], y[ok], color=color, linewidth=1.3, zorder=3)
            ax.errorbar(x[ok], y[ok], yerr=unc[ok] if pn["scalar"] and unc[ok].any() else None, linestyle="none", marker="o", color=color,
                        markeredgecolor="white", markeredgewidth=0.7, markersize=6.2, elinewidth=1.1, capsize=0, zorder=4)
            out = np.array([w is False for w in pn["within"]]) & ok
            if out.any():
                ax.scatter(x[out], y[out], s=150, facecolors="none", edgecolors=CRITICAL, linewidths=1.6, zorder=6)
            bad = np.array(pn["failed"])
            if bad.any():
                ax.plot(x[bad], np.zeros(int(bad.sum())), transform=ax.get_xaxis_transform(), marker="x", linestyle="none", color=style.STATUS["neutral"],
                        markersize=7, markeredgewidth=1.6, clip_on=False, zorder=5)
            ax.set_ylabel(axis_label(pn["p"]) if pn["scalar"] else "distance to expectation d", fontsize=8)
            if k == 0:
                handles = [Line2D([], [], color=color, marker="o", linestyle="-", markersize=6)]
                labels = ["response"]
                if any(q["draw"] in ("band", "tolerance") and q["draw"] for q in panels):
                    handles.append(Patch(facecolor=BAND_FILL, edgecolor="#b5b5b5", linewidth=0.8))
                    labels.append(style.EXPECTATION_LABEL)
                if any(q["draw"] == "limits" for q in panels):
                    handles.append(Line2D([], [], color="#666666", linestyle="--"))
                    labels.append("bound")
                if any(any(w is False for w in q["within"]) for q in panels):
                    handles.append(Line2D([], [], color=CRITICAL, marker="o", linestyle="none", markersize=9, markerfacecolor="none"))
                    labels.append("outside the expectation")
                if current_x is not None:
                    handles.append(Line2D([], [], color=style.REFERENCE_LINE, linestyle="--"))
                    labels.append(f"current ({probe.current})")
                if any(any(q["failed"]) for q in panels):
                    handles.append(Line2D([], [], color=style.STATUS["neutral"], marker="x", linestyle="none", markersize=7))
                    labels.append("run failed")
                craft.styled_legend(ax, handles, labels, loc="best", ncol=1, fontsize=7.8)
        bottom = axes[-1][0]
        bottom.set_xlabel(probe.knob)
        if tick_labels is not None:
            bottom.set_xticks(x, tick_labels)
        axes[0][0].set_title(f"{probe.id}: response to {probe.knob}", loc="left", fontweight="bold")
        axes[0][0].set_title(f"run {rec['run_at']}", loc="right", fontsize=8, color="#444851")

    served = list(probe.params)
    caption = (f"The response of {', '.join(served)} to the knob {probe.knob} ({n} value{'s' if n != 1 else ''}, one run each); the expectation is shaded"
               + (", the knob's current value dashed" if probe.current is not None else "") + ", a red ring marks a value outside the expectation.")
    look = ("Where each parameter leaves its expectation as the knob moves, and whether the current value sits well inside the safe range or near its edge; "
            "a flat response says the knob does not matter for that parameter.")
    return Rendered(title=f"{probe.id}: response of {', '.join(served)} to {probe.knob}", caption=caption, what_to_look_for=look, params_served=served,
                    columns=["knob_value", "param", "y", "unc", "d", "within", "status", "error", "expect_lo", "expect_hi"], rows=rows, marked=marked, draw=draw,
                    notes=notes, inputs=[ctx.rel(ctx.project.probe_ledger_dir / f"{probe.id}.yaml")], own_inputs=True,
                    figsize=(7.0, 2.4 * len(panels) + 1.0))


def draw_probe(project, products, watch, probe, record: dict) -> RenderReport:
    """Draw ``F3-<id>`` for one run record into ``viz/out/probes/<id>/`` (the five files of a figure)."""
    from ..style import Series

    ctx = ProbeContext(project=project, products=None, watch=watch, iteration=None, blind=False, data={}, iterations=[], baseline_id=None,
                       code_digest=project.code_digest(products), series=Series.load(project), checks=[], probe=probe, record=record)
    spec = FigureSpec(f"F3-{probe.id}", "F3", "f3_probe", list(probe.params), overview=True)
    return render_figures(ctx, [spec], project.probes_dir / probe.id, jobs=1)
