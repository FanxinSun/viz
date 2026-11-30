"""What is kept when an iteration closes (step 3-0, C8).

``viz iter close`` first checks that the products still are the ones the last build saw (the snapshot recorded their hashes);
if they changed it refuses, and the iteration stays open: "products changed since the build; build again". Once the iteration is
closed it keeps, from the figures of that last build,

* ``viz/out/history/<id>/figures/``: every figure's png, csv, json and txt (and pdf when ``project.yaml`` lists it in
  ``history_formats``, which replaces the default list), copied byte for byte, so that a figure of an earlier iteration is not
  lost when the next build replaces ``viz/out/figures/``; the links inside a kept card name the live directory as it was;
* ``viz/out/blind/<id>/``: the iteration's blind eye sheet, so that ``viz blind --iteration <id>`` can serve it for ever, also after
  the products have moved on.

Both need figures to keep: when the last build drew none (``viz build --no-figures``), nothing is kept and a note says so.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from .errors import Refused
from .products import ProductSet


@dataclass
class Kept:
    iteration: str
    directory: Optional[Path] = None  # viz/out/history/<id>/figures, None when no figure of this iteration was there to keep
    figures: int = 0
    files: int = 0
    blind: object = None  # blind.BlindResult, None when no sheet was written
    notes: List[str] = field(default_factory=list)


def figure_dir(project, figure: str) -> Optional[Path]:
    """Where the files of a figure of the current build are: ``viz/out/figures/``; ``viz/out/probes/<id>/`` for an F3 figure of a probe run;
    ``viz/out/process/`` for an F4 figure of the ledgers. None when there is no such figure."""
    if (project.figures_dir / f"{figure}.json").is_file():
        return project.figures_dir
    if figure.startswith("F3-") and (project.probes_dir / figure[3:] / f"{figure}.json").is_file():
        return project.probes_dir / figure[3:]
    if figure.startswith("F4-") and (project.process_dir / f"{figure}.json").is_file():
        return project.process_dir
    return None


def changed_products(project, products, snapshot_data: dict) -> List[str]:
    """The ids of the products whose hash is not the one the snapshot recorded (every declared product when it recorded them, the
    products with role input for a snapshot of an earlier build)."""
    ps = ProductSet.for_project(project, products)
    recorded = snapshot_data.get("product_hashes")
    now = ps.all_hashes() if recorded is not None else ps.input_hashes()
    recorded = recorded if recorded is not None else snapshot_data["inputs"]
    return sorted(pid for pid in set(now) | set(recorded) if now.get(pid) != recorded.get(pid))


def check_products_unchanged(project, products, snapshot_data: dict, iid: str) -> None:
    changed = changed_products(project, products, snapshot_data)
    if changed:
        shown = ", ".join(changed[:6]) + (", ..." if len(changed) > 6 else "")
        raise Refused(f"products changed since the build; build again (iteration '{iid}' stays open; changed: {shown})")


def keep_figures(project, iid: str) -> Kept:
    """Copy the figures of the last build, if they are this iteration's, to viz/out/history/<id>/figures/."""
    kept = Kept(iteration=iid)
    src = project.figures_dir
    cards = sorted(src.glob("*.json")) if src.is_dir() else []
    mine = []
    for card in cards:
        try:
            if json.loads(card.read_text(encoding="utf-8")).get("iteration") == iid:
                mine.append(card.stem)
        except (OSError, ValueError):
            continue
    if not mine:
        kept.notes.append(f"no figure of iteration '{iid}' is in {project.rel(src)}/ (the last build drew none, e.g. --no-figures): none kept")
        return kept
    dest = project.history_dir / iid / "figures"
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    for fid in mine:
        for ext in project.history_formats:
            f = src / f"{fid}.{ext}"
            if f.is_file():
                shutil.copyfile(f, dest / f.name)
                kept.files += 1
    kept.directory, kept.figures = dest, len(mine)
    return kept


def kept_sheet(project, iid: str) -> Optional[Path]:
    """The directory of the blind sheet kept for iteration ``iid``, or None."""
    d = project.blind_dir / iid
    return d if (d / "eye-sheet.md").is_file() and (d / "eye-sheet.pdf").is_file() else None


def kept_sheet_figures(directory: Path) -> int:
    return len(list(directory.glob("*.json")))


def keep_iteration(project, products, watch, rec: dict) -> Kept:
    """What ``viz iter close`` keeps of the iteration it just closed: its figures and its blind sheet. The iteration is closed
    already, so a failure here is reported in ``Kept.notes`` and never undoes the close."""
    from . import blind
    from .errors import VizError

    kept = keep_figures(project, rec["id"])
    if not kept.figures:
        # the last build drew no figure (viz build --no-figures asked for none): there is nothing to look at, so no sheet either
        kept.notes.append(f"no blind sheet was written for '{rec['id']}': no figure of it was drawn "
                          f"(viz blind --iteration {rec['id']} makes one while its products are unchanged)")
        return kept
    try:
        kept.blind = blind.run_blind(project, products, watch, rec["id"], verify=False)  # the products were checked just before
    except VizError as exc:
        kept.notes.append(f"the blind sheet could not be written: {exc}")
    return kept
