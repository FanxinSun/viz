"""``viz why PARAM``: a parameter's definition, expectation with provenance, significance rule, ``on_unexpected``, action
hints, its history over every iteration (value, within, d, verdict, reason, eye verdicts read live) and its figures.
"""

from __future__ import annotations

import json
from typing import List

from . import eye as eyemod
from . import iterations
from .compare import _yes
from .errors import Refused
from .text import format_d, significance_text, table


def _flow(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def why_text(project, watch, pid: str, products=None) -> str:
    if pid not in watch.by_id:
        raise Refused(f"no parameter '{pid}' in the watch list (known: {', '.join(p.id for p in watch) or 'none'})")
    p = watch.by_id[pid]
    exp = p.expectation
    provenance = "  ".join(f"{k}: {exp[k]}" for k in ("source", "set_by", "approved_by", "set_on", "note") if exp.get(k))
    spec = {k: v for k, v in exp.items() if k not in ("source", "set_by", "approved_by", "set_on", "note")}
    lines: List[str] = [f"{p.id} — {p.name}  [{p.form_name}{', ' + p.unit if p.unit else ''}]", ""]
    lines += ["DEFINITION",
              f"  how: {_flow(p.how)}",
              f"  uncertainty: {_flow(p.uncertainty) if p.uncertainty else '—'}",
              f"  why it matters: {p.why_it_matters or '—'}"]
    if p.symbol:
        lines.append(f"  symbol: {p.symbol} (names an element of this {p.form_name} in messages, e.g. {p.symbol}[0,1])")
    if products:  # C37: say it when the parameter reads a product that is sealed now
        from .products import ProductSet

        ps = ProductSet.for_project(project, products)
        for prod in sorted(p.uses_products):
            until = ps.sealed_until(prod) if prod in ps.by_id else None
            if until is not None:
                lines.append(f"  sealed: it reads the product '{prod}', sealed until step {until} closes: viz does not open it, so the value is not extracted (watch / sealed)")
    lines.append("")
    lines += ["EXPECTATION",
              f"  {_flow(spec)}",
              f"  provenance: {provenance or '—'}",
              f"  significance: {significance_text(p.significance)}",
              f"  on_unexpected: {p.on_unexpected or '— (not set: the user decides)'}",
              "  action hints (a plain one is shown only on rows in Attention; [when …] only when the verdict or reason code is listed):"]
    lines += [f"    - {h}" if isinstance(h, str) else f"    - [when {', '.join(h['when'])}] {h['text']}" for h in p.action_hints] or ["    —"]
    lines.append("")
    eye_records = eyemod.load_eye(project)
    rows = []
    for rec in iterations.load_iterations(project):
        if rec["closed"] is None and not iterations.snapshot_path(project, rec["id"]).is_file():
            rows.append((rec["id"] + ("" if rec["closed"] else " (open)"), "(not built)", "—", "—", "—", "—", "—"))
            continue
        snap = iterations.load_snapshot(project, rec)
        mine = eyemod.eye_for(eye_records, pid, rec["id"])
        eye_text = ", ".join(e["verdict"] for e in mine) or "—"
        if pid not in snap:
            rows.append((rec["id"], "(parameter not in this snapshot)", "—", "—", "—", "—", eye_text))
            continue
        e = snap.entry(pid)
        if eyemod.disagrees(e["verdict"], mine):
            eye_text += " (disagrees)"
        value = "sealed" if e["reason"] == "sealed" else snap.display(pid, p.form)
        rows.append((rec["id"] + ("" if rec["closed"] else " (open)"), value, _yes(e["within"]), format_d(snap.d(pid)) or "—", e["verdict"], e["reason"], eye_text))
    lines += ["HISTORY", table(["iteration", "value", "within", "d", "verdict", "reason", "eye"], rows), ""]
    lines += ["FIGURES", f"  {', '.join(p.figures) if p.figures else '—'}", ""]
    return "\n".join(lines)
