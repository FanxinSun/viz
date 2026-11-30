"""The eye ledger: verdicts given by looking at a figure, the double check of the computed verdict.

``viz/ledger/eye.yaml`` is append-only. A record: ``param, iteration, verdict, by, seen_computed, figure, note, at``.
Records may be added after an iteration closed: they live in this ledger, not in the frozen snapshot, and the
scorecard and ``viz why`` read them live. A *disagreement* exists when at least one eye verdict for (p, I) differs
from p's computed verdict at I, **unless that computed verdict is ``watch`` or ``unknown``**: those carry no computed
judgement, so there is nothing for the eye to disagree with (step 3-0, C9). Such rows are "not comparable": they raise no
disagreement, no Attention item and no ring in the trend, and the eye report leaves them out of the agreement.
"""

from __future__ import annotations

from typing import Iterable, List, Optional

from . import io, iterations, schemas
from .errors import Refused
from .verdict import VERDICTS

RECORD_FIELDS = ("param", "iteration", "verdict", "by", "seen_computed", "figure", "note", "at")
#: computed verdicts that make no judgement of their own (no expectation or no rule yet; no value): the eye cannot disagree with them
NOT_COMPARABLE = ("watch", "unknown")
NOT_COMPARABLE_TEXT = "not comparable (no computed judgement)"


def load_eye(project) -> List[dict]:
    path = project.eye_path
    if not path.is_file():
        return []
    data = io.read_yaml(path)
    data = [] if data is None else data
    schemas.validate("eye", data, path)
    return data


def normalize_verdict(text: str) -> str:
    """The verdict token of what an observer typed: ``as_expected``, ``as expected`` and ``As-Expected`` are the same; ``cannot
    tell`` (the blind sheet's own words) is ``unknown``."""
    token = "_".join(str(text).strip().lower().replace("-", " ").split())
    return "unknown" if token in ("cannot_tell", "can_not_tell") else token


def add_eye(project, watch, param: str, verdict: str, by: str, *, iteration: Optional[str] = None,
            seen_computed: bool = False, figure: Optional[str] = None, note: Optional[str] = None) -> dict:
    """Append an eye verdict; returns the record. The computed verdict is never consulted or revealed."""
    if param not in watch.by_id:
        raise Refused(f"no parameter '{param}' in the watch list")
    verdict = normalize_verdict(verdict)
    if verdict not in VERDICTS:
        raise Refused(f"eye verdict must be one of {', '.join(VERDICTS)} (or 'cannot tell' for unknown), got {verdict!r}")
    if not by or not by.strip():
        raise Refused("an eye verdict needs --by: who looked (the user, or an agent with its model)")
    records = iterations.load_iterations(project)
    if iteration is None:
        target = iterations.default_target_record(records)
        if target is None:
            raise Refused("there is no iteration yet to attach an eye verdict to")
        iteration = target["id"]
    else:
        iterations.find_record(records, iteration)  # raises Refused when unknown
    rec = {
        "param": param,
        "iteration": iteration,
        "verdict": verdict,
        "by": by.strip(),
        "seen_computed": bool(seen_computed),
        "figure": figure,
        "note": note,
        "at": io.now_iso(),
    }
    ledger = load_eye(project)
    ledger.append(rec)
    io.write_yaml(project.eye_path, [{k: r[k] for k in RECORD_FIELDS} for r in ledger])
    return rec


def eye_for(records: Iterable[dict], pid: str, iid: str) -> List[dict]:
    """The eye records for one parameter at one iteration, in the order they were added."""
    return [r for r in records if r["param"] == pid and r["iteration"] == iid]


def comparable(computed: Optional[str]) -> bool:
    """Whether the computed verdict makes a judgement the eye can agree or disagree with (``watch`` and ``unknown`` do not)."""
    return computed is not None and computed not in NOT_COMPARABLE


def disagrees(computed: str, eye_records: Iterable[dict]) -> bool:
    """True when the computed verdict is comparable and at least one eye verdict differs from it."""
    return comparable(computed) and any(r["verdict"] != computed for r in eye_records)


