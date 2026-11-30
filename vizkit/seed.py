"""Seeding the steps ledger from a project's own plan and progress documents (plan D8; step 3-2).

``viz ledger seed --doc <plan document> [--progress <progress ledger>] --out <proposal.yaml>`` reads, read only,

* the plan document: its **steps** (the rows of a table whose first column is the step, else bold bullets ``- **Step 3: ...**``,
  else ``## Step 3 ...`` headings), each with the text of its row;
* the step files of its sub-plan tree, if it has one (``subplan_<X>/<id>.md``: each file is a sub-step of the step ``<X>``);
* the progress ledger (``## <date>`` sections of bullets, newest first).

It writes a **proposal file** and nothing else: for every step an id, a title, a parent, the status that the cue words suggest, the
dates the documents give, how sure it is, and the ``source`` lines the suggestion rests on. **It never writes the ledger**; a person
reviews the proposal, and ``viz ledger accept`` merges the reviewed file.

**Dates without a year** (step 5-6, C33). A plan that writes ``DONE 09-23`` or ``09-11→13`` is read as dated: such a date takes its year from the
nearest dated heading or entry above it (a heading with a full date, or a line that starts with one), else from the document's own dates (the
year most of its full dates carry, the later one when they tie), else it stays as it is and the record reads "first seen" (C25). A range takes
its last day. ``complete_dates`` does this before anything is read; the proposal says how many dates it completed.

**The step table** is the first table whose header's first cell is ``Step`` or ``Step id``, or is ``#`` or ``Id`` with a later header cell that
starts with ``Step``, ``What``, ``Task`` or ``Work``. A decisions table (``# | Decision | Recommendation``) is no step table and is not read
as steps (C33; it was the root plan of a project).

How the status is read. Every statement about a step in the documents is an *event*: ``(date, status, evidence)``. The cues are
``opened`` (open), ``closed`` / ``accepted`` / ``Done <date>`` (closed), ``sent back`` / ``not accepted`` / ``failed`` (sent back),
``blocked``, ``retired`` (also a number struck through, ``~~4~~ 2a``) and ``not opened`` (planned). In a table row every cue counts;
in the other text a cue counts only in a sentence that names the step first ("Step 2a opened on 2026-11-07") and, outside the progress
ledger, gives a date. The newest dated event wins; on the same day a closure outranks a retirement, a retirement a stop (sent back or
blocked), a stop an opening. A step with no event is ``planned``. A sub-step takes ``closed`` from its step when that is closed (said as
inferred), has ``closed`` when its own file has a ``## Done`` section, and is otherwise ``planned`` with no confidence: the documents
rarely say.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import io, ledgers, steps
from .errors import Refused, ValidationError

DATE = r"(20\d\d-\d\d-\d\d)"
ID = r"\d+[A-Za-z]?(?:-\d+[A-Za-z]?)*"
#: a date without a year, ``09-23``, or a range ``09-11→13`` / ``09-11→09-13`` (C33): not inside a longer number, word or full date
YEARLESS = re.compile(r"(?<![\w.\-/])(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])(?:\s*[→–/]\s*(?:(0[1-9]|1[0-2])-)?(0[1-9]|[12]\d|3[01]))?(?![\w\-/])")
FULL_DATE = re.compile(DATE)
DATED_LINE = re.compile(r"^\s*(?:#{1,6}\s+.*?|(?:[-*]\s+)?(?:\*\*)?)" + DATE)
RANK = {"closed": 5, "retired": 4, "sent_back": 3, "blocked": 3, "open": 2, "planned": 1}
#: (status, pattern). The negative look-behinds keep "not closed" and "not accepted" out of "closed" and "accepted".
CUES: List[Tuple[str, "re.Pattern"]] = [
    ("sent_back", re.compile(r"(?i)\bnot accepted\b|\bsent\b[^.;]{0,25}?\bback\b|\bfailed\b|\bto be (?:re-?done|redone)\b")),
    ("blocked", re.compile(r"(?i)\bblocked\b")),
    # (C33) "not yet accepted" and "not yet closed" are not "accepted" and "closed" (the step has begun and is not finished: open); a date may follow
    # "Done" after the emphasis marks of a table cell ("**DONE** 09-11")
    ("closed", re.compile(r"(?i)(?<!not )(?<!not yet )(?<!never )\b(?:accepted|closed)\b|\bdone\b(?=[\s*_~,.:]*(?:[\w-]+[\s*_~,.:]+){0,3}" + DATE + ")")),
    ("open", re.compile(r"(?i)(?<!not )(?<!not yet )\b(?:opened|started|delegated|dispatched)\b|\bnot yet (?:accepted|closed)\b|\bnot closed\b")),
    ("retired", re.compile(r"(?i)\bretired\b")),
    ("planned", re.compile(r"(?i)\bnot (?:yet )?(?:opened|started)\b")),
]
STEP_MENTION = re.compile(r"\b[Ss]tep\s+(" + ID + r")(?:['’]s)?\b")
OPENED_FOR = re.compile(r"(?i)\bopened\b[^.;]{0,40}?\bfor step\s+(" + ID + r")\b")
SENTENCE_END = re.compile(r"[.;](?=\s|$|\*)|\n")


def _about_a_substep(before: str, step: str) -> bool:
    """C33: does the stretch just before a cue name a sub-step of ``step``: its id with a suffix (``Epsilon-15-0``), or, for an id with a prefix and a
    letter after it (``Epsilon-M``), the short form (``M-0``)? Then the cue is that sub-step's."""
    if re.search(r"(?<![\w.-])" + re.escape(step) + r"-[A-Za-z0-9]", before):
        return True
    tail = step.split("-", 1)[1] if "-" in step else ""
    return bool(tail and tail[0].isalpha() and re.search(r"(?<![\w-])" + re.escape(tail) + r"-\d", before))


