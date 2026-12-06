"""``viz primer``: the primer of a project, a few pictures a reader looks at before anything else (step 6-0-3 built it for one project; step 6-0-4 made it a
shared command).

A primer is one PDF, ``viz/out/primer.pdf`` (at most 5 A4 pages), in four parts, in this order: what the project is **about**, its **target**, its
**purpose**, its **goal** and road. Each part is a heading, a lead of at most 5 lines and one to three figures, each with a caption of at most 4 lines and its
source. It is made only from the references the project collected before it started (and the project's own steps ledger for the road): never from a result of
the project, and a sealed product never appears. The project's viz session writes ``viz/primer.yaml``; this module checks it and draws everything.

Commands:

* ``viz primer inventory --refs DIR [--hepdata DIR]`` (a relative folder is also tried from the project's root): lists the reference PDFs (file, sha256, pages), every figure and table caption with its page, and the
  HEPData files, into ``viz/primer/inventory/``. The references are read in place and only read.
* ``viz primer draft``: writes a skeleton ``viz/primer.yaml`` (the four parts, every word marked ``TODO``, the road taken from the steps ledger). It never
  overwrites a file.
* ``viz primer check``: the checks below; ``viz primer build`` runs them first and writes ``viz/out/primer.pdf``, its ``.tex`` and the figures in
  ``viz/out/primer/``.

The spec, ``viz/primer.yaml`` (paths are relative to the project root)::

    date: "2026-11-24"            # the date on the page and in the PDF (the build is deterministic)
    title: ...
    subtitle: ...
    sources: {key: {cite: "who, where", pdf: refs/paper.pdf}}     # a source may have no pdf (a document that is only quoted)
    pages:                         # exactly these four ids, in this order
      - {id: about, heading: ..., lead: ..., figures: [...]}      # then target, purpose, goal
    closing: ...

Figure kinds (each has ``id``, ``kind``, ``caption`` and ``source``; a figure that is cut from a reference also has ``from``, a key of ``sources``):
``ring`` (``detectors``, ``marks``), ``crop`` (``from``, ``page``, ``box_pt`` = [left, top, right, bottom] in PDF points, origin at the page's top left;
``axes`` = {x: [lo, hi], y: [lo, hi]} if labels are placed in the plot's own coordinates; ``labels`` = [{text, at: {x, y}} or {text, at_frac: {x, y}}]),
``bars`` (``groups``, ``series`` = [{name, values}], ``null`` leaves a gap; ``annotate``, ``totals``, ``ylabel``, ``xlabel``), ``ruler`` (``axis``, ``range``,
``lines``, ``spans``), ``tree`` (``root``, ``branches`` = [{if, then}]) and ``road`` (``as_of`` and either ``steps: ledger`` with ``names`` {step id: plain
name, in the order of execution}, optional ``decisions`` {step id: [labels]} and ``sealed`` [step ids], or an explicit list of {n, name, state, sealed, decisions}; ``note_now``,
``note_always``).

Checks (a build refuses on any problem): a ``TODO`` left anywhere; the four parts in order, one to three figures in each; a caption and a source on every
figure, and every ``from`` a key of ``sources``; leads at most 5 lines and captions at most 4 lines **as typeset** at the width the figure has; one value per
group in every bar series; **at least one product is declared in ``viz/products.yaml``** (the sealed-name check needs them: declare the products and their seals first); no figure id or text names a sealed product (``viz/products.yaml``) and no input path is a sealed product's file or under
a forbidden root; every crop's PDF exists and its box is on the page; the road's states are the ledger's.

The road of a ``steps: ledger`` figure: the top-level steps of the steps ledger **in the order the spec lists them under ``names``** (the project's order of
execution; the ledger carries no ordering of its own, and a project's order need not follow its ids), each with the state the ledger has now: ``closed`` is *done*, ``open``, ``running``, ``sent_back`` and ``blocked`` are *now*, ``planned`` is *not started*; a ``retired`` step is left out. A step the
spec lists under ``sealed`` is drawn sealed whatever its state.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
from pathlib import Path
from typing import Dict, List, Optional

import yaml

from . import io
from . import pdf as vpdf
from . import steps as steps_mod
from . import style
from .errors import Refused, ValidationError

PARTS = ("about", "target", "purpose", "goal")
KINDS = ("ring", "crop", "bars", "ruler", "tree", "road")
MAX_FIGURES, LEAD_LINES, CAPTION_LINES, MAX_PAGES = 3, 5, 4, 5
CROP_DPI = 300  # a crop is rendered at 300 dpi (at least 200 is asked)
STATES = ("done", "now", "not started")
STATE_OF_STATUS = {"closed": "done", "open": "now", "running": "now", "sent_back": "now", "blocked": "now", "planned": "not started"}
TEXT_MM = 178.0  # the text width of the page (A4, 16 mm margins)
HALF_MM = 86.0  # a figure beside another one
FIG_H = {"ring": 70.0, "crop": 0.0, "bars": 58.0, "ruler": 52.0, "tree": 42.0, "road": 128.0}
TODO = "TODO"
CAPTION = re.compile(r"^\s*(Figure|Fig\.|FIG\.|Table|TABLE)\s+([0-9]+|[IVXLC]+)\s*[:.]\s*(.*)$")


# --------------------------------------------------------------------------------------------------------------
# paths and loading

def spec_path(project) -> Path:
    return project.viz_dir / "primer.yaml"


def pdf_path(project) -> Path:
    return project.out_dir / "primer.pdf"


def tex_path(project) -> Path:
    return project.out_dir / "primer.tex"


def figures_dir(project) -> Path:
    return project.out_dir / "primer"


def inventory_dir(project) -> Path:
    return project.viz_dir / "primer" / "inventory"


def load_spec(project) -> dict:
    path = spec_path(project)
    if not path.is_file():
        raise Refused(f"{project.rel(path)} does not exist (viz primer draft writes a skeleton)")
    spec = io.read_yaml(path)
    if not isinstance(spec, dict):
        raise ValidationError(f"{path}: the primer spec must be a mapping")
    return spec


def resolve(project, rel: str) -> Path:
    return Path((project.root / str(rel)).resolve())


def figures_of(spec: dict):
    for p in spec.get("pages", []):
        for f in p.get("figures") or []:
            yield p, f


def strings_of(x, path: str = ""):
    """Every (path, string) of a nested structure."""
    if isinstance(x, str):
        yield path, x
    elif isinstance(x, dict):
        for k, v in x.items():
            yield from strings_of(v, f"{path}.{k}" if path else str(k))
    elif isinstance(x, (list, tuple)):
        for i, v in enumerate(x):
            yield from strings_of(v, f"{path}[{i}]")


def layout(part: dict) -> list:
    """[(figure, width in mm)] of a part: three figures are two side by side and one across; two or one are across."""
    figs = part["figures"]
    if len(figs) == 3:
        return [(figs[0], HALF_MM), (figs[1], HALF_MM), (figs[2], TEXT_MM)]
    return [(f, TEXT_MM) for f in figs]


def _natural(sid: str) -> list:
    return [(0, int(t)) if t.isdigit() else (1, t) for t in re.findall(r"\d+|[^\d]+", str(sid))]


def road_steps(project, fig: dict) -> List[dict]:
    """The steps of a ``road`` figure as ``[{n, name, state, sealed, decisions}]``, from the steps ledger (``steps: ledger``) or the spec's own list."""
    if fig.get("steps") == "ledger":
        records = {r["id"]: r for r in steps_mod.load_steps(project) if r["parent"] is None and r["status"] != "retired"}
        names, dec, sealed = fig.get("names") or {}, fig.get("decisions") or {}, set(fig.get("sealed") or [])
        # the order is the spec's (the project's order of execution), the states are the ledger's; a ledger step the spec does not name comes last, unnamed
        order = [sid for sid in names if sid in records] + sorted((sid for sid in records if sid not in names), key=_natural)
        return [{"n": sid, "name": names.get(sid, ""), "state": STATE_OF_STATUS[records[sid]["status"]], "sealed": sid in sealed, "decisions": list(dec.get(sid, []))}
                for sid in order]
    return [{"n": str(s.get("n")), "name": s.get("name", ""), "state": s.get("state"), "sealed": bool(s.get("sealed")), "decisions": list(s.get("decisions") or [])}
            for s in (fig.get("steps") or [])]


