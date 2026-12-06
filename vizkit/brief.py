"""``viz brief``: the one document a project's user reads before deciding anything (step 6-0-5). It merges the primer (6-0-3) and the decisions page (6-0-4)
and answers the user's format feedback of 2026-11-25: an abstract the size of a paper's, a numbered reference list, a target that shows each thing it consists
of, and the key quantities in pictures before the first decision.

The project's viz session writes ``viz/brief.yaml``; this module checks it and draws and typesets everything: ``viz/out/brief.pdf``, ``brief.tex`` and the figures in
``viz/out/brief/``. It holds no word of any project. Commands (the CLI is in ``cli.py``):

* ``viz brief inventory --refs DIR [--hepdata DIR]``: what ``viz primer inventory`` does, into ``viz/brief/inventory/``.
* ``viz brief draft``: a skeleton ``viz/brief.yaml`` (every word ``TODO``, the road from the steps ledger, one row under ``parameters`` for each parameter of the
  watch list). It never overwrites a file.
* ``viz brief check``: every check below, one line ``PROBLEM: <where>: <what>`` each; writes nothing. ``viz brief build``: the checks, then the PDF.
* ``viz decisions answer`` and ``viz decisions status`` read the decisions from ``viz/brief.yaml``.

The order of the document is fixed by the tool: the title and **What <name> is** (the abstract); the four parts (about, target, purpose, goal and road), without a
page break; **What you decide**, on a new page (what viz needs for each quantity, who decides what, how to answer, the words used, the key quantities in
pictures, one section per decision); what the project's own documents set; the references; the appendix with every quantity in plain words. Figures are
numbered through the whole document. There is no page cap.

The spec, ``viz/brief.yaml`` (paths are relative to the project's root; a text may cite a reference as ``[@key]``, printed ``[n]`` in the order of first citation)::

    date: "2026-11-26"           # on the page and in the PDF (the build is deterministic)
    title: ...
    subtitle: ...
    abstract: ...                # 150 to 300 words (a citation counts as one word): the question, the data and the method, the target, what the project delivers, where it stands
    references:                  # a key -> one of three types
      key1: {type: article, authors: ..., title: ..., year: 2020, journal: ..., arxiv: ..., doi: ..., report: ..., pdf: refs/a.pdf}    # at least one of journal, arxiv, doi, report; pdf when a figure is cut from it
      key2: {type: data, title: ..., record: ..., doi: ..., url: ..., file: x.csv | dir: tables/}      # at least one of record, doi, url; the local copy: file or dir
      key3: {type: document, path: docs/plan.md, what: "the project's question list"}                # a file of the project
    parts:                       # exactly these four ids, in this order
      - {id: about, heading: ..., lead: ..., figures: [...]}      # one to three figures; the target has 1 to 16 and also ``observables: {id: plain words}``
    key_quantities:              # 1 to 12 parameters of the watch list, each with its picture, shown before the first decision
      - {id: some_id, why: "one or two lines", figure: {kind: viz, figure: F2-some_id, caption: ...}}
      - {id: other, why: ..., figure: {kind: crop | points | bars | ruler, ..., caption: ..., source: "... [@key1] ..."}}
    topics, glossary, decisions, parameters, keeper_confirms, keeper_open     # as the decisions file of 6-0-4 (``decisions.py``), except that a part set by
                                 # an article is written {by: article, ref: <reference key>, where: <place>}

A figure has ``id``, ``kind``, ``caption`` and ``source`` (which cites at least one reference, or begins ``drawn:`` for a ``ring`` or a ``tree``), and ``width``:
``full``, ``half`` (the default; two in a row) or ``third`` (three in a row); a ``road`` is always full. Every figure of the target has ``shows: [observable ids]``.
The kinds of 6-0-3 (``ring``, ``crop``, ``bars``, ``ruler``, ``tree``, ``road``, see ``primer.py``) and, new in 6-0-5, ``points``: points with error bars and lines from
a reference's table::

    {id: ..., kind: points, from: <data or article reference>, file: table.csv,        # file: inside that reference's dir (or its file); without it the numbers are written here
     x: <column> | [numbers], xlabel: ..., ylabel: ..., logx: false, logy: false,
     series: [{name: ..., y: <column> | [numbers], yerr: <column> | [numbers] | [<low column>, <high column>], style: points | line}]}

``kind: viz`` (key quantities only) takes, as it is, the image ``viz/out/figures/<figure>.pdf`` that the last ``viz build`` made for that parameter; its source line is
written by the tool, "viz, iteration <id>, built <date>". It reads only viz's own output, never a product file, and never a sealed parameter.

The checks (the checks of ``primer.py`` and ``decisions.py``, with the primer's page cap dropped, and the new ones; every one has a test): a ``TODO`` left; no product
declared; the abstract's length; the references (the fields of each type, the files, never a declared product's file, nothing under a forbidden root; a key no entry has; an
entry never cited); every figure's source; the observables and ``shows``; the number of figures; ``points``; the key quantities; the decisions; the lengths as typeset
(a lead 5 lines, a caption 4, a ``why`` 2).
"""

from __future__ import annotations

import csv
import math
import os
import re
import shutil
import tempfile
import textwrap
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import yaml

from . import decisions as dec
from . import io
from . import pdf as vpdf
from . import primer
from . import steps as steps_mod
from . import style
from .errors import Refused, ValidationError

PARTS = primer.PARTS
KINDS = primer.KINDS + ("points",)
KQ_KINDS = ("viz", "crop", "points", "bars", "ruler")
REF_TYPES = ("article", "data", "document")
WIDTH_MM = {"full": primer.TEXT_MM, "half": primer.HALF_MM, "third": 56.0}
FRACTION = {"full": 1.0, "half": 0.5, "third": 1.0 / 3.0}
GAP_MM = 4.0
MAX_TARGET, MAX_OTHER = 16, 3
ABSTRACT_WORDS = (150, 300)
KQ_COUNT = (1, 12)
LEAD_LINES, CAPTION_LINES, WHY_LINES = 5, 4, 2
CITE = re.compile(r"\[@([A-Za-z0-9_.\-]+)\]")
TODO = primer.TODO
REQUIRED_KEYS = {"ring": ("detectors",), "bars": ("groups", "series"), "ruler": ("axis", "range"), "tree": ("root", "branches"), "road": ("as_of", "steps"),
                 "crop": ("from", "page", "box_pt"), "points": ("from", "x", "series")}


# --------------------------------------------------------------------------------------------------------------
# paths and loading

def spec_path(project) -> Path:
    return project.viz_dir / "brief.yaml"


def pdf_path(project) -> Path:
    return project.out_dir / "brief.pdf"


def tex_path(project) -> Path:
    return project.out_dir / "brief.tex"


def figures_dir(project) -> Path:
    return project.out_dir / "brief"


def inventory_dir(project) -> Path:
    return project.viz_dir / "brief" / "inventory"


def load_spec(project) -> dict:
    path = spec_path(project)
    if not path.is_file():
        raise Refused(f"{project.rel(path)} does not exist (viz brief draft writes a skeleton)")
    spec = io.read_yaml(path)
    if not isinstance(spec, dict):
        raise ValidationError(f"{path}: the brief must be a mapping")
    return spec


def references_of(spec: dict) -> dict:
    refs = spec.get("references")
    return refs if isinstance(refs, dict) else {}


def parts_of_spec(spec: dict) -> list:
    parts = spec.get("parts")
    return [p for p in parts if isinstance(p, dict)] if isinstance(parts, list) else []


def key_quantities_of(spec: dict) -> list:
    kq = spec.get("key_quantities")
    return [q for q in kq if isinstance(q, dict)] if isinstance(kq, list) else []


# --------------------------------------------------------------------------------------------------------------
# the figures, placed: their numbers, widths and rows

