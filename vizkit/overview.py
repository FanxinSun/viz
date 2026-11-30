"""``viz all [--registry FILE] [--out DIR]``: every registered project on one page (plan D10, step 5-3; the machine's registry since step 6-6-1).

The registry is ``projects.yaml`` in the machine's configuration folder (``config.py``; absent means empty), a list of ``{name, root,
machine}`` that ``viz register`` writes: ``root`` is the project's directory (a leading ``~`` is the home folder) and ``machine`` the name of
the machine that registered it. An entry whose ``root`` does not exist here is listed as not on this machine.

``viz all`` is **read-only on every project**. For each one it reads ``viz/out/status.json`` and ``viz/out/scorecard.json``, the ledgers and
the newest snapshot only to tell whether the page is stale, and ``viz/project.yaml``; it builds nothing, runs no git command, imports none of
the project's code and writes nothing into any project. It writes ``ALL.md`` and ``all.html`` into ``<state folder>/all/`` (or ``--out``),
offline like the pages of step 4, with one row per project:

* the last build (its iteration and time), marked **stale** when the ledgers or the newest snapshot changed after the status page was built;
* the numbers of ``unexpected``, ``worse``, still outside, outside-not-judged (C32) and eye disagreements;
* the open blockers by owner, the user's first; the blocked steps; the open questions.

A project is still listed, with its state in words, when it is not built yet, has no ``viz/`` folder yet, is not on this machine (its ``root``
does not exist here) or has an unreadable status.

``viz register`` (``register`` below) writes the entry of the project it runs in; ``viz register --list`` lists the registry.
"""

from __future__ import annotations

import json
import os
import platform
import re
from pathlib import Path
from typing import Dict, List, Optional

from . import config
from . import doc as docmod
from . import io, schemas
from . import status as status_mod
from .errors import Refused, VizError
from .project import Project

OWNERS = ("user", "agent", "external")
HEADER = ["Project", "Machine", "Last build", "Unexpected", "Worse", "Still outside", "Outside, not judged", "Eye disagrees", "Open blockers", "Blocked steps", "Open questions"]
UNKNOWN = "—"


def default_registry() -> Path:
    """The machine's registry: ``projects.yaml`` in the configuration folder."""
    return config.projects_file()


def default_out() -> Path:
    """Where ``viz all`` writes by default: ``<state folder>/all``."""
    return config.state_dir() / "all"


def host_name() -> str:
    """The machine's host name: ``platform.node()``, the value ``socket.gethostname()`` gives (both read the system's node name), without importing
    ``socket`` (the tool imports no module that can reach the network: tests/test_zz_budget.py)."""
    return platform.node()


def this_machine() -> str:
    """The name of the machine the command runs on: ``VIZ_MACHINE`` when set (for tests), else the host name."""
    return os.environ.get("VIZ_MACHINE") or host_name()


def expand_root(root: str) -> Path:
    return Path(os.path.expanduser(root))


def on_this_machine(entry: dict) -> bool:
    """An entry is on this machine when its ``root`` exists here (step 6-6-1, R3)."""
    return expand_root(entry["root"]).is_dir()


def load_registry(path, *, absent_is_empty: bool = False) -> List[dict]:
    path = Path(path)
    if not path.is_file():
        if absent_is_empty:
            return []
        raise Refused(f"the registry {path} does not exist (the default is projects.yaml in the machine's configuration folder: viz doctor prints it)")
    data = io.read_yaml(path)
    data = [] if data is None else data
    schemas.validate("projects", data, path)
    names = [e["name"] for e in data]
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        raise Refused(f"{path}: the project name {', '.join(dup)} is listed more than once")
    return data


def _json(path: Path) -> dict:
    data = json.loads(io.read_text_input(path))
    if not isinstance(data, dict):
        raise ValueError("not a JSON object")
    return data


