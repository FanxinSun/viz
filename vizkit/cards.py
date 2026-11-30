"""The card of a figure (plan D7): ``<id>.json``, and its terminal rendering ``<id>.txt``.

A card holds ``id, family, title, params_served, caption, what_to_look_for, inputs [{path, sha256}], producer {view,
code_digest, tools_version, font}, iteration, verdicts {param: {computed, eye}}, marked [{element, label, reason}], checks,
links``, and for an F1R figure ``residuals {param: the statistics and the label}`` (C10). An input that is the snapshot of an
earlier iteration is cited by its time-free ``values_sha256`` instead of ``sha256`` (C6). A card carries no date and no absolute
path of the project, so two builds of the same inputs write the same bytes (and so do two independent runs). A *blind* card has
empty ``verdicts``, ``marked`` and ``checks`` and no ``residuals``: it names no computed result.
"""

from __future__ import annotations

from typing import List

from . import __version__, schemas, style
from .figures.base import Rendered, csv_cell

MAX_TXT_ROWS = 40


def build_card(ctx, spec, rendered: Rendered, files: dict) -> dict:
    """The card of one figure. ``files`` maps png/pdf/csv/txt to the project-relative paths they are written to."""
    served = list(rendered.params_served)
    own = set(rendered.inputs)
    paths = sorted(own if rendered.own_inputs else {*(p for pid in served if pid in ctx.data for p in ctx.data[pid].inputs), *own})
    inputs = [ctx.input_entry(p) for p in paths]
    if ctx.blind:
        verdicts, marked, checks = {}, [], []
        links = dict(files)
    else:
        verdicts = {}
        for pid in served:
            if pid in ctx.data:
                d = ctx.data[pid]
                verdicts[pid] = {"computed": d.now.verdict,
                                 "eye": [{"verdict": e["verdict"], "by": e["by"], "seen_computed": bool(e["seen_computed"])} for e in d.eye]}
        marked = [dict(m) for m in rendered.marked]
        checks = [{k: c[k] for k in ("check", "severity", "what", "where")} for c in ctx.checks_for(served)]
        links = dict(files, show=f"viz show {spec.id}", why=[f"viz why {pid}" for pid in served])
    card = {
        "id": spec.id,
        "family": spec.family,
        "title": rendered.title,
        "params_served": served,
        "caption": rendered.caption,
        "what_to_look_for": rendered.what_to_look_for,
        "inputs": inputs,
        "producer": {"view": spec.view, "code_digest": ctx.code_digest, "tools_version": __version__, "font": style.font_name()},
        "iteration": ctx.iteration,
        "verdicts": verdicts,
        "marked": marked,
        "checks": checks,
        "links": links,
    }
    if rendered.notes:
        card["notes"] = list(rendered.notes)
    if rendered.residuals is not None and not ctx.blind:
        card["residuals"] = {pid: dict(rec) for pid, rec in rendered.residuals.items()}
    return card


def validate_card(card: dict, where="card") -> None:
    schemas.validate("card", card, where)


def _table(columns: List[str], rows: List[dict]) -> List[str]:
    cells = [[csv_cell(r.get(c)) for c in columns] for r in rows]
    widths = [max([len(c)] + [len(row[i]) for row in cells]) for i, c in enumerate(columns)]
    out = ["  ".join(c.ljust(widths[i]) for i, c in enumerate(columns)).rstrip()]
    out += ["  ".join(v.ljust(widths[i]) for i, v in enumerate(row)).rstrip() for row in cells[:MAX_TXT_ROWS]]
    if len(cells) > MAX_TXT_ROWS:
        out.append(f"... {len(cells) - MAX_TXT_ROWS} more rows in the csv")
    return out


def residual_text(rec: dict) -> str:
    """One curve's residual statistics in a line: chi2/ndf, the largest pull and where, the label and the runs test, the region."""
    from . import io

    chi = io.dec_float(rec["chi2ndf"])
    parts = [f"chi2/ndf {'n/a' if chi is None else format(chi, '.4g')} (chi2 {format(io.dec_float(rec['chi2']), '.4g')}, ndf {rec['ndf']})",
             f"largest pull {io.dec_float(rec['max_pull_signed']):+.2f} at {rec['max_pull_label']}"]
    runs = rec["runs"]
    if rec["label"] == "not classified":
        parts.append("not classified")
    else:
        parts.append(f"{rec['label']} (runs-test p = {format(io.dec_float(runs['p']), '.2g')}, n+ {runs['n_plus']}, n- {runs['n_minus']}, {runs['runs']} runs)")
    if rec.get("top_region") is not None:
        parts.append(f"largest share: {rec['top_region']} ({io.dec_float(rec['top_share']):.2f})")
    return "; ".join(parts)


def text_card(card: dict, rendered: Rendered) -> str:
    """The terminal rendering of a card: its fields, then the numbers as a small table."""
    lines = [f"{card['id']}  [{card['family']}]" + (f"  iteration {card['iteration']}" if card["iteration"] else ""), card["title"], "",
             f"params served: {', '.join(card['params_served']) or '—'}", f"caption: {card['caption']}",
             f"what to look for: {card['what_to_look_for']}"]
    for note in card.get("notes", []):
        lines.append(f"note: {note}")
    if card["verdicts"]:
        lines.append("verdicts:")
        for pid, v in card["verdicts"].items():
            eye = ", ".join(f"{e['verdict']} ({e['by']}{', had seen the computed verdict' if e['seen_computed'] else ''})" for e in v["eye"])
            lines.append(f"  {pid}: computed {v['computed']}; eye {eye or 'none recorded'}")
    if card["marked"]:
        lines.append("marked:")
        lines += [f"  {m['element']} — {m['label']}: {m['reason']}" for m in card["marked"]]
    else:
        lines.append("marked: none")
    if card["checks"]:
        lines.append("checks:")
        lines += [f"  {c['severity']}  {c['check']}  {c['where']}: {c['what']}" for c in card["checks"]]
    if card.get("residuals"):
        lines.append("residuals:")
        lines += [f"  {pid}: {residual_text(rec)}" for pid, rec in card["residuals"].items()]
    lines.append("inputs:")
    lines += [f"  {i['path']}  " + (f"values {i['values_sha256'][:12]}" if "values_sha256" in i else (i['sha256'] or 'missing')[:12]) for i in card["inputs"]] or ["  none"]
    p = card["producer"]
    lines.append(f"producer: view {p['view']}, font {p['font']}, code {p['code_digest']}, tools {p['tools_version']}")
    lines += ["", f"numbers ({len(rendered.rows)} rows):"] + _table(rendered.columns, rendered.rows)
    if rendered.text:
        lines += ["", rendered.text.rstrip("\n")]
    return "\n".join(lines) + "\n"
