"""One document model for the surfaces that carry the same content (plan D16, step 4).

The status page is made once, as blocks of Markdown-flavoured text, and every surface renders those blocks: ``STATUS.md`` here,
``status.html`` and the PDF in steps 4-2 and 4-3. The three therefore cannot differ in content: a number is written once.

A **block** is a dict:

* ``{"type": "heading", "level": 1..4, "text"}``
* ``{"type": "para", "text"}``
* ``{"type": "bullets", "ordered": bool, "items": [item, ...]}`` where an item is a string, or ``{"text", "children": [block, ...]}``
* ``{"type": "table", "header": [str], "rows": [[str]]}``
* ``{"type": "image", "src", "alt", "href"}``
* ``{"type": "raw", "lines": [str]}``: lines kept exactly as they are (a block another document repeats verbatim, such as the scorecard's
  Attention block); a renderer shows lines that start with ``- `` as a list

**Text** is Markdown-flavoured and has three inline forms only: ``**bold**``, `` `code` `` and ``[text](href)``. Everything else is
literal text. ``inline_tokens`` splits a string into ``(kind, text, href)`` so that any renderer can turn it into its own markup, and
``plain`` gives the words alone (what the surfaces are compared on).
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple, Union

from .text import one_line

Block = Dict[str, Any]
Item = Union[str, Dict[str, Any]]

# a code span, a bold run or a link; the first one that starts earliest wins
_INLINE = re.compile(r"`([^`]+)`|\*\*(.+?)\*\*|\[([^\]]+)\]\(([^)\s]+)\)")


# C34: every text a block carries is on one line, whoever wrote the record it comes from (a hand-entered ledger, an older tool): a list item
# and a table row end at the end of the line, so a field that ran over several lines would break the page.

def _one(item: Item) -> Item:
    if isinstance(item, str):
        return one_line(item)
    return {**item, "text": one_line(item["text"])}


def heading(level: int, text: str) -> Block:
    return {"type": "heading", "level": level, "text": one_line(text)}


def para(text: str) -> Block:
    return {"type": "para", "text": one_line(text)}


def bullets(items: Sequence[Item], ordered: bool = False) -> Block:
    return {"type": "bullets", "ordered": ordered, "items": [_one(it) for it in items]}


def table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> Block:
    return {"type": "table", "header": [one_line(c) for c in header], "rows": [[one_line(c) for c in r] for r in rows]}


def image(src: str, alt: str, href: Optional[str] = None) -> Block:
    """An image; ``href``, when given, is where a surface that can link (HTML) sends a click. Markdown shows the plain image."""
    return {"type": "image", "src": src, "alt": one_line(alt), "href": href}


def raw(lines: Sequence[str]) -> Block:
    """Lines kept as they are, except that a line that holds a line break is joined into one (C34): the spaces at its start, which make a
    nested list, stay."""
    return {"type": "raw", "lines": [re.sub(r"[ \t]*[\r\n]+[ \t]*", " ", ln) for ln in lines]}


# --------------------------------------------------------------------------------------------------------------
# inline text

def inline_tokens(text: str) -> Iterator[Tuple[str, str, str]]:
    """``(kind, text, href)`` for the pieces of ``text``: kind is ``text``, ``bold``, ``code`` or ``link`` (href is "" except for a link)."""
    pos = 0
    for m in _INLINE.finditer(text):
        if m.start() > pos:
            yield "text", text[pos:m.start()], ""
        if m.group(1) is not None:
            yield "code", m.group(1), ""
        elif m.group(2) is not None:
            yield "bold", m.group(2), ""
        else:
            yield "link", m.group(3), m.group(4)
        pos = m.end()
    if pos < len(text):
        yield "text", text[pos:], ""


def plain(text: str) -> str:
    """The words of ``text`` without the inline markup (links keep their text, not their address)."""
    return "".join(t for _, t, _ in inline_tokens(text))


def item_text(item: Item) -> str:
    return item if isinstance(item, str) else item["text"]


def item_children(item: Item) -> List[Block]:
    return [] if isinstance(item, str) else list(item.get("children") or [])


def plain_text(blocks: Sequence[Block]) -> str:
    """The words of a document, one line per heading, paragraph, item, table row and image, markup removed and white space normalised:
    what two surfaces are compared on."""
    lines: List[str] = []

    def walk(bs: Sequence[Block]) -> None:
        for b in bs:
            kind = b["type"]
            if kind in ("heading", "para"):
                lines.append(plain(b["text"]))
            elif kind == "bullets":
                for it in b["items"]:
                    lines.append(plain(item_text(it)))
                    walk(item_children(it))
            elif kind == "table":
                lines.append(" | ".join(plain(c) for c in b["header"]))
                lines.extend(" | ".join(plain(c) for c in row) for row in b["rows"])
            elif kind == "image":
                lines.append(b["alt"])
            elif kind == "raw":
                lines.extend(plain(ln[2:] if ln.startswith("- ") else ln) for ln in b["lines"])

    walk(blocks)
    return "\n".join(re.sub(r"\s+", " ", ln).strip() for ln in lines)


# --------------------------------------------------------------------------------------------------------------
# Markdown

def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _md_bullets(b: Block, indent: str) -> List[str]:
    out: List[str] = []
    for n, it in enumerate(b["items"], start=1):
        mark = f"{n}. " if b["ordered"] else "- "
        out.append(f"{indent}{mark}{item_text(it)}")
        for child in item_children(it):
            if child["type"] == "bullets":
                out += _md_bullets(child, indent + "  ")
            else:
                out += [indent + "  " + ln for ln in _md_block(child)]
    return out


def _md_block(b: Block) -> List[str]:
    kind = b["type"]
    if kind == "heading":
        return ["#" * b["level"] + " " + b["text"]]
    if kind == "para":
        return [b["text"]]
    if kind == "bullets":
        return _md_bullets(b, "")
    if kind == "table":
        head = "| " + " | ".join(_cell(c) for c in b["header"]) + " |"
        sep = "|" + "|".join("---" for _ in b["header"]) + "|"
        return [head, sep] + ["| " + " | ".join(_cell(c) for c in row) + " |" for row in b["rows"]]
    if kind == "image":
        return [f"![{b['alt']}]({b['src']})"]
    if kind == "raw":
        return list(b["lines"])
    raise ValueError(f"unknown block type {kind!r}")


def to_markdown(blocks: Sequence[Block]) -> str:
    """The blocks as Markdown: a blank line between blocks, a nested list indented under its item."""
    return "\n\n".join("\n".join(_md_block(b)) for b in blocks) + "\n"