@dataclass
class Fig:
    id: str            # the figure's own id (a key quantity's figure: kq_<parameter id>)
    f: dict
    kind: str
    part: str          # the part id, or "key_quantities"
    quantity: Optional[str]   # the parameter id of a key quantity's figure
    number: int
    wname: str
    w: float


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", str(text)).strip("_")


def width_name(f: dict) -> str:
    if f.get("kind") == "road":
        return "full"
    w = f.get("width", "half")
    return w if w in WIDTH_MM else "half"


def placed(spec: dict) -> List[Fig]:
    """Every figure of the document in its order, numbered: the parts' figures, then the key quantities'."""
    out: List[Fig] = []
    for p in parts_of_spec(spec):
        for f in p.get("figures") or []:
            if isinstance(f, dict):
                wn = width_name(f)
                out.append(Fig(str(f.get("id")), f, str(f.get("kind")), str(p.get("id")), None, len(out) + 1, wn, WIDTH_MM[wn]))
    for q in key_quantities_of(spec):
        f = q.get("figure")
        if isinstance(f, dict):
            wn = width_name(f)
            out.append(Fig(f"kq_{_slug(q.get('id'))}", {**f, "id": f"kq_{_slug(q.get('id'))}"}, str(f.get("kind")), "key_quantities", str(q.get("id")), len(out) + 1, wn, WIDTH_MM[wn]))
    return out


def rows_of(figs: List[Fig]) -> List[List[Fig]]:
    """Figures in rows: a row takes figures while their fractions (full 1, half 1/2, third 1/3) add up to at most 1."""
    rows: List[List[Fig]] = []
    used = 0.0
    for fig in figs:
        frac = FRACTION[fig.wname]
        if rows and used + frac <= 1.0 + 1e-9:
            rows[-1].append(fig)
            used += frac
        else:
            rows.append([fig])
            used = frac
    return rows


# --------------------------------------------------------------------------------------------------------------
# citations

class Cites:
    """The numbers of the references, in the order of first citation."""

    def __init__(self):
        self.order: Dict[str, int] = {}

    def num(self, key: str) -> int:
        if key not in self.order:
            self.order[key] = len(self.order) + 1
        return self.order[key]

    def sub(self, text) -> str:
        return CITE.sub(lambda m: f"[{self.num(m.group(1))}]", str(text))


def cited_keys(spec: dict) -> List[str]:
    """Every key the spec cites: ``[@key]`` in any text outside ``references``, ``from`` of a figure and ``ref`` of a part set by an article."""
    out: List[str] = []
    body = {k: v for k, v in spec.items() if k != "references"}
    for _p, s in primer.strings_of(body):
        out += CITE.findall(s)
    for _p, f in _all_figure_dicts(spec):
        if isinstance(f.get("from"), str):
            out.append(f["from"])
    for param in (spec.get("parameters") or {}).values():
        if isinstance(param, dict):
            for part in dec.PARTS:
                v = param.get(part)
                if isinstance(v, dict) and v.get("by") == "article" and isinstance(v.get("ref"), str):
                    out.append(v["ref"])
    return out


def _all_figure_dicts(spec: dict):
    for p in parts_of_spec(spec):
        for f in p.get("figures") or []:
            if isinstance(f, dict):
                yield p, f
    for q in key_quantities_of(spec):
        if isinstance(q.get("figure"), dict):
            yield q, q["figure"]


def abstract_words(text) -> int:
    return len(str(text).split())


# --------------------------------------------------------------------------------------------------------------
# the table of a ``points`` figure

def read_table(path: Path) -> Tuple[List[str], List[List[str]]]:
    """A CSV table of a reference (HEPData style: lines that begin with ``#`` are comments): the header and the rows."""
    io.guard_input_path(path)
    lines = [l for l in path.read_text(encoding="utf-8").split("\n") if l.strip() and not l.lstrip().startswith("#")]
    rows = list(csv.reader(lines))
    return ([c.strip() for c in rows[0]], [[c.strip() for c in r] for r in rows[1:]]) if rows else ([], [])


def _numbers(values, what: str) -> Tuple[Optional[List[float]], Optional[str]]:
    out = []
    for v in values:
        if isinstance(v, bool) or not isinstance(v, (int, float, str)):
            return None, f"{what}: {v!r} is not a number"
        try:
            x = float(v)
        except ValueError:
            return None, f"{what}: {v!r} is not a number"
        if not math.isfinite(x):
            return None, f"{what}: a number that is not finite ({v!r})"
        out.append(x)
    return out, None


def points_file(project, spec: dict, f: dict) -> Tuple[Optional[Path], Optional[str]]:
    """The file a ``points`` figure reads, inside its reference's ``dir`` or ``file``; or the reason it cannot."""
    ref = references_of(spec).get(f.get("from"))
    name = f.get("file")
    if not name:
        return None, None
    if not isinstance(ref, dict):
        return None, f"from {f.get('from')!r} is not an entry of references"
    if ref.get("dir"):
        base = primer.resolve(project, ref["dir"])
        path = Path((base / str(name)).resolve())
        if base != path and base not in path.parents:
            return None, f"the file {name} lies outside the reference's dir {ref['dir']}"
        return path, None
    if ref.get("file"):
        path = primer.resolve(project, ref["file"])
        if str(name) not in (str(ref["file"]), Path(str(ref["file"])).name):
            return None, f"the file {name} is not the reference's file {ref['file']}"
        return path, None
    return None, f"the reference {f.get('from')} has no file or dir, so a figure cannot read the file {name} from it"


def points_data(project, spec: dict, f: dict) -> Tuple[Optional[dict], List[str]]:
    """The numbers of a ``points`` figure as ``{x, series: [{name, y, lo, hi, style}]}``, and the problems found reading them."""
    probs: List[str] = []
    path, why = points_file(project, spec, f)
    if why:
        return None, [why]
    table = None
    if f.get("file"):
        if not path.is_file():
            return None, [f"the file {f.get('file')} does not exist"]
        try:
            table = read_table(path)
        except Exception as exc:  # noqa: BLE001
            return None, [f"the file {f.get('file')} cannot be read: {exc}"]

    def column(name) -> Optional[List[float]]:
        if table is None:
            probs.append(f"{name!r} names a column, but the figure has no file")
            return None
        header, rows = table
        if name not in header:
            probs.append(f"the file {f.get('file')} has no column {name!r} (it has {', '.join(header)})")
            return None
        vals, bad = _numbers([r[header.index(name)] for r in rows if len(r) > header.index(name)], f"column {name!r}")
        if bad:
            probs.append(bad)
        return vals

    def values(spec_value, what) -> Optional[List[float]]:
        if isinstance(spec_value, str):
            return column(spec_value)
        if isinstance(spec_value, list):
            vals, bad = _numbers(spec_value, what)
            if bad:
                probs.append(bad)
            return vals
        probs.append(f"{what} is neither a column nor a list of numbers")
        return None

    x = values(f.get("x"), "x")
    series = []
    raw = f.get("series")
    if not isinstance(raw, list) or not raw:
        probs.append("the figure has no series")
        raw = []
    for i, s in enumerate(raw):
        if not isinstance(s, dict):
            probs.append(f"series {i + 1} is not a mapping")
            continue
        name = str(s.get("name", f"series {i + 1}"))
        y = values(s.get("y"), f"series {name!r}: y")
        lo = hi = None
        err = s.get("yerr")
        if err is not None:
            if isinstance(err, list) and len(err) == 2 and all(isinstance(e, str) for e in err):
                lo, hi = column(err[0]), column(err[1])
            else:
                lo = hi = values(err, f"series {name!r}: yerr")
        style_ = s.get("style", "points")
        if style_ not in ("points", "line"):
            probs.append(f"series {name!r}: style {style_!r} is neither points nor line")
        for what, v in (("y", y), ("yerr", lo), ("yerr", hi)):
            if x is not None and v is not None and len(v) != len(x):
                probs.append(f"series {name!r}: {what} has {len(v)} values for {len(x)} x values")
        series.append({"name": name, "y": y, "lo": lo, "hi": hi, "style": style_})
    if probs:
        return None, probs
    return {"x": x, "series": series}, []


