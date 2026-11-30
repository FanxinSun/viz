"""The steps ledger ``viz/ledger/steps.yaml`` (plan D8, step 3-2): one record per plan step or sub-step.

A record: ``id, title, parent, status (planned | open | running | sent_back | closed | retired | blocked), status_since (the date of the
last change of status, stamped by every command that changes it), opened, closed, passes, compute_s {approved, used}, downloads_bytes, products_written (product ids), executor, decisions, notes``. The ledger carries **no
ordering** (see ``ledgers``): the writer sorts by id, the validator rejects any key that orders. The only structure is the tree
given by ``parent``.

``viz ledger open|close|set|note|list`` write it; ``viz ledger seed`` proposes records from a project's own plan and progress
documents into a *proposal file* (never into the ledger) and ``viz ledger accept`` merges a reviewed proposal (see ``seed``).
"""

from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional

from . import io, ledgers
from .errors import Refused, ValidationError

STATUSES = ("planned", "open", "running", "sent_back", "closed", "retired", "blocked")
ACTIVE = ("open", "running")
FIELD_ORDER = ("id", "title", "parent", "status", "status_since", "opened", "closed", "passes", "compute_s", "downloads_bytes", "products_written",
               "executor", "decisions", "notes")
LIST_FIELDS = ("products_written", "decisions", "notes")
SETTABLE = ("title", "parent", "status", "status_since", "opened", "closed", "passes", "executor", "downloads_bytes", "products_written", "decisions",
            "compute_s.approved", "compute_s.used")
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


def _normalise(rec: dict) -> dict:
    rec = dict(rec)
    for k in ("parent", "status_since", "opened", "closed", "passes", "downloads_bytes", "executor"):
        rec.setdefault(k, None)
    for k in LIST_FIELDS:
        rec.setdefault(k, [])
    cs = rec.get("compute_s")
    rec["compute_s"] = {"approved": None, "used": None, **(cs or {})}
    return rec


def load_steps(project) -> List[dict]:
    """The records of the steps ledger (none when absent), normalised, in file order (which means nothing), validated: no ordering key,
    the schema, unique ids, every parent present, no parent cycle."""
    path = project.steps_path
    records = [_normalise(r) for r in ledgers.read_ledger(path, "steps", "step")]
    ids = {r["id"] for r in records}
    parents = {r["id"]: r["parent"] for r in records}
    for r in records:
        if r["parent"] is not None and r["parent"] not in ids:
            raise ValidationError(f"{path}: item '{r['id']}': field 'parent': there is no step '{r['parent']}'")
        seen, cur = {r["id"]}, r["parent"]
        while cur is not None:
            if cur in seen:
                raise ValidationError(f"{path}: item '{r['id']}': field 'parent': the parents form a cycle through '{cur}'")
            seen.add(cur)
            cur = parents.get(cur)
    return records


def save_steps(project, records: Iterable[dict]) -> None:
    rows = []
    for r in records:
        r = dict(r)
        cs = r.get("compute_s") or {}
        r["compute_s"] = None if cs.get("approved") is None and cs.get("used") is None else {k: v for k, v in cs.items() if v is not None}
        rows.append(r)
    ledgers.write_ledger(project.steps_path, rows, FIELD_ORDER)


def find_step(records: List[dict], sid: str) -> dict:
    for r in records:
        if r["id"] == sid:
            return r
    raise Refused(f"no step '{sid}' in the steps ledger (known: {', '.join(r['id'] for r in ledgers.by_id(records)) or 'none'})")


def _check_id(sid: str) -> None:
    if not ID_RE.match(sid or ""):
        raise Refused(f"invalid step id {sid!r}: letters, digits, '_', '.', '-' (not starting with '.' or '-')")


