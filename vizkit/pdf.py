"""``viz pdf [--iteration ID]``: the PDF snapshot of an iteration (plan D16: a document is a local PDF made with xelatex).

``viz/out/snapshot.pdf`` is written beside its sources, ``viz/out/snapshot/`` (``snapshot.tex``, the log, and copies of the figure
PDFs it includes). It is a separate command: ``viz build`` does not run xelatex. In this order:

1. the status page, with exactly the content of ``STATUS.md`` (the blocks of ``status.document``, read from ``status.json``);
2. the scorecard of the iteration: header, Attention, Checks, Residuals, the table (on landscape pages) and the legend;
3. the instrument panel, one page;
4. the figures, one per page with its caption and a summary of its card, in the order F0-flow, F1 and F1R, F2 per parameter, F3, F4,
   then the F0 figures of the products.

Typesetting: xelatex with ``fontspec`` and TeX Gyre Heros, the font of the figures. Every string that comes from the project goes through
one escaping function (``tex_text``) for ``\\ # $ % & _ { } ~ ^ < >``, drops what LaTeX cannot take, sets what the main font lacks in a
fallback font and lets a long unbroken token break. xelatex runs twice, in batch mode, with a timeout of 120 s; a failure names the first
LaTeX error and leaves the previous ``snapshot.pdf`` where it was. The PDF is content-deterministic (its text is the same for the same
inputs), not byte-deterministic.
"""

from __future__ import annotations

import datetime
import functools
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from . import doc as docmod
from . import io, scorecard, status as status_mod
from .errors import Refused

TIMEOUT_S = 120
MAIN_FONT = "texgyreheros-regular.otf"
FALLBACK_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
LONG_TOKEN, CHUNK = 40, 20  # a run of characters with no place to break (a hash), longer than LONG_TOKEN, may break every CHUNK characters
TABLE_TOKEN = 8  # in a table cell (narrow), a token longer than TABLE_TOKEN that is no id may break after one of PLAIN_BREAKS
WORD_MIN = 7  # a plain word can be hyphenated by TeX: its column may be as narrow as this many characters; an id cannot, so it counts in full
PLAIN_BREAKS = "–—/:,;="  # the dash of a range, a slash, a colon, a comma: where a path or a range may end a line in a table cell
ID_BREAKS = "-_."  # (C26) a line may break inside an id only after one of these, never inside a word of it
ID_CAP = 0.40  # the first column of a table of ids is as wide as its longest id, but never more than this share of the text width
PUNCT_BEFORE, PUNCT_AFTER = "([{\"'", ")]}\"',;:!?."  # round an id in running text; they stay with the first and the last piece of it
ID_CORE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]*[A-Za-z0-9]$")
NUMBERISH = re.compile(r"^[+\-]?[\d.,]+([eE][+\-]?\d+)?%?$")  # 0.9355, 2026-11-04, 4.7e-05: never an id, never broken

PREAMBLE = r"""\documentclass[10pt,a4paper]{article}
\usepackage[a4paper,margin=16mm,headheight=14pt,footskip=10mm]{geometry}
\usepackage{fontspec}
\setmainfont{texgyreheros-regular.otf}[BoldFont=texgyreheros-bold.otf,ItalicFont=texgyreheros-italic.otf,BoldItalicFont=texgyreheros-bolditalic.otf]
\setsansfont{texgyreheros-regular.otf}[BoldFont=texgyreheros-bold.otf,ItalicFont=texgyreheros-italic.otf,BoldItalicFont=texgyreheros-bolditalic.otf]
\setmonofont{texgyrecursor-regular.otf}[BoldFont=texgyrecursor-bold.otf,ItalicFont=texgyrecursor-italic.otf,BoldItalicFont=texgyrecursor-bolditalic.otf,Scale=MatchLowercase]
\renewcommand{\familydefault}{\sfdefault}
\newfontfamily\fallbackfont{DejaVuSans.ttf}
\usepackage{longtable,array,graphicx,fancyhdr,pdflscape,enumitem,xcolor}
\usepackage[hidelinks]{hyperref}
\setlength{\parindent}{0pt}
\setlength{\parskip}{0.45em}
\setlength{\emergencystretch}{4em}
\setlist{leftmargin=*,nosep,itemsep=0.2em}
\pagestyle{fancy}
\fancyhf{}
\fancyhead[L]{\small HEADLEFT}
\fancyhead[R]{\small HEADRIGHT}
\fancyfoot[C]{\small\thepage}
\renewcommand{\headrulewidth}{0.3pt}
\begin{document}
"""


