"""``viz pin <figure id> [--iteration ID]`` and ``viz pin --list``: keep a figure for committing (plan D12, step 5-2).

A figure that a record or a verdict cites must outlive the next build, which replaces ``viz/out/figures/``. ``viz pin`` copies the five data
files of a figure (``png``, ``pdf``, ``csv``, ``json``, ``txt``) byte for byte to ``viz/out/pinned/<iteration>/``, which the project's
``viz/.gitignore`` keeps. The source is the figure of the current build, or, with ``--iteration``, the figures an earlier iteration kept when
it closed (``viz/out/history/<id>/figures/``: a ``pdf`` is there only if ``project.yaml`` lists it under ``history_formats``). It copies no
page: the page of a figure is regenerated. A figure pinned again is replaced by the copy of that moment.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import List, Optional, Tuple

from . import history as history_mod
from . import io
from .errors import Refused

FORMATS = ("png", "pdf", "csv", "json", "txt")
NO_ITERATION = "no-iteration"  # the directory of a figure that no build has drawn for an iteration (nothing was built yet)


def pinned_dir(project) -> Path:
    return project.out_dir / "pinned"


def _built_iteration(project) -> Optional[str]:
    """The iteration of the newest build (its scorecard), or None before the first build."""
    path = project.out_dir / "scorecard.json"
    return json.loads(io.read_text_input(path))["header"]["iteration"] if path.is_file() else None


def _iteration_of(project, directory: Path, figure: str) -> str:
    """The iteration a figure of the current build belongs to: its card's; a probe's F3 and the ledgers' F4 carry none, and belong to the
    iteration of the build that is current (the one open, or the last one built)."""
    card = json.loads(io.read_text_input(directory / f"{figure}.json"))
    return card.get("iteration") or _built_iteration(project) or NO_ITERATION


def source_of(project, figure: str, iteration: Optional[str]) -> Tuple[str, Path]:
    """``(iteration, directory)``: where the files of the figure are and which iteration they belong to."""
    current = history_mod.figure_dir(project, figure)
    if iteration is None:
        if current is None:
            raise Refused(f"no figure '{figure}' in the current build (viz show lists none either: run viz build, or name an iteration with --iteration)")
        return _iteration_of(project, current, figure), current
    if current is not None and _iteration_of(project, current, figure) == iteration:
        return iteration, current
    kept = project.history_dir / iteration / "figures"
    if (kept / f"{figure}.json").is_file():
        return iteration, kept
    have = sorted(p.name for p in project.history_dir.iterdir() if (p / "figures" / f"{figure}.json").is_file()) if project.history_dir.is_dir() else []
    raise Refused(f"figure '{figure}' of iteration '{iteration}' is neither in the current build nor kept in viz/out/history/{iteration}/figures/"
                  + (f" (kept for: {', '.join(have)})" if have else " (no iteration kept it)"))


def pin(project, figure: str, iteration: Optional[str] = None) -> Tuple[str, List[str], List[str]]:
    """Copy the figure's data files to ``viz/out/pinned/<iteration>/``; returns ``(iteration, copied formats, formats that were not there)``."""
    iid, src = source_of(project, figure, iteration)
    dest = pinned_dir(project) / iid
    copied: List[str] = []
    absent: List[str] = []
    for ext in FORMATS:
        path = src / f"{figure}.{ext}"
        if path.is_file():
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest / path.name)
            copied.append(ext)
        else:
            absent.append(ext)
    if not copied:
        raise Refused(f"no file of figure '{figure}' was found in {project.rel(src)}")
    return iid, copied, absent


def listing(project) -> List[Tuple[str, str, List[str]]]:
    """``[(iteration, figure id, formats)]`` of everything pinned, by iteration then figure."""
    root = pinned_dir(project)
    out: List[Tuple[str, str, List[str]]] = []
    for d in sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []:
        by: dict = {}
        for f in sorted(d.iterdir()):
            if f.is_file() and f.suffix[1:] in FORMATS:
                by.setdefault(f.stem, []).append(f.suffix[1:])
        out += [(d.name, fid, [e for e in FORMATS if e in exts]) for fid, exts in sorted(by.items())]
    return out