# --------------------------------------------------------------------------------------------------------------
# the checks

def product_of_path(project, products, ps, path: Path) -> Optional[str]:
    """The id of the declared product whose file (by its declared path or glob) ``path`` is, or None."""
    from .products import _glob_match
    import glob as globmod

    target = os.path.normpath(os.path.abspath(os.fspath(path)))
    for p in products:
        pattern = os.path.normpath(ps.pattern(p))
        if target == pattern or (globmod.has_magic(pattern) and _glob_match(target, pattern)):
            return p.id
    return None


def reference_problems(project, spec: dict, products, ps) -> List[str]:
    out: List[str] = []
    refs = spec.get("references")
    if not isinstance(refs, dict) or not refs:
        return ["references: the brief has no references (a mapping of keys to entries)"]
    for key, e in refs.items():
        where = f"references.{key}"
        if not isinstance(e, dict):
            out.append(f"{where}: an entry is a mapping")
            continue
        t = e.get("type")
        if t not in REF_TYPES:
            out.append(f"{where}: type {t!r} is none of {', '.join(REF_TYPES)}")
            continue

        def need(*names, any_of=False):
            have = [n for n in names if str(e.get(n, "")).strip()]
            if any_of and not have:
                out.append(f"{where}: {t} needs at least one of {', '.join(names)}")
            if not any_of:
                for n in names:
                    if n not in have:
                        out.append(f"{where}: {t} needs {n}")

        if t == "article":
            need("authors", "title", "year")
            need("journal", "arxiv", "doi", "report", any_of=True)
        elif t == "data":
            need("title")
            need("record", "doi", "url", any_of=True)
            need("file", "dir", any_of=True)
        else:
            need("path", "what")
        for field in ("pdf", "file", "dir", "path"):
            if not str(e.get(field, "")).strip():
                continue
            path = primer.resolve(project, e[field])
            try:
                io.guard_input_path(path)
            except Exception as exc:  # noqa: BLE001
                out.append(f"{where}: {exc}")
                continue
            exists = path.is_dir() if field == "dir" else path.is_file()
            if not exists:
                out.append(f"{where}: the {'folder' if field == 'dir' else 'file'} {e[field]} ({field}) does not exist")
                continue
            hit = product_of_path(project, products, ps, path)
            if hit:
                out.append(f"{where}: {e[field]} ({field}) is the file of the declared product {hit}")
    return out


def figure_problems(project, spec: dict, fig: Fig, sealed: List[str], seen: set) -> List[str]:
    out: List[str] = []
    f, fid = fig.f, fig.id
    refs = references_of(spec)
    if fid in seen:
        out.append(f"figure id {fid} appears twice")
    seen.add(fid)
    if fig.kind not in (KQ_KINDS if fig.part == "key_quantities" else KINDS):
        out.append(f"figure {fid}: unknown kind {fig.kind}")
        return out
    if f.get("width") is not None and f["width"] not in WIDTH_MM:
        out.append(f"figure {fid}: width {f['width']!r} is none of full, half, third")
    for key in REQUIRED_KEYS.get(fig.kind, ()):
        if f.get(key) in (None, "", [], {}):
            out.append(f"figure {fid}: a {fig.kind} figure needs {key}")
    if not str(f.get("caption", "")).strip():
        out.append(f"figure {fid}: no caption")
    source = str(f.get("source", "")).strip()
    if fig.kind != "viz":
        if not source:
            out.append(f"figure {fid}: no source")
        elif not CITE.search(source) and not (source.startswith("drawn:") and fig.kind in ("ring", "tree")):
            out.append(f"figure {fid}: the source cites no reference ([@key])" + (" and does not begin drawn:" if fig.kind in ("ring", "tree") else ""))
    if fig.kind in ("crop", "points") or "from" in f:
        ref = refs.get(f.get("from"))
        if ref is None:
            out.append(f"figure {fid}: from {f.get('from')!r} is not an entry of references")
        elif fig.kind == "crop" and ref.get("type") != "article":
            out.append(f"figure {fid}: a crop is cut from an article, and {f.get('from')} is a {ref.get('type')}")
        elif fig.kind == "points" and ref.get("type") not in ("data", "article"):
            out.append(f"figure {fid}: points are read from a data or article reference, and {f.get('from')} is a {ref.get('type')}")
    if fig.kind == "ring":
        dets = f.get("detectors") or []
        if isinstance(dets, list) and len(dets) > 8:
            out.append(f"figure {fid}: {len(dets)} detectors (at most 8)")
        if f.get("layout") not in (None, "ring", "barrel"):
            out.append(f"figure {fid}: layout {f.get('layout')!r} is neither ring nor barrel")
        for m in (f.get("marks") or {}):
            if isinstance(dets, list) and m not in dets:
                out.append(f"figure {fid}: marks names {m!r}, which is not in detectors")
    if fig.kind == "bars":
        n = len(f.get("groups") or [])
        for s in f.get("series") or []:
            if len(s.get("values", [])) != n:
                out.append(f"figure {fid}: series {s.get('name')!r} has {len(s.get('values', []))} values for {n} groups")
        if "annotate" in f and len(f["annotate"]) != n:
            out.append(f"figure {fid}: annotate has {len(f['annotate'])} texts for {n} groups")
        for k in f.get("totals") or {}:
            if not any(str(s.get("name", "")).startswith(k) for s in f.get("series") or []):
                out.append(f"figure {fid}: totals key {k!r} matches no series")
    if fig.kind == "tree":
        for b in f.get("branches") or []:
            if not (isinstance(b, dict) and "if" in b and "then" in b):
                out.append(f"figure {fid}: a branch has an if and a then")
    if fig.kind == "ruler" and not (isinstance(f.get("range"), list) and len(f["range"]) == 2) and "range" in f:
        out.append(f"figure {fid}: range is [low, high]")
    for sid in sealed:
        if any(sid in s for _, s in primer.strings_of(f)) or sid in str(fid):
            out.append(f"figure {fid}: names the sealed product {sid}")
    if fig.kind == "crop":
        sources = {k: {"pdf": v.get("pdf")} for k, v in refs.items() if isinstance(v, dict)}
        out += primer.crop_problems(project, f, sources)
    if fig.kind == "road":
        out += primer.road_problems(project, f)
    if fig.kind == "points":
        _data, probs = points_data(project, spec, f)
        out += [f"figure {fid}: {p}" for p in probs]
    return out


def parts_problems(project, spec: dict, sealed: List[str]) -> List[str]:
    out: List[str] = []
    parts = spec.get("parts")
    if not isinstance(parts, list):
        return ["parts: the brief has no parts (a list of the four parts)"]
    ids = [p.get("id") if isinstance(p, dict) else None for p in parts]
    if ids != list(PARTS):
        out.append(f"parts: the ids are {ids}, not {list(PARTS)} in this order")
    seen: set = set()
    figs = placed(spec)
    for p in parts_of_spec(spec):
        pid = p.get("id")
        cap = MAX_TARGET if pid == "target" else MAX_OTHER
        mine = [x for x in figs if x.part == pid]
        if not 1 <= len(mine) <= cap:
            out.append(f"parts.{pid}: {len(mine)} figures (one to {cap})")
        for key in ("heading", "lead"):
            if not str(p.get(key, "")).strip():
                out.append(f"parts.{pid}: no {key}")
    for fig in figs:
        out += figure_problems(project, spec, fig, sealed, seen)
        if fig.part != "target" and fig.part != "key_quantities" and "shows" in fig.f:
            out.append(f"figure {fig.id}: shows belongs to the target only")
        if fig.part == "key_quantities" and "shows" in fig.f:
            out.append(f"figure {fig.id}: shows belongs to the target only")
    target = next((p for p in parts_of_spec(spec) if p.get("id") == "target"), None)
    if target is not None:
        obs = target.get("observables")
        if not isinstance(obs, dict) or not obs:
            out.append("parts.target: the target lists no observable (observables: a map from an id to plain words)")
        else:
            for k, words in obs.items():
                if not str(words).strip():
                    out.append(f"parts.target.observables.{k}: no plain words")
            shown = set()
            for fig in [x for x in figs if x.part == "target"]:
                shows = fig.f.get("shows")
                if not isinstance(shows, list) or not shows:
                    out.append(f"figure {fig.id}: no shows (every figure of the target shows at least one observable)")
                    continue
                for o in shows:
                    if o not in obs:
                        out.append(f"figure {fig.id}: shows {o!r}, which is not an observable of the target")
                    shown.add(o)
            for k in obs:
                if k not in shown:
                    out.append(f"parts.target.observables.{k}: no figure shows it")
    return out