# --------------------------------------------------------------------------------------------------------------
# escaping

#: the characters LaTeX treats as special (and ``-``, which is followed by an empty box so that two hyphens are never read as a dash and a
#: long identifier may break after one)
SPECIAL = {"\\": r"\textbackslash{}", "#": r"\#", "$": r"\$", "%": r"\%", "&": r"\&", "_": r"\_", "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}",
           "^": r"\textasciicircum{}", "<": r"\textless{}", ">": r"\textgreater{}", "-": "-\\hspace{0pt}"}


@functools.lru_cache(maxsize=None)
def _cmap(path: str) -> Optional[frozenset]:
    """The code points a font file has a glyph for, or None when they cannot be read (then everything is assumed covered)."""
    try:
        from fontTools.ttLib import TTFont

        with TTFont(path, lazy=True) as font:
            return frozenset(font.getBestCmap())
    except Exception:  # noqa: BLE001 - fontTools missing or the file unreadable: no information
        return None


def _main_font_path() -> Optional[str]:
    try:
        out = subprocess.run(["kpsewhich", MAIN_FONT], capture_output=True, text=True, timeout=20).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return out or None


def _fallback_font_path() -> Optional[str]:
    if Path(FALLBACK_FONT).is_file():
        return FALLBACK_FONT
    try:
        out = subprocess.run(["kpsewhich", "DejaVuSans.ttf"], capture_output=True, text=True, timeout=20).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return out or None


@functools.lru_cache(maxsize=None)
def coverage() -> Tuple[Optional[frozenset], Optional[frozenset]]:
    main = _main_font_path()
    fb = _fallback_font_path()
    return (_cmap(main) if main else None), (_cmap(fb) if fb else None)


def tex_char(ch: str) -> str:
    """One character as LaTeX: escaped if it is special, dropped if LaTeX cannot take it, set in the fallback font if the main font has no
    glyph for it, and named (``U+XXXX``) if neither has."""
    if ch in SPECIAL:
        return SPECIAL[ch]
    o = ord(ch)
    if o < 32 or o == 127 or 0x80 <= o < 0xA0 or 0xD800 <= o <= 0xDFFF or o in (0xFFFE, 0xFFFF) or o == 0xFEFF:
        return ""
    main, fallback = coverage()
    if main is None or o in main:
        return ch
    if fallback is not None and o in fallback:
        return "{\\fallbackfont " + ch + "}"
    return f"[U+{o:04X}]"


def split_punct(tok: str) -> Tuple[str, str, str]:
    """``(before, core, after)``: the brackets and quotes in front of a token and the punctuation behind it, and what is left."""
    i, j = 0, len(tok)
    while i < j and tok[i] in PUNCT_BEFORE:
        i += 1
    while j > i and tok[j - 1] in PUNCT_AFTER:
        j -= 1
    return tok[:i], tok[i:j], tok[j:]


def is_id(core: str) -> bool:
    """An identifier: letters, digits and the separators ``- _ .``, with a separator inside it and a letter somewhere (not a number, not a
    date): ``auto-unexpected-res.model_pattern.runs_p-it1``, ``calib_offset``, ``F2-sel_eff``."""
    return bool(ID_CORE.match(core)) and any(c in ID_BREAKS for c in core) and any(c.isalpha() for c in core) and not NUMBERISH.match(core)


