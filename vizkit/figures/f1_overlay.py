"""F1: the observable of this iteration against its references (plan section 6, F1; sub-plan 2-2).

* **curve and vector:** an upper panel with *now* (slot 1, solid, with markers), the reference (black points with error bars,
  if the expectation or ``residuals.against`` gives one), the expectation's band (light gray), the previous iteration (slot 5,
  dashed) and the locked baseline (slot 2, dotted). A lower panel shows the pulls against the reference if there is one,
  else the ratio to the band's centre with the band's edges drawn. Elements outside the expectation are outlined in the
  critical colour and listed in the card's ``marked``.
* **matrix:** a heatmap of now with its values written in the cells; cells that break a bound or band are outlined and listed.
* **sample:** density histograms of now (filled), the reference sample (black step) and the previous (dashed).

A blind figure draws the same data, references, bands, previous and baseline, and none of the outlines, verdict words or marks.
"""

from __future__ import annotations

import math
from typing import List, Optional

import numpy as np

from .. import style
from ..errors import FormError, VizError
from ..registry import register_view
from ..residuals import residual_and_pulls
from . import craft
from .base import Rendered
from .common import (BAND_FILL, CRITICAL, axis_label, critical_outline, element_id, finite_or_nan, legend_if_any, no_value, padded_limits,
                     positions, set_header, short, verdict_note)


def _yerr(value: Optional[dict], el):
    """The error bar of a curve value: asymmetric [lo, hi] when the value keeps unc_lo and unc_hi, else the symmetric unc."""
    if value is not None and value.get("unc_lo") is not None:
        return np.vstack([np.asarray(value["unc_lo"], dtype=float), np.asarray(value["unc_hi"], dtype=float)])
    return None if el is None else el.unc


def _compatible(form, other: Optional[dict], value: dict):
    """The elements of ``other`` if it can be overlaid on ``value`` (same binning), else None."""
    if other is None:
        return None
    try:
        form.check_compatible(other, value)
        return form.elements(other)
    except FormError:
        return None


def _reason(form, value, symbol, geom, x, i) -> str:
    """Why element i is outside, in words: ``bin 7 [7, 8): 76.12 outside [59.1, 72.23]``."""
    name = form.element_label(value, i, symbol)
    if geom["kind"] == "bound":
        lo, hi = geom.get("lo"), geom.get("hi")
        xs = abs(x) if geom.get("abs") else x
        if hi is not None and xs > hi:
            body = f"{short(float(x))}{' (|x| = ' + short(abs(float(x))) + ')' if geom.get('abs') and x < 0 else ''} > {short(hi)}"
        else:
            body = f"{short(float(x))} < {short(lo)}"
        return f"{name}: {body}"
    lo, hi = np.asarray(geom["lo"], dtype=float)[i], np.asarray(geom["hi"], dtype=float)[i]
    return f"{name}: {short(float(x))} outside [{short(float(lo))}, {short(float(hi))}]"


def _marked(ctx, d, geom, x_flat) -> List[dict]:
    """The elements outside the expectation, as the card lists them (nothing in a blind figure)."""
    if ctx.blind or not geom or geom.get("outside") is None:
        return []
    out = np.asarray(geom["outside"], dtype=bool)
    p, form = d.param, d.param.form
    idx = list(np.where(out)[0])
    symmetric = False
    if p.form_name == "matrix":
        vals = np.asarray(d.value["value"], dtype=float)
        symmetric = vals.shape[0] == vals.shape[1] and np.allclose(vals, vals.T)
        cols = vals.shape[1]
        if symmetric:  # the mirror of a cell is the same element: listed once, from the upper triangle
            idx = [k for k in idx if divmod(k, cols)[0] <= divmod(k, cols)[1]]
    marks = []
    for k in idx:
        reason = _reason(form, d.value, p.symbol, geom, x_flat[k], k)
        if symmetric and divmod(k, cols)[0] != divmod(k, cols)[1]:
            i, j = divmod(k, cols)
            reason += f" (and its mirror [{j},{i}])"
        marks.append({"element": element_id(p, d.value, k), "label": "outside", "reason": reason})
    return marks