def _row_of(entry: dict, here: str) -> dict:
    """What ``viz all`` shows of one registered project: ``state`` is None when it could be read, else the words that say why not."""
    row: dict = {"name": entry["name"], "root": entry["root"], "machine": entry["machine"], "state": None, "built_at": None, "iteration": None,
                 "stale": [], "unexpected": None, "worse": None, "still_outside": None, "outside_not_judged": None, "eye": None, "blockers": None, "blocked_steps": None, "questions": None}
    root = expand_root(entry["root"])
    if not on_this_machine(entry):  # step 6-6-1, R3: decided from whether the root exists, not from the machine field
        row["state"] = f"not on this machine: {entry['root']} is not a directory here (registered on {entry['machine']})"
        return row
    out = root / "viz" / "out"
    if not (root / "viz").is_dir():
        row["state"] = "no viz/ folder yet (not adopted)"
        return row
    if not (out / "status.json").is_file() or not (out / "scorecard.json").is_file():
        row["state"] = "not built yet: viz/out/status.json or scorecard.json is missing"
        return row
    try:
        status = _json(out / "status.json")
        card = _json(out / "scorecard.json")
        header = card["header"]
        row["built_at"], row["iteration"] = header["built_at"], header["iteration"]
        rows = card["parameters"]
        counts = header["verdict_counts"]
        row["unexpected"], row["worse"] = int(counts.get("unexpected", 0)), int(counts.get("worse", 0))
        row["still_outside"] = sum(1 for r in rows if r.get("still_outside"))
        row["outside_not_judged"] = sum(1 for r in rows if r.get("outside_not_judged"))  # C32 (a scorecard of an earlier tool has none)
        row["eye"] = sum(1 for r in rows if r.get("disagreement"))
        board = status["blocked"]["board"]
        row["blockers"] = {o: sum(1 for b in board if b["owner"] == o) for o in OWNERS}
        row["blocked_steps"] = sorted({m.group(1) for b in board for m in [re.fullmatch(r"auto-step-(.+)-blocked", b["id"])] if m})
        row["questions"] = [f"{q['id']} ({q['state']})" for q in status["disagree"]["questions"]]
        row["stale"] = _stale(root, status)
    except (OSError, ValueError, KeyError, TypeError, VizError) as exc:
        row.update(built_at=None, iteration=None, unexpected=None, worse=None, still_outside=None, outside_not_judged=None, eye=None, blockers=None, blocked_steps=None, questions=None, stale=[])
        row["state"] = f"status unreadable: {type(exc).__name__}: {str(exc)[:120]}"
    return row


def _stale(root: Path, status: dict) -> List[str]:
    """Why the project's status page differs from what it was built from: the ledgers or the newest snapshot changed since (the same basis as
    ``viz status``, less the products, which ``viz all`` does not read). The project's code is never imported."""
    recorded = status.get("basis")
    if not isinstance(recorded, dict):
        return []  # a page written before the basis was kept: nothing to compare with
    project = Project(root)  # reads viz/project.yaml only: no local module is loaded, no git command is run
    return status_mod.ledger_differences(recorded, status_mod.basis_ledgers(project))


def inspect(registry: List[dict], here: Optional[str] = None) -> List[dict]:
    """One row per entry. ``here`` names this machine on the page only: whether an entry is read depends on whether its root exists."""
    here = here or this_machine()
    return [_row_of(entry, here) for entry in registry]


def _counts_cell(blockers: Optional[Dict[str, int]]) -> str:
    if blockers is None:
        return UNKNOWN
    parts = [f"{o} {blockers[o]}" for o in OWNERS if blockers[o]]
    return ", ".join(parts) or "none"


def table_row(r: dict) -> List[str]:
    if r["state"]:
        return [f"`{r['name']}`", r["machine"], r["state"]] + [UNKNOWN] * 8
    last = f"{r['built_at']} ({r['iteration']})"
    if r["stale"]:
        last += f" — **stale**: {'; '.join(r['stale'])} since the page was built"
    return [f"`{r['name']}`", r["machine"], last, str(r["unexpected"]), str(r["worse"]), str(r["still_outside"]), str(r["outside_not_judged"]), str(r["eye"]), _counts_cell(r["blockers"]),
            ", ".join(r["blocked_steps"]) or "none", ", ".join(r["questions"]) or "none"]


