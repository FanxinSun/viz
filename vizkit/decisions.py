"""``viz decisions``: what the user decides, in plain words, with every id defined (step 6-0-2 built it for one project; step 6-0-4 made it a shared command).

The project's viz session writes ``viz/decisions.yaml``. The tool checks it against the project's watch list (``viz/watch.yaml``), builds
``viz/out/decisions.pdf`` and records the user's answers in ``viz/ledger/decisions.jsonl``. It holds no rule of any project: what each part of a parameter
may be, and the checks, are below.

Commands:

* ``viz decisions check``: the checks. ``viz decisions build``: the checks, then ``viz/out/decisions.pdf`` (and ``decisions.tex``).
* ``viz decisions answer "D1: yes" "D4: no" ...``: appends each answer, verbatim and dated, to ``viz/ledger/decisions.jsonl``. An id that is not a decision of
  the file is refused and nothing is written. Applying an answer to the watch list stays the project session's own edit.
* ``viz decisions status``: the decisions and which are answered (the newest answer of each).

The file::

    date: "2026-11-24"
    title: ...
    about: what the project is, in plain words
    topics: {t1: "A topic's name"}                       # how the appendix groups the parameters
    glossary: [["a word", "what it means"], ...]
    decisions:                                           # the proposals of the tool's user side: a few, each defined
      - {id: D1, title: ..., what: ..., propose: [..], why: ..., if_no: ..., expectation: ..., rule: ..., action: ...}
      - {id: D4, title: ..., what: ..., propose: [..], why: ..., if_no: ..., general: true}   # about something else than a parameter's parts (the questions)
    parameters:                                          # every parameter of the watch list, once, and no other
      some_id:
        topic: t1
        what: a one-line plain definition
        expectation: watch                               # who sets each of the three parts (below)
        rule: watch
        action: watch
        proposal: {expectation: ..., rule: ..., action: ...}   # optional: this parameter's own wording of a part a decision sets
        sealed: true                                     # only a parameter that reads a sealed product
    keeper_confirms: [..]                                # what the project's own documents set (the parts they set)
    keeper_open: [..]

Each of a parameter's three parts, ``expectation`` (what its value should be and how far it may stray), ``rule`` (when a change between two runs is real) and
``action`` (what happens when a value is outside its expectation), is set by one of:

* ``watch``: nothing is set, the value is only shown and its trend followed (a parameter whose expectation kind in the watch list is ``watch``: all three parts);
* ``{by: article, article: ..., where: ...}``: an article sets it, in the figure, table or section named (checked against the article at the first build);
* ``{by: project, file: path, quote: ...}``: the project's own document sets it, and the quote is found in that file (the tool checks it);
* a decision id (``D1``): a proposal the user decides; the decision has wording for that part, in its own ``expectation``/``rule``/``action`` field or in the
  parameter's ``proposal``.

Checks: every parameter of the watch list is in the file once and no other; a ``watch`` part is exactly that of a ``watch`` expectation; a ``project`` part's
quote is in its file; an ``article`` part names the article and the place; every decision id used exists and has wording for the part it sets, and every decision
sets at least one part; a parameter that reads a sealed product is marked ``sealed`` (and only one). The words of a sealed parameter may hold numbers that are not its value (a range, a trigger level, a scale):
the tool never opens a sealed product, and a value of one is never written (a project's session has not seen one).
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
from pathlib import Path
from typing import Dict, List, Optional

from . import io
from . import pdf as vpdf
from .errors import Refused, ValidationError

PARTS = ("expectation", "rule", "action")
PART_WORDS = {"expectation": "its expectation", "rule": "its change rule", "action": "its action"}
DECISION_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]*$")
REQUIRED = ("date", "title", "about", "topics", "glossary", "decisions", "parameters", "keeper_confirms", "keeper_open")


def spec_path(project) -> Path:
    return project.viz_dir / "decisions.yaml"


def pdf_path(project) -> Path:
    return project.out_dir / "decisions.pdf"


def answers_path(project) -> Path:
    return project.ledger_dir / "decisions.jsonl"


def load_spec(project) -> dict:
    path = spec_path(project)
    if not path.is_file():
        raise Refused(f"{project.rel(path)} does not exist: the project's session writes it (docs/ADOPTING.md, decisions in plain words)")
    spec = io.read_yaml(path)
    if not isinstance(spec, dict):
        raise ValidationError(f"{path}: the decisions file must be a mapping")
    return spec


def norm(text) -> str:
    return " ".join(str(text).split())


def part_of(spec: dict, param: dict, part: str) -> dict:
    """A parameter's part as ``{by: watch|article|project|decision, ...}``; ``{by: invalid, why}`` when it is none of these."""
    value = param.get(part)
    if value == "watch":
        return {"by": "watch"}
    if isinstance(value, str) and any(d.get("id") == value for d in spec.get("decisions", [])):
        return {"by": "decision", "id": value}
    if isinstance(value, dict) and value.get("by") in ("article", "project"):
        return {**value}
    return {"by": "invalid", "why": f"{value!r} is neither watch, a decision id, nor a mapping with by: article or by: project"}