@register_view("f1_overlay", family="F1")
def f1_overlay(ctx, spec) -> Rendered:
    d = ctx.data[spec.params[0]]
    if d.value is None:
        return no_value(ctx, spec, "the overlay", d)
    form = d.param.form_name
    if form in ("curve", "vector"):
        return _line(ctx, d)
    if form == "matrix":
        return _matrix(ctx, d)
    if form == "sample":
        return _sample(ctx, d)
    raise VizError(f"no F1 overlay for the form '{form}'")


# --------------------------------------------------------------------------------------------------------------
# curve and vector

def _line(ctx, d) -> Rendered:
    p, form = d.param, d.param.form
    series = ctx.series
    now = form.elements(d.value)
    n = now.val.size
    xc, half, xlo, xhi, kind = positions(p, d.value)
    ids = [str(i) for i in range(n)]
    geom = None if d.expect is None else d.expect.geometry
    ref = None
    if geom and geom.get("ref") is not None:
        ref = _compatible(form, geom["ref"], d.value)
    is_bound = bool(geom) and geom["kind"] == "bound"
    band_lo = band_hi = None
    if geom and not is_bound and geom.get("lo") is not None:
        band_lo, band_hi = np.asarray(geom["lo"], dtype=float), np.asarray(geom["hi"], dtype=float)
    prev = _compatible(form, d.previous_value, d.value)
    base = _compatible(form, d.baseline_value, d.value)
    notes: List[str] = []
    if d.previous_value is not None and prev is None:
        notes.append(f"the previous iteration ({d.previous_id}) has a different binning: its curve is not drawn")
    if d.baseline_value is not None and base is None:
        notes.append(f"the locked baseline ({d.baseline_id}) has a different binning: its curve is not drawn")
    outside = None if (ctx.blind or not geom or geom.get("outside") is None) else np.asarray(geom["outside"], dtype=bool)
    out_idx = np.array([], dtype=int) if outside is None else np.where(outside)[0]
    pulls = hw_sig = None
    if ref is not None:
        _, pulls, _, _, _ = residual_and_pulls(now, ref)
        if geom.get("halfwidth") is not None:
            sig = np.sqrt((now.unc if now.unc is not None else np.zeros(n)) ** 2 + (ref.unc if ref.unc is not None else np.zeros(n)) ** 2)
            with np.errstate(divide="ignore", invalid="ignore"):
                hw_sig = np.where(sig > 0, np.asarray(geom["halfwidth"], dtype=float) / np.where(sig > 0, sig, 1.0), np.nan)
    centre = ratio = None
    if ref is None and band_lo is not None:
        centre = (band_lo + band_hi) / 2.0
        with np.errstate(divide="ignore", invalid="ignore"):
            ratio = np.where(centre != 0, now.val / np.where(centre != 0, centre, 1.0), np.nan)
    has_lower = ref is not None or ratio is not None
    use_log, log_note = style.wants_log(
        np.concatenate([now.val] + [a.val for a in (ref, prev, base) if a is not None] + ([band_lo, band_hi] if band_lo is not None else [])),
        p.view)
    if log_note:
        notes.append(log_note)

    # ---- the numbers drawn --------------------------------------------------------------------------------------
    columns = ["layer", "element"] + (["x_lo", "x_hi"] if kind == "bins" else ["x"]) + ["y", "unc", "lo", "hi", "pull"] + ([] if ctx.blind else ["outside"])
    rows: List[dict] = []

    def add(layer, i, y=None, unc=None, lo=None, hi=None, pull=None, flag=None):
        row = {"layer": layer, "element": ids[i], "y": y, "unc": unc, "lo": lo, "hi": hi, "pull": pull}
        if kind == "bins":
            row["x_lo"], row["x_hi"] = float(xlo[i]), float(xhi[i])
        else:
            row["x"] = float(xc[i])
        if not ctx.blind:
            row["outside"] = flag
        rows.append(row)

    for i in range(n):
        add("now", i, float(now.val[i]), None if now.unc is None else float(now.unc[i]),
            pull=None if pulls is None else float(pulls[i]), flag=None if outside is None else bool(outside[i]))
    if ref is not None:
        for i in range(n):
            add("reference", i, float(ref.val[i]), None if ref.unc is None else float(ref.unc[i]))
    if band_lo is not None:
        for i in range(n):
            add("band", i, lo=float(band_lo[i]), hi=float(band_hi[i]))
    for name, el in (("previous", prev), ("baseline", base)):
        if el is not None:
            for i in range(n):
                add(name, i, float(el.val[i]), None if el.unc is None else float(el.unc[i]))
    marked = _marked(ctx, d, geom, now.val)

    band_label = "tolerance band" if geom and geom["kind"] == "reference" else "band"
    ylabel = axis_label(p, wrap=36)
    xlabel = (p.view or {}).get("xlabel") or ("element index" if kind == "index" else "x")
    verdict = None if ctx.blind else verdict_note(d)
    layers = ["now"] + (["the reference"] if ref is not None else []) + ([band_label] if band_lo is not None else []) \
        + (["the previous iteration"] if prev is not None else []) + (["the locked baseline"] if base is not None else [])
    caption = (f"{p.name}: " + ", ".join(layers) + (f"; limits of the bound drawn as lines" if is_bound else "")
               + ". Lower panel: " + ("the pulls against the reference" if ref is not None else "the ratio to the band's centre" if ratio is not None else "none")
               + ".")
    look = ("Where the blue points leave the gray band or the black reference" + ("; elements outside the expectation are outlined in red"
            if not ctx.blind else "") + (", and how many sigma the lower panel says" if has_lower else "") + ".")

    def draw(fig):
        fig.set_layout_engine("constrained")
        fig.get_layout_engine().set(hspace=0.07)
        gs = fig.add_gridspec(2 if has_lower else 1, 1, height_ratios=[3, 1.25] if has_lower else [1])
        ax = fig.add_subplot(gs[0])
        step = float(np.median(np.diff(xc))) if n > 1 else 1.0
        width = (xhi - xlo) if kind == "bins" else np.full(n, 0.8 * step)
        contiguous_bins = kind == "bins" and n >= 1 and np.allclose(xhi[:-1], xlo[1:])
        if band_lo is not None:
            if kind == "bins":
                ax.bar(xlo, band_hi - band_lo, width=width, bottom=band_lo, align="edge", color=BAND_FILL, alpha=0.60, linewidth=0, label=band_label, zorder=1)
            else:
                ax.bar(xc, band_hi - band_lo, width=width, bottom=band_lo, color=BAND_FILL, alpha=0.60, linewidth=0, label=band_label, zorder=1)
        if is_bound:
            lines = [(geom.get("hi"), "bound"), (geom.get("lo"), None)]
            for k, (v, lab) in enumerate(lines):
                if v is None:
                    continue
                for s in ((1, -1) if geom.get("abs") else (1,)):
                    ax.axhline(s * v, color="#666666", linestyle="--", linewidth=1.0, label=lab if (k == 0 and s == 1) else None, zorder=1)
        # only continuous point curves join centres with straight lines; binned histograms use stairs or horizontal bin bars
        joined = kind == "points"
        if base is not None:
            st = series.role("baseline")
            if contiguous_bins:
                ax.stairs(base.val, np.r_[xlo, xhi[-1]], color=st.color, linestyle=st.linestyle, linewidth=1.3, label=f"baseline ({d.baseline_id})", zorder=2)
            else:
                ax.plot(xc, base.val, color=st.color, linestyle=st.linestyle if joined else "none", marker=st.marker if joined else "D",
                        markerfacecolor="none", markersize=6, label=f"baseline ({d.baseline_id})", zorder=2)
        if prev is not None:
            st = series.role("previous")
            if contiguous_bins:
                ax.stairs(prev.val, np.r_[xlo, xhi[-1]], color=st.color, linestyle=st.linestyle, linewidth=1.3, label=f"previous ({d.previous_id})", zorder=3)
            else:
                ax.plot(xc, prev.val, color=st.color, linestyle=st.linestyle if joined else "none", marker=st.marker if joined else "s",
                        markerfacecolor="none", markersize=6, label=f"previous ({d.previous_id})", zorder=3)
        st = series.role("now")
        ax.errorbar(xc, now.val, xerr=half, yerr=_yerr(d.value, now), color=st.color, linestyle=st.linestyle if joined else "none", marker=st.marker,
                    markersize=5.2, markeredgecolor="white", markeredgewidth=0.7, elinewidth=1.2, capsize=2.0 if kind == "bins" else 0,
                    label=f"now ({ctx.iteration})", zorder=4)
        if ref is not None:
            st = series.role("reference")
            ax.errorbar(xc, ref.val, xerr=half, yerr=_yerr(geom["ref"], ref), color=st.color, linestyle="none", marker=st.marker, markersize=5.0,
                        markeredgecolor="white", markeredgewidth=0.6, elinewidth=1.2, capsize=2.0 if kind == "bins" else 0, label="reference", zorder=5)
        if len(out_idx):
            critical_outline(ax, xc[out_idx], now.val[out_idx])
        if use_log:
            ax.set_yscale("log")
        lim = padded_limits([now.val - (now.unc if now.unc is not None else 0), now.val + (now.unc if now.unc is not None else 0)]
                            + [a.val for a in (ref, prev, base) if a is not None]
                            + ([ref.val - ref.unc, ref.val + ref.unc] if ref is not None and ref.unc is not None else [])
                            + ([band_lo, band_hi] if band_lo is not None else []), log=use_log, pad=0.07, top_pad=0.22)
        if lim:
            ax.set_ylim(*lim)
        if kind == "index":
            ax.set_xticks(range(n))
        ax.set_ylabel(ylabel)
        set_header(ax, p.name, f"[{p.id}]   {ctx.iteration}", verdict, max_chars=58)
        if not ctx.blind:
            stat_lines = [f"n = {n}"]
            if pulls is not None:
                fin = pulls[np.isfinite(pulls)]
                if fin.size:
                    diff = now.val - ref.val
                    fin_d = diff[np.isfinite(diff)]
                    stat_lines.append(f"max |pull| = {float(np.max(np.abs(fin))):.2f} σ")
                    if fin_d.size:
                        stat_lines.append(f"mean bias = {float(np.mean(fin_d)):+.3g}")
            elif ratio is not None:
                fin_r = ratio[np.isfinite(ratio)]
                if fin_r.size:
                    stat_lines.append(f"median ratio = {float(np.median(fin_r)):.3g}")
            craft.stat_box(ax, stat_lines, loc="upper left", kind="info", fontsize=7.6)
        legend_if_any(ax, loc="best" if ctx.blind else "upper right", fontsize=7.8)
        if has_lower:
            ax2 = fig.add_subplot(gs[1], sharex=ax)
            ax.tick_params(labelbottom=False)
            if ref is not None:
                if hw_sig is not None:
                    if kind == "bins":
                        ax2.bar(xlo, 2 * np.nan_to_num(hw_sig), width=width, bottom=-np.nan_to_num(hw_sig), align="edge", color=BAND_FILL, alpha=0.60, linewidth=0, zorder=1)
                    else:
                        ax2.bar(xc, 2 * np.nan_to_num(hw_sig), width=width, bottom=-np.nan_to_num(hw_sig), color=BAND_FILL, alpha=0.60, linewidth=0, zorder=1)
                ax2.bar(xc, finite_or_nan(pulls), width=width, color=style.PETROFF6[0], alpha=0.82, edgecolor=style.PETROFF6[0], linewidth=0.85, zorder=3)
                ax2.axhline(0, color="#555555", linewidth=0.8, zorder=2)
                y2 = finite_or_nan(pulls)
                reach = float(np.nanmax(np.abs(np.concatenate([y2, np.nan_to_num(hw_sig) if hw_sig is not None else np.zeros(1)])))) if np.any(np.isfinite(y2)) else 0.0
                limit = max(3.2, 1.15 * reach)  # at least +-3 sigma, so that small pulls look small
                for lvl in (-3.0, 3.0):
                    if limit >= 3.0:
                        ax2.axhline(lvl, color="#999999", linestyle=":", linewidth=0.8, zorder=1)
                ax2.set_ylabel("pull (σ)")
                ax2.set_ylim(-limit, limit)
            else:
                lo_r = band_lo / np.where(centre != 0, centre, np.nan)
                hi_r = band_hi / np.where(centre != 0, centre, np.nan)
                if kind == "bins":
                    ax2.bar(xlo, np.nan_to_num(hi_r - lo_r), width=width, bottom=np.nan_to_num(lo_r), align="edge", color=BAND_FILL, linewidth=0, zorder=1)
                else:
                    ax2.bar(xc, np.nan_to_num(hi_r - lo_r), width=width, bottom=np.nan_to_num(lo_r), color=BAND_FILL, linewidth=0, zorder=1)
                ax2.errorbar(xc, ratio, color=style.PETROFF6[0], linestyle="none", marker="o", markersize=3.5, zorder=3)
                ax2.axhline(1.0, color="#555555", linewidth=0.8, zorder=2)
                ax2.set_ylabel("ratio to band centre")
                y2 = ratio
                lim2 = padded_limits([ratio, lo_r, hi_r], pad=0.12)
                if lim2:
                    ax2.set_ylim(*lim2)
            if len(out_idx):
                ax2.scatter(xc[out_idx], np.asarray(y2)[out_idx], s=90, facecolors="none", edgecolors=CRITICAL, linewidths=1.5, zorder=6)
            ax2.set_xlabel(xlabel)
        else:
            ax.set_xlabel(xlabel)

    return Rendered(title=f"{p.name} [{p.id}] against its references, {ctx.iteration}", caption=caption, what_to_look_for=look,
                    params_served=[p.id], columns=columns, rows=rows, marked=marked, draw=draw, notes=notes,
                    figsize=(7.0, 5.4) if has_lower else (7.0, 4.2))