def open_step(project, sid: str, *, title: Optional[str] = None, parent: Optional[str] = None, executor: Optional[str] = None,
              compute_approved: Optional[float] = None) -> dict:
    """Open a step: a new record, or a planned one that now starts. Any other existing state is changed with ``set``, not ``open``."""
    _check_id(sid)
    records = load_steps(project)
    existing = next((r for r in records if r["id"] == sid), None)
    if existing is not None and existing["status"] != "planned":
        raise Refused(f"step '{sid}' is {existing['status']}, not planned: change a step's state with viz ledger set {sid} status=...")
    if parent is not None and not any(r["id"] == parent for r in records):
        raise Refused(f"no step '{parent}' to be the parent of '{sid}'")
    rec = existing or _normalise({"id": sid, "title": title or sid, "status": "planned"})
    if existing is None:
        records.append(rec)
    if title:
        rec["title"] = title
    if parent is not None:
        rec["parent"] = parent
    if executor is not None:
        rec["executor"] = executor
    if compute_approved is not None:
        rec["compute_s"]["approved"] = float(compute_approved)
    rec["status"], rec["opened"], rec["status_since"] = "open", io.now_iso(), io.today()
    save_steps(project, records)
    return rec


def close_step(project, sid: str, *, compute_used: Optional[float] = None, passes: Optional[int] = None) -> dict:
    records = load_steps(project)
    rec = find_step(records, sid)
    if rec["status"] in ("planned", "closed", "retired"):
        raise Refused(f"step '{sid}' is {rec['status']}: only an open, running, sent-back or blocked step is closed"
                      + (f" (open it first: viz ledger open {sid})" if rec["status"] == "planned" else ""))
    rec["status"], rec["closed"], rec["status_since"] = "closed", io.now_iso(), io.today()
    if compute_used is not None:
        rec["compute_s"]["used"] = float(compute_used)
    if passes is not None:
        rec["passes"] = int(passes)
    save_steps(project, records)
    return rec


def parse_assignments(items: Iterable[str]) -> Dict[str, object]:
    """``["status=blocked", "passes=2"]`` as ``{"status": "blocked", "passes": 2}``: values are read as YAML scalars (``null`` clears a
    field); a list field takes a comma-separated list. A key that orders is refused with the rule, any other unknown one with the list."""
    out: Dict[str, object] = {}
    for item in items:
        if "=" not in item:
            raise Refused(f"cannot read {item!r}: write key=value")
        key, text = item.split("=", 1)
        key = key.strip()
        if key.lower() in ledgers.FORBIDDEN_KEYS:
            raise Refused(f"the key '{key}' is an ordering: the steps ledger records states and carries no ordering ")
        if key not in SETTABLE:
            raise Refused(f"cannot set '{key}' (settable: {', '.join(SETTABLE)}; use viz ledger note for a note)")
        if key in LIST_FIELDS:
            out[key] = [t.strip() for t in text.split(",") if t.strip()]
        else:
            out[key] = io.load_yaml_text(text)
    return out


def set_fields(project, sid: str, changes: Dict[str, object]) -> dict:
    records = load_steps(project)
    rec = find_step(records, sid)
    for key, value in changes.items():
        if key.startswith("compute_s."):
            if value is not None and not isinstance(value, (int, float)):
                raise Refused(f"{key} must be a number of seconds, got {value!r}")
            rec["compute_s"][key.split(".", 1)[1]] = None if value is None else float(value)
            continue
        if key == "status" and value not in STATUSES:
            raise Refused(f"status must be one of {', '.join(STATUSES)}, got {value!r}")
        if key == "status_since" and value is not None and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(value)):
            raise Refused(f"status_since must be a date, YYYY-MM-DD, got {value!r}")
        if key == "title" and not (isinstance(value, str) and value.strip()):
            raise Refused("a step needs a title")
        if key in ("passes", "downloads_bytes") and value is not None and (not isinstance(value, int) or isinstance(value, bool) or value < 0):
            raise Refused(f"{key} must be a non-negative integer, got {value!r}")
        if key == "parent" and value is not None:
            if not any(r["id"] == value for r in records):
                raise Refused(f"no step '{value}' to be the parent of '{sid}'")
            if value == sid:
                raise Refused("a step cannot be its own parent")
        if key == "status" and value != rec["status"] and "status_since" not in changes:
            rec["status_since"] = io.today()  # every change of status is dated (C13); an explicit status_since in the same command wins
        rec[key] = value if key not in ("opened", "closed", "executor", "parent", "title", "status_since") or value is None else str(value)
    save_steps(project, records)
    load_steps(project)  # a change that made the tree a cycle is refused here, before anyone reads the file
    return rec