def listed_figures(project, watch_by_id: dict, pid: str) -> List[str]:
    """The figures listed for a parameter: those its watch entry declares and those the last build drew for it (their cards name it)."""
    import json

    out = list(watch_by_id[pid].figures) if pid in watch_by_id else []
    fdir = project.figures_dir
    if fdir.is_dir():
        for card in sorted(fdir.glob("*.json")):
            try:
                d = json.loads(io.read_text_input(card))
            except (OSError, ValueError):
                continue
            if isinstance(d, dict) and pid in (d.get("params_served") or []) and d.get("id") not in out:
                out.append(d["id"])
    return out


def key_quantity_problems(project, spec: dict, products, watch, sealed_params: List[str], ps) -> List[str]:
    out: List[str] = []
    kqs = spec.get("key_quantities")
    if not isinstance(kqs, list):
        return ["key_quantities: the brief has no key quantities (a list of 1 to 12)"]
    if not KQ_COUNT[0] <= len(kqs) <= KQ_COUNT[1]:
        out.append(f"key_quantities: {len(kqs)} key quantities; {KQ_COUNT[0]} to {KQ_COUNT[1]} are asked")
    watch_ids = {p.id: p for p in watch}
    params = spec.get("parameters") if isinstance(spec.get("parameters"), dict) else {}
    seen: List[str] = []
    for q in kqs:
        if not isinstance(q, dict):
            out.append("key_quantities: an entry is a mapping")
            continue
        qid = q.get("id")
        where = f"key_quantities.{qid}"
        if qid in seen:
            out.append(f"{where}: appears twice")
        seen.append(qid)
        if qid not in watch_ids or qid not in params:
            out.append(f"{where}: {qid!r} is not a parameter of both the watch list and parameters")
            continue
        if not str(q.get("why", "")).strip():
            out.append(f"{where}: no why")
        fig = q.get("figure")
        if not isinstance(fig, dict):
            out.append(f"{where}: no figure")
            continue
        if fig.get("kind") == "viz":
            if qid in sealed_params:
                out.append(f"{where}: sealed: no value of it is shown before its step")
                continue
            name = fig.get("figure")
            if not str(name or "").strip():
                out.append(f"{where}: a viz figure names the figure (figure: <id>)")
                continue
            image = project.figures_dir / f"{name}.pdf"
            if not image.is_file():
                out.append(f"{where}: no built figure {name}: build first (KICKOFF step 6), or draw it from a reference")
            elif name not in listed_figures(project, watch_ids, qid):
                out.append(f"{where}: {name} is not a figure that viz lists for {qid} ({', '.join(listed_figures(project, watch_ids, qid)) or 'none'})")
            elif not (project.figures_dir / f"{name}.json").is_file():
                out.append(f"{where}: the card of {name} (viz/out/figures/{name}.json) is missing: build again")
            if not str(fig.get("caption", "")).strip():
                out.append(f"{where}: no caption")
        elif qid in sealed_params:
            out.append(f"{where}: sealed: no value of it is shown before its step")
    return out


def decision_problems(project, spec: dict, products, watch) -> List[str]:
    """The decisions' checks of ``decisions.py`` on the brief, and the one of the key quantities: each decision has a typical quantity."""
    view = {**spec, "about": spec.get("abstract")}
    out = dec.problems(project, view, products, watch, article_key="ref")
    refs = references_of(spec)
    params = spec.get("parameters") if isinstance(spec.get("parameters"), dict) else {}
    for pid, param in params.items():
        if not isinstance(param, dict):
            continue
        for part in dec.PARTS:
            v = param.get(part)
            if isinstance(v, dict) and v.get("by") == "article" and v.get("ref") not in refs:
                out.append(f"parameter {pid}, {part}: ref {v.get('ref')!r} is not an entry of references")
    if out or not isinstance(spec.get("decisions"), list):
        return out
    key_ids = [q.get("id") for q in key_quantities_of(spec)]
    for d in spec["decisions"]:
        if d.get("general") is True:
            continue
        touched = decision_quantities(spec, d["id"])
        unsealed = [pid for pid in touched if not params[pid].get("sealed")]
        if unsealed and not [pid for pid in touched if pid in key_ids]:
            out.append(f"decisions.{d['id']}: sets a part of {len(unsealed)} quantit{'ies' if len(unsealed) != 1 else 'y'} and none of them is a key quantity (add one to key_quantities)")
    return out


def decision_quantities(spec: dict, did: str) -> List[str]:
    return [pid for pid, p in spec["parameters"].items()
            if any(dec.part_of(spec, p, part)["by"] == "decision" and dec.part_of(spec, p, part).get("id") == did for part in dec.PARTS)]


def static_problems(project, spec: dict, products, watch) -> List[str]:
    todos = [p for p, s in primer.strings_of(spec) if TODO in s]
    if todos:
        return [f"{p}: TODO is still there" for p in todos]
    out: List[str] = []
    for key in ("date", "title", "subtitle", "abstract"):
        if not str(spec.get(key, "")).strip():
            out.append(f"the brief has no {key}")
    n = abstract_words(spec.get("abstract", ""))
    if str(spec.get("abstract", "")).strip() and not ABSTRACT_WORDS[0] <= n <= ABSTRACT_WORDS[1]:
        out.append(f"abstract: {n} words; an abstract has {ABSTRACT_WORDS[0]} to {ABSTRACT_WORDS[1]}")
    sealed, ps = primer._sealed(project, products)
    out += reference_problems(project, spec, products, ps)
    out += parts_problems(project, spec, sealed)
    refs = references_of(spec)
    cited = cited_keys(spec)
    for key in dict.fromkeys(cited):
        if key not in refs:
            out.append(f"citation [@{key}]: {key!r} is not an entry of references")
    for key in refs:
        if key not in cited:
            out.append(f"references.{key}: never cited (no [@{key}] in any text, and no figure or part names it)")
    sealed_params = dec.sealed_parameters(project, products, watch)
    out += key_quantity_problems(project, spec, products, watch, sealed_params, ps)
    out += decision_problems(project, spec, products, watch)
    return out


# --------------------------------------------------------------------------------------------------------------
# the lengths, as typeset

def _measure(text: str) -> str:
    return vpdf.tex_inline(CITE.sub("[00]", str(text)).strip(), False, vpdf.MIN_PIECE)


def caption_text(fig: Fig, cites=None) -> str:
    return f"**Fig. {fig.number}.** {fig.f.get('caption', '')}"


def measure_items(spec: dict) -> List[Tuple[str, float, str, str]]:
    items = []
    for p in parts_of_spec(spec):
        items.append((f"lead:{p['id']}", primer.TEXT_MM, "\\normalsize", str(p["lead"])))
    for fig in placed(spec):
        items.append((f"caption:{fig.id}", fig.w, "\\small", caption_text(fig)))
    for q in key_quantities_of(spec):
        items.append((f"why:{q['id']}", primer.TEXT_MM, "\\small", str(q["why"])))
    return items


