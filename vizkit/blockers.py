"""The blockers ledger ``viz/ledger/blockers.yaml`` (plan section 2, D18; steps 3-3 and 4-0): whatever stops a step, a question or a
parameter.

A record: ``id, what, blocks {steps, questions, params}, kind (user_decision | approval_compute | approval_download | external_access
| data_not_available | technical | waiting_on_session | other), owner (user | agent | external), since, since_basis, plan_point, resolved,
resolution, unblocks_by, note, auto, source, cause``. Entered by hand (``viz block add`` / ``resolve``) and raised and resolved by every
build (the automatic blockers). Like the other ledgers it records states and carries no ordering (see ``ledgers``).

**Age** is today minus ``since`` in days (today is ``VIZ_NOW`` when that is set). **The board** lists the open blockers: the user's
first, then the oldest first, ties broken by kind in the order user_decision, approval_compute, approval_download, external_access,
data_not_available, waiting_on_session, technical, other, then by id.

**Automatic blockers** (``refresh``, at the end of every build; ``auto: true``, ``source`` names the cause, ``cause`` states it as
data: its family and key):

* a failing check: technical, owner agent;
* a step that is ``blocked`` or ``sent_back``: technical and agent, or the ``kind=<k>`` and ``owner=<o>`` its notes state;
* an open point of the project's plan document (``project.yaml: plan_doc``, read only): user_decision, owner the user;
* an ``unexpected`` verdict of a parameter that has no ``on_unexpected``: user_decision, owner the user (family ``unexpected``,
  key the parameter);
* an eye-computation disagreement (rows with a computed judgement only): technical, agent (family ``eye``, key the parameter at the
  iteration);
* a product that cannot be read (step 5-6, C31): data_not_available, id ``auto-product-<id>-missing`` (family ``product_missing``). "Cannot be
  read" means no file, an empty glob, a dead mount or no read permission, decided by ``stat`` and ``os.access`` without opening the file. An
  **input** raises it with the user as owner, blocking the steps its ``consumed_by`` names; the product of a **closed** step raises it with the
  agent as owner (it was made and is now lost). The product of a step that is not closed, or of no step, has not been produced yet and
  raises none;
* a sealed product opened early (C37): user_decision, owner the user, id ``auto-sealed-<id>-opened-early`` (family ``sealed``): the newest
  snapshot recorded the product as sealed until a step that is still not closed, and the product has no seal now.

The first three and the missing product **resolve themselves** when their cause disappears ("cause disappeared at <iteration>"): for them,
the cause going away is the fix. The unexpected result, the eye disagreement and the early opening are **decisions asked, and they stay
open until someone resolves them by hand** (step 4-0, C12; plan U7: an unexpected result has no default reaction): when the cause goes, the
build only adds the note "no longer seen since <iteration>", which the board shows in its "Unblocked by" column; if the cause comes back while
the blocker is open, the note is cleared and no second blocker is raised; after a resolution by hand, a new occurrence raises a new blocker.
The ids of the first two carry the iteration where they were raised: ``auto-unexpected-<param>-<iteration>``, ``auto-eye-<param>-<iteration>``;
an early opening is seen once, at the first build after the seal went, and a later one is ``auto-sealed-<id>-opened-early~2``.

**The ``since`` of an automatic blocker is as old as its cause** (C13): a step's ``status_since``; the first ISO date on the open
point's line unless it lies in the future; the build where an unexpected verdict, or a failing check, appeared; the eye record's date.
Without such a date it is the day the cause was first seen, and ``since_basis`` says "first seen". ``since_basis`` otherwise names
where a date came from ("dated in the plan document", "from <step>'s status_since"), for the board.

**A declared blocker may track a plan point** (``plan_point: U2``, C16): the build raises no automatic blocker for that point, so the
decision is asked once.
"""

from __future__ import annotations

import datetime
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import eye as eyemod
from . import io, ledgers, steps
from .errors import Refused

KINDS = ("user_decision", "approval_compute", "approval_download", "external_access", "data_not_available", "technical",
         "waiting_on_session", "other")
