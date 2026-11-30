"""``viz guide [--paths]``: the kit's instructions, in reading order (step 6-6-1, R4). Needs no project.

The list is ``docs/reading-list.txt`` of the kit: one line per file, its path relative to the kit, a TAB, its description. ``viz guide``
prints each with its absolute path; ``--paths`` prints the absolute paths only, one per line. A listed file that does not exist is an error
(exit 1).
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Tuple

from . import __version__
from .errors import VizError

KIT = Path(__file__).resolve().parent.parent
READING_LIST = Path("docs") / "reading-list.txt"
CLOSING = "Read every file above, whole, in this order. Then follow the order of work in the first one, in your project's folder, as its viz session."


def entries(kit: Optional[Path] = None) -> List[Tuple[Path, str]]:
    """``[(absolute path, description)]`` of the reading list, every file checked to exist."""
    kit = Path(kit) if kit is not None else KIT
    listing = kit / READING_LIST
    if not listing.is_file():
        raise VizError(f"the reading list {listing} does not exist")
    out = []
    for n, line in enumerate(listing.read_text(encoding="utf-8").split("\n"), 1):
        if not line.strip():
            continue
        if "\t" not in line:
            raise VizError(f"{listing}, line {n}: no TAB between the path and the description")
        rel, desc = line.split("\t", 1)
        path = (kit / rel.strip()).resolve()
        if not path.is_file():
            raise VizError(f"{listing}, line {n}: {path} does not exist")
        out.append((path, desc.strip()))
    if not out:
        raise VizError(f"the reading list {listing} names no file")
    return out


def text(kit: Optional[Path] = None, paths_only: bool = False) -> str:
    items = entries(kit)
    if paths_only:
        return "\n".join(str(p) for p, _ in items)
    lines = [f"viz {__version__}: the instructions, in reading order"]
    lines += [f"{i}. {p}  -  {d}" for i, (p, d) in enumerate(items, 1)]
    lines.append(CLOSING)
    return "\n".join(lines)
