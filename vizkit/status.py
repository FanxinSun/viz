"""The status page (plan section 6A, D16; steps 3-4 and 4-0): ``viz/out/STATUS.md`` and ``viz/out/status.json``, the user's entry point.

One page, built from the ledgers and the latest snapshot at every ``viz build`` (``viz status`` rebuilds it without building and prints
it), in a fixed order that answers four questions:

1. **Where we are**: the current step and its state; the open iteration; the question under test (the open iteration's own, others
   "also under test"); what the newest build of the open iteration did, in words; the last closed iteration (verdict counts, reason,
   and the failing checks if it was closed with them); and the decisions asked of the user: every open blocker the user owns, in the
   board's order;
2. **What still disagrees**: the residual list, the parameters worse, unexpected or still outside (each since when), what cannot be
   judged now, the eye-computation disagreements (live ones and every open blocker for one, of any iteration), the open questions;
3. **What progressed** since the previous status (named by its iteration and time): steps closed, opened, sent back or blocked;
   iterations run; the probes run; the data products the steps wrote; compute per step where it is over its approval, and in total;
   inputs present; and, for the whole project, the burn-up numbers;
4. **What is blocked**: the blocker board (the user's first, the oldest first), and below it what was resolved since the previous status;
5. the **instrument panel**: the image of ``F2-panel`` and a count per verdict.

The page is made once, as the blocks of ``doc`` (the words of every surface are written in one place): ``STATUS.md`` renders them
here, ``status.html`` and the PDF render the same blocks, and ``status.json`` is the structure they are made from, so no two surfaces
differ. Each build also keeps what it saw in ``viz/out/status-history/<timestamp>.json``, which is the "previous status" of the next
build's page; ``viz status`` and the commands that write a ledger keep the baseline of the page they rebuild (``previous_record``), so
printing the page again does not change what progressed. A page is **stale** when a snapshot, a ledger or a product has changed since
it was built outside viz; ``viz status`` and ``viz check`` say so.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, Optional

from . import blockers as blockers_mod
from . import doc as docmod
from . import eye as eyemod
from . import io, iterations, ledgers, questions as questions_mod, scorecard, steps as steps_mod
from .products import ProductSet
from .text import format_d

SECTIONS = (("where", "Where we are"), ("disagree", "What still disagrees"), ("progress", "What progressed"), ("blocked", "What is blocked"),
            ("panel", "The instrument panel"))
LEDGERS = ("iterations", "eye", "steps", "questions", "blockers", "probes")
PANEL_FIGURE = "figures/F2-panel.png"
STALE = "STATUS.md is stale"
FIRST_STATUS = "none: this is the first, so everything is new"


# --------------------------------------------------------------------------------------------------------------
# what the page is built from

def ledger_paths(project) -> Dict[str, Path]:
    return {"iterations": project.iterations_path, "eye": project.eye_path, "steps": project.steps_path, "questions": project.questions_path,
            "blockers": project.blockers_path}


def _hash(path: Path) -> Optional[str]:
    return io.sha256_file(path) if path.is_file() else None


def _hash_dir(path: Path) -> Optional[str]:
    """One hash for all the files of a directory (the probes' ledgers), or None when there are none."""
    files = sorted(p for p in path.glob("*.yaml")) if path.is_dir() else []
    return io.sha256_lines([f"{p.name}:{io.sha256_file(p)}" for p in files]) if files else None


def load_card(project) -> Optional[dict]:
    """The scorecard of the last build (None before the first build)."""
    path = project.out_dir / "scorecard.json"
    return json.loads(io.read_text_input(path)) if path.is_file() else None


def _history_key(path: Path) -> tuple:
    m = re.fullmatch(r"(.*?)(?:-(\d+))?", path.stem)
    return (m.group(1), int(m.group(2) or 1))


def history_files(project) -> List[Path]:
    d = project.status_history_dir
    return sorted((p for p in d.glob("*.json")), key=_history_key) if d.is_dir() else []


def previous_status(project, *, rebuilding: bool = False) -> tuple:
    """``(name, record)`` of the status a page is read against (its "previous status"), ``(None, None)`` when there is none.

    A build reads against what the newest build saw. ``viz status`` and the commands that write a ledger rebuild the page without
    building, so they keep the baseline of the page they replace (``status.json: previous_record``): printing the page again changes
    nothing, and what progressed since that baseline includes whatever the ledgers have done since the build. Only the next build moves
    the baseline."""
    files = history_files(project)
    if rebuilding and (project.out_dir / "status.json").is_file():
        name = json.loads((project.out_dir / "status.json").read_text(encoding="utf-8")).get("previous_record")
        if name is None:
            return None, None  # the page on disk was the first: everything has been new since the start
        kept = next((p for p in files if p.stem == name), None)
        if kept is not None:
            return name, json.loads(kept.read_text(encoding="utf-8"))
    return (files[-1].stem, json.loads(files[-1].read_text(encoding="utf-8"))) if files else (None, None)


def basis_ledgers(project) -> dict:
    """The newest snapshot and every ledger, by hash: the part of ``basis`` that needs no product (and no project code: ``viz all`` reads it)."""
    records = iterations.load_iterations(project)
    newest = next((r for r in reversed(records) if iterations.snapshot_path(project, r["id"]).is_file()), None)
    snap = None if newest is None else {"iteration": newest["id"], "sha256": _hash(iterations.snapshot_path(project, newest["id"]))}
    ledgers_now = {k: _hash(p) for k, p in ledger_paths(project).items()}
    ledgers_now["probes"] = _hash_dir(project.probe_ledger_dir)
    return {"snapshot": snap, "ledgers": ledgers_now}


def basis(project, products) -> dict:
    """What the page was built from: the newest snapshot, every ledger, every product, by hash."""
    return {**basis_ledgers(project), "products": ProductSet.for_project(project, products).all_hashes()}


def ledger_differences(old: dict, now: dict) -> List[str]:
    """What changed in the newest snapshot and the ledgers between two bases (the words of ``staleness``)."""
    why: List[str] = []
    a, b = old.get("snapshot"), now["snapshot"]
    if a != b:
        why.append("the newest snapshot changed" + (f" ({b['iteration']})" if b else ""))
    for k in LEDGERS:
        if (old.get("ledgers") or {}).get(k) != now["ledgers"][k]:
            why.append(f"the {k} ledger changed")
    return why


def staleness(project, products) -> List[str]:
    """Why the page on disk is stale ([] when it is fresh or there is none): the snapshot, the ledgers or the products changed since it
    was built."""
    path = project.out_dir / "status.json"
    if not path.is_file():
        return []
    old = json.loads(path.read_text(encoding="utf-8")).get("basis") or {}
    now = basis(project, products)
    why = ledger_differences(old, now)
    changed = sorted(pid for pid in set(now["products"]) | set(old.get("products") or {}) if (old.get("products") or {}).get(pid) != now["products"].get(pid))
    if changed:
        why.append(f"product{'s' if len(changed) != 1 else ''} {', '.join(changed[:5])}{' ...' if len(changed) > 5 else ''} changed")
    return why


# --------------------------------------------------------------------------------------------------------------
# gathering

def _counts(snapshot_counts: Optional[dict]) -> str:
    return "—" if snapshot_counts is None else iterations.counts_text(snapshot_counts)


def _closed_counts(project, rec: dict) -> Optional[dict]:
    try:
        return iterations.verdict_counts(iterations.load_snapshot(project, rec))
    except Exception:  # noqa: BLE001 - an altered or missing snapshot is reported by the commands that read it; the page goes on
        return None


def _blocker_row(b: dict, today) -> dict:
    blocks = "; ".join(f"{k}: {', '.join(v)}" for k, v in b["blocks"].items() if v)
    return {"id": b["id"], "what": b["what"], "blocks": blocks or None, "kind": b["kind"], "owner": b["owner"], "age_days": blockers_mod.age_days(b, today),
            "age_basis": b["since_basis"], "since": b["since"], "unblocks_by": b["unblocks_by"], "note": b["note"], "plan_point": b["plan_point"],
            "auto": b["auto"], "source": b["source"]}


def _build_state(card: Optional[dict], iid: str) -> Optional[dict]:
    """What the newest build of the open iteration did (None: it has not been built): its exit status as ``viz build`` gave it, the
    failing checks by name and place, the values that are unknown."""
    if not card or card["header"]["iteration"] != iid:
        return None
    fails = [c for c in card["checks"] if c["severity"] == "fail"]
    unknown = [r["id"] for r in card["parameters"] if r["verdict"] == "unknown"]
    return {"exit": 3 if fails else (2 if unknown else 0), "failing": [{"check": c["check"], "where": c["where"]} for c in fails],
            "warnings": sum(1 for c in card["checks"] if c["severity"] == "warn"), "unknown": unknown, "built_at": card["header"]["built_at"]}


def build_text(b: dict) -> str:
    """The build in words: ``exit 3 (a check failed): non_finite on parameter noise_level; 1 value unknown (noise_level)``."""
    head = {3: "exit 3 (a check failed)", 2: "exit 2 (some values are unknown)", 0: "exit 0 (no check failed, no value unknown)"}[b["exit"]]
    parts = []
    if b["failing"]:
        parts.append(", ".join(f"{c['check']} on {c['where']}" for c in b["failing"]))
    if b["unknown"]:
        parts.append(f"{len(b['unknown'])} value{'s' if len(b['unknown']) != 1 else ''} unknown ({', '.join(b['unknown'])})")
    if b["warnings"]:
        parts.append(f"{b['warnings']} warning{'s' if b['warnings'] != 1 else ''}")
    return head + (": " + "; ".join(parts) if parts else "")


def _probe_runs_since(project, previous: Optional[dict]) -> List[dict]:
    """The probe runs the ledgers hold beyond those the previous status had counted: id, knob, values, the values outside, those that failed."""
    from . import probes as probes_mod

    seen = (previous or {}).get("probe_runs", {})
    out: List[dict] = []
    d = project.probe_ledger_dir
    for path in sorted(d.glob("*.yaml")) if d.is_dir() else []:
        runs = probes_mod.load_runs(project, path.stem)
        for rec in runs[seen.get(path.stem, 0):]:
            values = [v["value"] for v in rec["values"]]
            outside = [v["value"] for v in rec["values"] if any(p.get("within") is False for p in v["params"].values())]
            failed = [v["value"] for v in rec["values"] if v["status"] != "ok"]
            out.append({"id": path.stem, "knob": rec["knob"], "values": [probes_mod.value_text(v) for v in values],
                        "outside": [probes_mod.value_text(v) for v in outside], "failed": [probes_mod.value_text(v) for v in failed], "run_at": str(rec["run_at"])})
    return out


def gather(project, products, watch, card: Optional[dict], previous: Optional[dict], previous_name: Optional[str] = None) -> dict:
    """The page as plain data. ``card`` is the scorecard of the last build (or None), ``previous`` the status it is read against (or None;
    ``previous_name`` is the name of its history record)."""
    today = blockers_mod.today_date()
    records = iterations.load_iterations(project)
    step_rows = steps_mod.load_steps(project)
    qs = questions_mod.load_questions(project)
    blks = blockers_mod.load_blockers(project)
    eye_ledger = eyemod.load_eye(project)
    open_rec = iterations.open_record(records)
    closed = [r for r in records if r["closed"] is not None]
    last = closed[-1] if closed else None
    qby = {q["id"]: q for q in qs}
    board = blockers_mod.board(blks, today)

    # 1. where we are
    open_it = None
    under_test = None
    if open_rec is not None:
        qtext = open_rec["question"]
        q = qby.get(qtext)
        built = bool(card and card["header"]["iteration"] == open_rec["id"])
        open_it = {"id": open_rec["id"], "hypothesis": " ".join(open_rec["hypothesis"].split()), "question": qtext,
                   "targets": list(open_rec["targets"]), "targets_outcome": card["header"]["targets_outcome"] if built else None, "built": built,
                   "build": _build_state(card, open_rec["id"])}
        if qtext:  # the question under test is the open iteration's own (C14)
            under_test = ({"id": q["id"], "question": q["question"], "state": q["state"], "in_ledger": True} if q is not None
                          else {"id": None, "question": qtext, "state": None, "in_ledger": False})
    also = [{"id": q["id"], "question": q["question"], "state": q["state"]} for q in ledgers.by_id(qs)
            if q["state"] == "under_test" and (under_test is None or q["id"] != under_test["id"])]
    where = {
        "current_steps": [{"id": r["id"], "title": r["title"], "status": r["status"], "opened": r["opened"], "parent": r["parent"]}
                          for r in ledgers.by_id(step_rows) if r["status"] in steps_mod.ACTIVE],
        "steps_in_ledger": len(step_rows),
        "open_iteration": open_it,
        "question_under_test": under_test,
        "also_under_test": also,
        "last_closed": None if last is None else {"id": last["id"], "closed": last["closed"], "verdict_counts": _closed_counts(project, last), "reason": last["reason"],
                                                  "failing_checks": list(last.get("failing_checks") or [])},
        "decisions_for_user": [_blocker_row(b, today) for b in board if b["owner"] == "user"],  # every blocker the user owns, in the board's order
    }
    documents = [{"name": name, "path": project.rel(path)} for name, path in (("brief", project.out_dir / "brief.pdf"), ("primer", project.out_dir / "primer.pdf"), ("decisions", project.out_dir / "decisions.pdf"))
                 if path.is_file()]
    if documents:  # steps 6-0-4 and 6-0-5: the page links the brief, the primer and the decisions PDF when they exist (no key when there are none, so a project without them is unchanged)
        where["documents"] = documents

    # 2. what still disagrees
    rows = card["parameters"] if card else []
    iid = card["header"]["iteration"] if card else None
    residuals = sorted(card["residuals"] if card else [], key=lambda r: (not r["available"], -(io.dec_float(r["chi2ndf"]) or 0.0) if r["available"] else 0.0))
    params = []
    for r in rows:
        if r["verdict"] in ("worse", "unexpected") or r["attention"] == "still_outside":
            since = r["outside_since"] if r["still_outside"] and r["outside_since"] else iid
            params.append({"id": r["id"], "verdict": r["verdict"], "reason": r["reason"], "since": since, "d": r["d"], "expected": r["expected"],
                           "still_outside": r["still_outside"], "outside_since": r["outside_since"]})
    live_eye: Dict[tuple, dict] = {}
    for r in rows:
        looks = eyemod.eye_for(eye_ledger, r["id"], iid) if iid else []
        if eyemod.disagrees(r["verdict"], looks):
            live_eye[(r["id"], iid)] = {"param": r["id"], "iteration": iid, "computed": r["verdict"], "eye": [{"verdict": e["verdict"], "by": e["by"]} for e in looks],
                                        "blocker": None, "note": None}
    for b in blks:  # every open blocker for a disagreement stays on the page, of any iteration, until someone resolves it (C12, C15)
        c = b["cause"] or {}
        if b["auto"] and not b["resolved"] and c.get("family") == "eye":
            key = (c["param"], c["iteration"])
            entry = live_eye.setdefault(key, {"param": c["param"], "iteration": c["iteration"], "computed": c["computed"],
                                              "eye": [{"verdict": v, "by": None} for v in c["eye"]], "blocker": None, "note": None})
            entry["blocker"], entry["note"] = b["id"], b["note"]
    ps_now = ProductSet.for_project(project, products)
    sealed_by_step: Dict[str, List[dict]] = {}
    for prod in products:  # C37: what is sealed, until which step; nothing of it is read to say so
        until = ps_now.sealed_until(prod.id)
        if until is not None:
            sealed_by_step.setdefault(until, []).append({"id": prod.id, "state": "not produced yet" if not ps_now.readability(prod.id)[0] else "present, not opened",
                                                         "read_by": [q.id for q in watch if prod.id in q.uses_products]})
    disagree = {
        "iteration": iid,
        "residuals": [dict(r, text=scorecard.residual_line(r)) for r in residuals],
        "parameters": params,
        "outside_not_judged": [{"id": r["id"], "since": r["outside_since"] or iid, "d": r["d"], "expected": r["expected"]} for r in rows if r.get("outside_not_judged")],  # C32
        "sealed": [{"step": step, "products": sealed_by_step[step]} for step in sorted(sealed_by_step)],  # C37
        "unjudged": [{"id": r["id"], "verdict": r["verdict"], "reason": r["reason"], "detail": r["detail"]} for r in rows if r["verdict"] == "unknown"],
        "eye_disagreements": sorted(live_eye.values(), key=lambda e: (e["param"], e["iteration"])),
        "questions": [{"id": q["id"], "state": q["state"], "question": q["question"], "evidence": q["evidence"]} for q in ledgers.by_id(qs) if q["state"] in questions_mod.LIVE],
    }

    # 3. what progressed
    prev_steps = (previous or {}).get("steps", {})
    by_new = {"closed": [], "opened": [], "sent_back": [], "blocked": []}
    wrote = []
    for r in ledgers.by_id(step_rows):
        if prev_steps.get(r["id"]) == r["status"]:
            continue
        key = {"closed": "closed", "open": "opened", "running": "opened", "sent_back": "sent_back", "blocked": "blocked"}.get(r["status"])
        if key:
            by_new[key].append({"id": r["id"], "title": r["title"]})
        if r["status"] == "closed" and r["products_written"]:
            wrote.append({"step": r["id"], "products": list(r["products_written"])})
    seen_its = set((previous or {}).get("iterations", []))
    ran = []
    for r in records:
        if r["id"] in seen_its:
            continue
        ran.append({"id": r["id"], "state": "open" if r["closed"] is None else "closed", "verdict_counts": _closed_counts(project, r) if r["closed"] else
                    (card["header"]["verdict_counts"] if card and card["header"]["iteration"] == r["id"] else None), "hypothesis": " ".join(r["hypothesis"].split())})
    used = sum(r["compute_s"]["used"] or 0.0 for r in step_rows)
    approved = sum(r["compute_s"]["approved"] or 0.0 for r in step_rows)
    overruns = [{"step": r["id"], "approved_s": r["compute_s"]["approved"], "used_s": r["compute_s"]["used"], "over_s": r["compute_s"]["used"] - r["compute_s"]["approved"]}
                for r in ledgers.by_id(step_rows) if r["compute_s"]["approved"] is not None and r["compute_s"]["used"] is not None
                and r["compute_s"]["used"] > r["compute_s"]["approved"]]
    ps = ps_now
    inputs = [p for p in products if p.role == "input"]
    missing = [p.id for p in inputs if not ps.exists(p.id)]
    stats = steps_mod.process_stats(step_rows, blks, qs)
    progress = {
        "since": None if previous is None else previous["built_at"],
        "since_iteration": None if previous is None else previous.get("iteration"),
        "steps": by_new,
        "iterations": ran,
        "probes": _probe_runs_since(project, previous),
        "products_written": wrote,
        "compute": {"used_s": used, "approved_s": approved, "over_s": sum(o["over_s"] for o in overruns), "overruns": overruns},
        "downloads_bytes": sum(r["downloads_bytes"] or 0 for r in step_rows),
        "inputs": {"declared": len(inputs), "present": len(inputs) - len(missing), "missing": missing},
        "burnup": {**{k: int(v) for k, v in stats.items() if k.startswith(("steps_", "passes_"))}, "iterations_closed": len(closed),
                   "steps_planned": sum(r["status"] == "planned" for r in step_rows), "steps_retired": sum(r["status"] == "retired" for r in step_rows),
                   "questions": {s: sum(1 for q in qs if q["state"] == s) for s in questions_mod.STATES if any(q["state"] == s for q in qs)},
                   "blockers_open": len(board), "blockers_resolved": sum(1 for b in blks if b["resolved"])},
    }

    # 4. what is blocked
    seen_resolved = set((previous or {}).get("blockers_resolved", []))
    blocked = {
        "board": [_blocker_row(b, today) for b in board],
        "plan_behind": _plan_behind(project, blks),
        "resolved_since": [{"id": b["id"], "what": b["what"], "resolved": b["resolved"], "resolution": b["resolution"], "owner": b["owner"], "kind": b["kind"]}
                           for b in ledgers.by_id(blks) if b["resolved"] and b["id"] not in seen_resolved],
    }

    # 5. the instrument panel
    panel = {"figure": PANEL_FIGURE, "exists": (project.out_dir / PANEL_FIGURE).is_file(), "iteration": iid,
             "verdict_counts": card["header"]["verdict_counts"] if card else None}
    return {"project": project.name, "built_at": io.now_iso(), "iteration": iid, "previous_status": None if previous is None else previous["built_at"],
            "previous_record": previous_name, "where": where, "disagree": disagree, "progress": progress, "blocked": blocked, "panel": panel,
            "basis": basis(project, products)}


def _plan_behind(project, blks: List[dict]) -> List[dict]:
    """C27: a declared blocker that tracks a plan point is resolved, and the plan document still lists the point as open. The line says the
    document lags the ledger; it raises no blocker and changes no exit code, and it goes when the document closes or retires the point."""
    doc = blockers_mod.plan_doc_path(project)
    if doc is None or not doc.is_file():
        return []
    still_open = {p["id"] for p in blockers_mod.open_points(doc)}
    found = [{"point": b["plan_point"], "blocker": b["id"], "resolved": str(b["resolved"])[:10]}
             for b in blks if not b["auto"] and b["plan_point"] and b["resolved"] and b["plan_point"] in still_open]
    return sorted(found, key=lambda x: (x["point"], x["blocker"]))


def history_record(status: dict, project) -> dict:
    """What the next page's "since the previous status" needs of this one."""
    from . import probes as probes_mod

    step_rows = steps_mod.load_steps(project)
    d = project.probe_ledger_dir
    return {"built_at": status["built_at"], "iteration": status["iteration"], "steps": {r["id"]: r["status"] for r in step_rows},
            "iterations": [r["id"] for r in iterations.load_iterations(project)],
            "blockers_resolved": [b["id"] for b in blockers_mod.load_blockers(project) if b["resolved"]],
            "questions": {q["id"]: q["state"] for q in questions_mod.load_questions(project)},
            "probe_runs": {p.stem: len(probes_mod.load_runs(project, p.stem)) for p in (sorted(d.glob("*.yaml")) if d.is_dir() else [])},
            "compute_used_s": status["progress"]["compute"]["used_s"]}


# --------------------------------------------------------------------------------------------------------------
# the page, as blocks

def _days(n: int) -> str:
    return f"{n} day{'s' if n != 1 else ''}"


def _age(x: dict) -> str:
    return _days(x["age_days"]) + (f", {x['age_basis']}" if x["age_basis"] else "")


def _blocker_line(b: dict) -> str:
    owner = {"user": "the user", "agent": "an agent", "external": "someone outside"}[b["owner"]]
    text = f"**{b['id']}** ({b['kind']}, {owner}, {_age(b)}): {b['what']}"
    if b["blocks"]:
        text += f" — blocks {b['blocks']}"
    if b["plan_point"]:
        text += f" — plan point {b['plan_point']}"
    if b["note"]:
        text += f" — {b['note']}"
    if b["unblocks_by"]:
        text += f" — unblocked by: {b['unblocks_by']}"
    return text


def _ids(items: List[dict]) -> str:
    return ", ".join(f"{i['id']} ({i['title']})" if i.get("title") else i["id"] for i in items)


def _bytes(n: int) -> str:
    for unit in ("B", "kB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return f"{n:g} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1000.0
    return f"{n} B"


def _failing_text(failing: List[dict]) -> str:
    return "; ".join(f"{c['check']} on {c['where']}" for c in failing)


def document(s: dict) -> List[dict]:
    """The status page as the blocks of ``doc``: what every surface renders."""
    w, d, g, b, pn = s["where"], s["disagree"], s["progress"], s["blocked"], s["panel"]
    D = docmod
    blocks: List[dict] = [
        D.heading(1, f"STATUS — {s['project']} — built {s['built_at']}"),
        D.para(f"Built from the ledgers and the latest snapshot ({s['iteration'] or 'none yet'}). It is refreshed by every `viz build` and by every viz command that "
               "writes a ledger; after a change made outside viz it is stale: `viz status` rebuilds it and says so."),
    ]
    # 1
    blocks.append(D.heading(2, f"1. {SECTIONS[0][1]}"))
    items: List[object] = []
    if w["current_steps"]:
        items.append("**Current step:** " + "; ".join(f"{r['id']} — {r['title']} ({r['status']}" + (f", since {r['opened'][:10]}" if r["opened"] else "") + ")" for r in w["current_steps"]))
    else:
        items.append("**Current step:** no step is open" + ("" if w["steps_in_ledger"] else " (the steps ledger is empty)"))
    oi = w["open_iteration"]
    if oi is None:
        items.append("**Open iteration:** none")
    else:
        tg = "none declared"
        if oi["targets"]:
            tg = ", ".join(f"{t['param']}: {t['verdict']}" + (f" — {t['outcome']}" if t["prediction"] else "") for t in oi["targets_outcome"]) if oi["targets_outcome"] else \
                f"{', '.join(oi['targets'])} (not built yet)"
        items.append(f"**Open iteration:** {oi['id']} — {oi['hypothesis']}; targets: {tg}")
    qt = w["question_under_test"]
    if qt is not None:
        items.append("**Question under test:** " + (f"{qt['id']} ({qt['state']}) — {qt['question']}" if qt["in_ledger"] else f"{qt['question']} (named by the open iteration; not in the questions ledger)"))
    else:
        items.append("**Question under test:** " + ("none named by the open iteration" if oi is not None else "none: no iteration is open"))
    if w["also_under_test"]:
        items.append("**Also under test:** " + "; ".join(f"{q['id']} ({q['state']}) — {q['question']}" for q in w["also_under_test"]))
    if oi is not None:
        items.append(f"**Newest build of {oi['id']}:** " + (build_text(oi["build"]) if oi["build"] else "none yet: the iteration has not been built"))
    lc = w["last_closed"]
    if lc is None:
        items.append("**Last closed iteration:** none")
    else:
        items.append(f"**Last closed iteration:** {lc['id']} — {_counts(lc['verdict_counts'])}; reason: {' '.join((lc['reason'] or '—').split())}"
                     + (f"; **closed with failing checks:** {_failing_text(lc['failing_checks'])}" if lc["failing_checks"] else ""))
    if w.get("documents"):
        items.append("**To read first:** " + "; ".join(f"the {x['name']}, `{x['path']}`" for x in w["documents"]))
    head = "**Next decisions asked of the user** (every blocker the user owns, in the board's order):"
    if w["decisions_for_user"]:
        items.append({"text": head, "children": [D.bullets([_blocker_line(x) for x in w["decisions_for_user"]], ordered=True)]})
    else:
        items.append(head + " none")
    blocks.append(D.bullets(items))
    # 2
    blocks.append(D.heading(2, f"2. {SECTIONS[1][1]}"))
    if d["iteration"] is None:
        blocks.append(D.para("No iteration has been built yet, so there is nothing to compare with an expectation."))
    blocks.append(D.para("**Residuals** (curves against their references, the worst χ²/ndf first):" + ("" if d["residuals"] else " none")))
    if d["residuals"]:
        blocks.append(D.table(scorecard.RESIDUAL_HEADER, [scorecard.residual_cells(r) for r in d["residuals"]]))
    blocks.append(D.para("**Parameters worse, unexpected or still outside their expectation:**" + ("" if d["parameters"] else " none")))
    if d["parameters"]:
        lines = []
        for x in d["parameters"]:
            dist = "" if x["d"] is None else f", d = {format_d(x['d'])}"
            label = "still outside" if x["verdict"] == "unchanged" else x["verdict"]
            lines.append(f"`{x['id']}` — {label} ({x['reason']}) since {x['since']}{dist}; expected {x['expected']}")
        blocks.append(D.bullets(lines))
    if d.get("outside_not_judged"):  # C32: shown, not judged; the line is there only when a parameter is in this state
        blocks.append(D.para("**Outside an expectation, not judged** (no significance rule set):"))
        blocks.append(D.bullets([f"`{x['id']}` — outside its expectation since {x['since']}"
                                 + ("" if x["d"] is None else f", d = {format_d(x['d'])}")
                                 + f"; expected {x['expected']}; a significance rule, set with the user, would have it judged" for x in d["outside_not_judged"]]))
    blocks.append(D.para("**Cannot be judged now:**" + ("" if d["unjudged"] else " none")))
    if d["unjudged"]:
        blocks.append(D.bullets([f"`{x['id']}` — {x['verdict']} ({x['reason']})" + (f": {x['detail']}" if x.get("detail") else "") for x in d["unjudged"]]))  # C29: its detail, as the Attention block says it
    if d.get("sealed"):  # C37: the line is there only when a product is sealed
        blocks.append(D.para("**Sealed** (viz never opens these products until their step closes; their parameters are `watch / sealed`):"))
        blocks.append(D.bullets([f"**Sealed until {s['step']}:** " + ", ".join(f"`{x['id']}` ({x['state']}" + (f"; read by {', '.join(f'`{r}`' for r in x['read_by'])}" if x["read_by"] else "") + ")"
                                 for x in s["products"]) for s in d["sealed"]]))
    blocks.append(D.para("**The eye and the computation disagree:**" + ("" if d["eye_disagreements"] else " none")))
    if d["eye_disagreements"]:
        lines = []
        for x in d["eye_disagreements"]:
            said = ", ".join(sorted({e["verdict"] for e in x["eye"]}))
            who = ", ".join(sorted({e["by"] for e in x["eye"] if e["by"]}))
            line = f"`{x['param']}` at {x['iteration']} — eye {said}, computed {x['computed']}" + (f" ({who})" if who else "")
            if x["blocker"]:
                line += f"; blocker {x['blocker']} is open" + (f" ({x['note']})" if x["note"] else "")
            lines.append(line)
        blocks.append(D.bullets(lines))
    blocks.append(D.para("**Open questions** (open and under test, with the evidence so far):" + ("" if d["questions"] else " none")))
    if d["questions"]:
        lines = []
        for q in d["questions"]:
            ev = "; ".join(f"{k}: {', '.join(q['evidence'][k])}" for k in questions_mod.EVIDENCE_KINDS if q["evidence"].get(k)) or "none yet"  # (a fixed order: status.json is read back sorted)
            lines.append(f"**{q['id']}** ({q['state']}) — {q['question']} — evidence: {ev}")
        blocks.append(D.bullets(lines))
    # 3
    blocks.append(D.heading(2, f"3. {SECTIONS[2][1]}"))
    named = FIRST_STATUS if g["since"] is None else (f"the build of {g['since_iteration']}, {g['since']}" if g["since_iteration"] else g["since"])
    blocks.append(D.para(f"Since the previous status ({named}):"))
    lines = []
    any_step = False
    for key, word in (("closed", "closed"), ("opened", "opened"), ("sent_back", "sent back"), ("blocked", "blocked")):
        if g["steps"][key]:
            any_step = True
            lines.append(f"**Steps {word}:** {_ids(g['steps'][key])}")
    if not any_step:
        lines.append("**Steps:** none opened, closed, sent back or blocked")
    if g["iterations"]:
        for it in g["iterations"]:
            lines.append(f"**Iteration {it['id']}** ({it['state']}): {it['hypothesis']} — {_counts(it['verdict_counts'])}")
    else:
        lines.append("**Iterations run:** none")
    if g["probes"]:
        for p in g["probes"]:
            lines.append(f"**Probe {p['id']}:** {len(p['values'])} value{'s' if len(p['values']) != 1 else ''} of {p['knob']} ({', '.join(p['values'])}), "
                         + (f"outside at {', '.join(p['outside'])}" if p["outside"] else "none outside")
                         + (f"; {len(p['failed'])} failed ({', '.join(p['failed'])})" if p["failed"] else ""))
    else:
        lines.append("**Probes run:** none")
    lines.append("**Data products the steps wrote:** " + ("; ".join(f"{x['step']}: {', '.join(x['products'])}" for x in g["products_written"]) or "none recorded"))
    c = g["compute"]
    over = ("; over its approval: " + "; ".join(f"{o['step']}: {o['used_s']:g} s of {o['approved_s']:g} s, {o['over_s']:g} s over" for o in c["overruns"])) if c["overruns"] else ""
    lines.append(f"**Compute:** {c['used_s']:g} s used of {c['approved_s']:g} s approved in all{over}; **downloads** recorded: {_bytes(g['downloads_bytes'])}")
    i = g["inputs"]
    lines.append(f"**Inputs:** {i['present']} of {i['declared']} declared present" + (f" (missing: {', '.join(i['missing'])})" if i["missing"] else ""))
    bu = g["burnup"]
    states = ", ".join(f"{n} {word}" for n, word in ((bu["steps_open"], "open"), (bu["steps_blocked"], "blocked"), (bu["steps_sent_back"], "sent back"),
                                                      (bu.get("steps_planned", 0), "planned")) if n)  # (C29: every state that has steps)
    retired = f"{bu['steps_retired']} retired, not counted" if bu.get("steps_retired") else ""
    inside = ", ".join(x for x in (states, retired) if x)
    lines.append(f"**The whole project:** {bu['steps_closed']} of {bu['steps_total']} steps closed" + (f" ({inside})" if inside else "") + ", "
                 f"{bu['passes_total']} passes, {bu['iterations_closed']} iterations closed; questions: " + (", ".join(f"{k} {bu['questions'][k]}" for k in questions_mod.STATES if k in bu["questions"]) or "none")
                 + f"; blockers: {bu['blockers_open']} open, {bu['blockers_resolved']} resolved")
    blocks.append(D.bullets(lines))
    # 4
    blocks.append(D.heading(2, f"4. {SECTIONS[3][1]}"))
    if b["board"]:
        rows = []
        for x in b["board"]:
            blocks_cell = "; ".join(p for p in (x["blocks"], f"plan point {x['plan_point']}" if x["plan_point"] else None) if p) or "—"
            rows.append([x["id"], x["what"], blocks_cell, x["kind"], x["owner"], f"{x['age_days']}" + (f" ({x['age_basis']})" if x["age_basis"] else ""),
                         "; ".join(p for p in (x["note"], x["unblocks_by"]) if p) or "—"])
        blocks.append(D.table(["Blocker", "What", "Blocks", "Kind", "Owner", "Age (days)", "Unblocked by"], rows))
    else:
        blocks.append(D.para("Nothing is blocked."))
    for x in b.get("plan_behind", []):  # (a status.json written before C27 has none)
        blocks.append(D.para(f"**The plan document is behind the ledger:** it still lists {x['point']} as open; {x['blocker']} was resolved on {x['resolved']}."))
    blocks.append(D.para("**Resolved since the previous status:**" + ("" if b["resolved_since"] else " none")))
    if b["resolved_since"]:
        blocks.append(D.bullets([f"**{x['id']}** ({x['kind']}, {x['owner']}), resolved {x['resolved']}: {x['what']} — {x['resolution']}" for x in b["resolved_since"]]))
    # 5
    blocks.append(D.heading(2, f"5. {SECTIONS[4][1]}"))
    if pn["exists"]:
        blocks.append(D.image(pn["figure"], "instrument panel", href="panel.html"))
    else:
        blocks.append(D.para(f"The instrument panel (`{pn['figure']}`) has not been drawn yet: run viz build."))
    counts = pn["verdict_counts"]
    # (in the fixed verdict order, not in the order of the dictionary: status.json is read back with its keys sorted)
    blocks.append(D.para("Verdicts" + (f" at {pn['iteration']}" if pn["iteration"] else "") + ": "
                         + (" · ".join(f"{k} {counts[k]}" for k in iterations.VERDICT_ORDER if k in counts) if counts else "no build yet")))
    return blocks


def render_markdown(s: dict) -> str:
    return docmod.to_markdown(document(s))


# --------------------------------------------------------------------------------------------------------------
# writing

def write_status(project, status: dict) -> str:
    """Write STATUS.md and status.json (one structure, so they cannot differ); returns the Markdown."""
    md = render_markdown(status)
    io.atomic_write_text(project.out_dir / "STATUS.md", md)
    io.write_json(project.out_dir / "status.json", status)
    return md


def write_history(project, status: dict) -> Path:
    """Keep what this build saw as ``viz/out/status-history/<timestamp>.json`` (a second one in the same second gets ``-2``, ``-3`` ...)."""
    stamp = re.sub(r"[^0-9A-Za-z+T-]", "-", status["built_at"])
    d = project.status_history_dir
    path, n = d / f"{stamp}.json", 1
    while path.exists():
        n += 1
        path = d / f"{stamp}-{n}.json"
    io.write_json(path, history_record(status, project))
    return path


def build_status(project, products, watch, card: Optional[dict], *, keep_history: bool) -> tuple:
    """Gather, write the page and, after a build, its history record. Returns (status dict, Markdown)."""
    name, previous = previous_status(project, rebuilding=not keep_history)
    status = gather(project, products, watch, card, previous, name)
    md = write_status(project, status)
    if keep_history:
        write_history(project, status)
    return status, md