def _lead_date(text: str, start: int) -> Optional[str]:
    """C33: the date an annotation opens with (``*11-06, about 19:55: Stage B started ...*``): the nearest date before the cue, within 120
    characters, with no emphasis mark between it and the cue. None when there is none."""
    before = text[max(0, start - 120): start]
    last = None
    for m in re.finditer(DATE, before):
        last = m
    if last is None or "*" in before[last.end():]:
        return None
    return last.group(1)


def _about_a_number(text: str, start: int) -> bool:
    """True for "the number 4 is retired": a retirement of a step number, not of the step the sentence is about."""
    return bool(re.search(r"(?i)\bnumbers?\b[^.;]{0,30}$", text[:start]))


def complete_dates(text: str) -> Tuple[str, int]:
    """C33: ``text`` with every date that has no year given one (``2026-09-23`` for ``09-23``; a range becomes its last day), and how many
    were completed. The year is the nearest dated heading or entry above the date (a heading with a full date, or a line that starts with
    one); else the document's own year (the one most full dates carry, the later when they tie); a date with neither stays as it is. Line
    numbers do not move: only the dates change."""
    if not YEARLESS.search(text):
        return text, 0
    lines = text.splitlines(keepends=True)
    years = [int(m.group(1)[:4]) for m in FULL_DATE.finditer(text)]
    counts: Dict[int, int] = {}
    for y in years:
        counts[y] = counts.get(y, 0) + 1
    document_year = max(counts, key=lambda y: (counts[y], y)) if counts else None
    here: Optional[int] = None
    out: List[str] = []
    done = 0
    for line in lines:
        m = DATED_LINE.match(line)
        if m:
            here = int(m.group(1)[:4])
        year = here if here is not None else document_year

        def fill(d, year=year):
            nonlocal done
            if year is None:
                return d.group(0)
            month, day = (d.group(3) or d.group(1)), (d.group(4) or d.group(2))
            done += 1
            return f"{year}-{month}-{day}"

        out.append(YEARLESS.sub(fill, line))
    return "".join(out), done


@dataclass
class Event:
    step: str
    status: str
    date: Optional[str]
    source: str
    order: int  # the position in the reading order, to keep ties stable


@dataclass
class Row:
    id: str
    aliases: List[str]
    title: str
    text: str
    line: int
    label: str  # the file as shown in sources
    open_order: int = 0
    full: str = ""  # the heading in full, from which the title is cut (and extended when two titles would be the same)
    status_text: Optional[str] = None  # (C33) the cell under a "Status" header, when the table has one: the row's cues are read from it alone


@dataclass
class Record:
    id: str
    title: str
    parent: Optional[str]
    status: str = "planned"
    status_since: Optional[str] = None  # the date of the cue that gave the status (None: no dated cue, or inferred)
    opened: Optional[str] = None
    closed: Optional[str] = None
    confidence: str = "none"  # high: stated for this step; inferred: from its step; none: not in the documents
    notes: List[str] = field(default_factory=list)
    source: List[str] = field(default_factory=list)
    full: str = ""


# --------------------------------------------------------------------------------------------------------------
# reading

def _read(path: Path) -> str:
    try:
        return io.read_text_input(path)
    except OSError as exc:  # a file that is not there is one line, not a traceback (step 6-0-4-2)
        raise Refused(f"{path}: {exc.strerror or exc}") from None


def _label(path: Path, root: Path) -> str:
    try:
        return Path(os.path.relpath(path, root)).as_posix()
    except ValueError:  # pragma: no cover
        return path.name


