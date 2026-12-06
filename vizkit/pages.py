"""The static HTML pages (plan D6, D16, section 6A; step 4-2): the same facts as ``STATUS.md`` and ``INDEX.md``, for a browser, from
``file://``, with nothing from the network.

Every ``viz build`` writes, into ``viz/out/``:

* ``status.html`` (the user's page): the blocks of ``status.document``, so the words, rows and numbers are those of ``STATUS.md`` (the
  blocker board and the residual list are tables; the instrument panel links to ``panel.html``);
* ``index.html``: the Attention block first, then Data, Results and Progress, with a thumbnail per figure that links to its page;
* ``panel.html``: the instrument panel large, and under it one small trend per parameter, each linking to its figure page;
* ``changes.html``: what changed since the previous iteration, parameter by parameter, the significant changes first;
* one page per figure, next to its files: ``figures/<id>.html``, ``probes/<probe>/F3-<probe>.html`` and ``process/F4-<name>.html``: the
  picture with its caption as alt text, the card as a table, the text rendering, **the table of the numbers drawn** (so no value is
  available only in the image), the links to the pdf, csv and json, and ``viz why`` for the parameters it shows.

The pages are **offline**: the stylesheet is inline, no font, script or image is fetched, every link is relative, so the folder can be
moved as a whole. They are **accessible**: a verdict is always a word with a marker (the colour is a border and the marker's colour, never
the text's), tables have header cells, images have alt text, the text is at least 4.5:1 on the surface. The chrome follows
``prefers-color-scheme`` (light by default); figures stay on their light surface. They are **deterministic**: the same inputs give the same
bytes apart from the one line that carries ``data-built-at``.
"""

from __future__ import annotations

import csv
import io as _io
import json
from collections import OrderedDict
from pathlib import Path
from typing import Dict, List, Optional

import jinja2
from markupsafe import Markup, escape

from . import doc as docmod
from . import io, scorecard, status as status_mod, style

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"
NAV = (("Status", "status.html"), ("Index", "index.html"), ("Panel", "panel.html"), ("What changed", "changes.html"), ("Scorecard", "SCORECARD.md"),
       ("Status as Markdown", "STATUS.md"), ("Agents' index", "INDEX.md"))
#: a marker for each verdict key, so that a verdict is never colour alone (the same shapes as the figures')
MARKERS = {"as_expected": "●", "improved": "▲", "still_outside": "■", "unchanged": "●", "watch": "○", "worse": "▼", "unexpected": "◆", "unknown": "✕"}
MAX_TABLE_ROWS = 5000
CARD_KEYS = {"id", "family", "title", "params_served", "caption", "what_to_look_for", "inputs", "producer", "iteration", "verdicts", "marked", "checks", "links"}
GROUPS = (("Data", ("F0",)), ("Results", ("F1", "F1R", "F2", "F5")), ("Progress", ("F3", "F4")))


# --------------------------------------------------------------------------------------------------------------
# the template environment

def inline(text) -> Markup:
    """The inline markup of ``doc`` (bold, code, links) as HTML; every piece of text is escaped."""
    out = []
    for kind, piece, href in docmod.inline_tokens(str(text)):
        if kind == "code":
            out.append(f"<code>{escape(piece)}</code>")
        elif kind == "bold":
            out.append(f"<strong>{escape(piece)}</strong>")
        elif kind == "link":
            out.append(f'<a href="{escape(href)}">{escape(piece)}</a>')
        else:
            out.append(str(escape(piece)))
    return Markup("".join(out))


def verdict_label(key: str) -> str:
    return style.VERDICT_STYLE[key][2]


def make_env() -> jinja2.Environment:
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(str(TEMPLATES)), autoescape=True, undefined=jinja2.StrictUndefined,
                             trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=True)
    env.filters["inline"] = inline
    env.globals.update(verdict_key=style.verdict_key, verdict_marker=lambda key: MARKERS[key], verdict_label=verdict_label)
    return env


# --------------------------------------------------------------------------------------------------------------
# the figures

class Figure:
    """One figure with its card: where its files and its page are, relative to ``viz/out/``."""

    def __init__(self, project, card_path: Path):
        self.card_path = card_path
        self.card = json.loads(io.read_text_input(card_path))
        if not (isinstance(self.card, dict) and CARD_KEYS <= set(self.card)):
            raise KeyError("not a figure card")
        self.id = self.card["id"]
        self.dir = card_path.parent
        self.rel_dir = self.dir.relative_to(project.out_dir).as_posix()
        self.page = f"{self.rel_dir}/{self.id}.html"
        self.png = f"{self.rel_dir}/{self.id}.png"
        self.depth = self.rel_dir.count("/") + 1

    @property
    def family(self) -> str:
        return self.card["family"]

    def alt(self) -> str:
        return f"{self.id}: {self.card['title']}"