def id_pieces(core: str) -> List[str]:
    """An id cut after each of its separators: the pieces a line may end with (``auto-``, ``unexpected-``, ``res.``, ``model_`` ...)."""
    return re.findall(r"[^-_.]+[-_.]*|[-_.]+", core)


MIN_PIECE = 3  # the primer and the decisions pages: a line never holds fewer than this many characters of an id alone (not counting the separators)


def break_pieces(core: str, min_piece: int = 0) -> List[str]:
    """``id_pieces`` with every piece of fewer than ``min_piece`` characters joined to its neighbour, so that a break never leaves one or two characters alone on a
    line: with ``min_piece=3``, ``res.model_pattern.runs_p`` breaks after ``res.``, ``model_`` or ``pattern.``, never before the ``p`` (step 6-0-4-1). A short id stays
    whole. ``min_piece=0`` (the default, which the snapshot PDF and the review document keep) leaves the pieces as ``id_pieces`` gives them."""
    out: List[str] = []
    for piece in id_pieces(core):
        if out and len(piece.strip("-_.")) < min_piece:
            out[-1] += piece
        else:
            out.append(piece)
    if len(out) > 1 and len(out[0].strip("-_.")) < min_piece:
        out[1] = out[0] + out[1]
        out.pop(0)
    return out


def _id_tex(before: str, core: str, after: str, min_piece: int = 0) -> str:
    """An id as boxes joined by break points: a line may end after ``-``, ``_`` or ``.`` and nowhere else (and never leaves one or two characters alone), and TeX
    cannot hyphenate inside a box."""
    pieces = break_pieces(core, min_piece)
    pieces[0], pieces[-1] = before + pieces[0], pieces[-1] + after
    return "\\allowbreak{}".join("\\mbox{" + "".join(tex_char(c) for c in piece) + "}" for piece in pieces)


def tex_text(text, breakable: bool = False, min_piece: int = 0) -> str:
    """Any string from the project as LaTeX text: escaped; an id may break only after ``-``, ``_`` or ``.`` and never inside a word (C26); with
    ``breakable`` (the cells of a table) a long token that is no id may also break after a dash, a slash, a colon or a comma; a long token with no place to break (a hash) may break
    every ``CHUNK`` characters."""
    parts: List[str] = []
    for tok in re.split(r"(\s+)", str(text)):
        if not tok:
            continue
        if tok.isspace():
            parts.append(" ")
            continue
        before, core, after = split_punct(tok)
        if core and is_id(core):
            parts.append(_id_tex(before, core, after, min_piece))
        elif breakable and len(tok) > TABLE_TOKEN and any(c in PLAIN_BREAKS for c in tok):
            parts.append("".join(tex_char(c) + ("\\allowbreak{}" if c in PLAIN_BREAKS else "") for c in tok))
        elif len(tok) > LONG_TOKEN:
            parts.append("\\allowbreak{}".join("".join(tex_char(c) for c in tok[i:i + CHUNK]) for i in range(0, len(tok), CHUNK)))
        else:
            parts.append("".join(tex_char(c) for c in tok))
    return "".join(parts)


def tex_inline(text, breakable: bool = False, min_piece: int = 0) -> str:
    out = []
    for kind, piece, _href in docmod.inline_tokens(str(text)):
        t = tex_text(piece, breakable, min_piece)
        out.append(f"\\textbf{{{t}}}" if kind == "bold" else (f"\\texttt{{{t}}}" if kind == "code" else t))
    return "".join(out)


# --------------------------------------------------------------------------------------------------------------
# blocks as LaTeX

PORTRAIT_MM, LANDSCAPE_MM = 178.0, 265.0  # the text width of an A4 page with 16 mm margins
CHAR_MM = 2.2  # the width of one character of the table font in mm (a code span in the monospace font is the widest: a token that cannot break must fit)
TABCOLSEP_PT = 4  # \tabcolsep of the tables (the default 6 pt leaves the dense tables of the status page and the scorecard too little room)
PAD_MM = 2 * TABCOLSEP_PT * 25.4 / 72.27 + 0.1  # the two column separators of a cell