# --------------------------------------------------------------------------------------------------------------
# inventory

def _one_line(s: str, n: int) -> str:
    return " ".join(s.split())[:n]


def _folder(project, arg, flag: str) -> Path:
    """A folder given on the command line: as written (from the current directory), else, when it is relative, from the project's root; the error names both."""
    path = Path(arg)
    if path.is_dir():
        return path
    if not path.is_absolute() and (project.root / path).is_dir():
        return project.root / path
    if path.is_absolute():
        raise Refused(f"{flag} {arg}: not a directory")
    raise Refused(f"{flag} {arg}: not a directory (tried {path.resolve()} and {(project.root / path).resolve()})")


def inventory(project, refs: Path, hepdata: Optional[Path] = None, out: Optional[Path] = None) -> dict:
    """List the reference PDFs (file, sha256, pages, caption counts, first lines), every figure and table caption with its page, and the HEPData files.
    The references are only read (``pdftotext`` writes to a pipe). Writes ``<name>-files.tsv``, ``-captions.tsv``, ``-hepdata.tsv`` (when a HEPData folder is
    given) and ``-problems.txt`` into ``out`` (default ``viz/primer/inventory/``). Returns the counts."""
    refs = _folder(project, refs, "--refs")
    io.guard_input_path(refs)
    out = Path(out) if out else inventory_dir(project)
    out.mkdir(parents=True, exist_ok=True)
    name = project.name
    files, caps, problems = [], [], []
    pdfs = sorted(p for p in refs.iterdir() if p.suffix.lower() == ".pdf")
    for pdf in pdfs:
        try:
            io.guard_input_path(pdf)
            sha = hashlib.sha256(pdf.read_bytes()).hexdigest()
            text = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True, timeout=300, check=True).stdout
        except Exception as exc:  # noqa: BLE001 - recorded, never hidden
            problems.append(f"{pdf.name}\t{type(exc).__name__}: {_one_line(str(exc), 300)}")
            continue
        pages = text.split("\f")
        if pages and not pages[-1].strip():
            pages = pages[:-1]
        nfig = ntab = 0
        for pno, page in enumerate(pages, 1):
            lines = page.split("\n")
            for i, line in enumerate(lines):
                m = CAPTION.match(line)
                if not m:
                    continue
                kind = "table" if m.group(1).lower().startswith("tab") else "figure"
                body = _one_line(" ".join([m.group(3)] + lines[i + 1:i + 3]), 300)
                caps.append(f"{pdf.name}\t{pno}\t{kind}\t{m.group(2)}\t{body}")
                nfig += kind == "figure"
                ntab += kind == "table"
        first = _one_line(" | ".join(l for l in (pages[0].split("\n") if pages else []) if l.strip())[:400], 300)
        files.append(f"{pdf.name}\t{sha}\t{len(pages)}\t{nfig}\t{ntab}\t{first}")
    (out / f"{name}-files.tsv").write_text("file\tsha256\tpages\tfigure_captions\ttable_captions\tfirst_lines\n" + "\n".join(files) + ("\n" if files else ""), encoding="utf-8")
    (out / f"{name}-captions.tsv").write_text("file\tpage\tkind\tnumber\ttext\n" + "\n".join(caps) + ("\n" if caps else ""), encoding="utf-8")
    rows: List[str] = []
    written = [f"{name}-files.tsv", f"{name}-captions.tsv"]
    if hepdata is not None:
        hepdata = _folder(project, hepdata, "--hepdata")
        for f in sorted(p for p in hepdata.iterdir() if p.is_file()):
            label = desc = ""
            if f.suffix == ".json":
                try:
                    d = json.loads(f.read_text(encoding="utf-8"))
                    label = _one_line(str(d.get("name", "")), 120)
                    desc = _one_line(str(d.get("description", "")), 200)
                except Exception as exc:  # noqa: BLE001
                    problems.append(f"{f.name}\t{type(exc).__name__}: {_one_line(str(exc), 300)}")
            rows.append(f"{f.name}\t{f.stat().st_size}\t{label}\t{desc}")
        (out / f"{name}-hepdata.tsv").write_text("file\tbytes\tname\tdescription\n" + "\n".join(rows) + ("\n" if rows else ""), encoding="utf-8")
        written.append(f"{name}-hepdata.tsv")
    (out / f"{name}-problems.txt").write_text("\n".join(problems) + ("\n" if problems else ""), encoding="utf-8")
    (out / f"{name}-refs-dir.txt").write_text(os.path.relpath(refs.resolve(), project.root) + "\n", encoding="utf-8")  # where the PDFs are, for `viz primer draft`
    written += [f"{name}-problems.txt", f"{name}-refs-dir.txt"]
    return {"pdfs": len(pdfs), "read": len(files), "captions": len(caps), "hepdata": len(rows), "problems": problems, "dir": out, "written": written}


# --------------------------------------------------------------------------------------------------------------
# draft

def draft_text(project) -> str:
    """A skeleton ``primer.yaml``: the four parts, every word ``TODO``, the sources from the inventory when it was made, the road from the steps ledger."""
    sources: Dict[str, dict] = {}
    inv = inventory_dir(project) / f"{project.name}-files.tsv"
    where = inventory_dir(project) / f"{project.name}-refs-dir.txt"
    refs = where.read_text(encoding="utf-8").strip() if where.is_file() else "refs"
    if inv.is_file():
        for line in inv.read_text(encoding="utf-8").split("\n")[1:]:
            if line.strip():
                f = line.split("\t")[0]
                sources[re.sub(r"[^A-Za-z0-9_]+", "_", Path(f).stem).strip("_").lower() or "ref"] = {"cite": TODO, "pdf": f"{refs}/{f}"}
    if not sources:
        sources = {"reference": {"cite": TODO, "pdf": "refs/TODO.pdf"}}
    first = next(iter(sources))
    names = {r["id"]: TODO for r in sorted((r for r in steps_mod.load_steps(project) if r["parent"] is None and r["status"] != "retired"), key=lambda r: _natural(r["id"]))}
    spec = {
        "date": io.today(),
        "title": TODO,
        "subtitle": TODO,
        "sources": sources,
        "pages": [
            {"id": "about", "heading": TODO, "lead": TODO, "figures": [
                {"id": "about_crop", "kind": "crop", "from": first, "page": 1, "box_pt": [60, 100, 300, 300], "caption": TODO, "source": TODO}]},
            {"id": "target", "heading": TODO, "lead": TODO, "figures": [
                {"id": "target_bars", "kind": "bars", "groups": [TODO], "series": [{"name": TODO, "values": [TODO]}], "caption": TODO, "source": TODO}]},
            {"id": "purpose", "heading": TODO, "lead": TODO, "figures": [
                {"id": "purpose_tree", "kind": "tree", "root": TODO, "branches": [{"if": TODO, "then": TODO}, {"if": TODO, "then": TODO}], "caption": TODO, "source": TODO}]},
            {"id": "goal", "heading": TODO, "lead": TODO, "figures": [
                {"id": "road", "kind": "road", "as_of": io.today(), "steps": "ledger", "names": names, "note_now": TODO, "note_always": TODO, "caption": TODO, "source": TODO}]},
        ],
        "closing": TODO,
    }
    head = ("# viz/primer.yaml: the primer of this project (viz primer). Written by the project's viz session.\n"
            "# Every TODO must be replaced by the project's own words and numbers, each with its source, before `viz primer check` passes.\n"
            "# Only the references the project collected before it started, and its steps ledger, may be used: never a result, never a sealed product.\n")
    body = yaml.safe_dump(spec, sort_keys=False, allow_unicode=True, width=140)
    body = re.sub(r"^(\s*)names:", r"\1# in the project's order of execution; change the order if it differs\n\1names:", body, flags=re.M)
    return head + body