def snapshot_form(rec: dict) -> dict:
    """An eye record as stored inside a snapshot (the parameter and the iteration are implied there)."""
    return {k: rec[k] for k in ("verdict", "by", "seen_computed", "figure", "note", "at")}


# --------------------------------------------------------------------------------------------------------------
# the eye report

def report_data(project, watch, iteration: Optional[str] = None) -> dict:
    """The computed verdict of every parameter of one iteration against the eye verdicts recorded for it.

    ``rows`` (watch-list order) each have ``param``, ``computed``, ``eye`` (the records), ``comparable`` and ``agree`` (True, False,
    or None when nobody looked or the computed verdict is not comparable); ``observers`` is ``{name: {agree, total, not_compared}}``
    in order of first appearance, ``total`` counting the comparable rows only."""
    records = iterations.load_iterations(project)
    if iteration is None:
        rec = iterations.default_target_record(records)
        if rec is None:
            raise Refused("there is no iteration yet")
    else:
        rec = iterations.find_record(records, iteration)
    path = iterations.snapshot_path(project, rec["id"])
    if not path.is_file():
        raise Refused(f"iteration '{rec['id']}' has not been built, so it has no computed verdicts to compare the eye with (viz build first)")
    snap = iterations.load_snapshot(project, rec)
    ledger = load_eye(project)
    rows, observers = [], {}
    for p in watch:
        if p.id not in snap:
            continue
        computed = snap.params[p.id]["verdict"]
        looks = eye_for(ledger, p.id, rec["id"])
        can = comparable(computed)
        for e in looks:
            o = observers.setdefault(e["by"], {"agree": 0, "total": 0, "not_compared": 0})
            if can:
                o["total"] += 1
                o["agree"] += int(e["verdict"] == computed)
            else:
                o["not_compared"] += 1
        rows.append({"param": p.id, "computed": computed, "eye": looks, "comparable": can,
                     "agree": None if not looks or not can else all(e["verdict"] == computed for e in looks)})
    return {"iteration": rec["id"], "rows": rows, "observers": observers}


def report_text(data: dict) -> str:
    """The eye report as text: the disagreements first, the agreement of every observer, then every parameter."""
    from .text import table

    def eye_cell(row):
        return ", ".join(f"{e['verdict']} ({e['by']}{', had seen the computed verdict' if e['seen_computed'] else ''})" for e in row["eye"]) or "—"

    def mark(row):
        if row["eye"] and not row["comparable"]:
            return NOT_COMPARABLE_TEXT
        if row["agree"] is None:
            return "—"
        if row["agree"]:
            return "agree"
        who = ", ".join(e["by"] for e in row["eye"] if e["verdict"] != row["computed"])
        return f"DISAGREE ({who})"

    rows = data["rows"]
    disagree = [r for r in rows if r["agree"] is False]
    lines = [f"eye report: iteration {data['iteration']} (the computed verdicts are those of its snapshot)", ""]
    lines.append("disagreements (listed first):")
    lines += ([f"  {r['param']}: computed {r['computed']}; eye {eye_cell(r)}" for r in disagree] or ["  none"])
    lines += ["", "agreement by observer:"]
    if data["observers"]:
        for name, o in data["observers"].items():
            skipped = f"; {o['not_compared']} on rows with no computed judgement not compared" if o["not_compared"] else ""
            if o["total"]:
                lines.append(f"  {name}: {o['agree']} of {o['total']} agree ({100.0 * o['agree'] / o['total']:.0f}%){skipped}")
            else:
                lines.append(f"  {name}: no comparable row{skipped}")
    else:
        lines.append("  no eye verdict recorded for this iteration")
    order = disagree + [r for r in rows if r["agree"] is not False]
    lines += ["", "every parameter:", table(["parameter", "computed", "eye", "eye vs computed"], [(r["param"], r["computed"], eye_cell(r), mark(r)) for r in order])]
    return "\n".join(lines)
