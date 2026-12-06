"""F0: data at every stage (plan section 6, F0 and D21; sub-plan 2-4).

* ``F0-<product>``, one per data product, by format: csv and tsv give histograms of up to six numeric columns (the rest are
  listed in the card), npz a histogram of each 1-d array (up to six) and a heatmap for each 2-d array, json a table of up to
  30 scalar leaves and histograms of numeric lists, and any other format has no image (its card gives the size and sha256 and
  the image holds one line saying so). The title gives the product's stage, its role and the check of its ``expected``
  properties in words ("rows 10 as expected", "columns differ from the declared: ...").
* ``F0-flow``, when ``stages`` are declared in ``viz/project.yaml``: a bar per stage with the event count of the product that
  declares ``count``, the number a cut stage ``removed`` annotated between the bars, and a stage marked "lost: N (not removed
  by any cut)" when a ``stage_consistency`` parameter of those stages is outside its expectation.

A blind figure draws the same data; its title states facts only (rows, columns), and no stage is marked.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional

import numpy as np

from .. import io, style
from ..errors import ProductError, ReaderError
from ..readers.basic import dig
from ..registry import register_view
from ..text import wrap_ids
from . import craft
from .base import Rendered
from .common import CRITICAL, short

MAX_ROWS = 200_000  # rows read for the histograms of a table
MAX_PANELS = 6
MAX_LEAVES = 30
JSON_DEPTH = 6
JSON_ITEMS = 5  # the items of a list of objects that are followed
MAX_LIST = 100_000
HIST_BINS = 30
MAX_CELLS = 2500  # a larger heatmap is averaged down to about this many cells
COLUMNS = ["series", "kind", "x_lo", "x_hi", "count", "row", "col", "value"]


# --------------------------------------------------------------------------------------------------------------
# the check of a product's declared properties, in words

def _rows_cols(ps, pid):
    return ps.prop(pid, "rows"), ps.prop(pid, "columns")


def check_words(ps, product) -> tuple:
    """(as expected: bool, words). ``rows 10 as expected``, ``columns differ from the declared: expected [a, b], found [a, c]``."""
    want = product.expected
    pid = product.id
    if not want:
        return True, "no expectations declared"
    try:
        exists = ps.exists(pid)
    except ProductError as exc:
        return False, str(exc)
    want_exists = want.get("exists", True)
    if exists != want_exists:
        return False, "expected to exist but is missing" if want_exists else "expected to be absent but is present"
    parts: List[str] = []
    ok = True
    if exists:
        if want.get("rows") is not None:
            try:
                got = ps.prop(pid, "rows")
                if got == want["rows"]:
                    parts.append(f"rows {got} as expected")
                else:
                    ok = False
                    parts.append(f"rows differ from the declared: expected {want['rows']}, found {got}")
            except ProductError as exc:
                ok = False
                parts.append(str(exc))
        if want.get("columns") is not None:
            try:
                got = ps.prop(pid, "columns")
                if got == want["columns"]:
                    parts.append("columns as expected")
                else:
                    ok = False
                    missing = [c for c in want["columns"] if c not in got]
                    extra = [c for c in got if c not in want["columns"]]
                    detail = ("; missing: " + ", ".join(missing) if missing else "") + ("; unexpected: " + ", ".join(extra) if extra else "")
                    parts.append(f"columns differ from the declared: expected [{', '.join(want['columns'])}], found [{', '.join(got)}]{detail}")
            except ProductError as exc:
                ok = False
                parts.append(str(exc))
    if not parts:
        parts.append("present as expected" if exists else "absent as expected")
    return ok, "; ".join(parts)


def facts_words(ps, product) -> str:
    """What is there, without judging it: rows and columns, arrays, or the size."""
    pid = product.id
    try:
        if not ps.exists(pid):
            return "missing"
        if product.format in ("csv", "tsv"):
            return f"{ps.prop(pid, 'rows')} rows, {len(ps.prop(pid, 'columns'))} columns"
        if product.format == "npz":
            return f"arrays {', '.join(ps.prop(pid, 'keys'))}"
        return f"{ps.prop(pid, 'size')} bytes"
    except ProductError as exc:
        return str(exc)


# --------------------------------------------------------------------------------------------------------------
# numbers

def _to_float(col) -> Optional[np.ndarray]:
    """A column as floats (an empty cell is NaN), or None when a cell is not a number."""
    out = np.empty(len(col))
    for i, v in enumerate(col):
        v = v.strip()
        if v == "":
            out[i] = math.nan
            continue
        try:
            out[i] = float(v)
        except ValueError:
            return None
    return out


def histogram(values: np.ndarray) -> Optional[tuple]:
    """(edges, counts) of the finite values; integer-valued data with few distinct values get one bin per integer."""
    v = values[np.isfinite(values)]
    if v.size == 0:
        return None
    lo, hi = float(v.min()), float(v.max())
    if hi == lo:
        edges = np.array([lo - 0.5, lo + 0.5])
    elif np.all(v == np.round(v)) and hi - lo <= 60 and np.unique(v).size <= 40:
        edges = np.arange(lo - 0.5, hi + 1.5, 1.0)
    else:
        edges = np.linspace(lo, hi, HIST_BINS + 1)
    return edges, np.histogram(v, bins=edges)[0]


def _hist_summary(values: np.ndarray) -> dict:
    v = values[np.isfinite(values)]
    return {
        "n": int(v.size),
        "mean": float(np.mean(v)) if v.size else math.nan,
        "std": float(np.std(v)) if v.size else math.nan,
        "missing": int(values.size - v.size),
    }


def _stat_line(name: str, arr: Optional[np.ndarray], n: int, raw=None) -> str:
    if arr is None:
        distinct = len(set(raw)) if raw is not None else "?"
        return f"{name}  text  n={n}  distinct={distinct}"
    finite = arr[np.isfinite(arr)]
    if finite.size == 0:
        return f"{name}  numeric  n={n}  missing={n}"
    return (f"{name}  numeric  n={n}  missing={n - finite.size}  distinct={np.unique(finite).size}  min={short(float(finite.min()))}  "
            f"max={short(float(finite.max()))}  mean={short(float(finite.mean()))}")


def _downsample(a: np.ndarray) -> tuple:
    """(a, (fr, fc)): a 2-d array averaged down by integer block factors to about MAX_CELLS cells."""
    if a.size <= MAX_CELLS:
        return a, (1, 1)
    f = math.ceil(math.sqrt(a.size / MAX_CELLS))
    r, c = (a.shape[0] // f) * f, (a.shape[1] // f) * f
    return a[:r, :c].reshape(r // f, f, c // f, f).mean(axis=(1, 3)), (f, f)


# --------------------------------------------------------------------------------------------------------------
# drawing the panels of a product

PANEL_HEIGHT = 2.4  # inches of one row of histograms


def table_height(rows: int) -> float:
    """Inches of the table of scalar leaves."""
    return 0.35 + 0.26 * rows


def _draw(fig, panels: List[dict], leaves: List[tuple], style_: str) -> None:
    """The scalar leaves as a table on top and the panels (histograms, heatmaps) in a grid below."""
    k = len(panels)
    ncols = max(1, min(3, k))
    nrows = math.ceil(k / ncols) if k else 0
    table_rows = len(leaves)
    ratios = ([table_height(table_rows)] if table_rows else []) + [PANEL_HEIGHT] * nrows
    fig.set_layout_engine("constrained")
    gs = fig.add_gridspec(len(ratios), ncols, height_ratios=ratios)
    row0 = 0
    if table_rows:
        ax = fig.add_subplot(gs[0, :])
        ax.axis("off")
        for i, (key, value) in enumerate(leaves):
            y = 1.0 - (i + 0.5) / table_rows
            ax.text(0.0, y, key, ha="left", va="center", fontsize=8, color="#333333", transform=ax.transAxes)
            ax.text(0.30, y, value, ha="left", va="center", fontsize=8, transform=ax.transAxes)
        row0 = 1
    for j, panel in enumerate(panels):
        ax = fig.add_subplot(gs[row0 + j // ncols, j % ncols])
        if panel["kind"] == "histogram":
            ax.stairs(panel["counts"], panel["edges"], fill=True, color=style.PETROFF6[0], alpha=0.55, linewidth=0)
            ax.stairs(panel["counts"], panel["edges"], color=style.PETROFF6[0], linewidth=1.1)
            ax.set_ylabel("entries", fontsize=8)
            max_c = float(np.max(panel["counts"])) if len(panel["counts"]) else 1.0
            ax.set_ylim(0, max(1.0, max_c) * 1.28)
            summ = panel.get("summary")
            if summ and summ.get("n", 0) > 0:
                lines = [f"n={summ['n']}", f"μ={short(summ['mean'], 3)}, σ={short(summ['std'], 3)}"]
                craft.stat_box(ax, lines, loc="upper right", kind="info", fontsize=6.8, pad=0.25)
        else:
            norm = None
            if float(np.nanmin(panel["data"])) < 0 < float(np.nanmax(panel["data"])):
                from matplotlib.colors import TwoSlopeNorm

                m = float(np.nanmax(np.abs(panel["data"])))
                norm = TwoSlopeNorm(vcenter=0.0, vmin=-m, vmax=m)
            im = ax.imshow(panel["data"], cmap=style.DIVERGING if norm is not None else style.SEQUENTIAL, norm=norm, aspect="auto")
            ax.grid(False)
            fig.colorbar(im, ax=ax, fraction=0.05, pad=0.03)
        ax.set_title(panel["name"], fontsize=9.5, fontweight="bold", loc="left")
        ax.tick_params(labelsize=7.5)


# --------------------------------------------------------------------------------------------------------------
# the views

def _text_only(ctx, product, title: str, notes: List[str], extra: str = "", rows=None) -> Rendered:
    return Rendered(title=title, caption=f"data product {product.id} (stage {product.stage}, {product.role}): no image",
                    what_to_look_for="the facts in the note", params_served=_served(ctx, product), columns=COLUMNS, rows=rows or [],
                    text=extra, notes=notes, inputs=_files(ctx, product), own_inputs=True)


def _served(ctx, product) -> List[str]:
    return [d.pid for d in ctx.data.values() if product.id in d.param.uses_products]


def _files(ctx, product) -> List[str]:
    try:
        return [ctx.rel(f) for f in ctx.products.files(product.id)]
    except ProductError:
        return []


def _flatten(doc, prefix: str, depth: int, leaves: List[tuple], lists: List[tuple]) -> None:
    if isinstance(doc, dict):
        for key, value in doc.items():
            _flatten(value, f"{prefix}.{key}" if prefix else str(key), depth + 1, leaves, lists)
    elif isinstance(doc, list):
        flat = _numbers(doc)
        if flat is not None and len(flat) >= 2:
            lists.append((prefix or "value", np.array(flat[:MAX_LIST], dtype=float)))
        elif depth < JSON_DEPTH:
            for i, item in enumerate(doc[:JSON_ITEMS]):
                _flatten(item, f"{prefix}.{i}" if prefix else str(i), depth + 1, leaves, lists)
    elif isinstance(doc, bool) or doc is None or isinstance(doc, (int, float, str)):
        leaves.append((prefix or "value", doc))


def _numbers(doc) -> Optional[list]:
    """A list of numbers, or of lists of numbers (flattened); None when something else is in it."""
    out: list = []
    for item in doc:
        if isinstance(item, bool) or not isinstance(item, (int, float, list)):
            return None
        if isinstance(item, list):
            inner = _numbers(item)
            if inner is None:
                return None
            out.extend(inner)
        else:
            out.append(item)
        if len(out) > MAX_LIST:
            return out
    return out


def _leaf_text(v) -> str:
    if isinstance(v, str):
        return v if len(v) <= 60 else v[:57] + "..."
    if isinstance(v, float):
        return short(v, 6)
    return str(v)


def _sealed_figure(ctx, product, until: str) -> Rendered:
    """C37: the figure of a sealed product says so and nothing else: the file is not opened, counted or drawn."""
    ps = ctx.products
    present = ps.readability(product.id)[0]
    state = "present, not opened" if present else "not produced yet"
    title = f"{product.id}: stage {product.stage}, {product.role}; sealed until step {until} ({state})"
    return Rendered(title=title, caption=f"data product {product.id} (stage {product.stage}, {product.role}): sealed until step {until} closes; viz does not open it, so nothing of it is drawn.",
                    what_to_look_for="that it stays sealed until its step closes", params_served=_served(ctx, product), columns=["product", "sealed_until", "state"],
                    rows=[{"product": product.id, "sealed_until": until, "state": state}], marked=[{"element": product.id, "label": "sealed", "reason": f"sealed until step {until}"}],
                    text=f"sealed until step {until}: {state}", notes=[f"sealed until step {until}: viz does not read, hash, count or draw it"], inputs=[], own_inputs=True)


@register_view("f0_stage", family="F0")
def f0_stage(ctx, spec) -> Rendered:
    ps = ctx.products
    product = ps.get(spec.options["product"])
    pid = product.id
    if ps.is_sealed(pid):
        return _sealed_figure(ctx, product, ps.sealed_until(pid))
    ok, words = check_words(ps, product)
    head = f"{pid}: stage {product.stage}, {product.role}; "
    title = head + (facts_words(ps, product) if ctx.blind else words)
    try:
        exists = ps.exists(pid)
    except ProductError as exc:
        return _text_only(ctx, product, head + "cannot be read", [str(exc)])
    if not exists:
        return _text_only(ctx, product, title, [f"the product is missing: nothing at {product.path} under the products root"])
    fmt = product.format
    panels: List[dict] = []
    leaves: List[tuple] = []
    notes: List[str] = []
    stats: List[str] = []
    rows: List[dict] = []
    try:
        if fmt in ("csv", "tsv"):
            header, data, total = ps.table_data(pid, MAX_ROWS)
            if total > len(data):
                notes.append(f"the histograms use the first {len(data)} of {total} rows")
            cols = list(zip(*data)) if data else [() for _ in header]
            skipped = []
            for name, col in zip(header, cols):
                arr = _to_float(col) if len(col) else np.array([])
                stats.append(_stat_line(name, arr, len(col), col))
                h = histogram(arr) if arr is not None and arr.size else None
                if h is not None and len(panels) < MAX_PANELS:
                    panels.append({"kind": "histogram", "name": name, "edges": h[0], "counts": h[1], "summary": _hist_summary(arr)})
                else:
                    skipped.append(name)
            if skipped:
                notes.append(f"not drawn: {', '.join(skipped)} (text, empty, or beyond the first {MAX_PANELS} numeric columns)")
            dup = len(data) - len({tuple(r) for r in data})
            stats.append(f"duplicate rows: {dup}")
        elif fmt == "npz":
            import io as _io

            with np.load(_io.BytesIO(io.read_bytes_input(ps.files(pid)[0])), allow_pickle=False) as npz:
                arrays = {name: np.array(npz[name]) for name in sorted(npz.files)}
            skipped = []
            for name, arr in arrays.items():
                stats.append(f"{name}  shape {arr.shape}  dtype {arr.dtype}")
                if arr.dtype.kind not in "biuf" or len(panels) >= MAX_PANELS:
                    skipped.append(name)
                elif arr.ndim == 1:
                    h = histogram(arr.astype(float))
                    if h is None:
                        skipped.append(name)
                    else:
                        panels.append({"kind": "histogram", "name": name, "edges": h[0], "counts": h[1], "summary": _hist_summary(arr.astype(float))})
                elif arr.ndim == 2:
                    small, f = _downsample(arr.astype(float))
                    if f != (1, 1):
                        notes.append(f"{name}: heatmap averaged in blocks of {f[0]}×{f[1]}")
                    panels.append({"kind": "heatmap", "name": name, "data": small})
                else:
                    skipped.append(name)
            if skipped:
                notes.append(f"not drawn: {', '.join(skipped)} (not numeric 1-d or 2-d, or beyond the first {MAX_PANELS})")
        elif fmt == "json":
            doc = ps.prop(pid, "data")
            all_leaves: List[tuple] = []
            lists: List[tuple] = []
            _flatten(doc, "", 0, all_leaves, lists)
            leaves = [(k, _leaf_text(v)) for k, v in all_leaves[:MAX_LEAVES]]
            if len(all_leaves) > MAX_LEAVES:
                notes.append(f"the table shows the first {MAX_LEAVES} of {len(all_leaves)} scalar leaves")
            for name, arr in lists[:MAX_PANELS]:
                h = histogram(arr)
                if h is not None:
                    panels.append({"kind": "histogram", "name": name, "edges": h[0], "counts": h[1], "summary": _hist_summary(arr)})
            if len(lists) > MAX_PANELS:
                notes.append(f"not drawn: {', '.join(n for n, _ in lists[MAX_PANELS:])} (beyond the first {MAX_PANELS} numeric lists)")
            stats += [f"{k} = {v}" for k, v in leaves] + [
                f"{n}: list of {a.size} numbers" + (f" = [{', '.join(short(float(x), 6) for x in a)}]" if a.size <= 12 else "") for n, a in lists]
            rows += [{"series": k, "kind": "leaf", "value": v} for k, v in leaves]
        else:  # text, any: no image view
            size, digest = ps.prop(pid, "size"), ps.prop(pid, "sha256")
            return _text_only(ctx, product, title, [f"no image view for format '{fmt}': the card's txt gives the size and sha256"],
                              extra=f"size: {size} bytes\nsha256: {digest}\nfiles: {', '.join(ps.prop(pid, 'files'))}")
    except ProductError as exc:
        return _text_only(ctx, product, head + "cannot be read", [str(exc)])
    except Exception as exc:  # noqa: BLE001 - a malformed product is reported on its own figure, not as a failed build
        return _text_only(ctx, product, head + "cannot be read", [f"{type(exc).__name__}: {exc}"])
    for panel in panels:
        if panel["kind"] == "histogram":
            rows += [{"series": panel["name"], "kind": "histogram", "x_lo": float(panel["edges"][i]), "x_hi": float(panel["edges"][i + 1]),
                      "count": int(panel["counts"][i])} for i in range(len(panel["counts"]))]
        else:
            data = panel["data"]
            rows += [{"series": panel["name"], "kind": "heatmap", "row": i, "col": j, "value": float(data[i, j])}
                     for i in range(data.shape[0]) for j in range(data.shape[1])]
    if not panels and not leaves:
        return _text_only(ctx, product, title, notes + ["nothing in the product can be drawn: no numeric column, array or list, and no scalar"],
                          extra="\n".join(stats), rows=rows)

    def draw(fig):
        _draw(fig, panels, leaves, fmt)
        fig.suptitle(title, fontsize=10.5, fontweight="bold", x=0.015, ha="left")

    n_rows = math.ceil(len(panels) / max(1, min(3, len(panels)))) if panels else 0
    height = (table_height(len(leaves)) if leaves else 0.0) + PANEL_HEIGHT * n_rows + 0.7
    return Rendered(title=title,
                    caption=f"data product {pid} (stage {product.stage}, {product.role}, format {fmt}): "
                            + ("distributions of its numeric columns" if fmt in ("csv", "tsv") else "distributions of its arrays" if fmt == "npz"
                               else "its scalar values and the distributions of its numeric lists") + ".",
                    what_to_look_for="Distributions that look wrong for this stage (empty bins, a spike, a cut edge in the wrong place), missing values, and any difference from what the declared properties promise.",
                    params_served=_served(ctx, product), columns=COLUMNS, rows=rows, draw=draw, text="\n".join(stats), notes=notes,
                    inputs=_files(ctx, product), own_inputs=True, figsize=(9.0, height))


# --------------------------------------------------------------------------------------------------------------
# the flow

def _resolve(ps, pid: str, path: str) -> float:
    """The number at a dotted path of a product's properties (``rows``, ``data.events``)."""
    first, *rest = path.split(".")
    cur = ps.prop(pid, first)
    if rest:
        cur = dig(cur, ".".join(rest), f"path {path}", f"product '{pid}'")
    if isinstance(cur, bool) or not isinstance(cur, (int, float)) or not math.isfinite(cur):
        raise ReaderError(f"product '{pid}': {path} is not a number (got {cur!r})")
    return cur