def draft(project) -> Path:
    path = spec_path(project)
    if path.exists():
        raise Refused(f"{project.rel(path)} exists: viz primer draft never overwrites a file")
    text = draft_text(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    io.atomic_write_text(path, text)
    return path


# --------------------------------------------------------------------------------------------------------------
# checks

def _sealed(project, products) -> tuple:
    """(sealed product ids, ProductSet)."""
    from .products import ProductSet

    ps = ProductSet.for_project(project, products)
    return sorted(ps.sealed()), ps


def crop_problems(project, f: dict, sources: dict) -> List[str]:
    """The checks of one ``crop`` figure: the PDF is there, the box is on the page, the labels have a place."""
    out: List[str] = []
    src = sources.get(f.get("from"), {})
    pdf = src.get("pdf")
    if not pdf:
        out.append(f"figure {f['id']}: the source has no pdf")
    elif not resolve(project, pdf).is_file():
        out.append(f"figure {f['id']}: the PDF is missing: {pdf}")
    box = f.get("box_pt")
    if not (isinstance(box, list) and len(box) == 4 and all(isinstance(v, (int, float)) for v in box)):
        out.append(f"figure {f['id']}: box_pt must be [left, top, right, bottom] in points")
    else:
        l, t, r, b = box
        if not (0 <= l < r <= 612 and 0 <= t < b <= 792):
            out.append(f"figure {f['id']}: the box {box} is not on the page")
    for lab in f.get("labels") or []:
        if "at" in lab:
            if not f.get("axes"):
                out.append(f"figure {f['id']}: the label {lab.get('text')!r} gives a place in the plot's coordinates, but the figure has no axes")
            elif not all(k in lab["at"] for k in ("x", "y")):
                out.append(f"figure {f['id']}: the label {lab.get('text')!r}: at needs x and y")
        elif "at_frac" not in lab:
            out.append(f"figure {f['id']}: the label {lab.get('text')!r} has neither at nor at_frac")
    return out


def road_problems(project, f: dict) -> List[str]:
    """The checks of one ``road`` figure: its steps, their names and states, and the ledger."""
    out: List[str] = []
    steps = road_steps(project, f)
    if not steps:
        out.append(f"figure {f['id']}: the road has no steps")
    for s in steps:
        if not str(s["name"]).strip():
            out.append(f"figure {f['id']}: step {s['n']} has no plain name")
        if s["state"] not in STATES:
            out.append(f"figure {f['id']}: step {s['n']}: state {s['state']!r} is none of {', '.join(STATES)}")
    if f.get("note_at") and f["note_at"] not in [s["n"] for s in steps]:
        out.append(f"figure {f['id']}: note_at {f['note_at']!r} is not a step of the road")
    if f.get("steps") == "ledger":
        allrecs = steps_mod.load_steps(project)
        ids = {r["id"] for r in allrecs}
        for sid in (f.get("names") or {}):
            r = next((r for r in allrecs if r["id"] == sid), None)
            if r is not None and (r["parent"] is not None or r["status"] == "retired"):
                out.append(f"figure {f['id']}: names {sid!r}, which is a sub-step or a retired step and is not drawn")
        for key in ("names", "decisions"):
            for sid in (f.get(key) or {}):
                if sid not in ids:
                    out.append(f"figure {f['id']}: {key} names {sid!r}, which is not a step of the steps ledger")
        for sid in f.get("sealed") or []:
            if sid not in ids:
                out.append(f"figure {f['id']}: sealed names {sid!r}, which is not a step of the steps ledger")
    return out


def static_problems(project, spec: dict, sealed: List[str], ps=None) -> List[str]:
    out: List[str] = []
    todos = [p for p, s in strings_of(spec) if TODO in s]
    if todos:
        return [f"{p}: TODO is still there" for p in todos]
    for key in ("date", "title", "subtitle", "closing"):
        if not str(spec.get(key, "")).strip():
            out.append(f"the spec has no {key}")
    ids = [p.get("id") for p in spec.get("pages", [])]
    if ids != list(PARTS):
        out.append(f"the spec's parts are {ids}, not {list(PARTS)} in this order")
    seen = set()
    sources = spec.get("sources") or {}
    for p in spec.get("pages", []):
        figs = p.get("figures") or []
        if not 1 <= len(figs) <= MAX_FIGURES:
            out.append(f"part {p.get('id')}: {len(figs)} figures (one to {MAX_FIGURES})")
        for key in ("heading", "lead"):
            if not str(p.get(key, "")).strip():
                out.append(f"part {p.get('id')}: no {key}")
        for f in figs:
            fid = f.get("id")
            if fid in seen:
                out.append(f"figure id {fid} appears twice")
            seen.add(fid)
            kind = f.get("kind")
            if kind not in KINDS:
                out.append(f"figure {fid}: unknown kind {kind}")
            if not str(f.get("caption", "")).strip():
                out.append(f"figure {fid}: no caption")
            if not str(f.get("source", "")).strip():
                out.append(f"figure {fid}: no source")
            if kind == "crop" or "from" in f:
                if f.get("from") not in sources:
                    out.append(f"figure {fid}: from {f.get('from')!r} is not an entry of sources")
            if kind == "ring":
                dets = f.get("detectors") or []
                if len(dets) > 8:
                    out.append(f"figure {fid}: {len(dets)} detectors (at most 8)")
                if f.get("layout") not in (None, "ring", "barrel"):
                    out.append(f"figure {fid}: layout {f.get('layout')!r} is neither ring nor barrel")
                for m in (f.get("marks") or {}):
                    if m not in dets:
                        out.append(f"figure {fid}: marks names {m!r}, which is not in detectors")
            if kind == "bars":
                n = len(f.get("groups", []))
                for s in f.get("series", []):
                    if len(s.get("values", [])) != n:
                        out.append(f"figure {fid}: series {s.get('name')!r} has {len(s.get('values', []))} values for {n} groups")
                if "annotate" in f and len(f["annotate"]) != n:
                    out.append(f"figure {fid}: annotate has {len(f['annotate'])} texts for {n} groups")
                for k in (f.get("totals") or {}):
                    if not any(s["name"].startswith(k) for s in f.get("series", [])):
                        out.append(f"figure {fid}: totals key {k!r} matches no series")
            for sid in sealed:
                if any(sid in s for _, s in strings_of(f)) or sid in str(fid):
                    out.append(f"figure {fid}: names the sealed product {sid}")
    for name, src in sources.items():
        for key in ("pdf", "file"):
            if key not in src:
                continue
            try:
                io.guard_input_path(resolve(project, src[key]))
            except Exception as exc:  # noqa: BLE001
                out.append(f"source {name}: {exc}")
            if ps is not None:
                hit = ps.sealed_for_path(resolve(project, src[key]))
                if hit:
                    out.append(f"source {name}: {src[key]} is a file of the sealed product {hit[0]}")
    for p, f in figures_of(spec):
        kind = f.get("kind")
        if kind == "crop":
            out += crop_problems(project, f, sources)
        if kind == "road":
            out += road_problems(project, f)
    return out


def measure_tex(spec: dict) -> str:
    """A small document that typesets each lead and caption at its width and writes the number of lines to the log."""
    pre = vpdf.PREAMBLE.replace("HEADLEFT", "measure").replace("HEADRIGHT", "")
    out = [pre, r"\newcount\nl",
           r"\newcommand{\measure}[4]{\setbox0=\vbox{\hsize=#2\relax #3\noindent #4\par\global\nl=\prevgraf}\immediate\write16{LINES #1 \the\nl}}"]
    for p in spec["pages"]:
        out.append(f"\\measure{{lead:{p['id']}}}{{{TEXT_MM}mm}}{{\\normalsize}}{{{vpdf.tex_inline(str(p['lead']).strip(), False, vpdf.MIN_PIECE)}}}")
        for f, w in layout(p):
            out.append(f"\\measure{{caption:{f['id']}}}{{{w}mm}}{{\\small}}{{{vpdf.tex_inline(str(f['caption']).strip(), False, vpdf.MIN_PIECE)}}}")
    out.append("\\end{document}")
    return "\n".join(out) + "\n"


def run_xelatex(tex: Path, work: Path, date: str) -> Path:
    import datetime
    import os

    exe = shutil.which("xelatex")
    if exe is None:
        raise Refused("xelatex is not installed: viz primer needs it (a PDF is made locally with xelatex, nowhere else)")
    try:
        epoch = int(datetime.datetime.fromisoformat(str(date)).replace(tzinfo=datetime.timezone.utc).timestamp())
    except ValueError:
        raise Refused(f"the spec's date {date!r} is not a date (YYYY-MM-DD)") from None
    env = dict(os.environ, SOURCE_DATE_EPOCH=str(epoch), FORCE_SOURCE_DATE="1")
    for run in (1, 2):
        try:
            proc = subprocess.run([exe, "-interaction=batchmode", "-halt-on-error", "-file-line-error", tex.name], cwd=work, env=env, capture_output=True,
                                  text=True, timeout=vpdf.TIMEOUT_S, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise Refused(f"xelatex did not finish in {vpdf.TIMEOUT_S} s (run {run})") from None
        if proc.returncode != 0:
            log = (work / tex.with_suffix(".log").name).read_text(encoding="utf-8", errors="replace")
            raise Refused(f"xelatex failed (run {run}): {vpdf.first_error(log)}")
    return work / tex.with_suffix(".pdf").name


def line_counts(spec: dict) -> dict:
    with tempfile.TemporaryDirectory(prefix="viz-primer-measure-") as tmp:
        work = Path(tmp)
        tex = work / "measure.tex"
        tex.write_text(measure_tex(spec), encoding="utf-8")
        run_xelatex(tex, work, spec["date"])
        log = (work / "measure.log").read_text(encoding="utf-8", errors="replace")
    return {m.group(1): int(m.group(2)) for m in re.finditer(r"^LINES (\S+) (\d+)$", log, flags=re.M)}


def length_problems(counts: dict) -> List[str]:
    out = []
    for k, n in counts.items():
        limit = LEAD_LINES if k.startswith("lead:") else CAPTION_LINES
        if n > limit:
            out.append(f"{k} is {n} lines long (at most {limit})")
    return out


def problems(project, spec: dict = None, measure: bool = True) -> List[str]:
    from .products import load_products

    spec = spec if spec is not None else load_spec(project)
    products = load_products(project)
    if not products:  # the primer's sealed-name check needs the declared products; a blinded project must not be built without them (step 6-0-4-3 R3.1)
        return ["no product is declared in viz/products.yaml: declare the products and their seals first (docs/ADOPTING.md, item 4)"]
    sealed, ps = _sealed(project, products)
    out = static_problems(project, spec, sealed, ps)
    if measure and not out:
        out += length_problems(line_counts(spec))
    return out


# --------------------------------------------------------------------------------------------------------------
# figures

def _mpl():
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    return matplotlib, plt


def _save(fig, path: Path) -> None:
    fig.savefig(path, format="pdf", metadata={"Creator": None, "Producer": None, "CreationDate": None, "ModDate": None})
    _mpl()[1].close(fig)


def _mm(w: float, h: float) -> tuple:
    return (w / 25.4, h / 25.4)


def _wrap(text: str, n: int) -> str:
    return "\n".join(textwrap.wrap(str(text), n))


def draw_bars(f: dict, w: float, h: float, out: Path) -> None:
    mpl, plt = _mpl()
    series, groups = f["series"], f["groups"]
    n = len(series)
    slots = (1, 2, 4)[:n] if n <= 3 else (1, 2, 4, 3, 6)[:n]
    hatches = ("", "///", "xx")
    totals = f.get("totals") or {}
    with mpl.rc_context(style.rc()):
        fig, ax = plt.subplots(figsize=_mm(w, h))
        width = 0.8 / n
        top = max(v for s in series for v in s["values"] if v is not None)
        for i, s in enumerate(series):
            label = s["name"]
            for k, t in totals.items():
                if label.startswith(k):
                    label += f"  (total {t})"
            xs = [j + (i - (n - 1) / 2) * width for j in range(len(groups))]
            vals = list(s["values"])
            ax.bar([x for x, v in zip(xs, vals) if v is not None], [v for v in vals if v is not None], width * 0.94, color=style.slot_color(slots[i]),
                   edgecolor="#333333", linewidth=0.55, alpha=0.88, hatch=hatches[i % 3], label=label)
            for x, v in zip(xs, vals):
                if v is not None:
                    ax.text(x, v + top * 0.014, str(v), ha="center", va="bottom", fontsize=6.5 if len(groups) > 3 else 7.5, fontweight="bold")
        if "annotate" in f:
            for j, t in enumerate(f["annotate"]):
                m = max((s["values"][j] for s in series if s["values"][j] is not None), default=0)
                ax.text(j, m + top * 0.12, t, ha="center", va="bottom", fontsize=9, fontweight="bold")
        ax.set_xticks(range(len(groups)))
        ax.set_xticklabels(groups)
        ax.set_ylim(0, top * (1.32 if ("annotate" in f or n > 1 or totals) else 1.24))
        ax.set_ylabel(f.get("ylabel", ""))
        if f.get("xlabel"):
            ax.set_xlabel(f["xlabel"])
        ax.grid(axis="x", visible=False)
        if n > 1 or totals:
            ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=n if n <= 2 and w > 120 else 1, frameon=False, fontsize=7.5)
        fig.tight_layout(pad=0.4)
        _save(fig, out)


def _tint_hex(hex_color: str, alpha: float = 0.18) -> tuple:
    from matplotlib.colors import to_rgb

    r, g, b = to_rgb(hex_color)
    return (1.0 - alpha * (1.0 - r), 1.0 - alpha * (1.0 - g), 1.0 - alpha * (1.0 - b))


def draw_ring(f: dict, w: float, h: float, out: Path) -> None:
    mpl, plt = _mpl()
    from matplotlib.patches import Circle, FancyBboxPatch, Wedge

    dets = list(f["detectors"])
    marks = f.get("marks") or {}
    mode = f.get("layout", "ring")
    shapes = ["*", "D", "^", "s", "o", "P", "v", "X"]
    marker_of = {name: shapes[k % len(shapes)] for k, name in enumerate(marks)}
    slots = (1, 2, 4, 6, 5, 3)  # avoid verdict red (slot 3) on 1..5 layer schematics
    color_of = {name: style.slot_color(slots[k % len(slots)]) for k, name in enumerate(marks)}

    with mpl.rc_context(style.rc()):
        fig, ax = plt.subplots(figsize=_mm(w, h))
        ax.axis("off")
        if mode == "barrel":
            # Coaxial r-phi collider barrel cross-section (innermost subsystem outward) with aligned callouts on the right
            ax.set_xlim(-1.42, 2.08)
            ax.set_ylim(-0.92, 0.92)
            ax.set_aspect("equal")
            cx0, cy0 = -0.64, 0.0
            n = len(dets)
            outer_n = max(n - 1, 1)
            radii = [0.0] + ([0.52] if n == 2 else [0.21 + 0.53 * (k / (outer_n - 1)) for k in range(outer_n)])
            band_hw = min(0.065, 0.22 / max(outer_n, 1))
            # Draw from outer shell inward so inner shells sit cleanly inside
            for idx in range(n - 1, -1, -1):
                name, r = dets[idx], radii[idx]
                marked = name in marks
                col = color_of.get(name, "#66666b")
                if idx == 0:
                    ax.add_patch(Circle((cx0, cy0), 0.075, facecolor=_tint_hex(col, 0.28) if marked else "white",
                                        edgecolor=col if marked else "#444444", linewidth=1.5, zorder=6))
                    ax.plot([cx0], [cy0], marker="+", color=col if marked else "#444444", markersize=6.5, markeredgewidth=1.3, zorder=7)
                else:
                    if marked:
                        ax.add_patch(Wedge((cx0, cy0), r + band_hw, 0, 360, width=2 * band_hw,
                                           facecolor=_tint_hex(col, 0.22), edgecolor="none", zorder=2))
                    ax.add_patch(Circle((cx0, cy0), r, fill=False, edgecolor=col if marked else "#7a7a80",
                                        linewidth=1.45 if marked else 1.0, linestyle="-" if marked else "--", zorder=4))
            ys = [0.0] if n == 1 else [0.74 - 1.48 * (k / (n - 1)) for k in range(n)]
            for idx, (name, r, yy) in enumerate(zip(dets, radii, ys)):
                marked = name in marks
                col = color_of.get(name, "#52514e")
                ang = math.radians(52.0 - 104.0 * (idx / max(n - 1, 1))) if idx > 0 else 0.0
                sx = cx0 + (0.075 if idx == 0 else r * math.cos(ang))
                sy = cy0 + (0.0 if idx == 0 else r * math.sin(ang))
                ax.plot([sx, 0.16, 0.27], [sy, yy, yy], color=col if marked else "#8c8c91", linewidth=0.9, zorder=5)
                ax.plot([sx], [sy], marker="o", color=col if marked else "#7a7a80", markersize=3.6, zorder=8)
                if marked:
                    ax.plot([0.34], [yy], marker=marker_of[name], color=col, markeredgecolor="#222222", markeredgewidth=0.8, markersize=6.5, zorder=8)
                tx = 0.43 if marked else 0.32
                desc = f"{name} — {marks[name]}" if marked else name
                wrapped = _wrap(desc, 30)
                head, rest = (wrapped.split("\n", 1) + [""])[:2]
                ax.text(tx, yy + (0.045 if rest else 0.0), head, ha="left", va="center", fontsize=7.4,
                        fontweight="bold" if not marked else "normal", color="#1f1f1f", zorder=8)
                if rest:
                    ax.text(tx, yy - 0.095, rest.replace("\n", " "), ha="left", va="center", fontsize=6.9, color="#444444", zorder=8)
            fig.subplots_adjust(0.01, 0.01, 0.99, 0.99)
            _save(fig, out)
            return

        first = list(marks)[0] if marks else None
        if len(dets) <= 4:
            corners = [(-1, 1), (1, 1), (1, -1), (-1, -1)]  # clockwise from the top left
            ax.set_xlim(-1.55, 1.55)
            ax.set_ylim(-1.25, 1.65)
            ax.set_aspect("equal")
            ax.add_patch(Circle((0, 0), 1.0, fill=False, linewidth=2.8, edgecolor="#52514e"))
            for ang in (90, 270):
                a = math.radians(ang)
                ax.annotate("", xy=(math.cos(a + 0.2), math.sin(a + 0.2)), xytext=(math.cos(a - 0.05), math.sin(a - 0.05)),
                            arrowprops={"arrowstyle": "-|>", "color": "#52514e", "lw": 1.6})
            for (sx, sy), name in zip(corners, dets):
                cx, cy = sx * 0.707, sy * 0.707
                marked = name in marks
                col = style.slot_color(1 if name == first else 2)
                box = FancyBboxPatch((cx - 0.42, cy - 0.16), 0.84, 0.32, boxstyle="round,pad=0.02,rounding_size=0.07",
                                     facecolor=_tint_hex(col, 0.25) if marked else "white", edgecolor=col if marked else "#333333",
                                     linewidth=1.5 if marked else 0.9, zorder=3)
                ax.add_patch(box)
                ax.text(cx, cy, name, ha="center", va="center", fontsize=8.8, fontweight="bold", color="#1a1a1a", zorder=5)
                if marked:
                    mx = cx - 0.54 if sx < 0 else cx + 0.54
                    ax.plot([mx], [cy], marker=marker_of[name], color=col, markeredgecolor="#222222", markeredgewidth=0.9, markersize=8.5, zorder=6)
                    ax.text(cx, cy + 0.27 * sy, _wrap(marks[name], 24), ha="center", va="bottom" if sy > 0 else "top", fontsize=7.4, linespacing=1.15)
        else:
            n = len(dets)
            ax.set_xlim(-1.95, 1.95)
            ax.set_ylim(-1.68, 1.68)
            ax.set_aspect("equal")
            ax.add_patch(Circle((0, 0), 0.92, fill=False, linewidth=2.4, edgecolor="#52514e"))
            for ang in (0, 180):
                a = math.radians(ang)
                ax.annotate("", xy=(0.92 * math.cos(a + 0.22), 0.92 * math.sin(a + 0.22)),
                            xytext=(0.92 * math.cos(a - 0.05), 0.92 * math.sin(a - 0.05)),
                            arrowprops={"arrowstyle": "-|>", "color": "#52514e", "lw": 1.4})
            for k, name in enumerate(dets):
                ang = math.radians(90.0 - 360.0 * k / n)
                ux, uy = math.cos(ang), math.sin(ang)
                cx, cy = 0.92 * ux, 0.92 * uy
                marked = name in marks
                col = color_of.get(name, "#333333")
                box = FancyBboxPatch((cx - 0.30, cy - 0.125), 0.60, 0.25, boxstyle="round,pad=0.015,rounding_size=0.06",
                                     facecolor=_tint_hex(col, 0.24) if marked else "white", edgecolor=col if marked else "#333333",
                                     linewidth=1.4 if marked else 0.9, zorder=3)
                ax.add_patch(box)
                ax.text(cx, cy, name, ha="center", va="center", fontsize=7.8, fontweight="bold", zorder=5)
                if marked:
                    tx, ty = 1.36 * ux, 1.34 * uy
                    ha = "center" if abs(ux) < 0.28 else ("left" if ux > 0 else "right")
                    va = "bottom" if uy > 0.45 else ("top" if uy < -0.45 else "center")
                    if ha != "center":
                        tx = (cx + 0.36) if ux > 0 else (cx - 0.36)
                        ty = cy + 0.16 * uy
                    ax.text(tx, ty, _wrap(marks[name], 20), ha=ha, va=va, fontsize=6.8, linespacing=1.12, color="#2b2b2b", zorder=6)
        fig.subplots_adjust(0.01, 0.01, 0.99, 0.99)
        _save(fig, out)


def render_crop(project, spec: dict, f: dict, scratch: Path):
    """The crop at CROP_DPI as an RGB array, and the plot frame found in it: (image, (left, right, top, bottom) in its pixels)."""
    import numpy as np
    from PIL import Image

    pdf = resolve(project, spec["sources"][f["from"]]["pdf"])
    io.guard_input_path(pdf)
    l, t, r, b = f["box_pt"]
    k = CROP_DPI / 72.0
    x, y, W, H = int(round(l * k)), int(round(t * k)), int(round((r - l) * k)), int(round((b - t) * k))
    stem = scratch / f"{f['id']}"
    try:
        subprocess.run(["pdftoppm", "-r", str(CROP_DPI), "-f", str(f["page"]), "-l", str(f["page"]), "-x", str(x), "-y", str(y), "-W", str(W), "-H", str(H),
                        "-png", "-singlefile", str(pdf), str(stem)], check=True, cwd=scratch, capture_output=True, timeout=120)
    except subprocess.CalledProcessError as exc:
        raise Refused(f"figure {f['id']}: pdftoppm failed: {exc.stderr.decode('utf-8', 'replace').strip()[:200]}") from None
    arr = np.array(Image.open(f"{stem}.png").convert("RGB"))
    frame = None
    if f.get("axes"):
        frame = find_frame(arr.mean(axis=2) < 80)
    return arr, frame


def _clusters(idx):
    out, cur = [], []
    for i in idx:
        if cur and i - cur[-1] > 2:
            out.append(cur)
            cur = []
        cur.append(i)
    if cur:
        out.append(cur)
    return [sum(c) / len(c) for c in out]


def find_frame(dark) -> tuple:
    """The black frame of the plot: the first two long dark columns (left, right) and the first two long dark rows (top, bottom)."""
    cols, rows = dark.sum(axis=0), dark.sum(axis=1)
    if cols.max() == 0 or rows.max() == 0:
        raise Refused("the plot frame was not found in the crop")
    cx = _clusters([i for i, v in enumerate(cols) if v > 0.5 * cols.max()])
    cy = _clusters([i for i, v in enumerate(rows) if v > 0.5 * rows.max()])
    if len(cx) < 2 or len(cy) < 2:
        raise Refused("the plot frame was not found in the crop")
    return cx[0], cx[1], cy[0], cy[1]


def label_position(frame: tuple, at: dict, axes: dict) -> tuple:
    """Pixel position of a place given in the plot's own coordinates (``at: {x, y}``, with ``axes: {x: [lo, hi], y: [lo, hi]}``)."""
    (xlo, xhi), (ylo, yhi) = axes["x"], axes["y"]
    left, right, top, bottom = frame
    return left + (float(at["x"]) - xlo) / (xhi - xlo) * (right - left), bottom - (float(at["y"]) - ylo) / (yhi - ylo) * (bottom - top)


def draw_crop(project, spec: dict, f: dict, w: float, out: Path, scratch: Path) -> None:
    mpl, plt = _mpl()
    from matplotlib.patches import Circle

    arr, frame = render_crop(project, spec, f, scratch)
    H, W = arr.shape[:2]
    with mpl.rc_context(style.rc()):
        fig = plt.figure(figsize=_mm(w, w * H / W))
        ax = fig.add_axes([0, 0, 1, 1])
        ax.imshow(arr, interpolation="lanczos")
        ax.axis("off")
        ax.grid(False)
        radius = 0.05 * W
        for lab in f.get("labels") or []:
            if "at" in lab:
                x, y = label_position(frame, lab["at"], f["axes"])
            else:
                x, y = lab["at_frac"]["x"] * W, (1 - lab["at_frac"]["y"]) * H
            ax.add_patch(Circle((x, y), radius, fill=False, edgecolor="black", linewidth=2.2, zorder=5))
            ax.add_patch(Circle((x, y), radius, fill=False, edgecolor="white", linewidth=0.9, linestyle=(0, (3, 2)), zorder=6))
            ax.text(x + radius * 1.15, y - radius * 1.1, lab["text"], fontsize=13, fontweight="bold", ha="left", va="bottom", zorder=7,
                    bbox={"boxstyle": "round,pad=0.18", "facecolor": "white", "edgecolor": "black", "linewidth": 1.0})
        _save(fig, out)


def draw_ruler(f: dict, w: float, h: float, out: Path) -> None:
    mpl, plt = _mpl()
    lo, hi = f["range"]
    spans, lines = f.get("spans", []), f.get("lines", [])
    hatches = ("", "///", "xx", "\\\\\\")
    step = 2.0
    with mpl.rc_context(style.rc()):
        fig, ax = plt.subplots(figsize=_mm(w, h))
        ax.set_xlim(lo, hi)
        ax.set_ylim(-0.45 if len(spans) == 1 else -0.5, (step - 0.15) if len(spans) == 1 else (len(spans) * step + 0.1))
        ax.set_yticks([])
        ax.spines["left"].set_visible(False)
        ax.grid(axis="y", visible=False)
        ax.set_xlabel(f.get("axis", ""))
        top = ax.get_ylim()[1]
        styles = [(0, (1, 1.5)), (0, (5, 3)), "-."]
        for i, ln in enumerate(lines):
            ax.axvline(ln["at"], color=style.REFERENCE_LINE, linestyle=styles[i % 3], linewidth=1.4, zorder=1)
        texts = []
        for k, s in enumerate(spans):
            y = (len(spans) - 1 - k) * step + 0.2
            slot = (1, 2, 4, 6)[k % 4]
            ax.barh(y, s["to"] - s["from"], left=s["from"], height=0.55, color=style.slot_color(slot), edgecolor="#222222", linewidth=0.7,
                    hatch=hatches[k % 4], zorder=3)
            stext = str(s["text"])
            raw_label = stext if (str(s["from"]) in stext and str(s["to"]) in stext) else f"{stext} ({s['from']} to {s['to']})"
            label = _wrap(raw_label, 30)
            texts.append((ax.text(s["from"], y + 0.36, label, ha="left", va="bottom", fontsize=7.5, zorder=6, linespacing=1.1,
                                  bbox={"boxstyle": "square,pad=0.1", "facecolor": "white", "edgecolor": "none", "alpha": 0.9}), s))
        placed_tiers: List[tuple] = []
        span_h = top - ax.get_ylim()[0]
        step_tier = 0.42 * span_h
        for ln in lines:  # a line's label, above the plot (staggered only when close to an earlier line)
            at = float(ln["at"])
            tier = 1 if any(t == 0 and abs(at - x0) < 0.42 * (hi - lo) for x0, t in placed_tiers) else 0
            placed_tiers.append((at, tier))
            ltext = str(ln["text"])
            shown = ltext if str(ln["at"]) in ltext else f"{ln['at']}: {ltext}"
            frac = (at - lo) / (hi - lo) if hi > lo else 0.5
            ha = "left" if frac < 0.20 else ("right" if frac > 0.80 else "center")
            tx = max(lo, at - 0.03 * (hi - lo)) if ha == "left" else (min(hi, at + 0.03 * (hi - lo)) if ha == "right" else at)
            ly = top + 0.06 * span_h + tier * step_tier
            ax.text(tx, ly, _wrap(shown, 34), ha=ha, va="bottom", fontsize=7.3, clip_on=False,
                    linespacing=1.1, bbox={"boxstyle": "square,pad=0.08", "facecolor": "white", "edgecolor": "none"})
            if tier:
                ax.plot([at, at], [top, ly], color=style.REFERENCE_LINE, linewidth=0.8, linestyle=styles[(len(placed_tiers) - 1) % 3], clip_on=False, zorder=0)
        max_tier = max((t for _, t in placed_tiers), default=0)
        fig.tight_layout(pad=0.35, rect=(0, 0, 1, 0.88 if max_tier == 0 else 0.78))
        fig.canvas.draw()
        inv = ax.transData.inverted()
        rend = fig.canvas.get_renderer()
        for t, s in texts:  # a label that would run past the right edge is right-aligned on the span's end
            bb = t.get_window_extent(rend)
            if inv.transform((bb.x1, bb.y1))[0] > hi:
                t.set_ha("right")
                t.set_x(s["to"])
        _save(fig, out)


def draw_tree(f: dict, w: float, h: float, out: Path) -> None:
    mpl, plt = _mpl()
    br = f["branches"]
    narrow = w <= HALF_MM + 5.0
    root_fs = 8.2 if narrow else 9.2
    br_fs = 7.2 if narrow else 8.2
    pad = 0.38 if narrow else 0.46
    n = max(len(br), 1)
    w_pt = w / 25.4 * 72.0
    col_pt = w_pt / n
    root_chars = max(24, int((w_pt - 24.0) / (root_fs * 0.54)))
    br_chars = max(14, int((col_pt - 18.0) / (br_fs * 0.55)))
    xs = [100.0 * (i + 0.5) / n for i in range(n)]

    def br_body(b: dict, width_c: int) -> str:
        return _wrap("if " + str(b["if"]), width_c) + "\n\n" + _wrap("then " + str(b["then"]), width_c)

    with mpl.rc_context(style.rc()):
        fig, ax = plt.subplots(figsize=_mm(w, h))
        fig.subplots_adjust(0.015, 0.02, 0.985, 0.98)
        ax.set_xlim(0, 100)
        ax.set_ylim(0, 100)
        ax.axis("off")
        root_t = ax.text(50, 94, _wrap(f["root"], root_chars), ha="center", va="top", fontsize=root_fs, fontweight="bold", linespacing=1.15,
                         bbox={"boxstyle": f"round,pad={pad}", "facecolor": "#f7f9fc", "edgecolor": "#222222", "linewidth": 1.3})
        br_ts = [ax.text(x, 54, br_body(b, br_chars), ha="center", va="top", fontsize=br_fs, linespacing=1.15,
                         bbox={"boxstyle": f"round,pad={pad}", "facecolor": "white", "edgecolor": "#333333", "linewidth": 1.0})
                 for x, b in zip(xs, br)]
        fig.canvas.draw()
        rend = fig.canvas.get_renderer()
        inv = ax.transData.inverted()
        # Tighten wrapping if any branch box exceeds 91% of its horizontal column share
        col_data = 100.0 / n
        for _ in range(3):
            widths = []
            for t in br_ts:
                bb = t.get_bbox_patch().get_window_extent(rend)
                (x0, _), (x1, _) = inv.transform((bb.x0, bb.y0)), inv.transform((bb.x1, bb.y1))
                widths.append(x1 - x0)
            if max(widths, default=0.0) <= col_data * 0.91 or br_chars <= 13:
                break
            br_chars = max(13, br_chars - 3)
            for t, b in zip(br_ts, br):
                t.set_text(br_body(b, br_chars))
            fig.canvas.draw()

        rbb = root_t.get_bbox_patch().get_window_extent(rend)
        (_, r_bot), (_, r_top) = inv.transform((rbb.x0, rbb.y0)), inv.transform((rbb.x1, rbb.y1))
        gap_y = max(18.0, (r_top - r_bot) * 0.90)
        br_top_target = r_bot - gap_y
        for t in br_ts:
            t.set_y(br_top_target)
        fig.canvas.draw()

        all_boxes = [root_t] + br_ts
        xs0, ys0, xs1, ys1 = [], [], [], []
        for k_idx, t in enumerate(all_boxes):
            bb = t.get_bbox_patch().get_window_extent(rend)
            (x0, y0), (x1, y1) = inv.transform((bb.x0, bb.y0)), inv.transform((bb.x1, bb.y1))
            xs0.append(x0)
            ys0.append(y0)
            xs1.append(x1)
            ys1.append(y1)
            if k_idx > 0:
                bx = xs[k_idx - 1]
                ax.annotate("", xy=(bx, y1 + 1.2), xytext=(50, r_bot - 1.0),
                            arrowprops={"arrowstyle": "-|>", "color": "#333333", "lw": 1.25})
        span_y = max(ys1) - min(ys0)
        pad_y = max(3.5, 0.06 * span_y)
        ax.set_xlim(min(0.0, min(xs0) - 2.0), max(100.0, max(xs1) + 2.0))
        ax.set_ylim(min(ys0) - pad_y, max(ys1) + pad_y)
        _save(fig, out)


def draw_road(f: dict, steps: List[dict], w: float, h: float, out: Path) -> None:
    """The road: one row per step with a marker (a filled circle, a star, an open circle, a hatched square) and the state in words."""
    mpl, plt = _mpl()
    from matplotlib.patches import Rectangle

    colors = {"done": style.slot_color(1), "now": style.slot_color(2)}
    with mpl.rc_context(style.rc()):
        fig, ax = plt.subplots(figsize=_mm(w, h))
        ax.set_xlim(0, 100)
        ax.axis("off")
        rows, y = [], 0.0
        note_at = f.get("note_at") or next((s["n"] for s in steps if s["state"] == "now"), None)
        for s in steps:
            extra = 1.1 if s["n"] == note_at and f.get("note_now") else 0.0
            rows.append((s, y, extra))
            y += 1.0 + extra
        ax.set_ylim(y + 3.2, -1.6)
        ax.text(0, -1.15, f"as of {f['as_of']}", fontsize=8.5, fontweight="bold", va="center")
        ax.plot([2, 2], [0, rows[-1][1]], color="#9c9ca1", linewidth=1.6, zorder=1)
        for s, yy, extra in rows:
            st, sealed = s["state"], s["sealed"]
            if sealed:
                ax.add_patch(Rectangle((1.1, yy - 0.28), 1.8, 0.56, facecolor="white", edgecolor="#222222", hatch="xxxx", linewidth=1.0, zorder=3))
            elif st == "done":
                ax.plot([2], [yy], marker="o", color=colors["done"], markeredgecolor="#222222", markersize=9, zorder=3)
            elif st == "now":
                ax.plot([2], [yy], marker="*", color=colors["now"], markeredgecolor="#222222", markersize=15, zorder=3)
            else:
                ax.plot([2], [yy], marker="o", color="white", markeredgecolor="#222222", markeredgewidth=1.3, markersize=9, zorder=3)
            ax.text(6, yy, str(s["n"]), fontsize=9.5, fontweight="bold", va="center", ha="left")
            ax.text(11, yy, _wrap(s["name"], 62), fontsize=8.5, va="center", ha="left", linespacing=1.05)
            label = ("sealed" + ("" if st == "not started" else f", {st}")) if sealed else st
            ax.text(99.5, yy, label, fontsize=7.5, va="center", ha="right", color="#333333")
            for k, d in enumerate(s["decisions"]):
                ax.text(74 + k * 5.6, yy, d, fontsize=7.5, fontweight="bold", va="center", ha="center",
                        bbox={"boxstyle": "round,pad=0.22", "facecolor": "white", "edgecolor": "#222222", "linewidth": 1.0})
            if extra:
                ax.text(11, yy + 0.62, _wrap(f["note_now"], 92), fontsize=7.5, style="italic", va="center", ha="left", color="#222222")
        yy = rows[-1][1] + rows[-1][2] + 1.45
        ax.set_ylim(yy + 1.95, -1.6)
        ax.plot([0.5, 99.5], [yy - 0.55, yy - 0.55], color="#cccccc", linewidth=0.7)
        if f.get("note_always"):
            ax.text(0, yy + 0.35, _wrap(f["note_always"], 64), fontsize=7.5, va="center", ha="left", linespacing=1.12)
        for k, (name, mk) in enumerate((("done", "o"), ("now", "*"), ("not started", "o"), ("sealed", "s"))):
            x = 54 + k * 12
            if name == "sealed":
                ax.add_patch(Rectangle((x - 0.9, yy + 0.35 - 0.28), 1.8, 0.56, facecolor="white", edgecolor="#222222", hatch="xxxx", linewidth=1.0))
            else:
                ax.plot([x], [yy + 0.35], marker=mk, color=colors.get(name, "white"), markeredgecolor="#222222", markersize=7 if mk == "o" else 11)
            ax.text(x + 1.8, yy + 0.35, name, fontsize=7.5, va="center", ha="left")
        fig.subplots_adjust(0.01, 0.01, 0.99, 0.99)
        _save(fig, out)


def _ring_height(part: dict, w: float) -> float:
    """A ring beside a crop is about as tall as the crop is at the same width, so that their captions line up."""
    for f in part["figures"]:
        if f["kind"] == "crop" and isinstance(f.get("box_pt"), list) and len(f["box_pt"]) == 4:
            l, t, r, b = f["box_pt"]
            return w * (b - t) / (r - l)
    return w * 0.8


def draw_all(project, spec: dict, fig_dir: Path, scratch: Path) -> None:
    fig_dir.mkdir(parents=True, exist_ok=True)
    for part in spec["pages"]:
        for f, w in layout(part):
            out = fig_dir / f"{f['id']}.pdf"
            kind = f["kind"]
            if kind == "ring":
                dets = f.get("detectors") or []
                if len(dets) > 8:
                    out.append(f"figure {fid}: {len(dets)} detectors (at most 8)")
                if f.get("layout") not in (None, "ring", "barrel"):
                    out.append(f"figure {fid}: layout {f.get('layout')!r} is neither ring nor barrel")
                for m in (f.get("marks") or {}):
                    if m not in dets:
                        out.append(f"figure {fid}: marks names {m!r}, which is not in detectors")
            if kind == "bars":
                draw_bars(f, w, 62.0 if w > HALF_MM else 80.0, out)
            elif kind == "ring":
                draw_ring(f, w, _ring_height(part, w), out)
            elif kind == "crop":
                draw_crop(project, spec, f, w, out, scratch)
            elif kind == "ruler":
                draw_ruler(f, w, 80.0 if w <= HALF_MM else 56.0, out)
            elif kind == "tree":
                draw_tree(f, w, FIG_H["tree"], out)
            elif kind == "road":
                draw_road(f, road_steps(project, f), w, FIG_H["road"], out)


# --------------------------------------------------------------------------------------------------------------
# the document

def t(s) -> str:
    return vpdf.tex_inline(str(s).strip(), False, vpdf.MIN_PIECE)


def figure_tex(f: dict, w: float, fig_dir_name: str, spec: dict) -> list:
    cite = f"Source: {str(f['source']).strip()}"
    if f["kind"] == "crop":
        cite += f"; paper: {spec['sources'][f['from']]['cite']}"
    return [f"\\includegraphics[width={w}mm]{{{fig_dir_name}/{f['id']}.pdf}}\\par\\vspace{{0.8mm}}",
            "{\\small " + t(f["caption"]) + "\\par}", "{\\footnotesize\\itshape " + t(cite) + "\\par}"]


def render(project, spec: dict, fig_dir_name: str) -> str:
    pre = vpdf.PREAMBLE.replace("HEADLEFT", f"viz: {project.name}, primer").replace("HEADRIGHT", str(spec["date"]))
    pre = pre.replace("\\begin{document}", "\\setlength{\\parskip}{0.3em}\n\\begin{document}")
    out = [pre, "{\\raggedright\\bfseries\\Large " + t(spec["title"]) + "\\par}", "\\vspace{0.2em}", "{\\small " + t(spec["subtitle"]) + "\\par}"]
    for i, part in enumerate(spec["pages"]):
        if i:
            out.append("\\clearpage")
        out += ["\\vspace{0.4em}", "{\\raggedright\\bfseries\\large " + t(part["heading"]) + "\\par}", "\\vspace{0.1em}", t(part["lead"]) + "\\par\\vspace{0.3em}"]
        items = layout(part)
        if len(items) == 3:
            out.append("\\noindent")
            for k, (f, w) in enumerate(items[:2]):
                out.append(f"\\begin{{minipage}}[t]{{{w}mm}}")
                out += figure_tex(f, w, fig_dir_name, spec)
                out.append("\\end{minipage}" + ("\\hfill" if k == 0 else "\\par"))
            items = items[2:]
        for f, w in items:
            out += ["\\vspace{0.3em}"] + figure_tex(f, w, fig_dir_name, spec)
    out += ["\\vspace{0.6em}", "{\\bfseries " + t(spec["closing"]) + "\\par}", "\\end{document}"]
    return "\n".join(out) + "\n"


def overfull(log: str) -> List[str]:
    return re.findall(r"^Overfull \\hbox \(([\d.]+)pt too wide\)[^\n]*", log, flags=re.M)


def build(project, out_dir: Optional[Path] = None) -> dict:
    """Check, then write ``primer.tex``, ``primer.pdf`` and ``primer/<figure>.pdf`` into ``out_dir`` (default ``viz/out/``). Raises ``Refused`` with every
    problem when a check fails. Returns ``{"pdf", "tex", "pages", "figures"}``."""
    spec = load_spec(project)
    probs = problems(project, spec)
    if probs:
        raise Refused("the primer has problems:\n  " + "\n  ".join(probs))
    out_dir = Path(out_dir) if out_dir else project.out_dir
    date = str(spec["date"])
    with tempfile.TemporaryDirectory(prefix="viz-primer-") as tmp:
        work = Path(tmp)
        scratch = work / "scratch"
        scratch.mkdir()
        draw_all(project, spec, work / "primer", scratch)
        (work / "primer.tex").write_text(render(project, spec, "primer"), encoding="utf-8")
        built = run_xelatex(work / "primer.tex", work, date)
        over = overfull((work / "primer.log").read_text(encoding="utf-8", errors="replace"))
        pages = vpdf.page_count(built)
        if pages is None or pages > MAX_PAGES:
            raise Refused(f"the primer is {pages} pages long (at most {MAX_PAGES})")
        if over:
            raise Refused(f"the primer has overfull boxes {over}: a line runs into the margin")
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "primer").mkdir(exist_ok=True)
        for p in sorted((work / "primer").glob("*.pdf")):
            shutil.copyfile(p, out_dir / "primer" / p.name)
        shutil.copyfile(work / "primer.tex", out_dir / "primer.tex")
        shutil.copyfile(built, out_dir / "primer.pdf")
    return {"pdf": out_dir / "primer.pdf", "tex": out_dir / "primer.tex", "pages": pages, "figures": sum(len(p["figures"]) for p in spec["pages"])}