def _runs(cell: str) -> List[int]:
    """The lengths of the runs of a cell that cannot be broken (see ``tex_text``): the pieces of an id, a plain word between its hyphens, a
    path between its slashes."""
    out: List[int] = []
    for tok in cell.split():
        before, core, after = split_punct(tok)
        if core and is_id(core):
            pieces = id_pieces(core)
            pieces[0], pieces[-1] = before + pieces[0], pieces[-1] + after
            out += [len(p) for p in pieces]
        elif len(tok) > TABLE_TOKEN and any(c in PLAIN_BREAKS for c in tok):
            out += [len(p) for p in re.split("(?<=[" + PLAIN_BREAKS + "])", tok) if p]
        elif len(tok) > LONG_TOKEN:
            out.append(CHUNK)
        else:
            out += [min(len(p), WORD_MIN) for p in re.split(r"(?<=-)", tok) if p]
    return out


def _is_id_column(cells: Sequence[str]) -> bool:
    """A column of ids: every cell one token, and at least one of them an id."""
    return bool(cells) and all(len(c.split()) == 1 for c in cells) and any(is_id(split_punct(c)[1]) for c in cells)


def _share(weights: Sequence[float], minima: Sequence[float], total: float) -> List[float]:
    """``total`` shared out by ``weights``, but never less than ``minima``; if that does not fit, the columns that have room give it up."""
    width = [max(total * w / sum(weights), m) for w, m in zip(weights, minima)]
    for _ in range(20):
        excess = sum(width) - total
        slack = [w - m for w, m in zip(width, minima)]
        if excess <= 0.01 or sum(slack) <= 0.01:
            break
        f = min(1.0, excess / sum(slack))
        width = [w - s * f for w, s in zip(width, slack)]
    return width


def _widths_mm(header: Sequence[str], rows: Sequence[Sequence[str]], total_mm: float) -> List[float]:
    """Column widths in mm: shared out by how much each column has to say (at least 5 and at most 38 characters' worth), but never less
    than its longest unbreakable run needs; if that does not fit, the columns that have room give it up. The first column of a table of
    ids (the blocker board, the residual list) is as wide as its longest id, where the page allows (C26): at most ``ID_CAP`` of the width,
    and no wider than what the other columns leave when each has its minimum."""
    n = len(header)
    cells = [[docmod.plain(header[i])] + [docmod.plain(r[i]) for r in rows if i < len(r)] for i in range(n)]
    weight = [max(5, min(max(len(c) for c in col), 38)) for col in cells]
    token = [min(max((x for c in col for x in _runs(c)), default=1), 60) * CHAR_MM for col in cells]
    avail = total_mm - n * PAD_MM
    if n > 1 and _is_id_column(cells[0][1:]):
        first = max(token[0], min(max(len(c) for c in cells[0][1:]) * CHAR_MM, ID_CAP * avail, avail - sum(token[1:])))
        return [first] + _share(weight[1:], token[1:], avail - first)
    return _share(weight, token, avail)


def _table(b: dict, size: str = "\\small", width_mm: float = PORTRAIT_MM) -> List[str]:
    header, rows = b["header"], b["rows"]
    spec = "".join(f">{{\\raggedright\\arraybackslash}}p{{{w:.1f}mm}}" for w in _widths_mm(header, rows, width_mm))
    lines = [f"{{{size}", f"\\setlength{{\\tabcolsep}}{{{TABCOLSEP_PT}pt}}", f"\\begin{{longtable}}{{{spec}}}", "\\hline",
             " & ".join(f"\\textbf{{{tex_inline(h, True)}}}" for h in header) + " \\\\ \\hline", "\\endhead"]
    lines += [" & ".join(tex_inline(c, True) for c in row) + " \\\\ \\hline" for row in rows]
    lines += ["\\end{longtable}", "}"]
    return lines