def measure_tex(spec: dict) -> str:
    pre = vpdf.PREAMBLE.replace("HEADLEFT", "measure").replace("HEADRIGHT", "")
    out = [pre, r"\newcount\nl", r"\newcommand{\measure}[4]{\setbox0=\vbox{\hsize=#2\relax #3\noindent #4\par\global\nl=\prevgraf}\immediate\write16{LINES #1 \the\nl}}"]
    for label, w, size, text in measure_items(spec):
        out.append(f"\\measure{{{label}}}{{{w}mm}}{{{size}}}{{{_measure(text)}}}")
    out.append("\\end{document}")
    return "\n".join(out) + "\n"


def line_counts(spec: dict) -> dict:
    with tempfile.TemporaryDirectory(prefix="viz-brief-measure-") as tmp:
        work = Path(tmp)
        tex = work / "measure.tex"
        tex.write_text(measure_tex(spec), encoding="utf-8")
        primer.run_xelatex(tex, work, spec["date"])
        log = (work / "measure.log").read_text(encoding="utf-8", errors="replace")
    return {m.group(1): int(m.group(2)) for m in re.finditer(r"^LINES (\S+) (\d+)$", log, flags=re.M)}


def length_problems(counts: dict) -> List[str]:
    out = []
    for k, n in counts.items():
        limit = LEAD_LINES if k.startswith("lead:") else WHY_LINES if k.startswith("why:") else CAPTION_LINES
        if n > limit:
            what = {"lead": "the lead of part", "why": "the why of", "caption": "the caption of figure"}[k.split(":")[0]]
            out.append(f"{what} {k.split(':', 1)[1]} is {n} lines long (at most {limit})")
    return out


def problems(project, products, watch, spec: dict = None, measure: bool = True) -> List[str]:
    spec = spec if spec is not None else load_spec(project)
    if not products:  # the sealed-name check needs the declared products: a blinded project must not be built without them (step 6-0-4-3 R3.1)
        return ["no product is declared in viz/products.yaml: declare the products and their seals first (docs/ADOPTING.md, item 4)"]
    out = static_problems(project, spec, products, watch)
    if measure and not out:
        out += length_problems(line_counts(spec))
    return out


# --------------------------------------------------------------------------------------------------------------
# draft

def draft_text(project, products, watch) -> str:
    """A skeleton ``brief.yaml``: every word ``TODO``, the references from the inventory when it was made, the road from the steps ledger, one row for each parameter."""
    refs: Dict[str, dict] = {}
    inv = inventory_dir(project) / f"{project.name}-files.tsv"
    where = inventory_dir(project) / f"{project.name}-refs-dir.txt"
    refs_dir = where.read_text(encoding="utf-8").strip() if where.is_file() else "refs"
    if inv.is_file():
        for line in inv.read_text(encoding="utf-8").split("\n")[1:]:
            if line.strip():
                name = line.split("\t")[0]
                refs[re.sub(r"[^A-Za-z0-9_]+", "_", Path(name).stem).strip("_").lower() or "ref"] = {
                    "type": "article", "authors": TODO, "title": TODO, "year": TODO, "journal": TODO, "pdf": f"{refs_dir}/{name}"}
    if not refs:
        refs = {"reference": {"type": "article", "authors": TODO, "title": TODO, "year": TODO, "journal": TODO, "pdf": "refs/TODO.pdf"}}
    first = next(iter(refs))
    names = {r["id"]: TODO for r in sorted((r for r in steps_mod.load_steps(project) if r["parent"] is None and r["status"] != "retired"), key=lambda r: primer._natural(r["id"]))}
    sealed = set(dec.sealed_parameters(project, products, watch))
    parameters = {}
    for p in watch:
        is_watch = p.expectation.get("kind") == "watch"
        row = {"topic": TODO, "what": TODO, "expectation": "watch" if is_watch else TODO, "rule": "watch" if is_watch else TODO, "action": "watch" if is_watch else TODO}
        if p.id in sealed:
            row["sealed"] = True
        parameters[p.id] = row
    today = io.today()
    spec = {
        "date": today, "title": TODO, "subtitle": TODO, "abstract": TODO,
        "references": refs,
        "parts": [
            {"id": "about", "heading": TODO, "lead": TODO, "figures": [
                {"id": "about_figure", "kind": "crop", "from": first, "page": 1, "box_pt": [60, 100, 300, 300], "caption": TODO, "source": TODO}]},
            {"id": "target", "heading": TODO, "lead": TODO, "observables": {"observable_1": TODO}, "figures": [
                {"id": "target_figure", "kind": "bars", "shows": ["observable_1"], "groups": [TODO], "series": [{"name": TODO, "values": [TODO]}], "caption": TODO, "source": TODO}]},
            {"id": "purpose", "heading": TODO, "lead": TODO, "figures": [
                {"id": "purpose_tree", "kind": "tree", "root": TODO, "branches": [{"if": TODO, "then": TODO}, {"if": TODO, "then": TODO}], "caption": TODO, "source": TODO}]},
            {"id": "goal", "heading": TODO, "lead": TODO, "figures": [
                {"id": "road", "kind": "road", "as_of": today, "steps": "ledger", "names": names, "note_now": TODO, "note_always": TODO, "caption": TODO, "source": TODO}]},
        ],
        "key_quantities": [{"id": TODO, "why": TODO, "figure": {"kind": "viz", "figure": TODO, "caption": TODO}}],
        "topics": {"topic_1": TODO},
        "glossary": [[TODO, TODO]],
        "decisions": [{"id": "D1", "title": TODO, "what": TODO, "propose": [TODO], "why": TODO, "if_no": TODO}],
        "parameters": parameters,
        "keeper_confirms": [TODO],
        "keeper_open": [TODO],
    }
    head = ("# viz/brief.yaml: the brief of this project (viz brief). Written by the project's viz session.\n"
            "# Every TODO must be replaced by the project's own words and numbers, each with its source, before `viz brief check` passes.\n"
            "# Cite a reference as [@key]. The four parts draw only from the references the project collected before it started and its steps ledger;\n"
            "# the key quantities may also show what the project has measured so far (kind: viz), never a sealed value. Format: the docstring of vizkit/brief.py.\n")
    body = yaml.safe_dump(spec, sort_keys=False, allow_unicode=True, width=140)
    body = re.sub(r"^(\s*)names:", r"\1# in the project's order of execution; change the order if it differs\n\1names:", body, flags=re.M)
    return head + body


def draft(project, products, watch) -> Path:
    path = spec_path(project)
    if path.exists():
        raise Refused(f"{project.rel(path)} exists: viz brief draft never overwrites a file")
    path.parent.mkdir(parents=True, exist_ok=True)
    io.atomic_write_text(path, draft_text(project, products, watch))
    return path


# --------------------------------------------------------------------------------------------------------------
# figures

def draw_points(f: dict, data: dict, w: float, h: float, out: Path) -> None:
    mpl, plt = primer._mpl()
    small = w <= 60
    with mpl.rc_context(style.rc()):
        fig, ax = plt.subplots(figsize=primer._mm(w, h))
        slots, markers = (1, 2, 4, 3, 6, 5), ("o", "s", "^", "D", "v", "P")
        x = data["x"]
        for i, s in enumerate(data["series"]):
            color, marker = style.slot_color(slots[i % 6]), markers[i % 6]
            err = None if s["lo"] is None else [s["lo"], s["hi"]]
            if s["style"] == "line":
                ax.plot(x, s["y"], "-", color=color, linewidth=1.4, label=s["name"])
                if err:
                    ax.fill_between(x, [y - e for y, e in zip(s["y"], err[0])], [y + e for y, e in zip(s["y"], err[1])], color=color, alpha=0.25, linewidth=0)
            else:
                ax.errorbar(x, s["y"], yerr=err, fmt=marker, color=color, markeredgecolor="#222222", markersize=3.8 if small else 4.8, elinewidth=0.95, capsize=1.6, label=s["name"])
        ax.set_xlabel(f.get("xlabel", ""), fontsize=7 if small else 8)
        ax.set_ylabel(f.get("ylabel", ""), fontsize=7 if small else 8)
        ax.tick_params(labelsize=6.5 if small else 7.5)
        if len(x) <= 12 and all(float(v).is_integer() for v in x):  # a few whole numbers (run periods, bins): one tick for each
            ax.set_xticks(x)
        if f.get("logx"):
            ax.set_xscale("log")
        if f.get("logy"):
            ax.set_yscale("log")
        else:
            ax.margins(y=0.14)
        if len(data["series"]) > 1:
            ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=1 if small else len(data["series"]), frameon=False, fontsize=6.5 if small else 7.5)
        fig.tight_layout(pad=0.4)
        primer._save(fig, out)