def figures_of(project) -> List[Figure]:
    """Every figure the last builds left: the figures, the probes' and the process figures, in a fixed order."""
    paths: List[Path] = []
    for d, pattern in ((project.figures_dir, "*.json"), (project.probes_dir, "*/F3-*.json"), (project.process_dir, "F4-*.json")):
        if d.is_dir():
            paths += sorted(d.glob(pattern))
    figs = []
    for p in paths:
        try:
            figs.append(Figure(project, p))
        except (ValueError, KeyError, TypeError):  # a json that is no figure's card is an orphan file, which the orphan check reports
            continue
    order = {fam: n for n, fam in enumerate(("F0", "F1", "F1R", "F2", "F5", "F3", "F4"))}
    return sorted(figs, key=lambda f: (order.get(f.family, 99), f.id))


def _read_csv(path: Path) -> dict:
    if not path.is_file():
        return {"header": [], "rows": [], "truncated": False, "total": 0}
    rows = list(csv.reader(_io.StringIO(io.read_text_input(path))))
    if not rows:
        return {"header": [], "rows": [], "truncated": False, "total": 0}
    header, body = rows[0], rows[1:]
    return {"header": header, "rows": body[:MAX_TABLE_ROWS], "truncated": len(body) > MAX_TABLE_ROWS, "total": len(body)}


def _card_rows(card: dict) -> List[List[str]]:
    p = card["producer"]
    rows = [["id", card["id"]], ["family", card["family"]], ["title", card["title"]], ["iteration", card["iteration"] or "—"],
            ["parameters served", ", ".join(card["params_served"]) or "—"],
            ["producer", f"view {p['view']}; code {p['code_digest']}; tools {p['tools_version']}; font {p['font']}"]]
    for i in card["inputs"]:
        rows.append([f"input {i['path']}", f"values sha256 {i['values_sha256']}" if "values_sha256" in i else f"sha256 {i['sha256']}"])
    for n in card.get("notes") or []:
        rows.append(["note", n])
    for k, v in sorted((card.get("links") or {}).items()):
        if k in ("show",):
            rows.append(["command", v])
    return rows


