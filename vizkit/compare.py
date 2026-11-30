"""``viz compare A B``: read two stored snapshots, recompute nothing.

Per parameter: the value at A and at B, the change statistic and significance under the parameter's *current*
significance rule (computed now from the two stored values), and ``within`` and ``d`` at each.
"""

from __future__ import annotations

from typing import Optional

from . import iterations
from .errors import RegistryError
from .forms.base import fmt
from .text import format_d, table


def _yes(x: Optional[bool]) -> str:
    return "—" if x is None else ("yes" if x else "no")


def compare_text(project, watch, a_id: str, b_id: str) -> str:
    records = iterations.load_iterations(project)
    ra, rb = iterations.find_record(records, a_id), iterations.find_record(records, b_id)
    sa, sb = iterations.load_snapshot(project, ra), iterations.load_snapshot(project, rb)
    pids = [p.id for p in watch] + sorted((set(sa.params) | set(sb.params)) - set(watch.by_id))
    rows = []
    for pid in pids:
        p = watch.by_id.get(pid)
        form = p.form if p is not None else _stored_form(project, sa, sb, pid)
        cells = {}
        values = {}
        for tag, snap in (("A", sa), ("B", sb)):
            if pid not in snap:
                cells[tag] = "—"
            elif not snap.has_value(pid):
                cells[tag] = "unknown"
            elif form is None:
                cells[tag] = "(form not registered)"
            else:
                cells[tag] = snap.display(pid, form)
                if not cells[tag].startswith("(stored as"):
                    values[tag] = snap.value(pid, form)
        change, sig = "—", "—"
        if p is None:
            sig = "not in the watch list"
        elif "A" in values and "B" in values:
            if p.significance is None:
                sig = "no rule"
            else:
                try:
                    ch = p.form.change(values["A"], values["B"], p.significance)
                    change, sig = f"{ch.stat_kind} {fmt(ch.statistic)}", "yes" if ch.significant else "no"
                except Exception as exc:  # noqa: BLE001 - incomparable values are reported, not fatal
                    change, sig = "incomparable", f"incomparable: {exc}"
        within = " → ".join(_yes(s.within(pid)) if pid in s else "—" for s in (sa, sb))
        dist = " → ".join((format_d(s.d(pid)) or "—") if pid in s else "—" for s in (sa, sb))
        rows.append((pid, cells["A"], cells["B"], change, sig, within, dist))
    head = ["parameter", f"A: {a_id}", f"B: {b_id}", "change", "significant", "within", "d"]
    intro = f"compare {a_id} -> {b_id}: values and verdict inputs as stored; the change is computed now under each parameter's current significance rule"
    return intro + "\n" + table(head, rows)


def _stored_form(project, sa, sb, pid):
    for s in (sa, sb):
        if pid in s:
            try:
                return project.form(s.entry(pid)["form"])
            except RegistryError:
                return None
    return None