def add_note(project, sid: str, text: str) -> dict:
    if not text or not text.strip():
        raise Refused("a note needs text")
    records = load_steps(project)
    rec = find_step(records, sid)
    rec["notes"].append(text.strip())
    save_steps(project, records)
    return rec


# --------------------------------------------------------------------------------------------------------------
# reading the states

def note_tokens(rec: dict) -> Dict[str, str]:
    """The ``kind=<k>`` and ``owner=<o>`` a step's notes state (the newest note that states one wins): what the automatic blocker of
    a blocked or sent-back step is."""
    found: Dict[str, str] = {}
    for note in rec["notes"]:
        for key, value in re.findall(r"\b(kind|owner)=([A-Za-z_]+)", note):
            found[key] = value
    return found


def tree(records: List[dict]) -> List[tuple]:
    """``[(record, depth)]``: parents before their children, siblings sorted by id. This is a layout, not an order of execution."""
    kids: Dict[Optional[str], List[dict]] = {}
    for r in ledgers.by_id(records):
        kids.setdefault(r["parent"], []).append(r)
    out: List[tuple] = []

    def walk(parent: Optional[str], depth: int) -> None:
        for r in kids.get(parent, []):
            out.append((r, depth))
            walk(r["id"], depth + 1)

    walk(None, 0)
    return out


def process_stats(records: List[dict], blockers: List[dict], questions: List[dict]) -> Dict[str, float]:
    """The process statistics that ``proc.<stat>`` parameters read (plan D8, step 3-2): counts of steps by state (a retired step is not
    counted in ``steps_total``), round-trips, compute, open blockers and open questions."""
    live = [r for r in records if r["status"] != "retired"]
    both = [(r["compute_s"]["approved"], r["compute_s"]["used"]) for r in records if r["compute_s"]["approved"] is not None and r["compute_s"]["used"] is not None]
    open_blockers = [b for b in blockers if not b.get("resolved")]
    return {
        "steps_total": float(len(live)),
        "steps_closed": float(sum(r["status"] == "closed" for r in records)),
        "steps_open": float(sum(r["status"] in ACTIVE for r in records)),
        "steps_blocked": float(sum(r["status"] == "blocked" for r in records)),
        "steps_sent_back": float(sum(r["status"] == "sent_back" for r in records)),
        "passes_total": float(sum(r["passes"] or 0 for r in records)),
        "compute_used_s": float(sum(r["compute_s"]["used"] or 0.0 for r in records)),
        "compute_over_approved_s": float(sum(max(0.0, used - approved) for approved, used in both)),
        "blockers_open": float(len(open_blockers)),
        "blockers_open_user": float(sum(b["owner"] == "user" for b in open_blockers)),
        "questions_open": float(sum(q["state"] in ("open", "under_test") for q in questions)),
    }


STAT_NAMES = tuple(process_stats([], [], []))


def list_text(records: List[dict]) -> str:
    from .text import table

    rows = []
    for r in ledgers.by_id(records):
        cs = r["compute_s"]
        compute = "—" if cs["used"] is None and cs["approved"] is None else f"{'?' if cs['used'] is None else format(cs['used'], 'g')} of {'?' if cs['approved'] is None else format(cs['approved'], 'g')} s"
        rows.append((r["id"], r["title"][:60], r["parent"] or "—", r["status"], r["opened"] or "—", r["closed"] or "—",
                     "—" if r["passes"] is None else r["passes"], compute))
    return table(["id", "title", "parent", "status", "opened", "closed", "passes", "compute"], rows) if rows else "the steps ledger is empty"