def document(rows: List[dict], registry: Path, built_at: str, here: str) -> List[dict]:
    D = docmod
    blocks: List[dict] = [D.heading(1, "ALL — every adopted project"),
                          D.para(f"Built {built_at} on this machine ({here}) from `{registry.name}`. It reads each project's `viz/out/status.json` and `scorecard.json` and nothing "
                                 "else: it builds nothing, runs no git command and writes nothing in any project.")]
    if rows:
        blocks.append(D.table(HEADER, [table_row(r) for r in rows]))
    else:
        blocks.append(D.para("No project is registered yet: adoption adds its entry to the registry."))
    blocks.append(D.bullets([
        "**Last build** is the build's time and iteration. **Stale** says the project's ledgers or its newest snapshot changed after its status page was built: "
        "the session that keeps the project runs `viz build`, or `viz status`, there.",
        "**Unexpected**, **worse**, **still outside**, **outside, not judged** (a `watch` parameter with no significance rule whose value is outside its expectation) and "
        "**eye disagrees** count the parameters of that build's scorecard.",
        "**Open blockers** are counted by owner, the user's first; **blocked steps** and **open questions** are those of the status page.",
        "A project that cannot be read says why in the last-build column; the other columns show a dash.",
    ]))
    return blocks


def build_all(registry_path, out_dir, here: Optional[str] = None, *, absent_is_empty: bool = False) -> tuple:
    """Write ``ALL.md`` and ``all.html`` into ``out_dir``; returns ``(rows, markdown, [paths written])``."""
    from . import pages

    here = here or this_machine()
    registry_path = Path(registry_path)
    rows = inspect(load_registry(registry_path, absent_is_empty=absent_is_empty), here)
    built_at = io.now_iso()
    blocks = document(rows, registry_path, built_at, here)
    md = docmod.to_markdown(blocks)
    out_dir = Path(out_dir)
    env = pages.make_env()
    html = env.get_template("all.html.j2").render(title="All projects", project="viz", built_at=built_at, nav=(("All projects", "all.html"), ("As Markdown", "ALL.md")),
                                                 current="all.html", root="", header_text=f"every adopted project · built {built_at}", doc_blocks=blocks)
    io.atomic_write_text(out_dir / "ALL.md", md)
    io.atomic_write_text(out_dir / "all.html", html)
    return rows, md, [out_dir / "ALL.md", out_dir / "all.html"]


# ---- viz register (step 6-6-1, R3) ---------------------------------------------------------------------------------

def tilde(path: Path) -> str:
    """``path`` with the home folder written as ``~``."""
    home = os.path.expanduser("~").rstrip(os.sep)
    text = str(path)
    if home and (text == home or text.startswith(home + os.sep)):
        return "~" + text[len(home):]
    return text


def _same_root(a: str, b: str) -> bool:
    return os.path.realpath(os.path.expanduser(a)) == os.path.realpath(os.path.expanduser(b))


def write_registry(path: Path, entries: List[dict]) -> None:
    schemas.validate("projects", entries, path)
    head = "# the machine's registry of the projects that use viz: written by `viz register`, read by `viz all`\n"
    io.atomic_write_text(path, head + io.dump_yaml(entries))


def register(root: Path, name: Optional[str] = None, machine: Optional[str] = None, path: Optional[Path] = None) -> tuple:
    """Write ``{name, root, machine}`` of the project at ``root`` into the registry; returns ``(entry, file)``. An entry with the same root is
    replaced; the same name with another root is refused."""
    path = Path(path) if path is not None else default_registry()
    entries = load_registry(path, absent_is_empty=True)
    entry = {"name": name or Path(root).name, "root": tilde(Path(root)), "machine": machine or host_name()}
    for e in entries:
        if e["name"] == entry["name"] and not _same_root(e["root"], entry["root"]):
            raise Refused(f"the name {entry['name']} is registered for {e['root']}: give --name")
    kept, replaced = [], False
    for e in entries:
        if _same_root(e["root"], entry["root"]):
            if not replaced:
                kept.append(entry)  # replaced in its place
                replaced = True
        else:
            kept.append(e)
    if not replaced:
        kept.append(entry)
    write_registry(path, kept)
    return entry, path


def listing(path: Optional[Path] = None) -> List[str]:
    """``viz register --list``: one line per entry, ``<name>  <root>  <machine>  <here | not on this machine>``."""
    path = Path(path) if path is not None else default_registry()
    return [f"{e['name']}  {e['root']}  {e['machine']}  {'here' if on_this_machine(e) else 'not on this machine'}"
            for e in load_registry(path, absent_is_empty=True)]
