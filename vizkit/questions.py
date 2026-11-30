"""The questions ledger ``viz/ledger/questions.yaml`` (plan section 2, D18; step 3-3): the investigation's questions and their states.

A record: ``id, question, state (open | under_test | supported | refuted | parked | answered), evidence {params, iterations,
figures}, opened, closed, note``. The board of questions is the "current investigation status". Like the steps ledger it records
states and carries no ordering (see ``ledgers``). ``supported``, ``refuted`` and ``answered`` close a question (``closed`` is set);
``open``, ``under_test`` and ``parked`` leave it without a closing date. An iteration names the question it tests with
``viz iter open --question <id>``.
"""

from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional

from . import io, ledgers
from .errors import Refused

STATES = ("open", "under_test", "supported", "refuted", "parked", "answered")
CLOSING = ("supported", "refuted", "answered")
LIVE = ("open", "under_test")
EVIDENCE_KINDS = ("params", "iterations", "figures")
FIELD_ORDER = ("id", "question", "state", "evidence", "opened", "closed", "note")
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


def normalise(rec: dict) -> dict:
    rec = dict(rec)
    for k in ("opened", "closed", "note"):
        rec.setdefault(k, None)
    rec["evidence"] = {k: list((rec.get("evidence") or {}).get(k, [])) for k in EVIDENCE_KINDS}
    return rec


def load_questions(project) -> List[dict]:
    """The records of the questions ledger (none when absent), normalised, in file order (which means nothing)."""
    return [normalise(r) for r in ledgers.read_ledger(project.questions_path, "questions", "question")]


def save_questions(project, records: Iterable[dict]) -> None:
    ledgers.write_ledger(project.questions_path, records, FIELD_ORDER)


def find(records: List[dict], qid: str) -> dict:
    for r in records:
        if r["id"] == qid:
            return r
    raise Refused(f"no question '{qid}' (known: {', '.join(r['id'] for r in ledgers.by_id(records)) or 'none'})")


def add_question(project, qid: str, text: str, *, state: str = "open", note: Optional[str] = None) -> dict:
    if not ID_RE.match(qid or ""):
        raise Refused(f"invalid question id {qid!r}: letters, digits, '_', '.', '-' (not starting with '.' or '-')")
    if not text or not text.strip():
        raise Refused("a question needs its text")
    if state not in STATES:
        raise Refused(f"state must be one of {', '.join(STATES)}, got {state!r}")
    records = load_questions(project)
    if any(r["id"] == qid for r in records):
        raise Refused(f"question '{qid}' exists already")
    rec = normalise({"id": qid, "question": text.strip(), "state": state, "opened": io.now_iso(), "note": note,
                     "closed": io.now_iso() if state in CLOSING else None})
    records.append(rec)
    save_questions(project, records)
    return rec


def set_state(project, qid: str, state: str, note: Optional[str] = None) -> dict:
    if state not in STATES:
        raise Refused(f"state must be one of {', '.join(STATES)}, got {state!r}")
    records = load_questions(project)
    rec = find(records, qid)
    rec["state"] = state
    rec["closed"] = io.now_iso() if state in CLOSING else None
    if note is not None:
        rec["note"] = note
    save_questions(project, records)
    return rec


def add_evidence(project, qid: str, *, params: Iterable[str] = (), iterations: Iterable[str] = (), figures: Iterable[str] = ()) -> dict:
    new = {"params": list(params), "iterations": list(iterations), "figures": list(figures)}
    if not any(new.values()):
        raise Refused("give some evidence: --param, --iteration or --figure")
    records = load_questions(project)
    rec = find(records, qid)
    for kind, items in new.items():
        for item in items:
            if item not in rec["evidence"][kind]:
                rec["evidence"][kind].append(item)
    save_questions(project, records)
    return rec


def start_testing(project, value: Optional[str], iid: str) -> Optional[str]:
    """``viz iter open --question Q``: the question under test is the open iteration's (C14). A question in the ledger that is ``open``
    moves to ``under_test``, and the iteration joins its evidence. Returns the line to print, or None when ``value`` is free text or no
    question of the ledger (nothing is written then)."""
    if value is None or re.search(r"\s", value):
        return None
    records = load_questions(project)
    rec = next((r for r in records if r["id"] == value), None)
    if rec is None:
        return None
    before = rec["state"]
    if before == "open":
        rec["state"] = "under_test"
    added = iid not in rec["evidence"]["iterations"]
    if added:
        rec["evidence"]["iterations"].append(iid)
    if rec["state"] == before and not added:
        return None
    save_questions(project, records)
    moved = f"{before} → under_test" if rec["state"] != before else f"{before}"
    return f"question {rec['id']}: {moved}" + (f"; {iid} added to its evidence" if added else "")


def check_reference(project, value: Optional[str]) -> Optional[str]:
    """What ``viz iter open --question`` is given: free text is kept as it is; a single word (no whitespace) that looks like an id has to
    be one, once the project has a questions ledger."""
    if value is None or re.search(r"\s", value):
        return value
    records = load_questions(project)
    if records and not any(r["id"] == value for r in records):
        raise Refused(f"no question '{value}' in the questions ledger (known: {', '.join(r['id'] for r in ledgers.by_id(records))}); "
                      "add it with viz question add, or give the question as text")
    return value


def list_text(records: List[dict]) -> str:
    from .text import table

    rows = [(r["id"], r["state"], r["question"][:70], ", ".join(f"{len(v)} {k}" for k, v in r["evidence"].items() if v) or "—", r["opened"] or "—", r["closed"] or "—")
            for r in ledgers.by_id(records)]
    return table(["id", "state", "question", "evidence", "opened", "closed"], rows) if rows else "the questions ledger is empty"