class Pages:
    def __init__(self, project, products, watch, card: dict, status: dict, ix: dict):
        self.project, self.products, self.watch, self.card, self.status, self.ix = project, products, watch, card, status, ix
        self.env = make_env()
        self.out = project.out_dir
        self.figs = figures_of(project)
        self.pagemap = {f.id: f.page for f in self.figs}
        self.built_at = status["built_at"]
        self.written: List[str] = []
        self._why: Dict[str, str] = {}

    # ---- plumbing -----------------------------------------------------------------------------------------------
    def ctx(self, title: str, current: str, depth: int = 0, **more) -> dict:
        return dict(title=title, project=self.status["project"], iteration=self.status["iteration"] or "none yet", built_at=self.built_at, nav=NAV,
                    current=current, root="../" * depth, **more)

    def write(self, rel: str, template: str, **ctx) -> None:
        text = self.env.get_template(template).render(**ctx)
        io.atomic_write_text(self.out / rel, text)
        self.written.append(rel)

    def why(self, pid: str) -> str:
        from .why import why_text

        if pid not in self._why:
            self._why[pid] = why_text(self.project, self.watch, pid)
        return self._why[pid]

    # ---- the pages ----------------------------------------------------------------------------------------------
    def status_page(self) -> None:
        self.write("status.html", "status.html.j2", **self.ctx("Status", "status.html", doc_blocks=status_mod.document(self.status)))

    def index_page(self) -> None:
        from . import index as index_mod

        ix = self.ix
        by_family = OrderedDict((name, []) for name, _ in GROUPS)
        for f in self.figs:
            for name, fams in GROUPS:
                if f.family in fams:
                    by_family[name].append({"id": f.id, "page": f.page, "png": f.png, "alt": f.alt()})
        data_rows = []
        for x in ix["data"]:
            fig = f"[{x['figure']['label']}]({self.pagemap[x['figure']['label']]})" if x["figure"] and x["figure"]["label"] in self.pagemap else "—"
            data_rows.append([f"`{x['id']}`", x["stage"], x["role"], x.get("state") or ("yes" if x["exists"] else "no"), x["rows"] or "—", x["expected"], fig])
        flow_text = None
        if ix["flow"]:
            marks = "; ".join(f"{m['element']}: {m['label']} ({m['reason']})" for m in ix["flow"]["marked"]) or "no mark"
            link = f"[F0-flow]({self.pagemap['F0-flow']})" if "F0-flow" in self.pagemap else "F0-flow"
            flow_text = f"Flow of events through the stages: {link} — marked: {marks}"
        result_rows = []
        for r in self.card["parameters"]:
            result_rows.append({"id": r["id"], "verdict": r["verdict"], "within": r["within"], "reason": r["reason"],
                                "eye": scorecard._eye_text(r) + (" (disagrees)" if r["disagreement"] else ""), "d": scorecard.d_cell(r) or "—", "now": r["now"],
                                "figures": [{"label": f, "page": self.pagemap[f]} for f in r["rendered_figures"] if f in self.pagemap]})
        steps_text, owners_text, questions_text = index_mod.progress_texts(ix)
        self.write("index.html", "index.html.j2", **self.ctx("Index", "index.html", ix=ix, groups=by_family, data_rows=data_rows, flow_text=flow_text,
                                                           result_rows=result_rows, steps_text=steps_text, owners_text=owners_text, questions_text=questions_text))

    def panel_page(self) -> None:
        panel = next((f for f in self.figs if f.id == "F2-panel"), None)
        params = [{"id": r["id"], "page": self.pagemap[f"F2-{r['id']}"], "png": f"figures/F2-{r['id']}.png", "alt": f"Trend of {r['id']}: {r['verdict']}"}
                  for r in self.card["parameters"] if f"F2-{r['id']}" in self.pagemap]
        alt = panel.card["caption"] if panel else "The instrument panel has not been drawn: run viz build."
        self.write("panel.html", "panel.html.j2", **self.ctx("Instrument panel", "panel.html", panel_png="figures/F2-panel.png",
                                                            panel_page=self.pagemap.get("F2-panel", "status.html"), panel_alt=alt, params=params))

    def changes_page(self) -> None:
        prev_id = self.card["header"]["previous_iteration"]
        before: Dict[str, dict] = {}
        if prev_id:
            path = self.project.scorecards_dir / f"{prev_id}.json"
            if path.is_file():
                before = {r["id"]: r for r in json.loads(io.read_text_input(path))["parameters"]}
        rows = []
        for n, r in enumerate(self.card["parameters"]):
            ch = r["change"]
            old = before.get(r["id"])
            significant = None if ch is None else bool(ch["significant"])
            rows.append({"order": n, "id": r["id"], "page": self.pagemap.get(f"F2-{r['id']}", "status.html"), "previous": r["previous"], "now": r["now"],
                         "change": r["change_detail"] or "no change was computed", "significant": "—" if significant is None else ("yes" if significant else "no"),
                         "sig": bool(significant), "before": old["verdict"] if old else None, "before_within": old["within"] if old else None,
                         "verdict": r["verdict"], "within": r["within"],
                         "moved": f"was {old['verdict']}" if old and old["verdict"] != r["verdict"] else ""})
        rows.sort(key=lambda x: (not x["sig"], x["order"]))
        self.write("changes.html", "changes.html.j2", **self.ctx("What changed", "changes.html", previous_iteration=prev_id, rows=rows))

    def figure_page(self, f: Figure) -> None:
        card = f.card
        files = {ext: f"{f.id}.{ext}" for ext in ("png", "pdf", "csv", "json", "txt")}
        txt_path = f.dir / files["txt"]
        marked_rows = [[m["element"], m["label"], m["reason"]] for m in card["marked"]]
        check_rows = [[c["check"], c["severity"], c["where"], c["what"]] for c in card["checks"]]
        verdict_rows = [{"id": pid, "computed": v["computed"], "eye": ", ".join(e["verdict"] for e in v["eye"]) or "—"} for pid, v in sorted(card["verdicts"].items())]
        why = [{"id": pid, "text": self.why(pid)} for pid in card["params_served"] if pid in self.watch.by_id]
        self.write(f.page, "figure.html.j2", **self.ctx(f.id, f.page, depth=f.depth, card=card, files=files, marked_rows=marked_rows, check_rows=check_rows,
                                                        verdict_rows=verdict_rows, csv=_read_csv(f.dir / files["csv"]),
                                                        txt=io.read_text_input(txt_path) if txt_path.is_file() else "", card_rows=_card_rows(card), why=why))

    def remove_stale_pages(self) -> None:
        keep = {f.page for f in self.figs}
        for d, pattern in ((self.project.figures_dir, "*.html"), (self.project.probes_dir, "*/*.html"), (self.project.process_dir, "*.html")):
            for p in sorted(d.glob(pattern)) if d.is_dir() else []:
                if p.relative_to(self.out).as_posix() not in keep:
                    p.unlink()


def build_pages(project, products, watch, card: dict, status: dict, ix: dict) -> List[str]:
    """Write every page; returns the paths written, relative to ``viz/out/``."""
    pages = Pages(project, products, watch, card, status, ix)
    pages.remove_stale_pages()
    pages.status_page()
    pages.index_page()
    pages.panel_page()
    pages.changes_page()
    for f in pages.figs:
        pages.figure_page(f)
    return pages.written
