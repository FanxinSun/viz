"""``INDEX.md`` and ``index.json``: what an agent reads first (plan D6; step 4-1).

Every ``viz build`` writes them to ``viz/out/``, after the scorecard, the status page and the figures. The page has a fixed order:

1. **Header**: the project, the iteration, when it was built, what the build did in words (its exit status, its failing checks, the unknown
   values), and links to the surfaces that exist: ``STATUS.md``, ``SCORECARD.md``, ``status.html``, ``index.html``, ``snapshot.pdf``;
2. **Attention** and **Checks**: the scorecard's two blocks, verbatim (the same rows in the same order: both come from the same
   functions, ``scorecard.attention_block`` and ``scorecard.checks_block``);
3. **one table per layer**: Data (D: one row per product, its stage, role, whether it exists, its rows, what its expected properties say,
   and its ``F0-<product>`` figure; then ``F0-flow`` with its marks), Results (R: one row per parameter, in the scorecard's order: computed
   and eye verdicts, d, the key number, its figures) and Progress (P: steps by status, open blockers by owner, open questions, the probes
   and the ``F4`` figures);
4. **Commands**: one line each for ``viz show``, ``viz why``, ``viz compare`` and ``viz status``.

The links are relative to ``viz/out/`` and point at files that exist: a surface or a figure that was not written is not linked. The page is
built once as the blocks of ``doc`` and ``index.json`` holds the same data, so the two never differ.

A build is not the only thing that moves what these pages say. A command that writes a ledger, ``viz status`` and ``viz pdf`` call
``refresh``: the status page is made again from the ledgers, and so are the pages made from it (``status.html``, ``index.html``,
``INDEX.md``, ``index.json``), so that the HTML form of the status never lags behind ``STATUS.md``; ``viz pdf`` only adds ``snapshot.pdf`` to
the links of ``INDEX.md``. The panel, the changes and the figure pages are made from a build alone and stay as the build left them.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional

from . import doc as docmod
from . import io, scorecard, status as status_mod, steps as steps_mod
from .errors import ProductError
from .products import ProductSet

#: the surfaces, in the order an agent reads them (C40: one reading order everywhere): ``INDEX.md`` (what needs attention), then ``SCORECARD.md`` (each
#: parameter's verdict and the action), then ``STATUS.md`` (the project's state, written for the user); the user's pages come after them
SURFACES = ("SCORECARD.md", "STATUS.md", "status.html", "index.html", "snapshot.pdf")
AGENT_FILES = {"SCORECARD.md": "each parameter's verdict and the action", "STATUS.md": "the project's state, written for the user"}
COMMANDS = (
    ("`viz show <figure>`", "a figure's card: its caption, the numbers drawn, the verdicts, its inputs and where its files are"),
    ("`viz why <param>`", "a parameter's definition, expectation, history and figures"),
    ("`viz compare <A> <B>`", "any two iterations, parameter by parameter, from their stored snapshots"),
    ("`viz status`", "rebuild the status page from the ledgers and the latest snapshot, without building, and print it"),
)


def _exists(project, rel: str) -> bool:
    return (project.out_dir / rel).is_file()


def _link(project, rel: str, label: Optional[str] = None) -> Optional[dict]:
    return {"label": label or Path(rel).stem, "path": rel} if _exists(project, rel) else None


def _md_link(item: Optional[dict]) -> str:
    return f"[{item['label']}]({item['path']})" if item else "—"


def gather(project, products, watch, card: dict, status: dict) -> dict:
    """The index as plain data (``index.json``)."""
    h = card["header"]
    iid = h["iteration"]
    ps = ProductSet.for_project(project, products)
    build = status_mod._build_state(card, iid)
    surfaces = [{"label": name, "path": name} for name in SURFACES if _exists(project, name)]

    data = []
    for p in products:
        try:
            exists = ps.exists(p.id)
            rows = str(ps.prop(p.id, "rows")) if exists and p.format in ("csv", "tsv") and not ps.is_sealed(p.id) else None
        except ProductError:
            exists, rows = False, "error"
        data.append({"id": p.id, "stage": p.stage, "role": p.role, "path": p.path, "exists": exists, "rows": rows, "state": ps.state_words(p.id),
                     "sealed_until": ps.sealed_until(p.id),
                     "expected": ps.expected_words(p.id), "figure": _link(project, f"figures/F0-{p.id}.png", f"F0-{p.id}")})
    flow = None
    if _exists(project, "figures/F0-flow.json"):
        fcard = json.loads(io.read_text_input(project.figures_dir / "F0-flow.json"))
        flow = {"figure": _link(project, "figures/F0-flow.png", "F0-flow"), "marked": [{"element": m["element"], "label": m["label"], "reason": m["reason"]} for m in fcard["marked"]]}

    results = []
    for r in card["parameters"]:
        results.append({"id": r["id"], "verdict": r["verdict"], "reason": r["reason"], "eye": scorecard._eye_text(r) + (" (disagrees)" if r["disagreement"] else ""),
                        "d": scorecard.d_cell(r) or "—", "now": r["now"], "figures": [x for x in (_link(project, f"figures/{f}.png", f) for f in r["rendered_figures"]) if x]})

    step_rows = steps_mod.load_steps(project)
    by_status = Counter(r["status"] for r in step_rows)
    board = status["blocked"]["board"]
    by_owner = Counter(b["owner"] for b in board)
    probes = sorted(p for p in (project.probes_dir.glob("*/F3-*.png") if project.probes_dir.is_dir() else []))
    process = sorted(p for p in (project.process_dir.glob("F4-*.png") if project.process_dir.is_dir() else []))
    progress = {
        "steps": {s: by_status[s] for s in steps_mod.STATUSES if by_status[s]},
        "blockers_by_owner": {o: by_owner[o] for o in ("user", "agent", "external") if by_owner[o]},
        "questions": [{"id": q["id"], "state": q["state"]} for q in status["disagree"]["questions"]],
        "probes": [{"label": p.stem, "path": project.rel(p)[len(project.rel(project.out_dir)) + 1:]} for p in probes],
        "process": [{"label": p.stem, "path": project.rel(p)[len(project.rel(project.out_dir)) + 1:]} for p in process],
    }
    return {"project": h["project"], "iteration": iid, "built_at": h["built_at"], "build": build, "build_text": status_mod.build_text(build), "surfaces": surfaces,
            "attention": scorecard.attention_block(card), "checks": scorecard.checks_block(card), "data": data, "flow": flow, "results": results, "progress": progress,
            "commands": [{"command": c, "what": w} for c, w in COMMANDS]}


def progress_texts(ix: dict) -> tuple:
    """``(steps, blockers by owner, open questions)`` in words, counted in a fixed order, not in the order of the dictionary (index.json is
    read back with its keys sorted)."""
    p = ix["progress"]
    steps_text = ", ".join(f"{k} {p['steps'][k]}" for k in steps_mod.STATUSES if k in p["steps"])
    owners_text = ", ".join(f"{k} {p['blockers_by_owner'][k]}" for k in ("user", "agent", "external") if k in p["blockers_by_owner"])
    questions_text = ", ".join(f"{q['id']} ({q['state']})" for q in p["questions"])
    return steps_text or "the steps ledger is empty", owners_text or "none", questions_text or "none"


def read_next(surfaces: List[dict]) -> str:
    """The "Read next" line (C40): the agents' files first, in their order, each with what it is for, then the user's pages. A page that was not
    written is not named."""
    agents = [x for x in surfaces if x["path"] in AGENT_FILES]
    users = [x for x in surfaces if x["path"] not in AGENT_FILES]
    if not agents and not users:
        return "Read next: nothing else was written."
    text = ", then ".join(f"{_md_link(x)} ({AGENT_FILES[x['path']]})" for x in agents)
    if users:
        text += ("; the user's pages: " if agents else "the user's pages: ") + ", ".join(_md_link(x) for x in users)
    return "Read next: " + text + "."


def document(ix: dict) -> List[dict]:
    """The index as the blocks of ``doc``."""
    D = docmod
    blocks: List[dict] = [D.heading(1, f"INDEX — {ix['project']} — iteration {ix['iteration']}"),
                          D.para(f"What an agent reads first. Built {ix['built_at']}; the build of {ix['iteration']}: {ix['build_text']}."),
                          D.para(read_next(ix["surfaces"]))]
    blocks += [D.heading(2, "Attention"), D.raw(ix["attention"]), D.heading(2, "Checks"), D.raw(ix["checks"])]
    blocks.append(D.heading(2, "Data (D)"))
    rows = [[f"`{x['id']}`", x["stage"], x["role"], x.get("state") or ("yes" if x["exists"] else "no"), x["rows"] or "—", x["expected"], _md_link(x["figure"])] for x in ix["data"]]
    blocks.append(D.table(["Product", "Stage", "Role", "Exists", "Rows", "Expected properties", "Figure"], rows) if rows else D.para("No data product is declared."))
    if ix["flow"]:
        marks = "; ".join(f"{m['element']}: {m['label']} ({m['reason']})" for m in ix["flow"]["marked"]) or "no mark"
        blocks.append(D.para(f"Flow of events through the stages: {_md_link(ix['flow']['figure'])} — marked: {marks}"))
    blocks.append(D.heading(2, "Results (R)"))
    rows = [[f"`{x['id']}`", f"{x['verdict']} ({x['reason']})", x["eye"], x["d"], x["now"], ", ".join(_md_link(f) for f in x["figures"]) or "—"] for x in ix["results"]]
    blocks.append(D.table(["Parameter", "Computed verdict", "Eye", "d", "Now", "Figures"], rows))
    blocks.append(D.heading(2, "Progress (P)"))
    p = ix["progress"]
    steps_text, owners_text, questions_text = progress_texts(ix)
    items = ["**Steps:** " + steps_text,
             "**Open blockers by owner:** " + owners_text,
             "**Open questions:** " + questions_text,
             "**Probes:** " + (", ".join(_md_link(x) for x in p["probes"]) or "none"),
             "**Process figures:** " + (", ".join(_md_link(x) for x in p["process"]) or "none")]
    blocks.append(D.bullets(items))
    blocks.append(D.heading(2, "Commands"))
    blocks.append(D.bullets([f"{c['command']}: {c['what']}" for c in ix["commands"]]))
    return blocks


def render_markdown(ix: dict) -> str:
    return docmod.to_markdown(document(ix))


def _write_index(project, ix: dict) -> dict:
    """``INDEX.md`` and ``index.json``, linking the surfaces that exist now (so: written after the pages)."""
    ix["surfaces"] = [{"label": name, "path": name} for name in SURFACES if _exists(project, name)]
    io.atomic_write_text(project.out_dir / "INDEX.md", render_markdown(ix))
    io.write_json(project.out_dir / "index.json", ix)
    return ix


def build_index(project, products, watch, card: dict, status: dict) -> dict:
    """Write the HTML pages, then ``INDEX.md`` and ``index.json`` (last, so that the surfaces it links exist); returns the index data."""
    from . import pages

    ix = gather(project, products, watch, card, status)
    pages.build_pages(project, products, watch, card, status, ix)
    return _write_index(project, ix)


def refresh(project, products, watch, card: Optional[dict], status: dict, *, with_pages: bool = True) -> List[str]:
    """The pages made from the status follow it when it is rebuilt without a build (a command that wrote a ledger, ``viz status``): ``status.html``
    and ``index.html`` are written again (``with_pages``), then ``INDEX.md`` and ``index.json``. A figure that a build did not draw — a probe's
    F3, drawn by ``viz probe run`` — gets its page too (the index links it), and so does any figure that has none. Returns the names written,
    relative to ``viz/out/`` (the figure pages are not listed): none before the first build of this version (no scorecard, or no pages to
    follow), when there is nothing to refresh."""
    if not card or not (project.out_dir / "index.html").is_file():
        return []
    from . import pages

    ix = gather(project, products, watch, card, status)
    written: List[str] = []
    if with_pages:
        pg = pages.Pages(project, products, watch, card, status, ix)
        pg.status_page()
        pg.index_page()
        for f in pg.figs:
            if f.family == "F3" or not (project.out_dir / f.page).is_file():
                pg.figure_page(f)
        written += ["status.html", "index.html"]
    _write_index(project, ix)
    return written + ["INDEX.md", "index.json"]
