"""Drawing a figure and writing its five files: ``<id>.png`` (dpi 200), ``<id>.pdf``, ``<id>.csv``, ``<id>.json`` (the card) and
``<id>.txt`` (the terminal rendering).

Two builds of the same inputs write byte-identical files: the images carry no software name, version or date (savefig
``metadata``), the CSV, card and text carry no date and no absolute path, and nothing is random.
"""

from __future__ import annotations

import csv
import io as _io
import multiprocessing
import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

from .. import cards, io, style
from ..errors import VizError
from .base import FigureSpec, Rendered, csv_cell, text_only
from .inventory import file_names

#: no "Software" text chunk in the PNG; no creator, producer or date in the PDF
PNG_METADATA = {"Software": None}
PDF_METADATA = {"Creator": None, "Producer": None, "CreationDate": None}


@dataclass
class RenderReport:
    cards: List[dict] = field(default_factory=list)
    failures: List[Tuple[str, str]] = field(default_factory=list)  # (figure id, why)

    @property
    def ids(self) -> List[str]:
        return [c["id"] for c in self.cards]


def _csv_text(columns: List[str], rows: List[dict]) -> str:
    buf = _io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(columns)
    for r in rows:
        writer.writerow([csv_cell(r.get(c)) for c in columns])
    return buf.getvalue()


def draw_bytes(rendered: Rendered, spec_id: str) -> Tuple[bytes, bytes]:
    """(png, pdf) of a rendered figure. Uses matplotlib's object-oriented API only: no global state, no window."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    fig = Figure(figsize=rendered.figsize)
    FigureCanvasAgg(fig)
    if rendered.draw is None:
        text_only(fig, [rendered.title] + list(rendered.notes))
    else:
        rendered.draw(fig)
    png, pdf = _io.BytesIO(), _io.BytesIO()
    fig.savefig(png, format="png", dpi=style.DPI, metadata=PNG_METADATA)
    fig.savefig(pdf, format="pdf", metadata=PDF_METADATA)
    return png.getvalue(), pdf.getvalue()


def render_one(ctx, spec: FigureSpec, outdir: Path) -> dict:
    """Draw one figure and write its five files into ``outdir``; returns its card. The card is written last, so a figure
    without a card is a figure whose writing was interrupted."""
    import matplotlib

    info = ctx.project.view(spec.view)
    rendered = info.func(ctx, spec)
    if not isinstance(rendered, Rendered):
        raise VizError(f"view '{spec.view}' returned {type(rendered).__name__}, not a figures.Rendered")
    rel_dir = ctx.rel(outdir)
    files = {ext: f"{rel_dir}/{spec.id}.{ext}" for ext in ("png", "pdf", "csv", "txt")}
    card = cards.build_card(ctx, spec, rendered, files)
    cards.validate_card(card, f"card of {spec.id}")
    with matplotlib.rc_context(style.rc()):
        png, pdf = draw_bytes(rendered, spec.id)
    outdir.mkdir(parents=True, exist_ok=True)
    io.atomic_write_bytes(outdir / f"{spec.id}.png", png)
    io.atomic_write_bytes(outdir / f"{spec.id}.pdf", pdf)
    io.atomic_write_text(outdir / f"{spec.id}.csv", _csv_text(rendered.columns, rendered.rows))
    io.atomic_write_text(outdir / f"{spec.id}.txt", cards.text_card(card, rendered))
    io.write_json(outdir / f"{spec.id}.json", card)
    return card


def _failure_text(exc: BaseException) -> str:
    """Why a figure failed, on one line: a library's message (matplotlib's parser errors) may run over several lines, which would break the
    Markdown of the scorecard, the status page and the blocker board that quote it."""
    text = str(exc) if isinstance(exc, VizError) else f"{type(exc).__name__}: {exc}"
    return " ".join(text.split())


#: what the forked workers read: the context, the specs and the output directory (set just before they are forked)
_JOB: dict = {}


def _job(index: int) -> tuple:
    ctx, specs, outdir = _JOB["state"]
    try:
        return index, render_one(ctx, specs[index], outdir), None
    except Exception as exc:  # noqa: BLE001 - reported, like the sequential case
        return index, None, _failure_text(exc)


def default_jobs(n_figures: int) -> int:
    """How many figures are drawn at once: ``VIZ_JOBS`` if set, else up to 8 when there are at least six figures and the platform can
    fork, else one. Every figure is drawn independently of the others, so the files do not depend on the number."""
    env = os.environ.get("VIZ_JOBS")
    if env:
        try:
            return max(1, int(env))
        except ValueError:
            return 1
    if n_figures < 6 or "fork" not in multiprocessing.get_all_start_methods():
        return 1
    return max(1, min(8, os.cpu_count() or 1))


def render_figures(ctx, specs: List[FigureSpec], outdir: Path, jobs: Optional[int] = None) -> RenderReport:
    """Render every planned figure. A view that fails is reported (and the others are still drawn): the build turns each
    failure into a failing check, so a broken figure is never silent. ``jobs`` figures are drawn at once (see ``default_jobs``),
    each in a forked worker that writes its own five files; the report keeps the order of ``specs``."""
    report = RenderReport()
    jobs = default_jobs(len(specs)) if jobs is None else jobs
    if jobs <= 1 or len(specs) < 2 or "fork" not in multiprocessing.get_all_start_methods():
        for spec in specs:
            try:
                report.cards.append(render_one(ctx, spec, outdir))
            except Exception as exc:  # noqa: BLE001 - one broken view must not stop the scorecard being written
                report.failures.append((spec.id, _failure_text(exc)))
        return report
    style.font_name()  # register the fonts once, before the workers are forked
    outdir.mkdir(parents=True, exist_ok=True)
    _JOB["state"] = (ctx, specs, outdir)
    try:
        with ProcessPoolExecutor(max_workers=min(jobs, len(specs)), mp_context=multiprocessing.get_context("fork")) as pool:
            results = list(pool.map(_job, range(len(specs)), chunksize=1))
    finally:
        _JOB.clear()
    for index, card, why in results:
        if why is None:
            report.cards.append(card)
        else:
            report.failures.append((specs[index].id, why))
    return report


def existing_files(outdir: Path) -> List[str]:
    return sorted(p.name for p in outdir.iterdir() if p.is_file()) if outdir.is_dir() else []


def orphans(outdir: Path, specs: List[FigureSpec]) -> List[str]:
    """Files in the figures directory that no planned figure produces."""
    planned = {name for s in specs for name in file_names(s.id)} | {f"{s.id}.html" for s in specs}  # (the page of a figure, written by the build, is one of its files)
    return [n for n in existing_files(outdir) if n not in planned]
