"""``viz blind``: the figures of an iteration without any computed verdict, as an eye sheet (plan section 5.2; sub-plan 2-7).

The eye is the double check of the computed verdict only if it looks *before* it has seen that verdict. ``viz blind`` writes, into
``viz/out/blind/<iteration>/``:

* every figure of the iteration in its blind form (the five files each): data, references, bands, previous and baseline in a
  neutral style, with no verdict colour, label, mark or Attention and no verdict in the card or the image metadata;
* ``eye-sheet.pdf``: one page per figure, captioned with the parameters it serves and the question;
* ``eye-sheet.md``: the figures in order, each with its parameters and a ready ``viz eye`` command line for every parameter.
  (The sheet's own words stay clear of the computed vocabulary: it says "no judgement", not what the judgement is.)

The blind figures come from a context made without any verdict (``figures.context.build_context(..., blind=True)``): the code that
draws them never sees a computed verdict, a reason code or an eye verdict. The command computes nothing that it could print and
writes no ledger, no snapshot and no scorecard.

For the open iteration the products on disk are read; for a closed one (by default the newest) they must still give exactly its
stored values, else the sheet would show another iteration's data, and the command refuses.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from . import build, iterations, style
from .errors import Refused
from .figures.context import build_context
from .figures.inventory import plan_from_items
from .figures.render import PDF_METADATA, render_figures
from .products import ProductSet
from .text import wrap_ids

QUESTION = "As expected, improved, worse, unexpected, unchanged, or cannot tell?"
PAGE_SIZE = (8.27, 11.69)  # A4, portrait, in inches
SHEET_PDF, SHEET_MD = "eye-sheet.pdf", "eye-sheet.md"


@dataclass
class BlindResult:
    iteration: str
    directory: Path
    cards: List[dict] = field(default_factory=list)
    failures: List[tuple] = field(default_factory=list)


def choose_record(records: List[dict], iteration_id: Optional[str]) -> dict:
    """The iteration a sheet is made for: the one named, else the open one, else the newest closed one."""
    if iteration_id is not None:
        return iterations.find_record(records, iteration_id)
    rec = iterations.default_target_record(records)
    if rec is None:
        raise Refused("there is no iteration yet: open one with viz iter open")
    return rec


def run_blind(project, products, watch, iteration_id: Optional[str] = None, verify: bool = True) -> BlindResult:
    """Write the blind figures and the eye sheet of one iteration; returns what was written. For a closed iteration the products
    must still give its stored values, unless ``verify`` is False (``viz iter close`` has just checked them)."""
    records = iterations.load_iterations(project)
    rec = choose_record(records, iteration_id)
    iid = rec["id"]
    _, history, baseline = build.load_history(project, records, iid)
    if rec["closed"] is not None and verify:
        differs = [pid for pid, ok, _ in iterations.reproduce(project, watch, products, rec) if not ok]
        if differs:
            raise Refused(f"the products on disk no longer give the values of iteration '{iid}' ({', '.join(differs[:6])}"
                          f"{', ...' if len(differs) > 6 else ''} differ), so a blind sheet of it would show other data: make the blind sheet while the "
                          f"iteration is current, before its products change")
    ps = ProductSet.for_project(project, products)
    g = build.gather(project, watch, ps, history, baseline)
    sealed = ps.sealed()
    specs = [s for s in plan_from_items(project, watch, products, g.items) if not (s.family == "F0" and s.options.get("product") in sealed)]  # C37: none on an eye sheet
    ctx = build_context(g, rec, blind=True, code_digest=project.code_digest(products))
    outdir = project.blind_dir / iid
    if outdir.exists():
        shutil.rmtree(outdir)  # a blind sheet is regenerated whole: it is this command's own directory
    report = render_figures(ctx, specs, outdir)
    result = BlindResult(iteration=iid, directory=outdir, cards=report.cards, failures=report.failures)
    write_sheet_md(project, rec, result)
    write_sheet_pdf(project, rec, result)
    return result


# --------------------------------------------------------------------------------------------------------------
# the markdown sheet

def sheet_markdown(project_name: str, iteration: str, cards: List[dict]) -> str:
    lines = [
        f"# Eye sheet — {project_name} — iteration {iteration}",
        "",
        f"{len(cards)} figures, below in order (also as `{SHEET_PDF}`, one per page). These figures and this page give no judgement of the data. "
        "Record what you see *before* you read the scorecard, `viz show` or anything else that does.",
        "",
        f"Question for each parameter: {QUESTION[0].lower() + QUESTION[1:]}",
        "",
        "Record the answer with the command under each figure: put one of those words in place of `<verdict>` (the two-word ones in quotes, for "
        'example "as expected" or "cannot tell") and your name or model in place of `<who>`. Say what you see in the figure.',
        "",
    ]
    for n, card in enumerate(cards, start=1):
        fid = card["id"]
        lines += [f"## {n}. {fid} — {card['title']}", "", f"![{fid}]({fid}.png)", ""]
        served = card["params_served"]
        lines.append(f"Parameters: {', '.join(served) if served else '(none: an overview of data products)'}")
        lines.append(f"Caption: {card['caption']}")
        if card["what_to_look_for"]:
            lines.append(f"What to look for: {card['what_to_look_for']}")
        lines.append("")
        for pid in served:
            lines.append(f'    viz eye {pid} <verdict> --by "<who>" --figure {fid} --iteration {iteration}')
        if served:
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def write_sheet_md(project, rec: dict, result: BlindResult) -> None:
    from . import io

    io.atomic_write_text(result.directory / SHEET_MD, sheet_markdown(project.name, rec["id"], result.cards))


# --------------------------------------------------------------------------------------------------------------
# the PDF sheet

def write_sheet_pdf(project, rec: dict, result: BlindResult) -> None:
    """One A4 page per figure: its caption and parameters, the question, and the blind image."""
    import matplotlib
    import numpy as np
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.figure import Figure
    from PIL import Image

    result.directory.mkdir(parents=True, exist_ok=True)
    total = len(result.cards)
    with matplotlib.rc_context(style.rc()):
        with PdfPages(result.directory / SHEET_PDF, metadata=PDF_METADATA) as pdf:
            if not result.cards:
                fig = Figure(figsize=PAGE_SIZE)
                fig.text(0.5, 0.5, f"Eye sheet, iteration {rec['id']}: no figure was drawn", ha="center", va="center")
                pdf.savefig(fig)
            for n, card in enumerate(result.cards, start=1):
                fig = Figure(figsize=PAGE_SIZE)
                served = ", ".join(card["params_served"]) or "(an overview of data products)"
                head = [f"Eye sheet · iteration {rec['id']} · figure {n} of {total} · {card['id']}", card["title"]]
                wrapped = "\n".join(wrap_ids(f"Parameters: {served}", 95))  # C39: an id breaks only after - _ .
                fig.text(0.06, 0.965, head[0], fontsize=9, color="#555555", va="top")
                fig.text(0.06, 0.94, "\n".join(wrap_ids(head[1], 95)), fontsize=11, va="top", weight="bold")
                fig.text(0.06, 0.895, wrapped, fontsize=9, va="top")
                fig.text(0.06, 0.085 + 0.0, QUESTION, fontsize=12, va="top", weight="bold")
                ax = fig.add_axes([0.05, 0.11, 0.90, 0.70])
                with Image.open(result.directory / f"{card['id']}.png") as img:
                    ax.imshow(np.asarray(img.convert("RGB")))
                ax.axis("off")
                pdf.savefig(fig)