KIND_ORDER = ("user_decision", "approval_compute", "approval_download", "external_access", "data_not_available", "waiting_on_session", "technical", "other")
OWNERS = ("user", "agent", "external")
FIELD_ORDER = ("id", "what", "first_what", "blocks", "kind", "owner", "since", "since_basis", "plan_point", "resolved", "resolution", "unblocks_by", "note", "auto",
               "source", "cause")
BLOCK_KINDS = ("steps", "questions", "params")
DISAPPEARED = "cause disappeared at "
GONE = "no longer seen since "  # C29: the note on a decision asked whose cause the build no longer sees (the old words left open whether "gone" meant resolved)
FIRST_SEEN = "first seen"
STICKY = ("unexpected", "eye", "sealed")  # families whose blocker is a decision asked: it stays open until resolved by hand
POINT_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]*$")
ISO_DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


def normalise(rec: dict) -> dict:
    rec = dict(rec)
    for k in ("first_what", "resolved", "resolution", "unblocks_by", "source", "since_basis", "plan_point", "note", "cause"):
        rec.setdefault(k, None)
    rec.setdefault("auto", False)
    rec["blocks"] = {k: list((rec.get("blocks") or {}).get(k, [])) for k in BLOCK_KINDS}
    return rec


def load_blockers(project) -> List[dict]:
    """The records of the blockers ledger (none when absent), normalised, in file order (which means nothing)."""
    return [normalise(r) for r in ledgers.read_ledger(project.blockers_path, "blockers", "blocker")]


def save_blockers(project, records) -> None:
    ledgers.write_ledger(project.blockers_path, records, FIELD_ORDER, keep=("auto",))


def today_date() -> datetime.date:
    return datetime.date.fromisoformat(io.today())


def _day(text: str) -> datetime.date:
    return datetime.date.fromisoformat(str(text)[:10])


def age_days(rec: dict, today: Optional[datetime.date] = None) -> int:
    """Whole days from ``since`` to today (``VIZ_NOW`` when set); never negative."""
    return max(0, ((today or today_date()) - _day(rec["since"])).days)


def is_open(rec: dict) -> bool:
    return not rec.get("resolved")


def board(records: List[dict], today: Optional[datetime.date] = None) -> List[dict]:
    """The open blockers in board order: the user's first, then the oldest first, then by kind, then by id."""
    today = today or today_date()
    open_ = [r for r in records if is_open(r)]
    return sorted(open_, key=lambda r: (r["owner"] != "user", -age_days(r, today), KIND_ORDER.index(r["kind"]), r["id"]))


def resolved_since(records: List[dict], since: Optional[str]) -> List[dict]:
    """The blockers resolved on or after ``since`` (a day), by id; all of them when ``since`` is None."""
    out = [r for r in records if r.get("resolved") and (since is None or str(r["resolved"])[:10] >= since[:10])]
    return sorted(out, key=lambda r: r["id"])


# --------------------------------------------------------------------------------------------------------------
# by hand

def parse_blocks(text: Optional[str]) -> Dict[str, List[str]]:
    """``steps=s4,s5,params=a`` as ``{"steps": ["s4", "s5"], "params": ["a"]}``: a word with ``=`` starts a list, the others continue it."""
    out: Dict[str, List[str]] = {}
    key = None
    for word in (w.strip() for w in (text or "").split(",")):
        if not word:
            continue
        if "=" in word:
            key, first = (s.strip() for s in word.split("=", 1))
            if key not in BLOCK_KINDS:
                raise Refused(f"--blocks names {key!r}: use {', '.join(BLOCK_KINDS)} (for example steps=s5,params=a)")
            out.setdefault(key, [])
            if first:
                out[key].append(first)
        elif key is None:
            raise Refused(f"--blocks: {word!r} is not under steps=, questions= or params=")
        else:
            out[key].append(word)
    return out


def next_id(records: List[dict]) -> str:
    used = [int(m.group(1)) for r in records for m in [re.fullmatch(r"B(\d+)", r["id"])] if m]
    return f"B{max(used, default=0) + 1}"