def heading_tex(level: int, title_tex: str) -> str:
    """A heading that is ragged on the right (a long identifier in a title cannot overflow) and keeps with what follows it."""
    size = {1: "\\Large", 2: "\\large"}.get(level, "\\normalsize")
    return f"\\par\\vspace{{0.8em}}{{\\raggedright\\bfseries{size} {title_tex}\\par}}\\nopagebreak\\vspace{{0.2em}}"


def _bullets(b: dict, images: Dict[str, str], width_mm: float, depth: int = 0) -> List[str]:
    env = "enumerate" if b["ordered"] else "itemize"
    lines = [f"\\begin{{{env}}}"]
    for it in b["items"]:
        lines.append("\\item " + tex_inline(docmod.item_text(it)))
        for child in docmod.item_children(it):
            lines += _block(child, images, width_mm, depth + 1)
    lines.append(f"\\end{{{env}}}")
    return lines


def _block(b: dict, images: Dict[str, str], width_mm: float, depth: int = 0) -> List[str]:
    kind = b["type"]
    if kind == "heading":
        return [heading_tex(b["level"], tex_inline(b["text"]))]
    if kind == "para":
        return [tex_inline(b["text"]), ""]
    if kind == "bullets":
        return _bullets(b, images, width_mm, depth)
    if kind == "table":
        return _table(b, width_mm=width_mm)
    if kind == "image":
        name = images.get(b["src"])
        return [f"\\begin{{center}}\\includegraphics[width=0.8\\linewidth,height=0.45\\textheight,keepaspectratio]{{{name}}}\\end{{center}}"] if name else [tex_text(b["alt"]), ""]
    if kind == "raw":
        if b["lines"] and b["lines"][0].startswith("- "):
            return _bullets({"ordered": False, "items": [ln[2:] if ln.startswith("- ") else ln for ln in b["lines"]]}, images, width_mm, depth)
        return [tex_inline(ln) + "\n" for ln in b["lines"]]
    raise ValueError(f"unknown block type {kind!r}")


def blocks_to_latex(blocks: Sequence[dict], images: Optional[Dict[str, str]] = None, width_mm: float = PORTRAIT_MM) -> str:
    images = images or {}
    lines: List[str] = []
    for b in blocks:
        lines += _block(b, images, width_mm)
        lines.append("")
    return "\n".join(lines)


# --------------------------------------------------------------------------------------------------------------
# what goes into the document

ORDER = ("F0-flow", "F1", "F1R", "F2", "F3", "F4", "F0")


class Fig:
    def __init__(self, card: dict, directory: Path, ext: str):
        self.card, self.id, self.dir, self.ext = card, card["id"], directory, ext

    @property
    def source(self) -> Path:
        return self.dir / f"{self.id}.{self.ext}"


def _order(f: "Fig") -> tuple:
    if f.id == "F0-flow":
        return (0, f.id)
    fam = f.card["family"]
    rank = {"F1": 1, "F1R": 1, "F2": 2, "F3": 3, "F4": 4, "F0": 5}.get(fam, 6)
    return (rank, f.id)


