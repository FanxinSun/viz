"""F1R: residuals, what still disagrees, and whether it is structure or noise (plan section 6, F1R; sub-plan 2-2).

* ``F1R-<param>``: the pulls of a curve per element as bars (purple where positive, orange where negative: PuOr, never red, C7),
  the declared regions shaded, and an annotation with chi2/ndf, the runs test (n+, n-, R, p) and the label (pattern or noise).
  The card carries the statistics and the label in its ``residuals`` field (C10), the same for the map and the trend.
* ``F1R-map``: rows are the curves that have residuals, columns the regions (and "all"); a cell is the mean pull (PuOr centred
  at 0, the middle neutral) with the region's share of the chi-square written in it.
* ``F1R-trend``: chi2/ndf of every curve across the iterations, one line per curve (small multiples beyond six curves).

A blind figure draws the pulls and the regions and none of the annotation (the label is a computed judgement).
"""

from __future__ import annotations

import math
from typing import List

import numpy as np

from .. import residuals as res_mod
from .. import style
from ..registry import register_view
from ..residuals import region_mask
from . import craft
from .base import Rendered
from .common import axis_label, finite_or_nan, legend_if_any, positions

REGION_SHADES = style.PASTEL_BANDS


def _nothing(d, what: str) -> Rendered:
    why = d.residual_error or d.error or "this iteration has no residuals for the curve"
    return Rendered(title=f"{d.param.name} [{d.param.id}]: no residuals", caption=f"{what} of {d.param.id} cannot be drawn: {why}",
                    what_to_look_for="the reason in the note", params_served=[d.param.id], columns=["note"], rows=[{"note": why}], notes=[why])


@register_view("f1r_residuals", family="F1R")
def f1r_residuals(ctx, spec) -> Rendered:
    d = ctx.data[spec.params[0]]
    p, res = d.param, d.residual
    if d.value is None or res is None:
        return _nothing(d, "the residuals")
    xc, half, xlo, xhi, kind = positions(p, d.value)
    n = xc.size
    regions = res.regions
    in_region = [[name for name, b in regions.items() if region_mask(res.positions, b)[i]] for i in range(n)]
    columns = ["element"] + (["x_lo", "x_hi"] if kind == "bins" else ["x"]) + ["residual", "pull", "region"]
    rows = []
    for i in range(n):
        row = {"element": str(i), "residual": float(res.r[i]), "pull": float(res.pulls[i]), "region": ",".join(in_region[i])}
        if kind == "bins":
            row["x_lo"], row["x_hi"] = float(xlo[i]), float(xhi[i])
        else:
            row["x"] = float(xc[i])
        rows.append(row)
    pulls = finite_or_nan(res.pulls)
    runs = res.runs
    lines = [f"χ²/ndf = {res.chi2:.4g}/{res.ndf}" if res.ndf and math.isfinite(res.chi2) else "χ²/ndf = n/a",
             "runs: n₊ = %d, n₋ = %d, R = %d, p = %s" % (runs["n_plus"], runs["n_minus"], runs["runs"], "n/a" if runs["p"] is None else format(runs["p"], ".2g")),
             res.label]
    notes = [] if res.decorrelated else ["the covariance is singular: the pulls drawn are the plain diagonal ones"]

    def draw(fig):
        fig.set_layout_engine("constrained")
        ax = fig.add_subplot(1, 1, 1)
        step = float(np.median(np.diff(xc))) if n > 1 else 1.0
        width = (xhi - xlo) if kind == "bins" else np.full(n, 0.8 * step)
        top = max(3.6, 1.28 * float(np.nanmax(np.abs(pulls))) if np.any(np.isfinite(pulls)) else 3.6)
        for k, (name, (lo, hi)) in enumerate(regions.items()):
            ax.axvspan(lo, hi, color=REGION_SHADES[k % len(REGION_SHADES)], alpha=0.58, zorder=0, linewidth=0)
            ax.text((lo + hi) / 2.0, top * 0.96, name, ha="center", va="top", fontsize=8.5, fontweight="bold", color="#2b303a")
        colors = [style.SIGN_POSITIVE if (v >= 0 or not np.isfinite(v)) else style.SIGN_NEGATIVE for v in pulls]
        ax.bar(xc, pulls, width=width, color=colors, linewidth=0, zorder=3)
        ax.axhline(0, color="#555555", linewidth=0.8, zorder=2)
        for level in (-3, 3):
            ax.axhline(level, color="#999999", linestyle=":", linewidth=0.8, zorder=1)
        ax.set_ylim(-top, top)
        ax.set_ylabel("pull (σ)")
        ax.set_xlabel("element index" if kind == "index" else "x")
        ax.set_title(f"{p.name}   [{p.id}]   residuals, {ctx.iteration}", loc="left", fontweight="bold")
        if not ctx.blind:
            craft.stat_box(ax, lines, loc="lower left", kind="warning" if res.label == "pattern" else "info", fontsize=8.0)

    caption = (f"{p.name}: the pull of every element against the reference (purple where the curve is above it, orange below)"
               + (", regions shaded" if regions else "") + ("; χ²/ndf, the runs test and its label are written in the box" if not ctx.blind else "") + ".")
    look = "A run of bars of one colour is a coherent pattern, a shape problem of the model; scattered bars are statistical noise."
    return Rendered(title=f"{p.name} [{p.id}]: residuals against the reference, {ctx.iteration}", caption=caption, what_to_look_for=look,
                    params_served=[p.id], columns=columns, rows=rows, draw=draw, notes=notes, figsize=(7.0, 4.2),
                    residuals=None if ctx.blind else {p.id: res_mod.card_record(p, d.value, res)})