def add_blocker(project, what: str, *, kind: str, owner: str, blocks: Optional[Dict[str, List[str]]] = None, since: Optional[str] = None,
                unblocks_by: Optional[str] = None, bid: Optional[str] = None, plan_point: Optional[str] = None) -> dict:
    if not what or not what.strip():
        raise Refused("a blocker needs a description: what is blocked, and by what")
    if kind not in KINDS:
        raise Refused(f"kind must be one of {', '.join(KINDS)}, got {kind!r}")
    if owner not in OWNERS:
        raise Refused(f"owner must be one of {', '.join(OWNERS)}, got {owner!r}")
    if plan_point is not None and not POINT_RE.match(plan_point):
        raise Refused(f"--plan-point names a point of the plan document, such as U2, got {plan_point!r}")
    records = load_blockers(project)
    bid = bid or next_id(records)
    if any(r["id"] == bid for r in records):
        raise Refused(f"blocker '{bid}' exists already")
    if since is not None:
        try:
            _day(since)
        except ValueError:
            raise Refused(f"--since must be a date, YYYY-MM-DD, got {since!r}") from None
    rec = normalise({"id": bid, "what": what.strip(), "kind": kind, "owner": owner, "since": since or io.today(), "blocks": blocks or {},
                     "unblocks_by": unblocks_by, "plan_point": plan_point})
    records.append(rec)
    save_blockers(project, records)
    return rec


def resolve_blocker(project, bid: str, resolution: str) -> dict:
    if not resolution or not resolution.strip():
        raise Refused("resolving a blocker needs its resolution: what was done")
    records = load_blockers(project)
    rec = next((r for r in records if r["id"] == bid), None)
    if rec is None:
        raise Refused(f"no blocker '{bid}' (known: {', '.join(r['id'] for r in ledgers.by_id(records)) or 'none'})")
    if rec["resolved"]:
        raise Refused(f"blocker '{bid}' was resolved on {rec['resolved']}: {rec['resolution']}")
    rec["resolved"], rec["resolution"] = io.today(), resolution.strip()
    save_blockers(project, records)
    return rec


def list_text(records: List[dict], everything: bool = False) -> str:
    from .text import table

    today = today_date()
    shown = board(records, today)
    if everything:
        shown += sorted((r for r in records if not is_open(r)), key=lambda r: r["id"])
    rows = []
    for r in shown:
        blocks = "; ".join([f"{k}: {', '.join(v)}" for k, v in r["blocks"].items() if v] + ([f"plan point {r['plan_point']}"] if r["plan_point"] else [])) or "—"
        age = "resolved" if r["resolved"] else f"{age_days(r, today)} d" + (f" ({r['since_basis']})" if r["since_basis"] else "")
        rows.append((r["id"], r["what"][:60], blocks, r["kind"], r["owner"], age,
                     (r["resolution"] or "; ".join(x for x in (r["note"], r["unblocks_by"]) if x) or "—")[:70], "auto" if r["auto"] else "—"))
    return table(["id", "what", "blocks", "kind", "owner", "age", "unblocks by / resolution", "by"], rows) if rows else "no open blocker"


# --------------------------------------------------------------------------------------------------------------
# open points of the project's plan document

def open_points(doc: Path) -> List[dict]:
    """The open points of a plan document: items ``- **U<n>** ...`` (with their continuation lines) that are not marked ``*Closed`` or
    ``*Retired``. ``[{id, text, line, date}]``, ``date`` being the first ISO date on the point's own line (or None). The document is only
    read."""
    lines = io.read_text_input(doc).splitlines()
    found: List[dict] = []
    i = 0
    while i < len(lines):
        m = re.match(r"^(\s*)[-*]\s+\*\*(U\d+)\*\*\s*(.*)$", lines[i])
        if not m:
            i += 1
            continue
        indent = len(m.group(1))
        j = i + 1
        item = [m.group(3)]
        # the item goes on over its continuation lines, and its deeper bullets; a bullet at its own level, a blank line or a heading ends it
        while j < len(lines) and lines[j].strip() and not re.match(r"^\s{0," + str(indent) + r"}[-*]\s+", lines[j]) and not lines[j].startswith("#"):
            item.append(lines[j].strip())
            j += 1
        text = " ".join(item)
        if not re.search(r"(?i)\*\s*(?:closed|retired)\b", text):
            dated = ISO_DATE.search(m.group(3))  # the date on the point's own line (C13)
            found.append({"id": m.group(2), "text": re.sub(r"\s+", " ", re.sub(r"[*`]", "", text)).strip(), "line": i + 1,
                          "date": dated.group(1) if dated else None})
        i = j
    return found