def _project_root(doc: Path) -> Path:
    """The directory the sources are shown relative to: the project (the parent of a ``plan`` directory), else the document's own."""
    return doc.parent.parent if doc.parent.name.lower() == "plan" else doc.parent


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[*`]|~~", "", text)).strip()


def _excerpt(text: str, start: int, end: int, width: int = 70) -> str:
    a, b = max(0, start - width), min(len(text), end + width)
    return ("…" if a else "") + re.sub(r"\s+", " ", text[a:b]).strip() + ("…" if b < len(text) else "")


def split_cells(line: str) -> List[str]:
    """The cells of a markdown table row: split at ``|`` outside backticks and not escaped."""
    cells, cur, in_code = [], [], False
    body = line.strip()
    body = body[1:] if body.startswith("|") else body
    body = body[:-1] if body.endswith("|") and not body.endswith("\\|") else body
    prev = ""
    for ch in body:
        if ch == "`":
            in_code = not in_code
        if ch == "|" and not in_code and prev != "\\":
            cells.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
        prev = ch
    cells.append("".join(cur).strip())
    return cells


def _id_cell(cell: str) -> Tuple[Optional[str], List[str]]:
    """(id, retired aliases) of a Step cell: ``2a`` is 2a; ``~~4~~ 2a`` is 2a with the retired number 4; ``Step 3`` is 3."""
    aliases = re.findall(r"~~\s*([^~\s]+)\s*~~", cell)
    rest = re.sub(r"~~[^~]*~~", " ", cell)
    rest = re.sub(r"(?i)\bstep\b", " ", rest)
    m = re.search(r"(?<![\w.-])([A-Za-z0-9][A-Za-z0-9_.-]*)(?![\w.-])", re.sub(r"[*`]", "", rest))
    return (m.group(1) if m else None), aliases


def _is_step_header(head: List[str]) -> bool:
    """C33: the header of the plan's step table: ``Step`` or ``Step id`` first, or ``#`` / ``Id`` first with a later cell that starts with
    ``Step``, ``What``, ``Task`` or ``Work`` (a table of decisions, ``# | Decision | Recommendation``, is not one)."""
    if not head:
        return False
    if head[0] in ("step", "step id"):
        return True
    return head[0] in ("id", "#") and any(re.match(r"(step|what|task|work)\b", c) for c in head[1:])


def table_rows(text: str, label: str) -> List[Row]:
    """The steps of the first step table (see ``_is_step_header``): one Row each. Empty when there is none."""
    lines = text.splitlines()
    rows: List[Row] = []
    i = 0
    while i < len(lines):
        if lines[i].lstrip().startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|[\s:|-]+\|?\s*$", lines[i + 1]):
            head = [_clean(c).lower() for c in split_cells(lines[i])]
            if _is_step_header(head):
                what = 1
                status_col = next((k for k, c in enumerate(head) if c.startswith("status")), None)
                j = i + 2
                while j < len(lines) and lines[j].lstrip().startswith("|"):
                    cells = split_cells(lines[j])
                    sid, aliases = _id_cell(cells[0]) if cells else (None, [])
                    if sid is None and aliases and len(cells) > 1:  # a step number struck through and not replaced: that step is retired
                        rows.append(Row(id=aliases[0], aliases=[], title=_title(cells[what]), text=" ".join(cells[1:]) + " retired", line=j + 1, label=label, full=_full(cells[what])))
                    elif sid and len(cells) > 1:
                        raw = " ".join(cells[1:])
                        status = None
                        if status_col is not None and status_col < len(cells):
                            extra = max(0, len(cells) - len(head))  # a "|" inside the status text made more cells than the header has: they belong to it
                            status = " | ".join(cells[status_col: status_col + extra + 1])
                        rows.append(Row(id=sid, aliases=aliases, title=_title(cells[what]), text=raw, line=j + 1, label=label, full=_full(cells[what]), status_text=status))
                    j += 1
                return rows
            i += 2
            continue
        i += 1
    return rows


def _close_parenthesis(text: str) -> str:
    """Drop a parenthetical that a cut left open ("Re-read it (preselection text" becomes "Re-read it"); a text that starts inside it stays."""
    opened: list = []
    for i, ch in enumerate(text):
        if ch == "(":
            opened.append(i)
        elif ch == ")" and opened:
            opened.pop()
    return text[:opened[0]].rstrip(" ,;:") if opened and opened[0] > 0 else text


def _close_parenthesis(text: str) -> str:
    """Drop a parenthetical that a cut left open ("Re-read it (preselection text" becomes "Re-read it"); a text that starts inside it stays."""
    opened: List[int] = []
    for i, ch in enumerate(text):
        if ch == "(":
            opened.append(i)
        elif ch == ")" and opened:
            opened.pop()
    return text[:opened[0]].rstrip(" ,;:") if opened and opened[0] > 0 else text


def _full(cell: str) -> str:
    """A step's heading in full: the cell that says what it is, without markdown and without an ``*Amended ...*`` note."""
    return _clean(re.split(r"\*Amended|\*\*Amended", cell)[0]).rstrip(" .;:,")


def _cut(text: str, limit: int) -> str:
    """``text`` cut at a word boundary to at most ``limit`` characters, with an ellipsis, and never inside a parenthesis."""
    if len(text) <= limit:
        return text
    head = text[:limit] if text[limit] == " " else text[:limit].rsplit(" ", 1)[0]
    return _close_parenthesis(head).rstrip(" ,;:(") + "…"


def _title(cell: str, limit: int = 100) -> str:
    """A step's title: its heading kept in full up to ``limit`` characters (C20), cut at a word boundary with an ellipsis, never inside a
    parenthesis. It is no longer cut at the first colon or full stop: that made "Third pass: ..." the title of five steps."""
    return _cut(_full(cell), limit)


def unique_titles(records: List["Record"]) -> None:
    """Two records of one proposal never get the same title: the ones that collide are extended, a word boundary at a time, from their
    full headings, until they differ; if their full headings are the same too, the id is added."""
    limit = 100
    for _ in range(60):
        groups: Dict[str, List["Record"]] = {}
        for r in records:
            groups.setdefault(r.title, []).append(r)
        clashing = [g for g in groups.values() if len(g) > 1]
        if not clashing:
            return
        limit += 40
        for g in clashing:
            if all(len(r.full) <= len(r.title.rstrip("…")) for r in g):  # nothing left to extend: the headings are the same
                for r in g:
                    r.title = f"{r.title} [{r.id}]"
            else:
                for r in g:
                    r.title = _cut(r.full, limit)


BULLET_STEP = re.compile(r"^(\s*)[-*]\s+\*\*(?:Step\s+)?(" + ID + r")\s*[:.]\s*(.*?)\*\*(.*)$")
HEADING_STEP = re.compile(r"^#{2,4}\s+(?:Step\s+)?(" + ID + r")\s*[:.—–-]\s*(.+?)\s*$")


def bullet_rows(text: str, label: str) -> List[Row]:
    """Steps written as ``- **Step 3: the title.** what follows``: the bullet and its indented lines are the step's text."""
    lines = text.splitlines()
    rows: List[Row] = []
    for i, line in enumerate(lines):
        m = BULLET_STEP.match(line)
        if not m:
            continue
        indent = len(m.group(1))
        body = [m.group(4)]
        for nxt in lines[i + 1:]:
            if re.match(r"^\s*$", nxt) and not body[-1].strip():
                break
            if re.match(r"^\s{0," + str(indent) + r"}[-*]\s+\*\*", nxt) or nxt.startswith("#"):
                break
            body.append(nxt)
        rows.append(Row(id=m.group(2), aliases=[], title=_title(m.group(3)), text=" ".join(body), line=i + 1, label=label, full=_full(m.group(3))))
    return rows


def heading_rows(text: str, label: str) -> List[Row]:
    lines = text.splitlines()
    rows: List[Row] = []
    for i, line in enumerate(lines):
        m = HEADING_STEP.match(line)
        if not m:
            continue
        j = i + 1
        while j < len(lines) and not lines[j].startswith("#"):
            j += 1
        rows.append(Row(id=m.group(1), aliases=[], title=_title(m.group(2)), text=" ".join(lines[i + 1:j]), line=i + 1, label=label, full=_full(m.group(2))))
    return rows


def find_rows(text: str, label: str) -> List[Row]:
    for finder in (table_rows, bullet_rows, heading_rows):
        rows = finder(text, label)
        if rows:
            return rows
    return []


# --------------------------------------------------------------------------------------------------------------
# events

def _cue_events(text: str, base_line: int, lines_text: Optional[List[str]], step: str, label: str, order: int, *, dated_only: bool,
                default_date: Optional[str] = None, window: int = 60, own_substeps: Optional[str] = None) -> List[Event]:
    """Every cue in ``text`` as an event of ``step``. The date is the first one within ``window`` characters after the cue (inside the
    same sentence), else ``default_date``. With ``dated_only`` an event without a date is dropped."""
    out: List[Event] = []
    for status, pat in CUES:
        for m in pat.finditer(text):
            if status == "retired" and _about_a_number(text, m.start()):
                continue
            if m.start() and text[m.start() - 1] in "\"“‘'":
                continue  # a quoted word ("accepted (PASS)" was withdrawn) is not a statement of the step's state
            if own_substeps and status == "closed" and _about_a_substep(text[max(0, m.start() - 60): m.start()], own_substeps):
                continue  # "Epsilon-15-0 accepted": a sub-step was accepted, not the step
            tail = text[m.end(): m.end() + window]
            end = SENTENCE_END.search(tail)
            seg = tail[: end.start()] if end else tail
            d = re.search(DATE, seg)
            if d is None and m.group(0).lower() == "done":  # "Done 2026-11-05": the date follows at once
                d = re.search(DATE, tail)
            date = d.group(1) if d else (_lead_date(text, m.start()) or default_date)
            if dated_only and date is None:
                continue
            line = base_line
            if lines_text is not None:
                upto = text[: m.start()].count("\n")
                line = base_line + upto
            out.append(Event(step, status, date, f"{label}:{line}: {_excerpt(text, m.start(), m.end())}", order))
    return out


STRUCK = re.compile(r"~~.+?~~", re.S)


def row_events(row: Row, order: int) -> List[Event]:
    """The events of a table row or bullet: every cue in its text belongs to its step (a cue without a date is kept). Since step 5-6 (C33) a
    table that has a Status column is read from that cell alone (the other cells hold evidence, notes and files, whose words are not the
    step's state), text struck through is not read (it was withdrawn), and a cue that follows the id of one of the step's own sub-steps in
    the same stretch ("Epsilon-15-0 accepted") is that sub-step's, not the step's."""
    text = STRUCK.sub(" ", row.status_text if row.status_text is not None else row.text)
    events = _cue_events(text, row.line, None, row.id, row.label, order, dated_only=False, own_substeps=row.id)
    return events


def sentence_events(text: str, label: str, known: set, order: int, *, default_date: Optional[str], dated_only: bool, skip_lines=(),
                    first_line: int = 1) -> List[Event]:
    """Events from prose: for each ``Step <id>`` mention, the first cue after it in the same sentence belongs to that step; and the
    form ``Opened <date> for step <id>``. Lines in ``skip_lines`` (the plan's table rows) are not read."""
    events: List[Event] = []
    for ln, line in enumerate(text.splitlines(), start=first_line):
        if ln in skip_lines or line.lstrip().startswith("|"):
            continue
        for m in OPENED_FOR.finditer(line):
            sid = m.group(1)
            if sid in known:
                d = re.search(DATE, line[m.start(): m.end() + 30])
                date = d.group(1) if d else default_date
                if date or not dated_only:
                    events.append(Event(sid, "open", date, f"{label}:{ln}: {_excerpt(line, m.start(), m.end())}", order))
        mentions = list(STEP_MENTION.finditer(line))
        for k, m in enumerate(mentions):
            sid = m.group(1)
            if sid not in known:
                continue
            stop = mentions[k + 1].start() if k + 1 < len(mentions) else len(line)
            seg = line[m.end(): stop]
            end = SENTENCE_END.search(seg)
            seg_end = m.end() + (end.start() if end else len(seg))
            span = line[m.end(): seg_end]
            first = None
            for status, pat in CUES:
                for cm in pat.finditer(span):
                    if status == "retired" and _about_a_number(span, cm.start()):
                        continue
                    if first is None or cm.start() < first[1].start():
                        first = (status, cm)
                    break
            if first is None or first[1].start() > 90:
                continue
            status, cm = first
            tail = line[m.end() + cm.end(): m.end() + cm.end() + 60]
            tend = SENTENCE_END.search(tail)
            d = re.search(DATE, tail[: tend.start()] if tend else tail)
            if d is None and cm.group(0).lower() == "done":
                d = re.search(DATE, tail)
            date = d.group(1) if d else default_date
            if date is None and dated_only:
                continue
            events.append(Event(sid, status, date, f"{label}:{ln}: {_excerpt(line, m.start(), m.end() + cm.end())}", order))
    return events


def progress_events(text: str, label: str, known: set) -> List[Event]:
    """Events of a progress ledger: sections ``## <date>`` of bullets; a statement is dated by its section when it names no date."""
    events: List[Event] = []
    date: Optional[str] = None
    for ln, line in enumerate(text.splitlines(), start=1):
        h = re.match(r"^#{1,4}\s+" + DATE, line)
        if h:
            date = h.group(1)
            continue
        if date is None or line.lstrip().startswith("#"):
            continue
        events += sentence_events(line, label, known, 2, default_date=date, dated_only=True, first_line=ln)
    return events


# --------------------------------------------------------------------------------------------------------------
# deciding

def decide(events: List[Event]) -> Tuple[str, Optional[str], Optional[str], List[Event], Optional[str]]:
    """(status, opened, closed, the events the decision rests on, the date of the cue that gave the status). The newest dated event wins;
    ties by RANK; with no dated event, the best-ranked undated one; with none at all, planned."""
    dated = [e for e in events if e.date]
    if dated:
        top = max(dated, key=lambda e: (e.date, RANK[e.status], -e.order))
        status = top.status
    elif events:
        top = max(events, key=lambda e: (RANK[e.status], -e.order))
        status = top.status
    else:
        return "planned", None, None, [], None
    opened = min((e.date for e in dated if e.status == "open"), default=None)
    closed = top.date if status == "closed" else None
    evidence = [e for e in events if e.status == status or e is top][:3]
    return status, opened, closed, evidence, top.date


# --------------------------------------------------------------------------------------------------------------
# where a step that is not closed has got to

def natural_key(sid: str) -> tuple:
    """A sort key that reads numbers as numbers: 2a-6 < 2a-6a < 2a-6c < 2a-7 < 2a-10."""
    return tuple((0, int(t), "") if t.isdigit() else (1, 0, t) for t in re.findall(r"\d+|[A-Za-z]+", sid))


def follows_mentions(text: str, label: str, child_ids: List[str], *, headings_date: bool) -> List[tuple]:
    """``[(date, child id, source)]``: the places that say a sub-step *follows* ("Correction step 2a-6c follows, with ..."), dated by the
    paragraph's bold lead sentence (the plan) or by the section heading (a progress ledger). An undated mention is not used."""
    out = []
    date: Optional[str] = None
    pats = {cid: re.compile(r"(?<![\w-])" + re.escape(cid) + r"(?![\w-])\s+follows\b") for cid in child_ids}
    for ln, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if headings_date:
            h = re.match(r"^#{1,4}\s+" + DATE, stripped)
            if h:
                date = h.group(1)
                continue
        elif stripped.startswith("**"):
            lead = re.match(r"^\*\*(.+?)\*\*", stripped)
            d = re.search(DATE, lead.group(1)) if lead else None
            date = d.group(1) if d else None
        elif stripped.startswith("#"):
            date = None
        if date is None:
            continue
        for cid, pat in pats.items():
            m = pat.search(line)
            if m:
                out.append((date, cid, f"{label}:{ln}: {_excerpt(line, m.start(), m.end())}"))
    return out


# --------------------------------------------------------------------------------------------------------------
# the step files

def step_file_trees(doc: Path) -> List[Path]:
    """The directories ``subplan_*`` of the plan: beside the document, or under a ``plan/`` there (any depth)."""
    found: List[Path] = []
    for base in (doc.parent, doc.parent / "plan"):
        if base.is_dir():
            found += [p for p in sorted(base.rglob("*")) if p.is_dir() and "subplan_" in p.name and p not in found]
    return found


def read_step_files(doc: Path, root: Path) -> List[dict]:
    """``[{id, parent, title, path, label, done_date}]`` for every ``.md`` file of the sub-plan trees."""
    out = []
    for d in step_file_trees(doc):
        parent = d.name.split("subplan_")[-1]
        for f in sorted(d.glob("*.md")):
            text, completed = complete_dates(_read(f))
            first = next((ln for ln in text.splitlines() if ln.lstrip().startswith("#")), "")
            heading = re.sub(r"^#+\s*", "", first.strip())
            title = re.sub(r"(?i)^step\s+", "", heading)
            title = re.sub(r"^" + re.escape(f.stem) + r"\s*[—–:.-]*\s*", "", title, flags=re.I).strip() or heading
            done = re.search(r"(?m)^##\s+Done\s*$(.*?)(?=^##\s|\Z)", text, flags=re.S)
            done_date = None
            if done:
                m = re.search(DATE, done.group(1))
                done_date = m.group(1) if m else ""
            out.append({"id": f.stem, "parent": parent, "title": _title(title, 100) or heading, "full": _full(title) or heading, "path": f, "label": _label(f, root), "done": done_date, "completed": completed})
    return out


# --------------------------------------------------------------------------------------------------------------
# the proposal

def seed_proposal(doc: Path, progress: Optional[Path] = None) -> dict:
    """Read the documents (only read) and build the proposal as plain data."""
    doc = Path(doc)
    root = _project_root(doc)
    doc_label = _label(doc, root)
    completed = 0
    text, n = complete_dates(_read(doc))
    completed += n
    rows = find_rows(text, doc_label)
    if not rows:
        raise Refused(f"no step found in {doc}: expected a table whose first column is the step, bold bullets '- **Step 3: ...**' or "
                      "'## Step 3 ...' headings")
    known = {r.id for r in rows}
    aliases = {a for r in rows for a in r.aliases}
    events: Dict[str, List[Event]] = {r.id: [] for r in rows}
    skip = set()
    for n, r in enumerate(rows):
        for e in row_events(r, 0):
            events[r.id].append(e)
        skip.add(r.line)
    for e in sentence_events(text, doc_label, known, 1, default_date=None, dated_only=True, skip_lines=skip):
        events[e.step].append(e)
    prog_label = None
    prog_text = None
    if progress is not None:
        prog_label = _label(Path(progress), root)
        prog_text, n = complete_dates(_read(Path(progress)))
        completed += n
        for e in progress_events(prog_text, prog_label, known):
            events[e.step].append(e)
    records: Dict[str, Record] = {}
    for r in rows:
        status, opened, closed, evidence, since = decide(events[r.id])
        rec = Record(id=r.id, title=r.title, parent=None, status=status, status_since=since, opened=opened, closed=closed,
                     confidence="high" if events[r.id] else "none", full=r.full)
        rec.source = [f"{r.label}:{r.line}: step {r.id}: {_clean(r.text)[:90]}…"] + [e.source for e in evidence]
        if not events[r.id]:
            rec.notes.append("no cue word about this step in the documents: planned")
        records[r.id] = rec
    for r in rows:  # a number struck through in the step column is retired, with the step that replaced it
        for a in r.aliases:
            if a not in records:
                records[a] = Record(id=a, title=f"(number {a}, renumbered {r.id})", parent=None, status="retired", confidence="high", full=f"(number {a}, renumbered {r.id})",
                                    notes=[f"the number {a} was retired; the step is now {r.id}"],
                                    source=[f"{r.label}:{r.line}: ~~{a}~~ {r.id}"])
    files = read_step_files(doc, root)
    completed += sum(f.get("completed", 0) for f in files)
    file_ids = {f["id"] for f in files}
    for f in files:
        parent = f["parent"] if (f["parent"] in records or f["parent"] in file_ids) else None
        rec = Record(id=f["id"], title=f["title"], parent=parent, source=[f"{f['label']}:1: {f['title'][:80]}"], full=f["full"])
        if parent is None:
            rec.notes.append(f"its directory names '{f['parent']}', which is no step of the plan: no parent")
        if f["done"] is not None:
            rec.status, rec.confidence = "closed", "high"
            rec.closed = f["done"] or None
            rec.status_since = rec.closed
            rec.source.append(f"{f['label']}: a '## Done' section" + (f" dated {f['done']}" if f["done"] else ""))
        records[rec.id] = rec
    # A step that is not closed has got as far as the sub-step the newest dated text says "follows": the sub-steps before it (in the
    # natural order of their ids, which is the order of the files) are taken as done, it as open, the later ones as planned.
    mentions = follows_mentions(text, doc_label, sorted(file_ids), headings_date=False)
    if progress is not None:
        mentions += follows_mentions(prog_text, prog_label, sorted(file_ids), headings_date=True)
    for parent, rec_parent in list(records.items()):
        if rec_parent.status not in ("open", "sent_back", "blocked", "running"):
            continue
        kids = sorted((r for r in records.values() if r.parent == parent and r.confidence == "none"), key=lambda r: natural_key(r.id))
        mine = [m for m in mentions if records.get(m[1]) is not None and records[m[1]].parent == parent]
        if not kids or not mine:
            continue
        top = max(mine, key=lambda m: (m[0], natural_key(m[1])))
        front = top[1]
        for k in kids:
            if natural_key(k.id) < natural_key(front):
                k.status, k.confidence = "closed", "inferred"
                k.notes.append(f"closed because the documents say {front} follows (inferred, not stated)")
                k.source.append(f"status inferred: {top[2]}")
            elif k.id == front:
                k.status, k.confidence = "open", "inferred"
                k.notes.append("open because the newest dated text says it follows (inferred)")
                k.source.append(top[2])
            else:
                k.status, k.confidence = "planned", "inferred"
                k.notes.append(f"planned: it comes after {front}, which follows (inferred)")
    for rec in records.values():  # a sub-step of a closed step is taken as closed, and says so
        if rec.parent and rec.confidence == "none" and records[rec.parent].status == "closed":
            rec.status, rec.confidence = "closed", "inferred"
            rec.notes.append(f"closed because its step {rec.parent} is closed (inferred, not stated)")
            rec.source.append(f"status inferred from step {rec.parent}: closed")
        elif rec.parent and rec.confidence == "none":
            rec.notes.append(f"its step {rec.parent} is {records[rec.parent].status}: this sub-step's own state is not in the documents")
    ordered = sorted(records.values(), key=lambda r: r.id)
    unique_titles(ordered)
    by_status: Dict[str, int] = {}
    for r in ordered:
        by_status[r.status] = by_status.get(r.status, 0) + 1
    return {
        "proposal": {
            "made_by": "viz ledger seed (a proposal: review it, then viz ledger accept; the ledger itself was not written)",
            "plan_document": str(doc), "progress_ledger": None if progress is None else str(progress),
            "steps_in_the_plan": len(rows), "step_files": len(files), "records": len(ordered), "by_status": by_status,
            "how_sure": {"high": sum(r.confidence == "high" for r in ordered), "inferred": sum(r.confidence == "inferred" for r in ordered),
                         "none": sum(r.confidence == "none" for r in ordered)},
            "dates_completed": completed,
            "reading": "status = the newest dated cue about the step (opened, closed, accepted, Done <date>, sent back, not accepted, "
                       "failed, blocked, retired); sub-steps of a closed step are taken as closed (inferred); the rest are planned. A date without a year "
                       "takes the year of the nearest dated heading or entry above it, else of the document's own dates" + (f" ({completed} completed this way)" if completed else ""),
        },
        "steps": [_as_dict(r) for r in ordered],
    }


def _as_dict(r: Record) -> dict:
    out = {"id": r.id, "title": r.title, "parent": r.parent, "status": r.status, "status_since": r.status_since, "opened": r.opened, "closed": r.closed,
           "confidence": r.confidence, "source": r.source[:6]}
    if r.notes:
        out["notes"] = r.notes
    return out


def write_proposal(proposal: dict, out: Path, project=None) -> None:
    """Write the proposal to ``out``: never over a document it was read from, never over the ledger."""
    out = Path(out)
    src = {Path(proposal["proposal"]["plan_document"]).resolve()}
    if proposal["proposal"]["progress_ledger"]:
        src.add(Path(proposal["proposal"]["progress_ledger"]).resolve())
    if out.resolve() in src:
        raise Refused(f"refused: --out {out} is a document the proposal was read from")
    if project is not None and out.resolve() == project.steps_path.resolve():
        raise Refused("refused: seeding never writes the ledger itself; write a proposal file and use viz ledger accept")
    io.write_yaml(out, proposal)


# --------------------------------------------------------------------------------------------------------------
# accepting

LEDGER_FIELDS = ("id", "title", "parent", "status", "status_since", "opened", "closed", "passes", "compute_s", "downloads_bytes", "products_written",
                 "executor", "decisions", "notes")


def accept(project, proposal_path: Path, skip_existing: bool = False) -> Tuple[List[str], List[str]]:
    """Merge a reviewed proposal into the steps ledger: (added ids, skipped ids). An id already in the ledger is a conflict (refused,
    nothing written) unless ``skip_existing``. The proposal's ``confidence`` and ``source`` are not copied; a note says what a record
    was seeded from."""
    try:
        data = io.read_yaml(Path(proposal_path))
    except OSError as exc:
        raise Refused(f"{proposal_path}: {exc.strerror or exc}") from None
    if not isinstance(data, dict) or not isinstance(data.get("steps"), list):
        raise Refused(f"{proposal_path} is not a seeding proposal: it has no 'steps' list")
    ledgers.check_no_ordering(data, proposal_path)
    records = steps.load_steps(project)
    have = {r["id"] for r in records}
    new, added, skipped = [], [], []
    for item in data["steps"]:
        sid = item.get("id")
        if sid in have:
            skipped.append(sid)
            continue
        rec = {k: item[k] for k in LEDGER_FIELDS if k in item and item[k] is not None}
        # (C25) status_since comes from a dated cue of the plan document, which the proposal carries, or from a command that changes a status
        # (viz ledger open, close, set); accepting is not a change of status, so an undated record gets none and its automatic blocker
        # counts from the day it is first seen
        how = item.get("confidence")
        first = (item.get("source") or [""])[0]
        rec["notes"] = list(rec.get("notes", [])) + [f"seeded from the project's documents ({how or 'unrated'}): {first}".strip()]
        new.append(rec)
        added.append(sid)
    if skipped and not skip_existing:
        raise Refused(f"the ledger already has {', '.join(skipped[:8])}{' ...' if len(skipped) > 8 else ''}: nothing was merged "
                      "(--skip-existing merges the others)")
    merged = records + [steps._normalise(r) for r in new]
    try:
        # validate the merged ledger as a whole before it is written (schema, parents, cycles)
        from . import schemas

        ids = {r["id"] for r in merged}
        for r in merged:
            if r["parent"] is not None and r["parent"] not in ids:
                raise ValidationError(f"item '{r['id']}': field 'parent': there is no step '{r['parent']}'")
        steps.save_steps(project, merged)
        steps.load_steps(project)
    except ValidationError as exc:
        raise Refused(f"the proposal does not make a valid ledger: {exc}") from None
    return added, skipped