@register_view("f1r_map", family="F1R")
def f1r_map(ctx, spec) -> Rendered:
    curves = [pid for pid in spec.params if pid in ctx.data and ctx.data[pid].residual is not None]
    names: List[str] = []
    for pid in curves:
        for r in ctx.data[pid].residual.regions:
            if r not in names:
                names.append(r)
    cols = ["all"] + names
    mean = np.full((len(curves), len(cols)), np.nan)
    share = np.full((len(curves), len(cols)), np.nan)
    rows = []
    for i, pid in enumerate(curves):
        res = ctx.data[pid].residual
        finite = np.isfinite(res.pulls)
        mean[i, 0] = float(np.mean(res.pulls[finite])) if finite.any() else np.nan
        share[i, 0] = 1.0 if math.isfinite(res.chi2) and res.chi2 > 0 else np.nan
        rows.append({"curve": pid, "region": "all", "mean_pull": None if np.isnan(mean[i, 0]) else float(mean[i, 0]),
                     "chi2_share": None if np.isnan(share[i, 0]) else float(share[i, 0])})
        for j, name in enumerate(names, start=1):
            m, s = res.mean_pulls.get(name), res.shares.get(name)
            mean[i, j] = np.nan if m is None else m
            share[i, j] = np.nan if s is None else s
            if name in res.regions:
                rows.append({"curve": pid, "region": name, "mean_pull": m, "chi2_share": s})
    if not curves:
        return Rendered(title="residual map: no curve has residuals", caption="no curve has residuals in this iteration", what_to_look_for="",
                        params_served=[], columns=["curve", "region", "mean_pull", "chi2_share"], rows=[], notes=["no curve has residuals in this iteration"])

    def draw(fig):
        from matplotlib.colors import TwoSlopeNorm

        fig.set_layout_engine("constrained")
        ax = fig.add_subplot(1, 1, 1)
        m = max(1.0, float(np.nanmax(np.abs(mean))) if np.any(np.isfinite(mean)) else 1.0)
        norm = TwoSlopeNorm(vcenter=0.0, vmin=-m, vmax=m)
        im = ax.imshow(np.ma.masked_invalid(mean), cmap=style.RESIDUAL_MAP, norm=norm, aspect="auto")
        ax.grid(False)
        rgba = im.cmap(norm(np.nan_to_num(mean)))
        for i in range(len(curves)):
            for j in range(len(cols)):
                if np.isnan(mean[i, j]):
                    continue
                lum = 0.299 * rgba[i, j, 0] + 0.587 * rgba[i, j, 1] + 0.114 * rgba[i, j, 2]
                txt = f"{mean[i, j]:+.2f}" + ("" if np.isnan(share[i, j]) else f"\nχ² share {share[i, j]:.2f}")
                ax.text(j, i, txt, ha="center", va="center", fontsize=8, color="white" if lum < 0.5 else "black")
        ax.set_xticks(range(len(cols)), cols)
        ax.set_yticks(range(len(curves)), curves)
        ax.set_title(f"residual map, {ctx.iteration}", loc="left")
        fig.colorbar(im, ax=ax, fraction=0.04, pad=0.03, label="mean pull (σ)")

    return Rendered(title=f"residual map, {ctx.iteration}",
                    caption="Rows are the curves that have residuals, columns the declared regions (and all bins). A cell is the mean pull; below it is the region's share of the curve's χ².",
                    what_to_look_for="A cell far from white is a region where the model is systematically above (purple) or below (orange) the reference; a large share says where the χ² comes from.",
                    params_served=curves, columns=["curve", "region", "mean_pull", "chi2_share"], rows=rows, draw=draw,
                    residuals=None if ctx.blind else {pid: res_mod.card_record(ctx.data[pid].param, ctx.data[pid].value, ctx.data[pid].residual) for pid in curves},
                    figsize=(max(5.5, 1.6 * len(cols) + 2.5), max(2.6, 0.9 * len(curves) + 1.6)))