# --------------------------------------------------------------------------------------------------------------
# matrix

def _matrix(ctx, d) -> Rendered:
    p = d.param
    vals = np.asarray(d.value["value"], dtype=float)
    unc = d.value.get("unc")
    r, c = vals.shape
    geom = None if d.expect is None else d.expect.geometry
    outside = None if (ctx.blind or not geom or geom.get("outside") is None) else np.asarray(geom["outside"], dtype=bool).reshape(r, c)
    columns = ["row", "col", "y", "unc"] + ([] if ctx.blind else ["outside"])
    rows = []
    for i in range(r):
        for j in range(c):
            row = {"row": i, "col": j, "y": float(vals[i, j]), "unc": None if unc is None else float(np.asarray(unc)[i, j])}
            if not ctx.blind:
                row["outside"] = None if outside is None else bool(outside[i, j])
            rows.append(row)
    marked = _marked(ctx, d, geom, vals.ravel())
    diverging = float(vals.min()) < 0.0 < float(vals.max())
    verdict = None if ctx.blind else verdict_note(d)

    def draw(fig):
        from matplotlib.colors import Normalize, TwoSlopeNorm
        from matplotlib.patches import Rectangle

        fig.set_layout_engine("constrained")
        ax = fig.add_subplot(1, 1, 1)
        if diverging:
            m = float(np.abs(vals).max())
            norm, cmap = TwoSlopeNorm(vcenter=0.0, vmin=-m, vmax=m), style.DIVERGING
        else:
            norm, cmap = Normalize(vmin=float(vals.min()), vmax=float(vals.max()) if vals.max() > vals.min() else float(vals.min()) + 1.0), style.SEQUENTIAL
        im = ax.imshow(vals, cmap=cmap, norm=norm, aspect="equal")
        ax.grid(False)
        rgba = im.cmap(norm(vals))
        for i in range(r):
            for j in range(c):
                lum = 0.299 * rgba[i, j, 0] + 0.587 * rgba[i, j, 1] + 0.114 * rgba[i, j, 2]
                ax.text(j, i, format(vals[i, j], ".2g"), ha="center", va="center", fontsize=8.2, fontweight="bold",
                        color="white" if lum < 0.5 else "black")
                if outside is not None and outside[i, j]:
                    ax.add_patch(Rectangle((j - 0.5, i - 0.5), 1, 1, fill=False, edgecolor=CRITICAL, linewidth=2.6, zorder=5))
        ax.set_xticks(range(c))
        ax.set_yticks(range(r))
        ax.set_xlabel("column")
        ax.set_ylabel("row")
        set_header(ax, p.name, f"[{p.id}]   {ctx.iteration}", verdict, max_chars=48)
        fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04, label=axis_label(p, wrap=32))

    look = "Cells with unexpected sizes or signs" + ("; cells that break the bound or band are outlined in red" if not ctx.blind else "") + "."
    return Rendered(title=f"{p.name} [{p.id}], {ctx.iteration}", caption=f"{p.name}: the {r}×{c} matrix now ({ctx.iteration}), values written in the cells.",
                    what_to_look_for=look, params_served=[p.id], columns=columns, rows=rows, marked=marked, draw=draw, figsize=(5.8, 4.8))