def wording(spec: dict, param: dict, part: str, did: str) -> str:
    own = (param.get("proposal") or {}).get(part)
    if own:
        return str(own)
    d = next((d for d in spec.get("decisions", []) if d.get("id") == did), {})
    return str(d.get(part) or "")


def sealed_parameters(project, products, watch) -> List[str]:
    from .products import ProductSet
    from .watch import products_used_by_how

    ps = ProductSet.for_project(project, products)
    sealed = set(ps.sealed())
    out = []
    for p in watch:
        explicit, implicit = products_used_by_how(p.how, products)
        if sealed & (explicit | implicit):
            out.append(p.id)
    return out


def problems(project, spec: dict, products, watch, article_key: str = "article") -> List[str]:
    """The checks of the file. ``article_key`` is the key that names the article of a ``by: article`` part: ``article`` here, ``ref`` in the brief (step 6-0-5)."""
    out: List[str] = []
    for key in REQUIRED:
        if key not in spec or spec[key] is None:
            out.append(f"the file has no {key}")
    if out:
        return out
    for key in ("title", "about", "date"):
        if not str(spec[key]).strip():
            out.append(f"{key} is empty")
    decisions = spec["decisions"]
    ids: List[str] = []
    for d in decisions:
        did = d.get("id")
        if not isinstance(did, str) or not DECISION_ID.match(did):
            out.append(f"a decision has the id {did!r}: letters, digits, '_', '.', '-', starting with a letter")
            continue
        if did in ids:
            out.append(f"decision {did} appears twice")
        ids.append(did)
        for key in ("title", "what", "why", "if_no"):
            if not str(d.get(key, "")).strip():
                out.append(f"decision {did}: no {key}")
        if not (isinstance(d.get("propose"), list) and d["propose"]):
            out.append(f"decision {did}: propose must be a list of what is proposed")
    params: Dict[str, dict] = spec["parameters"]
    watch_ids = [p.id for p in watch]
    for pid in watch_ids:
        if pid not in params:
            out.append(f"parameter {pid} of the watch list is not in the file")
    for pid in params:
        if pid not in watch_ids:
            out.append(f"parameter {pid} is in the file but not in the watch list")
    sealed = set(sealed_parameters(project, products, watch))
    kind = {p.id: p.expectation.get("kind") for p in watch}
    used: Dict[str, int] = {i: 0 for i in ids}
    for pid, param in params.items():
        if pid not in watch_ids or not isinstance(param, dict):
            continue
        if param.get("topic") not in spec["topics"]:
            out.append(f"parameter {pid}: topic {param.get('topic')!r} is not one of the topics")
        if not str(param.get("what", "")).strip():
            out.append(f"parameter {pid}: no one-line plain definition (what)")
        parts = {part: part_of(spec, param, part) for part in PARTS}
        is_watch = kind[pid] == "watch"
        for part, v in parts.items():
            where = f"parameter {pid}, {part}"
            if v["by"] == "invalid":
                out.append(f"{where}: {v['why']}")
            elif v["by"] == "watch" and not is_watch:
                out.append(f"{where}: is watch, but the watch list gives {pid} an expectation of kind {kind[pid]}")
            elif v["by"] != "watch" and is_watch:
                out.append(f"{where}: the watch list gives {pid} no expectation (kind watch), so every part is watch")
            elif v["by"] == "article":
                if not str(v.get(article_key, "")).strip() or not str(v.get("where", "")).strip():
                    out.append(f"{where}: an article part names the article and the figure, table or section ({article_key}, where)")
            elif v["by"] == "project":
                f, q = v.get("file"), v.get("quote")
                if not f or not str(q or "").strip():
                    out.append(f"{where}: a project part gives a file and a quote")
                else:
                    path = (project.root / str(f)).resolve()
                    try:
                        io.guard_input_path(path)
                        text = path.read_text(encoding="utf-8") if path.is_file() else None
                    except Exception as exc:  # noqa: BLE001
                        out.append(f"{where}: {exc}")
                        continue
                    if text is None:
                        out.append(f"{where}: the file {f} does not exist")
                    elif norm(q) not in norm(text):
                        out.append(f"{where}: the quote is not in {f}")
            elif v["by"] == "decision":
                used[v["id"]] += 1
                if not wording(spec, param, part, v["id"]).strip():
                    out.append(f"{where}: decision {v['id']} has no wording for {part} (its own {part} field, or this parameter's proposal.{part})")
        if (pid in sealed) != bool(param.get("sealed")):
            out.append(f"parameter {pid}: " + ("reads a sealed product and must be marked sealed: true" if pid in sealed else "is marked sealed but reads no sealed product"))
    general = {d["id"] for d in decisions if d.get("general") is True and isinstance(d.get("id"), str)}
    for did, n in used.items():
        if did in general and n:
            out.append(f"decision {did} is general (it sets no part of a parameter), but {n} parts name it")
        elif n == 0 and did not in general:
            out.append(f"decision {did} sets no part of any parameter (a decision that is about something else, such as the project's questions, says general: true)")
    for key in ("keeper_confirms", "keeper_open"):
        if not isinstance(spec[key], list):
            out.append(f"{key} must be a list")
    for g in spec["glossary"]:
        if not (isinstance(g, list) and len(g) == 2):
            out.append(f"glossary entry {g!r} is not [word, meaning]")
    return out