@register_view("f1r_trend", family="F1R")
def f1r_trend(ctx, spec) -> Rendered:
    curves = [pid for pid in spec.params if pid in ctx.data]
    its = ctx.iterations
    series_by = {}
    rows = []
    for pid in curves:
        d = ctx.data[pid]
        vals = [h.chi2ndf for h in d.history] + [d.now.chi2ndf]
        series_by[pid] = vals
        for it, v in zip(its, vals):
            rows.append({"curve": pid, "iteration": it, "chi2ndf": v})
    multiples = len(curves) > style.MAX_SERIES

    def draw(fig):
        def plot(ax, pid, st):
            ys = [np.nan if v is None else (v if math.isfinite(v) else np.nan) for v in series_by[pid]]
            ax.plot(range(len(its)), ys, color=st.color, linestyle=st.linestyle, marker=st.marker, label=pid)
            ax.axhline(1.0, color="#999999", linestyle=":", linewidth=0.8, zorder=1)
            ax.set_xticks(range(len(its)), its, rotation=45 if len(its) > 6 else 0)
            ax.set_ylabel("χ²/ndf")

        if not multiples:
            fig.set_layout_engine("constrained")
            ax = fig.add_subplot(1, 1, 1)
            for k, pid in enumerate(curves):
                plot(ax, pid, ctx.series.entity(pid, k))
            legend_if_any(ax, loc="best")
            ax.set_title(f"residual trend, {ctx.iteration}", loc="left", fontweight="bold")
        else:
            fig.set_layout_engine("constrained")
            ncols = 3
            nrows = math.ceil(len(curves) / ncols)
            axes = fig.subplots(nrows, ncols, squeeze=False)
            for k, pid in enumerate(curves):
                ax = axes[k // ncols][k % ncols]
                plot(ax, pid, ctx.series.entity(pid, k % style.MAX_SERIES))
                ax.set_title(pid, fontsize=8, loc="left")
            for k in range(len(curves), nrows * ncols):
                axes[k // ncols][k % ncols].set_visible(False)

    return Rendered(title=f"residual trend, {ctx.iteration}",
                    caption="χ²/ndf of every curve that has residuals, iteration by iteration; the dotted line is 1.",
                    what_to_look_for="Did the last change reduce the residuals? A line that falls toward 1 is a model that is converging on the reference.",
                    params_served=curves, columns=["curve", "iteration", "chi2ndf"], rows=rows, draw=draw,
                    residuals=None if ctx.blind else {pid: res_mod.card_record(ctx.data[pid].param, ctx.data[pid].value, ctx.data[pid].residual)
                                                      for pid in curves if ctx.data[pid].residual is not None},
                    figsize=(7.0, 4.2) if not multiples else (9.0, 2.6 * math.ceil(len(curves) / 3) + 0.6))