def height_of(fig: Fig, part: dict, steps_n: int = 0) -> float:
    k, wn = fig.kind, fig.wname
    if k == "bars":
        return {"full": 62.0, "half": 70.0, "third": 56.0}[wn]
    if k == "points":
        return {"full": 62.0, "half": 62.0, "third": 50.0}[wn]
    if k == "ruler":
        if wn == "half" and len(fig.f.get("spans") or []) <= 1:
            return 58.0
        return {"full": 56.0, "half": 70.0, "third": 56.0}[wn]
    if k == "tree":
        if wn == "full":
            return 48.0 if len(fig.f.get("branches") or []) >= 3 else 42.0
        return 58.0
    if k == "road":
        return max(60.0, 8.5 * steps_n + 20.0)
    if k == "ring":
        return min(primer._ring_height(part, fig.w) if part else fig.w * 0.8, 90.0)
    return 60.0


def crop_spec(spec: dict) -> dict:
    return {"sources": {k: {"pdf": v.get("pdf")} for k, v in references_of(spec).items() if isinstance(v, dict) and v.get("pdf")}}


def viz_figure_pdf(project, name: str) -> Path:
    return project.figures_dir / f"{name}.pdf"


def viz_iteration_and_date(project, name: str) -> Tuple[str, str]:
    """The iteration id and build date of a ``kind: viz`` figure, taken as the source line takes them."""
    import json

    card = json.loads(io.read_text_input(project.figures_dir / f"{name}.json"))
    iteration = str(card.get("iteration") or "")
    built = ""
    snap = project.snapshots_dir / f"{iteration}.json"
    if iteration and snap.is_file():
        built = str(json.loads(io.read_text_input(snap)).get("built_at", ""))[:10]
    return iteration, built


def viz_source(project, name: str) -> str:
    """The source line of a ``kind: viz`` figure: the iteration whose build drew it, and when."""
    iteration, built = viz_iteration_and_date(project, name)
    return f"viz, iteration {iteration}, built {built}" if built else f"viz, iteration {iteration}"


def draw_all(project, spec: dict, fig_dir: Path, scratch: Path, watch=None) -> None:
    from .figures import f2_trend

    fig_dir.mkdir(parents=True, exist_ok=True)
    cs = crop_spec(spec)
    parts = {p["id"]: p for p in parts_of_spec(spec)}
    if watch is None:
        from .products import load_products
        from .watch import load_watch

        watch = load_watch(project, load_products(project))
    watch_by_id = {p.id: p for p in watch}
    for fig in placed(spec):
        out = fig_dir / f"{fig.id}.pdf"
        f, k, part = fig.f, fig.kind, parts.get(fig.part)
        if k == "viz":
            fig_name = str(f["figure"])
            if fig.wname != "full" and fig_name.startswith("F2-") and f2_trend.draw_brief_f2(project, watch_by_id, fig_name, fig.w, fig.w * 0.60, out):
                continue
            shutil.copyfile(viz_figure_pdf(project, fig_name), out)
        elif k == "points":
            data, _ = points_data(project, spec, f)
            draw_points(f, data, fig.w, height_of(fig, part), out)
        elif k == "bars":
            primer.draw_bars(f, fig.w, height_of(fig, part), out)
        elif k == "ring":
            primer.draw_ring(f, fig.w, height_of(fig, part), out)
        elif k == "crop":
            primer.draw_crop(project, cs, f, fig.w, out, scratch)
        elif k == "ruler":
            primer.draw_ruler(f, fig.w, height_of(fig, part), out)
        elif k == "tree":
            primer.draw_tree(f, fig.w, height_of(fig, part), out)
        elif k == "road":
            steps = primer.road_steps(project, f)
            primer.draw_road(f, steps, fig.w, height_of(fig, part, len(steps)), out)


# --------------------------------------------------------------------------------------------------------------
# the document