# --------------------------------------------------------------------------------------------------------------
# automatic blockers

@dataclass
class Cause:
    """What a build sees now that asks for a blocker. ``family`` and ``key`` identify the cause independently of the iteration; ``id`` is the
    id of the blocker it raises (for the families in ``STICKY`` it carries the iteration). ``since`` is the date the cause carries (None:
    today), ``since_basis`` where that date came from."""

    id: str
    family: str
    key: str
    what: str
    kind: str
    owner: str
    blocks: Dict[str, List[str]] = field(default_factory=dict)
    source: str = ""
    unblocks_by: Optional[str] = None
    since: Optional[str] = None
    since_basis: Optional[str] = None
    facts: Dict[str, Any] = field(default_factory=dict)


def slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.]+", "-", text).strip("-")[:60]


def plan_doc_path(project) -> Optional[Path]:
    """The project's plan document as ``project.yaml: plan_doc`` names it (relative to the project root), or None."""
    if not project.plan_doc:
        return None
    doc = Path(project.plan_doc)
    return doc if doc.is_absolute() else project.root / doc


def check_plan_doc(project) -> None:
    """Refuse, before a build does any work, when ``plan_doc`` names a file that cannot be read: its open points would silently be none."""
    doc = plan_doc_path(project)
    if doc is not None and not doc.is_file():
        raise Refused(f"project.yaml: plan_doc names {project.rel(doc)}, which is not a file: fix the path, or remove plan_doc (its open points are blockers)")


def tracked_points(records: List[dict]) -> Dict[str, str]:
    """``{plan point: id of the declared blocker that tracks it}`` (C16). Open or resolved, a declared blocker that names the point asks the
    decision: once it is resolved by hand the decision was taken, whatever the plan document still says."""
    return {r["plan_point"]: r["id"] for r in records if r["plan_point"] and not r["auto"]}


def product_causes(project, ps, watch) -> List[Cause]:
    """C31: one cause for every product that cannot be read and whose loss is a fault (see ``ProductSet.not_readable``)."""
    out: List[Cause] = []
    known = {r["id"] for r in steps.load_steps(project)}
    for p in ps.products:
        lost = ps.not_readable(p.id)
        if lost is None:
            continue
        why, owner = lost
        consumers = [s for s in p.consumed_by if not known or s in known]
        readers = [q.id for q in (watch or ()) if p.id in q.uses_products]
        what = (f"the input {p.id} cannot be read: {why}" if owner == "user"
                else f"the product {p.id} of step {p.produced_by}, which is closed, cannot be read any more: {why}")
        out.append(Cause(id=f"auto-product-{p.id}-missing", family="product_missing", key=p.id, what=" ".join(what.split())[:240], kind="data_not_available", owner=owner,
                         blocks={"steps": consumers, "params": readers}, source=f"product {p.id} at {p.path}", unblocks_by="the path can be read again",
                         since_basis=FIRST_SEEN))
    return out


def sealed_causes(ps, watch, sealed_before: Dict[str, str], iid: str) -> List[Cause]:
    """C37: a product the newest snapshot recorded as sealed until a step that is still not closed, which has no seal now."""
    out: List[Cause] = []
    for pid, until in sorted((sealed_before or {}).items()):
        if pid not in ps.by_id or ps.is_sealed(pid) or until in ps.closed_steps:
            continue
        readers = [q.id for q in (watch or ()) if pid in q.uses_products]
        out.append(Cause(id=f"auto-sealed-{pid}-opened-early", family="sealed", key=pid,
                         what=f"a sealed product was opened before its step closed: {pid} was sealed until step {until}, which is not closed, and its seal is gone",
                         kind="user_decision", owner="user", blocks={"params": readers}, source=f"the newest snapshot recorded {pid} as sealed until step {until}",
                         unblocks_by="the user decides what the early opening means for the blinded analysis, and the decision is recorded (viz block resolve)",
                         facts={"product": pid, "until_step": until, "iteration": iid}))
    return out