def collect_figures(project, iid: str) -> Tuple[List[Fig], str]:
    """The figures of iteration ``iid`` and where they come from: the current build's directories (figure PDFs) or, for an iteration that
    was closed, the figures kept when it closed (``viz/out/history/<id>/figures``: PNG)."""
    top = project.out_dir / "scorecard.json"
    current = top.is_file() and json.loads(io.read_text_input(top))["header"]["iteration"] == iid
    figs: List[Fig] = []
    if current:
        dirs = [(project.figures_dir, "*.json"), (project.probes_dir, "*/F3-*.json"), (project.process_dir, "F4-*.json")]
        for d, pattern in dirs:
            for p in sorted(d.glob(pattern)) if d.is_dir() else []:
                card = json.loads(io.read_text_input(p))
                if isinstance(card, dict) and {"id", "family", "title", "caption", "producer", "verdicts", "marked", "checks", "inputs"} <= set(card):
                    figs.append(Fig(card, p.parent, "pdf"))  # (a json that is no card is an orphan file, not a figure)
        return sorted(figs, key=_order), "the current build"
    kept = project.history_dir / iid / "figures"
    if not kept.is_dir():
        raise Refused(f"iteration '{iid}' has no figures on disk: it is not the iteration of the last build, and no figures were kept when it closed "
                      f"({project.rel(kept)} does not exist)")
    for p in sorted(kept.glob("*.json")):
        figs.append(Fig(json.loads(io.read_text_input(p)), kept, "png"))
    return sorted(figs, key=_order), f"the figures kept when {iid} closed"


def _picture(name: str, height: str = "0.52") -> str:
    return f"\\begin{{center}}\\includegraphics[width=\\linewidth,height={height}\\textheight,keepaspectratio]{{{name}}}\\end{{center}}"


def _figure_tex(f: Fig, name: str) -> List[str]:
    c = f.card
    lines = ["\\clearpage", heading_tex(2, f"{tex_text(c['id'])} — {tex_text(c['title'])}"), _picture(name), tex_text(c["caption"]), ""]
    if c.get("what_to_look_for"):
        lines += [f"\\textbf{{What to look for:}} {tex_text(c['what_to_look_for'])}", ""]
    rows = []
    for pid, v in sorted(c["verdicts"].items()):
        rows.append([f"`{pid}`", v["computed"], ", ".join(e["verdict"] for e in v["eye"]) or "—"])
    if rows:
        lines += _table(docmod.table(["Parameter", "Computed", "Eye"], rows), "\\footnotesize")
    if c["marked"]:
        lines += _table(docmod.table(["Marked", "Label", "Why"], [[m["element"], m["label"], m["reason"]] for m in c["marked"]]), "\\footnotesize")
    if c["checks"]:
        lines += _table(docmod.table(["Check", "Severity", "Where", "What"], [[k["check"], k["severity"], k["where"], k["what"]] for k in c["checks"]]), "\\footnotesize")
    p = c["producer"]
    lines += [f"{{\\footnotesize Producer: view {tex_text(p['view'])}, code {tex_text(p['code_digest'][:12])}, tools {tex_text(p['tools_version'])}. "
              f"Inputs: {tex_text('; '.join(i['path'] for i in c['inputs']) or 'none')}.}}", ""]
    return lines


def build_tex(project, status: dict, card: dict, figs: List[Fig], names: Dict[str, str], iid: str) -> str:
    head = PREAMBLE.replace("HEADLEFT", tex_text(f"{status['project']} — snapshot of {iid}")).replace("HEADRIGHT", tex_text(f"built {status['built_at']}"))
    panel = next((f for f in figs if f.id == "F2-panel"), None)
    images = {status_mod.PANEL_FIGURE: names[panel.id]} if panel else {}
    parts = [head, blocks_to_latex(status_mod.document(status), images)]
    parts += ["\\clearpage", "\\begin{landscape}", "{\\footnotesize", blocks_to_latex(scorecard.document(card), width_mm=LANDSCAPE_MM), "}", "\\end{landscape}"]
    if panel:
        parts += ["\\clearpage", heading_tex(1, "The instrument panel"), _picture(names[panel.id], "0.78"), tex_text(panel.card["caption"]), ""]
    for f in figs:
        if f.id != "F2-panel":
            parts += _figure_tex(f, names[f.id])
    parts.append("\\end{document}\n")
    return "\n".join(parts)


# --------------------------------------------------------------------------------------------------------------
# running xelatex

