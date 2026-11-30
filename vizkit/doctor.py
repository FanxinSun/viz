"""``viz doctor``: what the machine has for viz, and what is missing (step 6-6-1, R5). Needs no project; prints at most 40 lines.

Required (exit 1 when one is missing): the Python modules numpy, scipy, matplotlib, yaml, jinja2, jsonschema, markupsafe and cycler, and the
programs xelatex, pdftotext and pdftoppm. Optional (never changes the exit code): the other modules that ``vizkit/`` imports when a command needs
them (``OPTIONAL_MODULES``), and the other programs that it starts, each of which it does without (see ``OPTIONAL_PROGRAMS``).

The configuration is read last and may fail: the report is printed all the same, and the ``config`` line says why it was not read.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import os
import platform
import shutil
import sys
from pathlib import Path
from typing import List, Optional, Tuple

from . import __version__, config
from .errors import VizError

KIT = Path(__file__).resolve().parent.parent
LABEL = 11  # the width of the first column

#: (module, its distribution for the version, what needs it)
REQUIRED_MODULES = (
    ("numpy", "numpy", "every command"),
    ("scipy", "scipy", "the expectation kinds and the figures"),
    ("matplotlib", "matplotlib", "the figures"),
    ("yaml", "PyYAML", "every file of viz/"),
    ("jinja2", "Jinja2", "the pages"),
    ("jsonschema", "jsonschema", "the checks of every file of viz/"),
    ("markupsafe", "MarkupSafe", "the pages (pages.py; installed with Jinja2)"),
    ("cycler", "cycler", "the figures (style.py; installed with matplotlib)"),
)
#: the modules that vizkit/ imports only when a command needs them (each is found by reading every import of vizkit/; a test does it again)
OPTIONAL_MODULES = (
    ("h5py", "h5py", "the hdf5 reader (optional)"),
    ("ROOT", None, "the root reader (optional)"),
    ("PIL", "pillow", "viz blind sheets and the primer's cut-out figures (optional)"),
    ("fontTools", "fonttools", "the PDFs' font check (optional: without it every glyph is assumed covered)"),
)
#: every external program that vizkit/ starts: the three required ones, then those it does without
REQUIRED_PROGRAMS = (
    ("xelatex", "viz pdf and viz brief build"),
    ("pdftotext", "viz brief inventory and cut-out figures"),
    ("pdftoppm", "viz brief inventory and cut-out figures"),
)
OPTIONAL_PROGRAMS = (
    ("git", "the build's code digest (optional: without it the digest has no git part)"),
    ("kpsewhich", "the PDFs' font check (optional)"),
    ("pdfinfo", "the page count of viz pdf (optional)"),
)


def _line(label: str, text: str) -> str:
    return f"{label:<{LABEL}}{text}"


def _module(name: str, dist: Optional[str]) -> Tuple[bool, str]:
    try:
        mod = importlib.import_module(name)
    except Exception as exc:  # noqa: BLE001 - whatever stops the import, the module is missing
        return False, f"{type(exc).__name__}"
    version = None
    if dist:
        try:
            version = importlib.metadata.version(dist)
        except importlib.metadata.PackageNotFoundError:
            version = None
    if version is None:
        version = getattr(mod, "__version__", None) or "(version unknown)"
    return True, str(version)


def report() -> Tuple[List[str], int]:
    """``(lines, exit code)``."""
    lines = [f"viz {__version__}  at {KIT}", _line("python", f"{sys.executable} {platform.python_version()}")]
    missing = 0
    for mods, required in ((REQUIRED_MODULES, True), (OPTIONAL_MODULES, False)):
        for name, dist, need in mods:
            ok, what = _module(name, dist)
            if ok:
                lines.append(_line("ok", f"{name} {what}"))
            else:
                lines.append(_line("MISSING", f"{name}: {need}"))
                missing += required
    for progs, required in ((REQUIRED_PROGRAMS, True), (OPTIONAL_PROGRAMS, False)):
        for name, need in progs:
            if shutil.which(name):
                lines.append(_line("ok", f"{name}: {need}"))
            else:
                lines.append(_line("MISSING", f"{name}: {need}"))
                missing += required
    try:
        cfg = config.load()
        cfg_note = "read" if cfg["read"] else "absent"
    except (VizError, ImportError) as exc:  # a config.yaml that cannot be read (also: no PyYAML to read it with): the rest is still reported
        cfg = {"forbidden_roots": [], "sys_path": [], "read": False}
        cfg_note = f"not read: {exc}" if isinstance(exc, VizError) else f"not read: {type(exc).__name__}: {exc}"
    lines.append(_line("config", f"{config.config_dir()} (config.yaml: {cfg_note})"))
    try:  # io and overview need the required modules: a machine without them still gets the rest of the report
        from . import io, overview
    except ImportError as exc:
        io = overview = None
        why = f"not read: {type(exc).__name__}: {exc} (a required module is missing)"
    if io is not None and not cfg_note.startswith("not read"):
        roots = io.configured_forbidden_roots()
        lines.append(_line("forbidden", "; ".join(roots) if roots else "none configured"))
    elif io is not None:
        lines.append(_line("forbidden", "not read (config.yaml was not read)"))
    else:
        lines.append(_line("forbidden", why))
    folders = [f"{f} ({'exists' if os.path.isdir(f) else 'absent'})" for f in cfg["sys_path"]]
    lines.append(_line("sys_path", "; ".join(folders) if folders else "none"))
    registry = config.projects_file()
    if overview is not None:
        n = len(overview.load_registry(registry, absent_is_empty=True))
        lines.append(_line("registry", f"{n} project(s) in {registry}"))
    else:
        lines.append(_line("registry", f"{registry}: {why}"))
    on_path = shutil.which("viz")
    lines.append(_line("on PATH", f"yes: {on_path}" if on_path else f"no: run {KIT / 'install-viz.sh'}"))
    return lines, (1 if missing else 0)