class Doc:
    """The brief as LaTeX: every text goes through ``t`` or ``tb``, which print a citation as ``[n]`` in the order the text is met."""

    def __init__(self, project, spec: dict, fig_dir_name: str):
        self.project, self.spec, self.dir = project, spec, fig_dir_name
        self.cites = Cites()
        self.figs = {x.id: x for x in placed(spec)}

    def t(self, s) -> str:
        return vpdf.tex_inline(self.cites.sub(str(s).strip()), False, vpdf.MIN_PIECE)

    def tb(self, s) -> str:
        return vpdf.tex_inline(self.cites.sub(str(s).strip()), True, vpdf.MIN_PIECE)

    def code(self, i: str) -> str:
        return vpdf.tex_inline(f"`{i}`", True, vpdf.MIN_PIECE)

    @staticmethod
    def heading(level: int, title_tex: str, need_mm: int = 32) -> str:
        """A heading that never ends a page: if less than ``need_mm`` is left, it starts the next one."""
        return f"\\Needspace{{{need_mm}mm}}" + vpdf.heading_tex(level, title_tex)

    def figure_block(self, fig: Fig, lead: Optional[List[str]] = None) -> List[str]:
        """One figure with its caption and its source line, kept together."""
        f = fig.f
        if f.get("from"):
            self.cites.num(f["from"])
        source = viz_source(self.project, f["figure"]) if fig.kind == "viz" else str(f["source"]).strip()
        out = [f"\\begin{{minipage}}[t]{{{fig.w}mm}}"] + (lead or [])
        out += [f"\\includegraphics[width={fig.w}mm]{{{self.dir}/{fig.id}.pdf}}\\par\\vspace{{0.8mm}}",
                "{\\small " + self.t(caption_text(fig)) + "\\par}", "{\\footnotesize\\itshape " + self.t(f"Source: {source}") + "\\par}", "\\end{minipage}"]
        return out

    def figure_rows(self, figs: List[Fig], lead_of=None) -> List[str]:
        out: List[str] = []
        for row in rows_of(figs):
            out.append("\\par\\vspace{0.3em}\\noindent")
            for k, fig in enumerate(row):
                if k:
                    out.append(f"\\hspace{{{GAP_MM}mm}}%")
                block = self.figure_block(fig, lead_of(fig) if lead_of else None)
                out += block[:-1] + [block[-1] + "%"]  # no space between the boxes of a row
            out.append("\\par")
        return out

    # ---- the parts

    def part(self, p: dict) -> List[str]:
        out = [self.heading(1, self.t(p["heading"])), self.t(p["lead"]) + "\\par\\vspace{0.3em}"]
        figs = [x for x in self.figs.values() if x.part == p["id"]]
        if p["id"] == "target":
            out += ["\\textbf{" + self.t("The target consists of:") + "}", "\\begin{itemize}"]
            for oid, words in p["observables"].items():
                numbers = [x.number for x in figs if oid in (x.f.get("shows") or [])]
                out.append("\\item " + self.code(oid) + " " + self.t(words) + " (" + ", ".join(f"Fig.~{n}" for n in numbers) + ")")
            out.append("\\end{itemize}")
        return out + self.figure_rows(figs)

    # ---- what you decide

    def decide(self) -> List[str]:
        spec, project = self.spec, self.project
        params, decisions, topics = spec["parameters"], spec["decisions"], spec["topics"]
        name = project.name
        c = dec.counts(spec)
        parts_of = {pid: {part: dec.part_of(spec, p, part) for part in dec.PARTS} for pid, p in params.items()}
        touched = {d["id"]: decision_quantities(spec, d["id"]) for d in decisions}
        out = ["\\clearpage", self.heading(1, self.t("What you decide")),
               self.heading(2, self.t("What viz needs for each quantity the project produces")), "\\begin{itemize}",
               "\\item " + self.t("**its expectation:** what the value should be, and how far it may stray;"),
               "\\item " + self.t("**its change rule:** when a change between two runs of the work is real and is flagged, rather than noise;"),
               "\\item " + self.t("**its action:** what happens when a value is outside its expectation: only shown, recorded, someone told, the work stopped, or you told."),
               "\\end{itemize}",
               self.heading(2, self.t("Who decides what")),
               "\\begin{tabular}{@{}l r r r r@{}}",
               "\\textbf{part} & \\textbf{an article} & \\textbf{the project's documents} & \\textbf{a proposal: you} & \\textbf{watch} \\\\ \\hline"]
        for part, label in (("expectation", "expectations"), ("rule", "change rules"), ("action", "actions")):
            out.append(f"{label} & {c[part]['article']} & {c[part]['project']} & {c[part]['you']} & {c[part]['watch']} \\\\")
        out += ["\\end{tabular}\\par",
                self.t(f"Of {len(params)} quantities. The parts taken from the project's documents are facts of the project: the tool finds each quote in its file (listed before the "
                       f"references). Every number taken from an article is checked against the article at the first build, whoever's rule uses it. **You decide only the proposals, in "
                       f"{len(decisions)} decision{'s' if len(decisions) != 1 else ''}:**"),
                "\\par\\begin{tabular}{@{}l p{120mm} r@{}}", "& & \\textbf{quantities} \\\\ \\hline"]
        for d in decisions:
            out.append(f"\\textbf{{{vpdf.tex_inline(str(d['id']))}}} & {self.tb(d['title'])} & {'--' if d.get('general') else len(touched[d['id']])} \\\\")
        first = decisions[0]["id"] if decisions else "D1"
        out += ["\\end{tabular}\\par", self.heading(2, self.t("How to answer")), "\\begin{itemize}",
                "\\item " + self.t(f"`{first}: yes`: one decision as proposed;"),
                "\\item " + self.t(f"`{first}: no`: one decision refused;"),
                "\\item " + self.t(f"`{first}: <what you want instead>`: one decision changed."),
                "\\end{itemize}",
                self.t("A refused expectation leaves its parameters as watch; a refused change rule leaves them without a change flag; a refused action leaves a value outside its "
                       "expectation only listed. Your answers are recorded as you wrote them, with the date (`viz decisions answer`)."),
                self.heading(2, self.t("Words used")), "{\\small\\begin{longtable}{@{}p{42mm} p{132mm}@{}}"]
        out += [f"{self.tb(k)} & {self.tb(v)} \\\\" for k, v in spec["glossary"]]
        out += ["\\end{longtable}}"]
        # the key quantities in pictures
        kq_figs = [x for x in self.figs.values() if x.part == "key_quantities"]
        out += [self.heading(2, self.t("The key quantities in pictures"), 110),
                self.t(f"{len(kq_figs)} of the {len(params)} quantities, each standing for the others it is like. Every decision below names the ones that are typical of it.") + "\\par"]
        viz_kqs = [x for x in kq_figs if x.kind == "viz"]
        if viz_kqs:
            it_id, it_date = viz_iteration_and_date(self.project, viz_kqs[0].f["figure"])
            para = (
                f"How to read these pictures. Each is viz's own figure of the quantity, from its record of iteration {it_id} "
                f"(one run of the project's pipeline, built {it_date}). The point, or the curve, is the measured value with its "
                "uncertainty. The shaded band is the expectation that the watch list holds for it, proposed or approved. "
                "The words at the top right are viz's verdict at that run; watch means not judged, because no rule is set yet. "
                "d is how far the value is from the expectation, counted in the tolerance that the watch list allows: below 1 is inside the band, above 1 outside."
            )
            out.append(self.t(para) + "\\par")
        qs = {q["id"]: q for q in key_quantities_of(spec)}

        def lead_of(fig: Fig) -> List[str]:
            q = qs[fig.quantity]
            return ["{\\raggedright " + self.code(fig.quantity) + " " + self.tb(params[fig.quantity]["what"]) + "\\par}",
                    "{\\small\\itshape " + self.t(q["why"]) + "\\par}\\vspace{0.5mm}"]

        out += self.figure_rows(kq_figs, lead_of)
        number_of = {x.quantity: x.number for x in kq_figs}
        for d in decisions:
            did = d["id"]
            out += ["\\clearpage" if d is decisions[0] else "\\bigskip", self.heading(1, self.t(f"{did}. {d['title']}")),
                    "\\textbf{What these are.} " + self.t(d["what"]) + "\\par", "\\textbf{What is proposed.}", "\\begin{itemize}"]
            out += ["\\item " + self.t(x) for x in d["propose"]]
            # the decision's own wording of a part is said once; a quantity that has its own shows it as an exception (step 6-0-4-1 R4)
            shared = [part for part in dec.PARTS if d.get(part) and any(
                parts_of[pid][part]["by"] == "decision" and parts_of[pid][part]["id"] == did and not (params[pid].get("proposal") or {}).get(part) for pid in touched[did])]
            for part in shared:
                out.append("\\item \\textit{" + dec.PART_WORDS[part] + ":} " + self.t(d[part]))
            out += ["\\end{itemize}"]
            own = {pid: [part for part in dec.PARTS if parts_of[pid][part]["by"] == "decision" and parts_of[pid][part]["id"] == did and (params[pid].get("proposal") or {}).get(part)]
                   for pid in touched[did]}
            out += ["\\textbf{Why.} " + self.t(d["why"]) + "\\par", "\\textbf{If you say no.} " + self.t(d["if_no"]) + "\\par"]
            if d.get("general"):
                continue  # a decision about something else than a parameter's parts has no quantities
            typical = sorted((pid for pid in touched[did] if pid in number_of), key=lambda pid: number_of[pid])
            out.append("\\textbf{Its typical quantities:} " + ", ".join(self.code(pid) + f" (Fig.~{number_of[pid]})" for pid in typical) + "\\par")
            exceptions = [pid for pid in touched[did] if own[pid]]
            if exceptions:
                out += ["\\textbf{Its exceptions:}", "\\begin{itemize}"]
                for pid in exceptions:
                    out.append("\\item " + self.code(pid) + " " + "; ".join("\\textit{" + part + ":} " + self.t(params[pid]["proposal"][part]) for part in own[pid]))
                out.append("\\end{itemize}")
            more = [pid for pid in touched[did] if pid not in typical]
            if more:
                cols = " and ".join({"expectation": "expect.", "rule": "rule", "action": "action"}[part] for part in dec.PARTS
                                    if any(parts_of[pid][part]["by"] == "decision" and parts_of[pid][part]["id"] == did for pid in touched[did]))
                out.append(self.t(f"and {len(more)} more quantit{'ies' if len(more) != 1 else 'y'}: the appendix, column {cols}" + ("" if cols.endswith(".") else ".")) + "\\par")
        return out

    # ---- the project's own documents, the references and the appendix

    def keeper(self) -> List[str]:
        spec = self.spec
        out = ["\\clearpage", self.heading(1, self.t("What the project's own documents set (each quote found in its file; not yours to decide)")), "\\begin{itemize}"]
        out += ["\\item " + self.t(x) for x in spec["keeper_confirms"]]
        out += ["\\end{itemize}"]
        parts_of = {pid: {part: dec.part_of(spec, p, part) for part in dec.PARTS} for pid, p in spec["parameters"].items()}
        mine = [(pid, part, v) for pid, ps in parts_of.items() for part, v in ps.items() if v["by"] == "project"]
        if mine:
            out += ["\\textbf{" + self.t("Every part a project document sets:") + "}", "{\\small\\begin{longtable}{@{}p{44mm} p{20mm} p{44mm} p{62mm}@{}}",
                    "\\textbf{id} & \\textbf{part} & \\textbf{file} & \\textbf{what it says} \\\\ \\hline \\endhead"]
            out += [f"{self.code(pid)} & {part} & {self.tb(v['file'])} & {self.tb(v['quote'])} \\\\" for pid, part, v in mine]
            out += ["\\end{longtable}}"]
        if spec["keeper_open"]:
            out += ["\\textbf{" + self.t("Open points in the project's documents:") + "}", "\\begin{itemize}"]
            out += ["\\item " + self.t(x) for x in spec["keeper_open"]]
            out += ["\\end{itemize}"]
        return out

    def appendix(self) -> List[str]:
        spec = self.spec
        params, topics = spec["parameters"], spec["topics"]
        parts_of = {pid: {part: dec.part_of(spec, p, part) for part in dec.PARTS} for pid, p in params.items()}
        out = [self.heading(1, self.t(f"Appendix: every quantity in plain words ({len(params)})")),
               self.t("Who sets each part: **watch** = nothing set, the value is shown and its trend followed; **article** = an article alone; **project** = the project's own "
                      "documents (checked by the tool); a decision id = your decision of that number. A **sealed** quantity is not looked at before its step, and no value of it "
                      "is shown here.")]
        arts = [(pid, part, v) for pid, ps in parts_of.items() for part, v in ps.items() if v["by"] == "article"]
        if arts:
            out += ["\\textbf{" + self.t("Every part an article sets:") + "}", "{\\small\\begin{longtable}{@{}p{44mm} p{20mm} p{40mm} p{66mm}@{}}",
                    "\\textbf{id} & \\textbf{part} & \\textbf{article} & \\textbf{where in it} \\\\ \\hline \\endhead"]
            out += [f"{self.code(pid)} & {part} & {self.tb('[@' + v['ref'] + ']')} & {self.tb(v['where'])} \\\\" for pid, part, v in arts]
            out += ["\\end{longtable}}"]
        out += ["{\\small\\begin{longtable}{@{}p{44mm} p{76mm} p{15mm} p{15mm} p{15mm}@{}}",
                "\\textbf{id} & \\textbf{what it is} & \\textbf{expect.} & \\textbf{rule} & \\textbf{action} \\\\ \\hline \\endhead"]
        for key, label in topics.items():
            ids = [pid for pid, p in params.items() if p["topic"] == key]
            if not ids:
                continue
            out.append(f"\\multicolumn{{5}}{{@{{}}l}}{{\\textbf{{{self.t(label)}}}}} \\\\")
            for pid in ids:
                p = params[pid]
                what = self.tb(p["what"]) + (" \\textbf{(sealed)}" if p.get("sealed") else "")
                out.append(f"{self.code(pid)} & {what} & {self.tb(dec.owner(parts_of[pid]['expectation']))} & {self.tb(dec.owner(parts_of[pid]['rule']))} & "
                           f"{self.tb(dec.owner(parts_of[pid]['action']))} \\\\")
        out += ["\\end{longtable}}"]
        return out

    def references(self) -> List[str]:
        refs = references_of(self.spec)
        out = [self.heading(1, self.t("References"))]
        for key, n in sorted(self.cites.order.items(), key=lambda kv: kv[1]):
            e = refs[key]
            if e["type"] == "article":
                bits = [f"{self.tb(e['authors'])}, \\textit{{{self.tb(e['title'])}}}"]
                tail = [str(e[k]) for k in ("journal",) if e.get(k)]
                text = bits[0] + (", " + self.tb(tail[0]) if tail else "") + f" ({self.tb(e['year'])})"
                for k, label in (("arxiv", "arXiv:"), ("doi", "doi:"), ("report", "report: ")):
                    if e.get(k):
                        text += ", " + self.tb(f"{label}{e[k]}")
                if e.get("pdf"):
                    text += ". Local copy: " + self.tb(e["pdf"])
            elif e["type"] == "data":
                text = self.tb(e["title"])
                for k, label in (("record", "record: "), ("doi", "doi:"), ("url", "")):
                    if e.get(k):
                        text += ", " + self.tb(f"{label}{e[k]}")
                text += ". Local copy: " + self.tb(e.get("file") or e.get("dir"))
            else:
                text = self.tb(e["what"]) + ". File: " + self.tb(e["path"])
            out.append(f"\\noindent\\hangindent=9mm\\hangafter=1 \\makebox[9mm][l]{{[{n}]}}{text}\\par\\vspace{{0.6em}}")
        return out

    def render(self) -> str:
        spec, project = self.spec, self.project
        pre = vpdf.PREAMBLE.replace("HEADLEFT", f"viz: {project.name}, brief").replace("HEADRIGHT", str(spec["date"]))
        pre = pre.replace("\\begin{document}", "\\usepackage{needspace}\n\\setlength{\\parskip}{0.3em}\n\\setlength{\\tabcolsep}{3pt}\n\\begin{document}")
        out = [pre, "{\\raggedright\\bfseries\\LARGE " + self.t(spec["title"]) + "\\par}", "\\vspace{0.2em}", "{\\small " + self.t(spec["subtitle"]) + "\\par}", "\\vspace{0.3em}",
               self.t(f"Prepared {spec['date']} for the user. You answer in the project's viz session; nothing is applied before you answer."),
               self.heading(2, self.t(f"What {project.name} is")), self.t(spec["abstract"]) + "\\par"]
        for p in parts_of_spec(spec):
            out += self.part(p)
        out += self.decide()
        out += self.keeper()
        appendix = self.appendix()  # built before the list of references so that every citation is numbered when the list is made; printed after it
        refs = self.references()
        out += refs + appendix + ["\\end{document}"]
        return "\n".join(out) + "\n"