def first_error(log: str) -> str:
    """The first LaTeX error of a log: the ``file:line: message`` line ``-file-line-error`` writes, else the first ``!`` line."""
    for pattern in (r"^(?:\./)?[^\s:]+\.tex:\d+: .*$", r"^! .*$"):
        m = re.search(pattern, log, flags=re.M)
        if m:
            return m.group(0).strip()
    return "xelatex failed (no error line in the log)"


def run_xelatex(workdir: Path, status: dict) -> Path:
    """Run xelatex twice in ``workdir``; returns the PDF. Raises ``Refused`` naming the first LaTeX error, or the timeout."""
    exe = shutil.which("xelatex")
    if exe is None:
        raise Refused("xelatex is not installed: viz pdf needs it (a PDF is made locally with xelatex, nowhere else)")
    env = dict(os.environ)
    try:
        epoch = int(datetime.datetime.fromisoformat(status["built_at"]).replace(tzinfo=datetime.timezone.utc).timestamp())
        env.update(SOURCE_DATE_EPOCH=str(epoch), FORCE_SOURCE_DATE="1")  # the dates inside the PDF are those of the build, not of the run
    except (ValueError, TypeError):
        pass
    log = workdir / "snapshot.log"
    for run in (1, 2):
        try:
            proc = subprocess.run([exe, "-interaction=batchmode", "-halt-on-error", "-file-line-error", "snapshot.tex"], cwd=workdir, env=env,
                                  capture_output=True, text=True, timeout=TIMEOUT_S, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise Refused(f"xelatex did not finish in {TIMEOUT_S} s (run {run}): see {log}") from None
        if proc.returncode != 0:
            text = log.read_text(encoding="utf-8", errors="replace") if log.is_file() else proc.stdout
            raise Refused(f"xelatex failed (run {run}): {first_error(text)} (the log is {log})")
    return workdir / "snapshot.pdf"


def page_count(pdf: Path) -> Optional[int]:
    exe = shutil.which("pdfinfo")
    if exe is None:
        return None
    out = subprocess.run([exe, str(pdf)], capture_output=True, text=True, timeout=60).stdout
    m = re.search(r"^Pages:\s+(\d+)", out, flags=re.M)
    return int(m.group(1)) if m else None


def build_pdf(project, products, iteration: Optional[str] = None) -> dict:
    """Write ``viz/out/snapshot.pdf`` and its sources. Returns ``{"pdf", "pages", "iteration", "figures", "source", "stale"}``."""
    out = project.out_dir
    status_path = out / "status.json"
    if not status_path.is_file() or not (out / "scorecard.json").is_file():
        raise Refused("nothing has been built yet: run viz build first (the PDF is made from its status page, scorecard and figures)")
    status = json.loads(io.read_text_input(status_path))
    top_card = json.loads(io.read_text_input(out / "scorecard.json"))
    iid = iteration or top_card["header"]["iteration"]
    card_path = project.scorecards_dir / f"{iid}.json"
    if not card_path.is_file():
        raise Refused(f"no scorecard for iteration '{iid}' (known: {', '.join(sorted(p.stem for p in project.scorecards_dir.glob('*.json'))) or 'none'})")
    card = json.loads(io.read_text_input(card_path))
    figs, source = collect_figures(project, iid)
    work = out / "snapshot"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    names: Dict[str, str] = {}
    for f in figs:
        if f.source.is_file():
            shutil.copyfile(f.source, work / f.source.name)
            names[f.id] = f.source.name
    figs = [f for f in figs if f.id in names]
    (work / "snapshot.tex").write_text(build_tex(project, status, card, figs, names, iid), encoding="utf-8")
    pdf = run_xelatex(work, status)
    target = out / "snapshot.pdf"
    tmp = out / "snapshot.pdf.tmp"
    shutil.copyfile(pdf, tmp)
    os.replace(tmp, target)  # the previous snapshot.pdf stays until the new one is complete
    return {"pdf": target, "pages": page_count(target), "iteration": iid, "figures": len(figs), "source": source, "stale": status_mod.staleness(project, products)}