# --------------------------------------------------------------------------------------------------------------
# sample

N_DENSITY_BINS = 30


def _sample(ctx, d) -> Rendered:
    p = d.param
    series = ctx.series
    now = np.asarray(d.value["values"], dtype=float)
    geom = None if d.expect is None else d.expect.geometry
    ref = None
    if geom and geom.get("ref") is not None and "values" in geom["ref"]:
        ref = np.asarray(geom["ref"]["values"], dtype=float)
    prev = None if d.previous_value is None or "values" not in d.previous_value else np.asarray(d.previous_value["values"], dtype=float)
    base = None if d.baseline_value is None or "values" not in d.baseline_value else np.asarray(d.baseline_value["values"], dtype=float)
    pool = np.concatenate([a for a in (now, ref, prev, base) if a is not None])
    edges = np.histogram_bin_edges(pool, bins=N_DENSITY_BINS)
    dens = {name: np.histogram(a, bins=edges, density=True)[0] for name, a in (("now", now), ("reference", ref), ("previous", prev), ("baseline", base)) if a is not None}
    columns = ["layer", "x_lo", "x_hi", "y"]
    rows = [{"layer": name, "x_lo": float(edges[i]), "x_hi": float(edges[i + 1]), "y": float(h[i])} for name, h in dens.items() for i in range(len(h))]
    verdict = None if ctx.blind else verdict_note(d)

    def draw(fig):
        fig.set_layout_engine("constrained")
        ax = fig.add_subplot(1, 1, 1)
        centres = (edges[:-1] + edges[1:]) / 2.0
        st = series.role("now")
        ax.stairs(dens["now"], edges, fill=True, color=st.color, alpha=0.35, linewidth=0, label=f"now ({ctx.iteration}), n = {now.size}")
        ax.stairs(dens["now"], edges, color=st.color, linewidth=1.2)
        if "baseline" in dens:
            sb = series.role("baseline")
            ax.stairs(dens["baseline"], edges, color=sb.color, linestyle=sb.linestyle, linewidth=1.2, label=f"baseline ({d.baseline_id})")
        if "previous" in dens:
            sp = series.role("previous")
            ax.stairs(dens["previous"], edges, color=sp.color, linestyle=sp.linestyle, linewidth=1.2, label=f"previous ({d.previous_id})")
        if "reference" in dens:
            sr = series.role("reference")
            ax.stairs(dens["reference"], edges, color=sr.color, linewidth=1.4, label=f"reference sample, n = {ref.size}")
        ax.set_xlabel(axis_label(p, wrap=44))
        ax.set_ylabel("density")
        max_d = max((float(np.max(h)) for h in dens.values() if h.size), default=1.0)
        ax.set_ylim(0, max_d * 1.26)
        if not ctx.blind:
            slines = [f"now: μ={float(np.mean(now)):.3g}, σ={float(np.std(now)):.3g}"]
            if ref is not None and ref.size:
                slines.append(f"ref: μ={float(np.mean(ref)):.3g}, σ={float(np.std(ref)):.3g}")
            craft.stat_box(ax, slines, loc="upper left", kind="info", fontsize=7.6)
        set_header(ax, p.name, f"[{p.id}]   {ctx.iteration}", verdict, max_chars=58)
        legend_if_any(ax, loc="best" if ctx.blind else "upper right", fontsize=7.8)

    return Rendered(title=f"{p.name} [{p.id}] against its reference sample, {ctx.iteration}",
                    caption=f"{p.name}: density histograms in {N_DENSITY_BINS} bins of now" + (", the reference sample" if ref is not None else "")
                    + (", the previous iteration" if prev is not None else "") + ".",
                    what_to_look_for="Differences in shape between the filled histogram and the black reference or the dashed previous.",
                    params_served=[p.id], columns=columns, rows=rows, marked=[], draw=draw, figsize=(7.0, 4.2),
                    notes=["a sample has no per-element expectation: nothing is marked"] if not ctx.blind else [])