# --------------------------------------------------------------------------------------------------------------
# answers

def load_answers(project) -> List[dict]:
    path = answers_path(project)
    if not path.is_file():
        return []
    return [json.loads(l) for l in path.read_text(encoding="utf-8").split("\n") if l.strip()]


def source_path(project) -> Path:
    """The file that holds the decisions: ``viz/brief.yaml`` when the project has one (step 6-0-5), else ``viz/decisions.yaml``."""
    brief = project.viz_dir / "brief.yaml"
    return brief if brief.is_file() else spec_path(project)


def decisions_of(project) -> List[dict]:
    """The decisions of the project, from ``viz/brief.yaml`` when it exists, else from ``viz/decisions.yaml``."""
    path = source_path(project)
    if path == spec_path(project):
        return load_spec(project).get("decisions", [])
    spec = io.read_yaml(path)
    if not isinstance(spec, dict):
        raise ValidationError(f"{path}: the brief must be a mapping")
    return spec.get("decisions") or []


def answer(project, texts: List[str], by: str = "the user") -> List[dict]:
    """Append each answer (``"D1: yes"``) verbatim and dated to ``viz/ledger/decisions.jsonl``. Nothing is written when any id is not a decision of the file."""
    ids = [d["id"] for d in decisions_of(project)]
    recs = []
    for text in texts:
        m = re.match(r"^\s*([^:\s][^:]*?)\s*:\s*(.*\S)\s*$", text, flags=re.S)
        if not m:
            raise Refused(f"answer {text!r}: write it as \"D1: yes\" (the decision's id, a colon, the answer)")
        did = m.group(1)
        if did not in ids:
            raise Refused(f"answer {text!r}: {did!r} is not a decision of {project.rel(source_path(project))} (decisions: {', '.join(ids)})")
        recs.append({"at": io.now_iso(), "date": io.today(), "decision": did, "answer": m.group(2), "text": text, "by": by})
    path = answers_path(project)
    old = path.read_text(encoding="utf-8") if path.is_file() else ""
    io.atomic_write_text(path, old + "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in recs))
    return recs


def status_rows(project) -> List[dict]:
    newest: Dict[str, dict] = {}
    for r in load_answers(project):
        newest[r["decision"]] = r
    return [{"id": d["id"], "title": d["title"], "answered": d["id"] in newest, "answer": newest.get(d["id"], {}).get("answer"), "date": newest.get(d["id"], {}).get("date")}
            for d in decisions_of(project)]


# --------------------------------------------------------------------------------------------------------------
# the PDF

def t(s) -> str:
    return vpdf.tex_inline(str(s).strip(), False, vpdf.MIN_PIECE)


def tb(s) -> str:
    return vpdf.tex_inline(str(s).strip(), True, vpdf.MIN_PIECE)


def code(i: str) -> str:
    return vpdf.tex_inline(f"`{i}`", True, vpdf.MIN_PIECE)


def owner(v: dict) -> str:
    return {"watch": "watch", "article": "article", "project": "project"}.get(v["by"], v.get("id", "?"))


def counts(spec: dict) -> Dict[str, Dict[str, int]]:
    c = {part: {"watch": 0, "article": 0, "project": 0, "you": 0} for part in PARTS}
    for param in spec["parameters"].values():
        for part in PARTS:
            v = part_of(spec, param, part)
            c[part]["you" if v["by"] == "decision" else v["by"]] += 1
    return c


def render(project, spec: dict) -> str:
    date = str(spec["date"])
    name = project.name
    pre = (vpdf.PREAMBLE.replace("HEADLEFT", f"viz: {name}, what you decide").replace("HEADRIGHT", date)
           .replace("\\begin{document}", "\\setlength{\\tabcolsep}{3pt}\n\\begin{document}"))
    params, decisions, topics = spec["parameters"], spec["decisions"], spec["topics"]
    c = counts(spec)
    parts_of = {pid: {part: part_of(spec, p, part) for part in PARTS} for pid, p in params.items()}
    touched = {d["id"]: [pid for pid, ps in parts_of.items() if any(v["by"] == "decision" and v["id"] == d["id"] for v in ps.values())] for d in decisions}
    out = [pre, f"{{\\raggedright\\bfseries\\LARGE {t(spec['title'])}\\par}}", "\\vspace{0.3em}",
           t(f"viz, decisions. Prepared {date} for the user. You answer in the project's viz session; nothing is applied before you answer."),
           vpdf.heading_tex(2, f"What {name} is"), t(spec["about"]),
           vpdf.heading_tex(2, "What viz needs for each quantity the project produces"), "\\begin{itemize}",
           "\\item " + t("**its expectation:** what the value should be, and how far it may stray;"),
           "\\item " + t("**its change rule:** when a change between two runs of the work is real and is flagged, rather than noise;"),
           "\\item " + t("**its action:** what happens when a value is outside its expectation: only shown, recorded, someone told, the work stopped, or you told."),
           "\\end{itemize}",
           vpdf.heading_tex(2, "Who decides what"),
           "\\begin{tabular}{@{}l r r r r@{}}",
           "\\textbf{part} & \\textbf{an article} & \\textbf{the project's documents} & \\textbf{a proposal: you} & \\textbf{watch} \\\\ \\hline"]
    for part, label in (("expectation", "expectations"), ("rule", "change rules"), ("action", "actions")):
        out.append(f"{label} & {c[part]['article']} & {c[part]['project']} & {c[part]['you']} & {c[part]['watch']} \\\\")
    out += ["\\end{tabular}\\par",
            t(f"Of {len(params)} quantities. The parts taken from the project's documents are facts of the project: the tool finds each quote in its file (listed before the "
              f"appendix). Every number taken from an article is checked against the article at the first build, whoever's rule uses it. **You decide only the proposals, in "
              f"{len(decisions)} decision{'s' if len(decisions) != 1 else ''}:**"),
            "\\par\\begin{tabular}{@{}l p{120mm} r@{}}", "& & \\textbf{quantities} \\\\ \\hline"]
    for d in decisions:
        out.append(f"\\textbf{{{vpdf.tex_inline(str(d['id']))}}} & {tb(d['title'])} & {'--' if d.get('general') else len(touched[d['id']])} \\\\")
    first = decisions[0]["id"] if decisions else "D1"
    out += ["\\end{tabular}\\par", vpdf.heading_tex(2, "How to answer"), "\\begin{itemize}",
            "\\item " + t(f"`{first}: yes`: one decision as proposed;"),
            "\\item " + t(f"`{first}: no`: one decision refused;"),
            "\\item " + t(f"`{first}: <what you want instead>`: one decision changed."),
            "\\end{itemize}",
            t("A refused expectation leaves its parameters as watch; a refused change rule leaves them without a change flag; a refused action leaves a value outside its "
              "expectation only listed. Your answers are recorded as you wrote them, with the date (`viz decisions answer`)."),
            vpdf.heading_tex(2, "Words used"), "{\\small\\begin{longtable}{@{}p{42mm} p{132mm}@{}}"]
    out += [f"{tb(k)} & {tb(v)} \\\\" for k, v in spec["glossary"]]
    out += ["\\end{longtable}}"]
    for d in decisions:
        out += ["\\clearpage" if d is decisions[0] else "\\bigskip", vpdf.heading_tex(1, t(f"{d['id']}. {d['title']}")),
                "\\textbf{What these are.} " + t(d["what"]) + "\\par", "\\textbf{What is proposed.}", "\\begin{itemize}"]
        out += ["\\item " + t(x) for x in d["propose"]]
        # the decision's own wording of a part is said once, above the table; a row shows only what is its own (step 6-0-4-1 R4)
        shared = [part for part in PARTS if d.get(part) and any(
            parts_of[pid][part]["by"] == "decision" and parts_of[pid][part]["id"] == d["id"] and not (params[pid].get("proposal") or {}).get(part) for pid in touched[d["id"]])]
        for part in shared:
            out.append("\\item \\textit{" + PART_WORDS[part] + ":} " + t(d[part]))
        out += ["\\end{itemize}"]
        own = {pid: [part for part in PARTS if parts_of[pid][part]["by"] == "decision" and parts_of[pid][part]["id"] == d["id"] and (params[pid].get("proposal") or {}).get(part)]
               for pid in touched[d["id"]]}
        if shared and any(own.values()):
            out.append(t("The wording above holds for every quantity below, except where a quantity shows its own proposal.") + "\\par")
        out += ["\\textbf{Why.} " + t(d["why"]) + "\\par", "\\textbf{If you say no.} " + t(d["if_no"]) + "\\par"]
        if d.get("general"):
            continue  # a decision about something else than a parameter's parts has no table
        if any(own.values()):
            out += ["{\\small\\begin{longtable}{@{}p{48mm} p{72mm} p{52mm}@{}}",
                    "\\textbf{id} & \\textbf{what it is} & \\textbf{its own proposal} \\\\ \\hline \\endhead"]
        else:
            out += ["{\\small\\begin{longtable}{@{}p{56mm} p{116mm}@{}}", "\\textbf{id} & \\textbf{what it is} \\\\ \\hline \\endhead"]
        for pid in touched[d["id"]]:
            p = params[pid]
            what = tb(p["what"]) + (" \\textbf{(sealed)}" if p.get("sealed") else "")
            if any(own.values()):
                props = [f"\\textit{{{part}:}} " + t(p["proposal"][part]) for part in own[pid]]
                out.append(f"{code(pid)} & {what} & {' \\newline '.join(props)} \\\\")
            else:
                out.append(f"{code(pid)} & {what} \\\\")
        out += ["\\end{longtable}}"]
    out += ["\\clearpage", vpdf.heading_tex(1, t("What the project's own documents set (each quote found in its file; not yours to decide)")), "\\begin{itemize}"]
    out += ["\\item " + t(x) for x in spec["keeper_confirms"]]
    out += ["\\end{itemize}"]
    mine = [(pid, part, v) for pid, ps in parts_of.items() for part, v in ps.items() if v["by"] == "project"]
    if mine:
        out += ["\\textbf{" + t("Every part a project document sets:") + "}", "{\\small\\begin{longtable}{@{}p{44mm} p{20mm} p{44mm} p{62mm}@{}}",
                "\\textbf{id} & \\textbf{part} & \\textbf{file} & \\textbf{what it says} \\\\ \\hline \\endhead"]
        out += [f"{code(pid)} & {part} & {tb(v['file'])} & {tb(v['quote'])} \\\\" for pid, part, v in mine]
        out += ["\\end{longtable}}"]
    if spec["keeper_open"]:
        out += ["\\textbf{" + t("Open points in the project's documents:") + "}", "\\begin{itemize}"]
        out += ["\\item " + t(x) for x in spec["keeper_open"]]
        out += ["\\end{itemize}"]
    out += [vpdf.heading_tex(1, t(f"Appendix: every quantity in plain words ({len(params)})")),
            t("Who sets each part: **watch** = nothing set, the value is shown and its trend followed; **article** = an article alone; **project** = the project's own "
              "documents (checked by the tool); a decision id = your decision of that number. A **sealed** quantity is not looked at before its step, and no value of it "
              "is shown here."),
            "{\\small\\begin{longtable}{@{}p{44mm} p{76mm} p{15mm} p{15mm} p{15mm}@{}}",
            "\\textbf{id} & \\textbf{what it is} & \\textbf{expect.} & \\textbf{rule} & \\textbf{action} \\\\ \\hline \\endhead"]
    for key, label in topics.items():
        ids = [pid for pid, p in params.items() if p["topic"] == key]
        if not ids:
            continue
        out.append(f"\\multicolumn{{5}}{{@{{}}l}}{{\\textbf{{{t(label)}}}}} \\\\")
        for pid in ids:
            p = params[pid]
            what = tb(p["what"]) + (" \\textbf{(sealed)}" if p.get("sealed") else "")
            out.append(f"{code(pid)} & {what} & {tb(owner(parts_of[pid]['expectation']))} & {tb(owner(parts_of[pid]['rule']))} & {tb(owner(parts_of[pid]['action']))} \\\\")
    out += ["\\end{longtable}}", "\\end{document}"]
    return "\n".join(out) + "\n"


def build(project, products, watch, out_dir: Optional[Path] = None) -> dict:
    from .primer import overfull, run_xelatex

    spec = load_spec(project)
    probs = problems(project, spec, products, watch)
    if probs:
        raise Refused("the decisions file has problems:\n  " + "\n  ".join(probs))
    out_dir = Path(out_dir) if out_dir else project.out_dir
    with tempfile.TemporaryDirectory(prefix="viz-decisions-") as tmp:
        work = Path(tmp)
        (work / "decisions.tex").write_text(render(project, spec), encoding="utf-8")
        built = run_xelatex(work / "decisions.tex", work, str(spec["date"]))
        over = overfull((work / "decisions.log").read_text(encoding="utf-8", errors="replace"))
        if over:
            raise Refused(f"the decisions page has overfull boxes {over}: a line runs into the margin")
        out_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(work / "decisions.tex", out_dir / "decisions.tex")
        shutil.copyfile(built, out_dir / "decisions.pdf")
    return {"pdf": out_dir / "decisions.pdf", "tex": out_dir / "decisions.tex", "pages": vpdf.page_count(out_dir / "decisions.pdf"), "overfull": over,
            "decisions": len(spec["decisions"]), "parameters": len(spec["parameters"])}