def causes(project, card: dict, found: List[dict], declared: Optional[List[dict]] = None, ps=None, watch=None,
           sealed_before: Optional[Dict[str, str]] = None) -> List[Cause]:
    """The causes a build sees now: ``card`` is the scorecard it wrote (its rows say what is unexpected or disagrees), ``found`` its
    checks, ``declared`` the blockers on file (those that track a plan point keep that point from raising one of its own); ``ps`` and ``watch``
    are the build's products and parameters (a product that cannot be read, C31) and ``sealed_before`` what the newest snapshot recorded as
    sealed (an early opening, C37)."""
    out: List[Cause] = []
    iid = card["header"]["iteration"]
    today = io.today()
    for c in found:
        if c["severity"] == "fail":
            where = c["where"]
            out.append(Cause(id=f"auto-check-{c['check']}-{slug(where)}", family="check", key=f"{c['check']}|{where}",
                             what=" ".join(f"a check fails ({c['check']}): {where}: {c['what']}".split())[:240], kind="technical", owner="agent",
                             blocks={"params": list(c.get("params") or [])}, source=f"check {c['check']} at {iid}",
                             unblocks_by="fix the cause so that the check passes"))
    for rec in steps.load_steps(project):
        if rec["status"] in ("blocked", "sent_back"):
            tokens = steps.note_tokens(rec)
            kind = tokens.get("kind") if tokens.get("kind") in KINDS else "technical"
            owner = tokens.get("owner") if tokens.get("owner") in OWNERS else "agent"
            what = f"step {rec['id']} is {rec['status'].replace('_', ' ')}: {rec['title']}"
            dated = rec.get("status_since")
            out.append(Cause(id=f"auto-step-{rec['id']}-{rec['status']}", family="step", key=f"{rec['id']}|{rec['status']}", what=what, kind=kind, owner=owner,
                             blocks={"steps": [rec["id"]]}, source=f"the steps ledger: step {rec['id']} is {rec['status']}",
                             unblocks_by=f"the step leaves {rec['status']} (viz ledger set {rec['id']} status=...)",
                             since=str(dated)[:10] if dated else None,
                             since_basis=f"from {rec['id']}'s status_since" if dated else FIRST_SEEN))
    eye_records = eyemod.load_eye(project)
    for row in card["parameters"]:
        if row["verdict"] == "unexpected" and not row["on_unexpected"]:
            out.append(Cause(id=f"auto-unexpected-{row['id']}-{iid}", family="unexpected", key=row["id"],
                             what=f"decide what this unexpected result triggers: {row['id']} ({row['reason']})", kind="user_decision", owner="user",
                             blocks={"params": [row["id"]]}, source=f"verdict unexpected of {row['id']} at {iid}",
                             unblocks_by="the user decides, and the decision is recorded (viz block resolve)",
                             facts={"iteration": iid, "reason": row["reason"]}))
        if row["disagreement"]:
            looked = sorted({e["verdict"] for e in row["eye"] if e["verdict"] != row["verdict"]})
            ats = sorted(str(r["at"])[:10] for r in eyemod.eye_for(eye_records, row["id"], iid) if r["verdict"] != row["verdict"])
            out.append(Cause(id=f"auto-eye-{row['id']}-{iid}", family="eye", key=f"{row['id']}@{iid}",
                             what=f"look again: for {row['id']} the eye said {', '.join(looked)} at {iid} and the computation {row['verdict']}", kind="technical",
                             owner="agent", blocks={"params": [row["id"]]}, source=f"eye and computation disagree on {row['id']} at {iid}",
                             unblocks_by="find which is right: the computation misses something the eye saw, or the eye was misled",
                             since=ats[0] if ats else None,
                             facts={"param": row["id"], "iteration": iid, "eye": looked, "computed": row["verdict"]}))
    doc = plan_doc_path(project)
    if doc is not None:
        label = project.rel(doc)
        tracked = tracked_points(declared or [])
        for pt in open_points(doc):
            if pt["id"] in tracked:
                continue  # a declared blocker asks this decision (C16)
            when = pt.get("date")
            dated = bool(when and when <= today)  # a date in the future is no date for "since"
            out.append(Cause(id=f"auto-open-point-{pt['id']}", family="open_point", key=pt["id"], what=f"open point {pt['id']}: {pt['text']}"[:240],
                             kind="user_decision", owner="user", source=f"{label}:{pt['line']}", unblocks_by="the point is closed or retired in the plan document",
                             since=when if dated else None, since_basis="dated in the plan document" if dated else FIRST_SEEN))
    if ps is not None:
        out += product_causes(project, ps, watch)
        out += sealed_causes(ps, watch, sealed_before or {}, iid)
    for c in out:
        c.facts = {**c.facts, "family": c.family, "key": c.key}
    return out


