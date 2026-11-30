"""Plain-text helpers: aligned tables, sparklines, short descriptions of rules."""

from __future__ import annotations

import math
import re
from typing import Iterable, List, Optional, Sequence

SPARK = "▁▂▃▄▅▆▇█"
UNKNOWN_MARK = "·"


def format_d(d) -> str:
    """The distance to the expectation as every page prints it (C43): two decimals, ``inf``, or nothing when there is none. ``d`` is a number,
    ``"inf"`` (how the cards store infinity) or None."""
    if d is None:
        return ""
    if d == "inf" or (isinstance(d, float) and math.isinf(d)):
        return "inf"
    return f"{float(d):.2f}"


def table(headers: Sequence[str], rows: Iterable[Sequence[str]]) -> str:
    """Left-aligned columns separated by two spaces; the last column is not padded."""
    rows = [[str(c) for c in r] for r in rows]
    widths = [len(h) for h in headers]
    for r in rows:
        for i, c in enumerate(r):
            widths[i] = max(widths[i], len(c))

    def line(cells: Sequence[str]) -> str:
        parts = [c.ljust(widths[i]) for i, c in enumerate(cells)]
        return "  ".join(parts).rstrip()

    return "\n".join([line(headers)] + [line(r) for r in rows])


def sparkline(values: Sequence[Optional[float]]) -> str:
    """One character per value. ``None`` (unknown, or no number) shows as '·'; infinity as the top bar.

    Finite values are scaled between their minimum and maximum; a constant series shows as '▄' (as '▁' when an
    infinite value is present, so that the infinity stands out).
    """
    finite = [v for v in values if v is not None and math.isfinite(v)]
    has_inf = any(v is not None and math.isinf(v) for v in values)
    lo = min(finite) if finite else 0.0
    hi = max(finite) if finite else 0.0
    out: List[str] = []
    for v in values:
        if v is None:
            out.append(UNKNOWN_MARK)
        elif math.isinf(v):
            out.append(SPARK[-1])
        elif hi == lo:
            out.append(SPARK[0] if has_inf else SPARK[3])
        else:
            out.append(SPARK[int(round((v - lo) / (hi - lo) * (len(SPARK) - 1)))])
    return "".join(out)


def significance_text(rule) -> str:
    """``nsigma 3``, ``abs 0.5``, ``any_change``, ``ks nsigma 3``; an em dash for none."""
    if not rule:
        return "—"
    if rule.get("any_change"):
        return "any_change"
    parts = []
    if "test" in rule:
        parts.append(str(rule["test"]))
    for key in ("nsigma", "abs", "rel"):
        if key in rule:
            parts.append(f"{key} {rule[key]}")
    return " ".join(parts)


_BLANKS = re.compile(r"[ \t\r\n\f\v]+")


def one_line(text) -> str:
    """C34: a record's text on one line, whoever wrote it: every run of white space (newlines, tabs, repeated spaces) becomes one space and
    the ends are trimmed. A ledger entered by hand, or written by an older tool, may hold a field that runs over several lines; a page that
    showed it as it is would break its Markdown (a list item or a table row ends at the end of the line). A no-break space stays: it is
    there on purpose."""
    return _BLANKS.sub(" ", str(text)).strip(" ")


def md_cell(text: str) -> str:
    """Make a string safe inside a Markdown table cell: on one line (C34), with its pipes escaped."""
    return one_line(text).replace("|", "\\|")


# --------------------------------------------------------------------------------------------------------------
# text drawn in a figure (C39)

#: where an identifier may break, as in the PDF's tables (C26): after one of these, never inside a word
ID_BREAKS = "-_."


def id_pieces(word: str) -> list:
    """``auto-check-non_finite`` as ``["auto-", "check-", "non_", "finite"]``: a word cut after each ``-``, ``_`` and ``.``, which stays at
    the end of its piece. The pieces joined give the word back."""
    pieces, cur = [], ""
    for ch in word:
        cur += ch
        if ch in ID_BREAKS:
            pieces.append(cur)
            cur = ""
    if cur:
        pieces.append(cur)
    return pieces


def wrap_ids(text: str, width: int) -> list:
    """C39: the lines of ``text`` for a column ``width`` characters wide. A line breaks at a space, and a word longer than the width breaks
    only after ``-``, ``_`` or ``.`` (as the PDF's tables do): never inside a word. A piece that is still longer than the width stays
    whole, so the line is longer than ``width`` rather than an identifier cut in two. Never returns no line."""
    lines: list = []
    line = ""
    for word in one_line(text).split(" "):
        if not word:
            continue
        for k, piece in enumerate(id_pieces(word) if len(word) > width else [word]):
            gap = " " if (line and k == 0) else ""
            if line and len(line) + len(gap) + len(piece) > width:
                lines.append(line)
                line = piece
            else:
                line += gap + piece
    if line:
        lines.append(line)
    return lines or [""]


def cut_words(text: str, limit: int, ellipsis: str = "\u2026") -> str:
    """C39: ``text`` on one line and at most about ``limit`` characters, cut at the end of a word, or inside an identifier after one of ``-``
    ``_`` ``.``, and ended with an ellipsis; never in the middle of a word. A first word longer than ``limit`` is kept whole."""
    t = one_line(text)
    if len(t) <= limit:
        return t
    best = 0
    for i in range(1, limit + 1):
        if t[i] == " " or t[i - 1] in ID_BREAKS and t[i - 1] != " ":
            best = i
    if best == 0:  # the first word is longer than the limit: keep it whole
        best = t.find(" ") if " " in t else len(t)
    return t[:best].rstrip() + (ellipsis if best < len(t) else "")