def render(project, spec: dict, fig_dir_name: str) -> str:
    return Doc(project, spec, fig_dir_name).render()


def build(project, products, watch, out_dir: Optional[Path] = None) -> dict:
    """Check, then write ``brief.tex``, ``brief.pdf`` and ``brief/<figure>.pdf`` into ``out_dir`` (default ``viz/out/``). Raises ``Refused`` with every problem when a
    check fails. Returns ``{"pdf", "tex", "pages", "figures", "overfull", ...}``."""
    spec = load_spec(project)
    probs = problems(project, products, watch, spec)
    if probs:
        raise Refused("the brief has problems:\n  " + "\n  ".join(probs))
    out_dir = Path(out_dir) if out_dir else project.out_dir
    with tempfile.TemporaryDirectory(prefix="viz-brief-") as tmp:
        work = Path(tmp)
        scratch = work / "scratch"
        scratch.mkdir()
        draw_all(project, spec, work / "brief", scratch, watch=watch)
        (work / "brief.tex").write_text(render(project, spec, "brief"), encoding="utf-8")
        built = primer.run_xelatex(work / "brief.tex", work, str(spec["date"]))
        over = primer.overfull((work / "brief.log").read_text(encoding="utf-8", errors="replace"))
        if over:
            raise Refused(f"the brief has overfull boxes {over}: a line runs into the margin")
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "brief").mkdir(exist_ok=True)
        for p in sorted((work / "brief").glob("*.pdf")):
            shutil.copyfile(p, out_dir / "brief" / p.name)
        shutil.copyfile(work / "brief.tex", out_dir / "brief.tex")
        shutil.copyfile(built, out_dir / "brief.pdf")
    return {"pdf": out_dir / "brief.pdf", "tex": out_dir / "brief.tex", "pages": vpdf.page_count(out_dir / "brief.pdf"), "figures": len(placed(spec)),
            "overfull": over, "decisions": len(spec["decisions"]), "parameters": len(spec["parameters"]), "references": len(references_of(spec))}