def refresh(project, card: dict, found: List[dict], ps=None, watch=None, sealed_before: Optional[Dict[str, str]] = None) -> Tuple[List[str], List[str]]:
    """Raise the automatic blockers whose cause is new, resolve those whose cause is gone (the first three families), note on the others
    that their cause is gone. An open blocker whose cause goes on takes the cause's present words as its reason (C46: a folder that was "not
    there" and is now "unreadable: permission denied"), and its record keeps the reason it was raised with as ``first_what``. Returns
    (raised ids, resolved ids)."""
    iid = card["header"]["iteration"]
    records = load_blockers(project)
    now = causes(project, card, found, records, ps, watch, sealed_before)
    today = io.today()
    raised: List[str] = []
    resolved: List[str] = []
    changed = False

    def family(rec: dict) -> Optional[str]:
        return (rec["cause"] or {}).get("family")

    live = {c.id for c in now if c.family not in STICKY}
    present = {(c.family, c.key) for c in now if c.family in STICKY}
    tracked = tracked_points(records)
    # the causes that went away: the self-resolving families are resolved; a decision asked stays open, with a note
    for rec in records:
        if not rec["auto"] or not is_open(rec):
            continue
        if family(rec) in STICKY:
            seen = (family(rec), (rec["cause"] or {}).get("key")) in present
            if seen and rec["note"]:
                rec["note"], changed = None, True  # the cause is back
            elif not seen and not rec["note"]:
                rec["note"], changed = GONE + iid, True
        elif _base(rec["id"]) not in live:
            point = (rec["cause"] or {}).get("key")
            rec["resolved"], changed = today, True
            rec["resolution"] = f"tracked by {tracked[point]} (plan point {point})" if family(rec) == "open_point" and point in tracked else DISAPPEARED + iid
            resolved.append(rec["id"])
    # the causes that are here: open (kept), decided by hand (left alone) or new
    for c in now:
        if c.family in STICKY:
            same = [r for r in records if r["auto"] and (family(r), (r["cause"] or {}).get("key")) == (c.family, c.key)]
            if any(is_open(r) for r in same):
                continue  # asked already (one blocker per open cause)
            if c.family == "sealed":  # an early opening is seen once: a blocker answered by hand answered that occurrence, a later one is a new blocker
                taken = [r for r in same if _base(r["id"]) == c.id]
                new_id = c.id if not taken else f"{c.id}~{max(_generation(r['id']) for r in taken) + 1}"
            elif any(r["id"] == c.id for r in same):
                continue  # answered at this iteration
            else:
                new_id = c.id
        else:
            mine = [r for r in records if r["auto"] and _base(r["id"]) == c.id]
            opened = [r for r in mine if is_open(r)]
            if opened:  # C46: the cause goes on, so the blocker stays; its reason is the cause as it is now, and the first reason stays in the record
                rec = opened[0]
                if c.what and rec["what"] != c.what:
                    rec["first_what"] = rec["first_what"] or rec["what"]
                    rec["what"], changed = c.what, True
                continue
            latest = max(mine, key=lambda r: _generation(r["id"]), default=None)
            if latest is not None and latest["resolved"] and not str(latest["resolution"] or "").startswith(DISAPPEARED):
                continue  # resolved by hand while the cause persists: it has been decided
            new_id = c.id if latest is None else f"{c.id}~{_generation(latest['id']) + 1}"
        records.append(normalise({"id": new_id, "what": c.what, "kind": c.kind, "owner": c.owner, "since": c.since or today, "since_basis": c.since_basis,
                                  "blocks": c.blocks, "unblocks_by": c.unblocks_by, "auto": True, "source": c.source, "cause": c.facts}))
        raised.append(new_id)
        changed = True
    if changed:
        save_blockers(project, records)
    return raised, resolved


def _base(bid: str) -> str:
    return bid.split("~")[0]


def _generation(bid: str) -> int:
    return int(bid.split("~")[1]) if "~" in bid else 1