def _num(x) -> str:
    return f"{int(x)}" if float(x) == int(x) else short(float(x))


#: how many characters of a stage's product list fit under its bar (a stage gets 1.8 inches of the figure at 8 pt), and how many ids are listed
LABEL_CHARS, LABEL_IDS = 26, 12


def stage_label(stage: str, product_ids: List[str]) -> str:
    """The tick label of a stage: its name, then the products that belong to it, wrapped to the width of the stage's share of the axis
    so that neighbouring labels never run into each other (a long list ends with "+k more")."""
    if not product_ids:
        return stage
    shown = list(product_ids[:LABEL_IDS])
    text = ", ".join(shown) + (f", +{len(product_ids) - len(shown)}\u00a0more" if len(product_ids) > len(shown) else "")
    return stage + "\n" + "\n".join(wrap_ids(text, LABEL_CHARS))  # C39: an id breaks only after '-', '_' or '.'


@register_view("f0_flow", family="F0")
def f0_flow(ctx, spec) -> Rendered:
    ps = ctx.products
    stages: List[str] = list(spec.options.get("stages") or ctx.project.stages)
    products = list(ps.products)
    by_stage: Dict[str, list] = {s: [p for p in products if p.stage == s] for s in stages}
    counts: Dict[str, tuple] = {}
    removed: Dict[str, tuple] = {}
    notes: List[str] = []
    for s in stages:
        for prod in by_stage[s]:
            for table, attr, what in ((counts, prod.count, "count"), (removed, prod.removed, "removed")):
                if attr and ps.is_sealed(prod.id):  # C37: a sealed product is not read for a count
                    notes.append(f"stage {s}: {what} of product {prod.id} not read: sealed until step {ps.sealed_until(prod.id)}")
                elif attr and s not in table:
                    try:
                        table[s] = (_resolve(ps, prod.id, attr), prod.id)
                    except (ProductError, ReaderError) as exc:
                        notes.append(f"stage {s}: {what} of product {prod.id} unavailable: {exc}")
    outside = sorted({p.stage for p in products} - set(stages))
    if outside:
        notes.append("products at stages outside the declared flow: " + ", ".join(outside))
    # a stage that lost events no cut accounts for (a stage_consistency parameter that is outside its expectation)
    lost: Dict[str, List[tuple]] = {}
    served: List[str] = []
    for d in ctx.data.values():
        exp = d.param.expectation
        if exp["kind"] != "stage_consistency":
            continue
        named = [s for s in exp.get("stages", []) if s in stages]
        if not named:
            continue
        served.append(d.pid)
        if not ctx.blind and d.expect is not None and d.expect.within is False and d.value is not None:
            lost.setdefault(named[-1], []).append((d.value["value"] - float(exp["expect"]), d))
    marked = [{"element": s, "label": "lost", "reason": f"{d.pid}: {d.expect.detail}; not removed by any cut"} for s, entries in lost.items() for _, d in entries]
    columns = ["stage", "count", "removed", "count_product"] + ([] if ctx.blind else ["lost"])
    rows = []
    for s in stages:
        row = {"stage": s, "count": counts.get(s, (None,))[0], "removed": removed.get(s, (None,))[0], "count_product": counts.get(s, (None, None))[1]}
        if not ctx.blind:
            row["lost"] = sum(v for v, _ in lost[s]) if s in lost else None
        rows.append(row)
    table = ["stage  id  produced_by  role  exists  rows  sha256"]
    for p in products:
        if ps.is_sealed(p.id):  # C37: only what stat says
            table.append(f"{p.stage}  {p.id}  {p.produced_by or '—'}  {p.role}  {ps.state_words(p.id)}  —  —")
            continue
        try:
            exists = ps.exists(p.id)
            nrows = ps.prop(p.id, "rows") if exists and p.format in ("csv", "tsv") else None
            digest = ps.prop(p.id, "sha256")[:12] if exists else None
        except ProductError as exc:
            exists, nrows, digest = False, None, None
            notes.append(f"product {p.id}: {exc}")
        table.append(f"{p.stage}  {p.id}  {p.produced_by or '—'}  {p.role}  {'yes' if exists else 'no'}  {'—' if nrows is None else nrows}  {digest or '—'}")

    def draw(fig):
        fig.set_layout_engine("constrained")
        ax = fig.add_subplot(1, 1, 1)
        xs = np.arange(len(stages))
        heights = [counts[s][0] if s in counts else 0.0 for s in stages]
        top = max(heights + [1.0])
        ax.bar(xs, heights, width=0.6, color=style.PETROFF6[0], alpha=0.85, zorder=3)
        first_counted = next((heights[k] for k, stg in enumerate(stages) if stg in counts and heights[k] > 0), None)
        for i, s in enumerate(stages):
            if s in counts:
                lab = _num(heights[i])
                if first_counted and i > 0:
                    lab = f"{lab}\n({100.0 * heights[i] / first_counted:.1f}%)"
                ax.text(i, heights[i] + 0.015 * top, lab, ha="center", va="bottom", fontsize=8.5, fontweight="bold", linespacing=1.1)
            else:
                ax.bar([i], [0.03 * top], width=0.6, fill=False, edgecolor="#999999", linestyle="--", zorder=3)
                ax.text(i, 0.045 * top, "no count", ha="center", va="bottom", fontsize=8, color="#777777")
            if s in lost:  # outlined, and labelled inside the bar where nothing else is written
                ax.bar([i], [heights[i]], width=0.6, fill=False, edgecolor=CRITICAL, linewidth=2.4, zorder=5)
                total = sum(v for v, _ in lost[s])
                ax.text(i, 0.55 * heights[i], f"lost: {_num(total)} (not removed by any cut)", ha="center", va="center", fontsize=8.2, fontweight="bold",
                        color="#8b0000", zorder=7, bbox={"facecolor": "#fff5f5", "edgecolor": CRITICAL, "boxstyle": "round,pad=0.35", "alpha": 0.95})
            if i > 0 and s in removed:
                mid = i - 0.5
                prev_h = heights[i - 1] if stages[i - 1] in counts else None
                if prev_h is not None and s in counts:
                    ax.plot([i - 1 + 0.3, i - 0.3], [prev_h, heights[i]], color="#888888", linestyle="--", linewidth=1.0, zorder=2)
                    y = (prev_h + heights[i]) / 2.0
                else:
                    y = 0.5 * top
                ax.text(mid, y, f"removed: {_num(removed[s][0])}", ha="center", va="bottom", fontsize=8, color="#444444",
                        bbox={"facecolor": "white", "edgecolor": "#dddddd", "boxstyle": "round,pad=0.2", "alpha": 0.90}, zorder=6)
        ax.set_xticks(xs, [stage_label(s, [p.id for p in by_stage[s]]) for s in stages], fontsize=8)
        ax.set_ylabel("events")
        ax.set_ylim(0, top * 1.32)
        ax.set_title(f"data flow, {ctx.iteration}", loc="left", fontweight="bold")

    return Rendered(title=f"data flow across the stages, {ctx.iteration}",
                    caption="Events at every stage, from acquisition to results, in the declared order; the number a cut removed is written between the bars"
                            + ("; a stage that lost events no cut accounts for is outlined and labelled" if not ctx.blind else "") + ".",
                    what_to_look_for="Does every step down in the bars equal what a cut removed? Events that vanish between two stages without a cut are a silent loss.",
                    params_served=served, columns=columns, rows=rows, marked=marked, draw=draw, text="\n".join(table), notes=notes,
                    inputs=sorted({ctx.rel(f) for p in products if not ps.is_sealed(p.id) for f in (ps.files(p.id) if ps.exists(p.id) else [])}), own_inputs=True,
                    figsize=(max(6.0, 1.8 * len(stages) + 1.5), 4.6))
