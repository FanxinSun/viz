"""The scorecard: ``SCORECARD.md`` (the file agents read first) and ``scorecard.json`` (the same content, structured).

Both are rendered from one structure (``make_card``), so they cannot diverge. Rows are ordered by rank (ties keep the
watch-list order):

    0 unexpected   1 an eye-computation disagreement (on a row not already unexpected)   2 worse   3 unknown
    4 still outside (unchanged but outside its expectation)   5 improved   6 as_expected   7 other unchanged   8 watch

The Attention list is the rows of rank 0 to 4, each still-outside row with the iteration since which it has been outside. Since step 5-6 (C32) it
also lists, after the still-outside rows and at the same rank, a **watch row with no significance rule whose value lies outside its expectation**
(the same comparison that gives ``d``): "outside, not judged". Its verdict stays ``watch``: nothing judges it, nothing defaults a rule, no
blocker is raised and the exit code does not change; it is only not hidden.
An action hint is a string, shown only on rows that are in Attention, or ``{when: [...], text}``, shown only when the row's
verdict or reason code is listed. Everything is deterministic apart from ``built_at``.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from . import eye as eyemod
from . import io
from . import predictions as predictions_mod
from .build import BuildResult, ParamResult
from .errors import SnapshotError
from .forms.base import fmt, plots_value
from .text import format_d, md_cell, sparkline

RANKS = {"unexpected": 0, "disagreement": 1, "worse": 2, "unknown": 3, "still_outside": 4, "improved": 5, "as_expected": 6,
         "unchanged": 7, "watch": 8}
ATTENTION_CLASSES = ("unexpected", "disagreement", "worse", "unknown", "still_outside", "outside_not_judged")
ATTENTION_MAX_RANK = RANKS["still_outside"]
TREND_LENGTH = 12
COUNT_ORDER = ("unexpected", "worse", "improved", "as_expected", "unchanged", "watch", "unknown")
NO_ON_UNEXPECTED = "not set for this parameter: the user decides, and the decision is recorded beside it"
TABLE_HEADER = ["Parameter", "Now", "Previous", "Baseline", "Expected", "d", "Verdict", "Eye", "Trend", "Figures", "Why", "Hint"]
NO_TARGETS = "none declared: side effects cannot be judged"
PROVENANCE_KEYS = ("kind", "source", "set_by", "approved_by", "set_on", "note")

#: fixed text, at most 15 lines
LEGEND = [
    "- **Verdicts:** `unexpected` = a change this iteration did not target, a first value outside its expectation, a parameter that left its expectation, or a result that did not reproduce; `worse` / `improved` = significantly farther from / closer to the expectation (or in the worse / better direction); `as_expected` = within the expectation; `unchanged` = no significant change; `watch` = no expectation or no significance rule yet; `unknown` = no value or no judgement (see its reason).",
    "- **Compared with what:** a verdict compares the value with the previous iteration (the *change*, under the parameter's significance rule) and with the expectation (the *distance* `d`). The **Baseline** is shown for reference only: `=` means no significant change from it, `≠` a significant change.",
    "- **d** is the distance to the expectation in tolerance units: within ⇔ d ≤ 1; `inf` = infinitely far (no tolerance left). The `d` column shows two decimals, `inf`, or nothing when the expectation gives no distance (`direction`, `watch`, no value).",
    "- **Expected:** `band [lo, hi]`; `ref x ±t abs|rel|nsigma` or `ref … chi2/ndf<c` (a reference with its tolerance); `bound |x| <= b` (a limit on elements); `lower|higher is better` (a direction, no target yet); `consistent across …`; `watch` = no expectation yet.",
    "- **Significance** (what decides \"changed significantly\"): `nsigma k` = more than k standard deviations; `abs a` / `rel r` = an absolute / relative change of at least a / r; `any_change` = any difference; `ks|ad nsigma k` = a two-sample test.",
    "- **Eye:** the verdicts recorded by looking at the figure (`—` = none recorded); a row whose eye verdict differs from the computed one is a disagreement and is listed under Attention.",
    "- **Trend:** the last ≤ 12 iterations, oldest → newest, each row scaled between its own minimum and maximum (a scalar's value, otherwise its distance `d`); `·` = no value; `▄` = constant. The bracket after it gives the range of the plotted quantity, three significant digits (`[d lo–hi]` when it is the distance).",
    "- **Attention** lists, in this order: unexpected, eye disagreement, worse, unknown, still outside (unchanged but outside its expectation, with the iteration since which it has been), outside not judged (a `watch` row with no significance rule whose value is outside its expectation: shown, never judged). A hint appears only where it applies.",
    "- **Numbering:** bins, elements and matrix cells are numbered from 0 (`bin 7` is the eighth bin; `ρ[0,1]` is row 0, column 1).",
    "- **`unchanged` is not always fine:** it can still be outside its expectation; it is then \"still outside\" under Attention, with the iteration since which it has been outside and, in brackets, the iterations in between where it was not judged (unknown, or no distance).",
    "- **`unexpected` without targets:** it can arise when the iteration declared no targets: a result that did not reproduce, a first value outside its expectation, or a parameter that left its expectation.",
    "- **Checks** (after Attention): `fail` = the build cannot be trusted (NaN or infinity in a value, a product whose columns drifted from the declared ones, a figure that could not be drawn): `viz build` exits 3; `warn` = look at it (a dead extractor, a missing uncertainty, a log axis with non-positive values, empty bins, orphan figure files).",
    "- **Residuals** (a curve compared with its reference): `chi2/ndf` and its change since the earlier iteration that had residuals; the largest pull (in sigma) and where; `pattern` = the residuals run coherently on one side (runs-test p below the curve's `pattern_p`: a shape problem of the model), `noise` = they scatter; the largest share is the region that carries most of the chi2.",
]
#: added to the legend of an iteration that was opened with predictions (and only then, so the legend of the others is unchanged)
PREDICTION_LEGEND = ("- **Targets' outcome:** each target shows its verdict and, after a dash, whether it moved as predicted (the kind predicted is in brackets): "
                     "`as predicted`, `against prediction`, `not significant` (the change was not significant), `not judged` (nothing could be tested: no change was computed, "
                     "or the distance did not move) or `no prediction`. A prediction never changes a verdict.")


def classify(verdict: str, disagreement: bool, still_outside: bool, outside_not_judged: bool = False) -> tuple:
    """(rank, attention class or None) of a row. ``outside_not_judged`` (C32) ranks with ``still_outside`` and is listed after it."""
    if verdict == "unexpected":
        return RANKS["unexpected"], "unexpected"
    if disagreement:
        return RANKS["disagreement"], "disagreement"
    if verdict == "worse":
        return RANKS["worse"], "worse"
    if verdict == "unknown":
        return RANKS["unknown"], "unknown"
    if still_outside:
        return RANKS["still_outside"], "still_outside"
    if outside_not_judged:
        return RANKS["still_outside"], "outside_not_judged"
    return RANKS[verdict], None


def shown_hints(hints: list, verdict: str, reason: str, in_attention: bool) -> List[str]:
    """The hints that apply to a row: a plain string only on rows in Attention, a ``when`` item when the row's verdict or
    reason code is in its list."""
    out = []
    for hint in hints:
        if isinstance(hint, str):
            if in_attention:
                out.append(hint)
        elif verdict in hint["when"] or reason in hint["when"]:
            out.append(hint["text"])
    return out


def _trend_value(p, snap) -> Optional[float]:
    """One number per past iteration: a scalar's value, else the distance d; None when there is none."""
    if not snap.has_value(p.id):
        return None
    summary = snap.summary(p.id, p.form)
    return summary if summary is not None else snap.d(p.id)


def _enc(x):
    return None if x is None else io.enc_float(x)


def _sig3(x: float) -> str:
    return "inf" if x == float("inf") else ("-inf" if x == float("-inf") else format(float(x), ".3g"))


def trend_range(values: list, quantity: str) -> Optional[dict]:
    """The range of the plotted quantity over the finite-or-infinite known values, or None when there is none."""
    known = [v for v in values if v is not None]
    if not known:
        return None
    return {"min": _enc(min(known)), "max": _enc(max(known)), "quantity": quantity}


def trend_range_text(rng: Optional[dict]) -> str:
    """``[0.299–0.301]``, ``[d 0.41–1.06]`` (the quantity is the distance), ``[0.3]`` when it is constant; "" without values."""
    if rng is None:
        return ""
    lo, hi = io.dec_float(rng["min"]), io.dec_float(rng["max"])
    a, b = _sig3(lo), _sig3(hi)
    prefix = "d " if rng["quantity"] == "d" else ""
    return f"[{prefix}{a}]" if a == b else f"[{prefix}{a}–{b}]"


def _outside_run(res: BuildResult, p) -> tuple:
    """(the first iteration of the current run outside the expectation, the iterations inside that run where the parameter
    was not judged). The current iteration is outside. An earlier iteration where the parameter was within ends the run;
    one where it was outside extends it; one where it was unknown, or had a value but no distance, is a gap: it does not
    end the run, and is named when the run goes on beyond it (a gap at the far end of the run is not part of it)."""
    since = res.record["id"]
    gaps: List[str] = []
    pending: List[str] = []
    for snap in reversed(res.history):
        if not snap.has_value(p.id) or snap.within(p.id) is None:
            pending.append(snap.id)
        elif snap.within(p.id) is False:
            since = snap.id
            gaps.extend(pending)
            pending = []
        else:
            break
    return since, gaps[::-1]


def _baseline_marker(res: BuildResult, r: ParamResult) -> Optional[str]:
    """``=`` if the change from the locked baseline is not significant under the parameter's rule, ``≠`` if it is, None when
    there is no baseline or no rule (or the two values cannot be compared)."""
    p = r.param
    if res.baseline is None or not res.baseline.has_value(p.id) or r.value is None or p.significance is None:
        return None
    try:
        change = p.form.change(res.baseline.value(p.id, p.form), r.value, p.significance)
    except SnapshotError:
        raise  # a damaged sidecar is never hidden
    except Exception:  # noqa: BLE001 - incomparable (for example rebinned since the baseline): no marker
        return None
    return "≠" if change.significant else "="


def declared_text(expectation: dict) -> str:
    """The expectation as declared, for a row whose value was unknown so the kind could not describe itself."""
    spec = {k: v for k, v in expectation.items() if k not in PROVENANCE_KEYS}
    text = ", ".join(f"{k}={v}" for k, v in spec.items())
    text = text if len(text) <= 70 else text[:67] + "..."
    return f"{expectation['kind']} {text}".strip() + " (not evaluated)"


@dataclass
class FigureIndex:
    """Which figures this build rendered, for the Figures column and the header. ``rendered`` are the cards written."""

    rendered: List[dict] = field(default_factory=list)
    overview: List[str] = field(default_factory=list)  # ids of the overview figures (panel, map, trend, flow)
    skipped: bool = False  # viz build --no-figures

    def for_param(self, pid: str) -> List[str]:
        return [c["id"] for c in self.rendered if pid in c["params_served"] and c["id"] not in self.overview]


def figure_index(report, specs, skipped: bool = False) -> FigureIndex:
    return FigureIndex(rendered=list(report.cards), overview=[s.id for s in specs if s.overview], skipped=skipped)


def _row(res: BuildResult, r: ParamResult, figures: FigureIndex) -> dict:
    p = r.param
    verdict = r.decision.verdict
    disagreement = eyemod.disagrees(verdict, r.eye)
    still_outside = verdict == "unchanged" and r.expect is not None and r.expect.within is False
    # C32: a value outside its expectation that nothing judges because no significance rule is set: shown, not judged
    outside_not_judged = verdict == "watch" and r.decision.reason == "no_significance_rule" and r.expect is not None and r.expect.within is False
    rank, attention = classify(verdict, disagreement, still_outside, outside_not_judged)
    now_summary = None if r.value is None else p.form.summary(r.value)
    trend = [_trend_value(p, s) for s in res.history[-(TREND_LENGTH - 1):]]
    if r.value is None:
        trend.append(None)
    else:
        trend.append(now_summary if now_summary is not None else (None if r.expect is None else r.expect.d))
    previous = "—"
    if r.previous is not None:
        previous = r.previous.display(p.id, p.form)
        if r.previous.id != res.previous_iteration:
            previous += f" ({r.previous.id})"
    baseline = "—"
    marker = None
    if res.baseline is not None and res.baseline.has_value(p.id):
        baseline = res.baseline.display(p.id, p.form)
        marker = _baseline_marker(res, r)
    hints = shown_hints(p.action_hints, verdict, r.decision.reason, attention is not None)
    since, gaps = _outside_run(res, p) if (still_outside or outside_not_judged) else (None, [])
    quantity = "value" if plots_value(p) else "d"
    return {
        "id": p.id,
        "name": p.name,
        "form": p.form_name,
        "unit": p.unit,
        "now": ("sealed" if r.decision.reason == "sealed" else "unknown") if r.value is None else p.form.display(r.value),
        "previous": previous,
        "previous_iteration": None if r.previous is None else r.previous.id,
        "baseline": baseline,
        "baseline_marker": marker,
        "expected": r.expect.ref_display if r.expect is not None else declared_text(p.expectation),
        "kind": p.expectation["kind"],
        "verdict": verdict,
        "reason": r.decision.reason,
        "reason_text": r.decision.sentence,
        "detail": r.detail,
        "expectation_detail": r.expectation_detail,
        "change_detail": r.change_detail,
        "within": None if r.expect is None else r.expect.within,
        "d": _enc(None if r.expect is None else r.expect.d),
        "change": None if r.change is None else {
            "significant": bool(r.change.significant), "statistic": _enc(r.change.statistic),
            "stat_kind": r.change.stat_kind, "direction": r.change.direction},
        "eye": [{k: e[k] for k in ("verdict", "by", "seen_computed", "figure", "note", "at")} for e in r.eye],
        "disagreement": disagreement,
        "still_outside": still_outside,
        "outside_not_judged": outside_not_judged,
        "outside_since": since,
        "outside_gaps": gaps,
        "attention": attention,
        "rank": rank,
        "trend": [_enc(v) for v in trend],
        "trend_text": sparkline(trend),
        "trend_quantity": quantity,
        "trend_range": trend_range(trend, quantity),
        "hint": hints[0] if hints else None,
        "hints": hints,
        "action_hints": list(p.action_hints),
        "figures": list(p.figures),
        "rendered_figures": figures.for_param(p.id),
        "on_unexpected": p.on_unexpected,
        "why_it_matters": p.why_it_matters,
    }


def residual_rows(res: BuildResult) -> List[dict]:
    """One entry per curve that has a residuals block, in watch-list order: chi2/ndf and its change since the earlier iteration
    that had residuals, the largest pull and where, the label and the runs test, the region with the largest share."""
    errors = {it.param.id: it.residual_error for it in res.gathered.items} if res.gathered is not None else {}
    rows = []
    for r in res.results:
        p = r.param
        if p.residuals is None:
            continue
        if r.residual is None:
            rows.append({"param": p.id, "name": p.name, "available": False, "why": errors.get(p.id) or r.detail or "no value"})
            continue
        stored = r.residual.stored()
        chi = io.dec_float(stored["chi2ndf"])
        earlier = next((s for s in reversed(res.history) if s.residuals(p.id) is not None), None)
        before = None if earlier is None else io.dec_float(earlier.residuals(p.id)["chi2ndf"])
        change = None if chi is None or before is None or not (math.isfinite(chi) and math.isfinite(before)) else chi - before
        shares = {k: io.dec_float(v) for k, v in stored["shares"].items() if v is not None}
        top = max(shares, key=lambda k: (shares[k], -list(shares).index(k))) if shares else None
        rows.append({
            "param": p.id, "name": p.name, "available": True,
            "chi2": stored["chi2"], "ndf": stored["ndf"], "chi2ndf": stored["chi2ndf"],
            "previous_iteration": None if earlier is None else earlier.id, "chi2ndf_previous": _enc(before), "chi2ndf_change": _enc(change),
            "max_pull": stored["max_pull_signed"], "max_pull_element": stored["max_pull_element"],
            "max_pull_label": p.form.element_label(r.value, stored["max_pull_element"], p.symbol),
            "label": stored["label"], "pattern_p": stored["pattern_p"], "runs": stored["runs"],
            "top_region": top, "top_share": _enc(None if top is None else shares[top]), "shares": stored["shares"],
        })
    return rows


def check_line(c: dict) -> str:
    """``- **fail** `non_finite` — parameter `p`: what``: severity, the check, where, and what."""
    return " ".join(f"- **{c['severity']}** `{c['check']}` — {c['where']}: {c['what']}".split())


def residual_line(row: dict) -> str:
    if not row["available"]:
        return f"- `{row['param']}` — residuals not available: {row['why']}."
    chi = io.dec_float(row["chi2ndf"])
    parts = [f"- `{row['param']}` — chi2/ndf {'n/a' if chi is None else fmt(chi)}"]
    if row["chi2ndf_change"] is not None:
        change = io.dec_float(row["chi2ndf_change"])
        parts[0] += f" ({'+' if change >= 0 else '-'}{fmt(abs(change))} since {row['previous_iteration']})"
    elif row["previous_iteration"] is None:
        parts[0] += " (no earlier iteration with residuals)"
    mp = io.dec_float(row["max_pull"])
    parts.append(f"largest pull {mp:+.2f} at {row['max_pull_label']}")
    runs = row["runs"]
    if row["label"] == "not classified":
        parts.append("not classified" + ("" if runs["p"] is not None else " (the runs test is not defined)") + (", no pattern_p set" if row["pattern_p"] is None else ""))
    else:
        p = io.dec_float(runs["p"])
        parts.append(f"**{row['label']}** (runs-test p = {format(p, '.2g')}, n+ {runs['n_plus']}, n- {runs['n_minus']}, {runs['runs']} runs)")
    if row["top_region"] is not None:
        parts.append(f"largest share: {row['top_region']} ({io.dec_float(row['top_share']):.2f})")
    return "; ".join(parts) + "."


RESIDUAL_HEADER = ["Observable", "χ²/ndf", "Change", "Largest pull", "Pattern or noise", "Largest region share"]


def residual_cells(row: dict) -> List[str]:
    """The cells of one row of the residual table (the status page lists the residuals as a table): the observable, χ²/ndf, its change
    since the previous iteration, the largest pull and where, the label with the runs test, and the region that carries most of χ²."""
    if not row["available"]:
        return [f"`{row['param']}`", "n/a", "—", "—", f"residuals not available: {row['why']}", "—"]
    chi = io.dec_float(row["chi2ndf"])
    if row["chi2ndf_change"] is not None:
        change = io.dec_float(row["chi2ndf_change"])
        change_text = f"{'+' if change >= 0 else '-'}{fmt(abs(change))} since {row['previous_iteration']}"
    else:
        change_text = "no earlier iteration with residuals" if row["previous_iteration"] is None else "—"
    runs = row["runs"]
    if row["label"] == "not classified":
        label = "not classified" + ("" if runs["p"] is not None else " (the runs test is not defined)") + (", no pattern_p set" if row["pattern_p"] is None else "")
    else:
        label = f"**{row['label']}** (runs-test p = {format(io.dec_float(runs['p']), '.2g')}, n+ {runs['n_plus']}, n- {runs['n_minus']}, {runs['runs']} runs)"
    share = "—" if row["top_region"] is None else f"{row['top_region']} ({io.dec_float(row['top_share']):.2f})"
    return [f"`{row['param']}`", "n/a" if chi is None else fmt(chi), change_text, f"{io.dec_float(row['max_pull']):+.2f} at {row['max_pull_label']}", label, share]


def make_card(res: BuildResult, figures: Optional[FigureIndex] = None, checks: Optional[List[dict]] = None) -> dict:
    """The scorecard as one JSON-able structure: header, attention list, checks, residuals, rows, legend."""
    from . import checks as checks_mod

    rec = res.record
    figures = figures or FigureIndex(skipped=True)
    checks = list(checks or [])
    rows = [_row(res, r, figures) for r in res.results]
    order = sorted(range(len(rows)), key=lambda i: (rows[i]["rank"], rows[i]["attention"] == "outside_not_judged", i))  # ties keep the watch-list order; "not judged" after "still outside"
    rows = [rows[i] for i in order]
    by_id = {row["id"]: row for row in rows}
    counts = {v: 0 for v in COUNT_ORDER}
    for row in rows:
        counts[row["verdict"]] += 1
    attention = [row["id"] for row in rows if row["rank"] <= ATTENTION_MAX_RANK]
    # the outcome of the hypothesis: each target with its verdict and, where a direction was predicted, how it came out
    results_by_id = {r.param.id: r for r in res.results}
    predictions = rec.get("predictions") or {}
    targets_outcome = []
    for t in rec["targets"]:
        r = results_by_id.get(t)
        kind = predictions.get(t)
        label, note = predictions_mod.outcome(
            kind, None if r is None else r.change, None if r is None or r.expect is None else r.expect.d,
            None if r is None or r.previous is None else r.previous.d(t))
        targets_outcome.append({"param": t, "verdict": by_id[t]["verdict"] if t in by_id else None, "prediction": kind,
                                "outcome": label, "note": note})
    # eye verdicts recorded for this iteration, and by whom
    eye_by: Dict[str, int] = {}
    for e in res.eye_records:  # in the order they were recorded
        eye_by[e["by"]] = eye_by.get(e["by"], 0) + 1
    # a result that did not reproduce its previous
    not_reproduced: List[str] = []
    for row in rows:
        if row["reason"] == "non_reproducible" and row["previous_iteration"] not in not_reproduced:
            not_reproduced.append(row["previous_iteration"])
    warning = None
    if not_reproduced:
        warning = f"This iteration did not reproduce {', '.join(not_reproduced)}: treat its values with caution until the cause is found."
    window = [s.id for s in res.history[-(TREND_LENGTH - 1):]] + [rec["id"]]
    project = res.project
    return {
        "header": {
            "project": project.name,
            "iteration": rec["id"],
            "step": rec["step"],
            "question": rec["question"],
            "hypothesis": rec["hypothesis"],
            "targets": list(rec["targets"]),
            "targets_outcome": targets_outcome,
            "previous_iteration": res.previous_iteration,
            "baseline_iteration": None if res.baseline is None else res.baseline.id,
            "built_at": res.built_at,
            "tools_version": res.snapshot["tools_version"],
            "verdict_counts": counts,
            "disagreements": sum(1 for row in rows if row["disagreement"]),
            "eye_summary": {"count": sum(eye_by.values()), "by": [{"name": n, "count": c} for n, c in eye_by.items()]},
            "reproducibility_warning": warning,
            "trend_window": {"first": window[0], "last": window[-1], "iterations": window},
            "check_counts": checks_mod.counts(checks),
            "figures": {"rendered": [c["id"] for c in figures.rendered], "overview": [i for i in figures.overview if i in {c["id"] for c in figures.rendered}],
                        "skipped": figures.skipped, "directory": project.rel(project.figures_dir)},
            "parameters": len(rows),
            "snapshot": project.rel(project.snapshots_dir / f"{rec['id']}.json"),
            "scorecard_json": project.rel(project.out_dir / "scorecard.json"),
        },
        "attention": attention,
        "checks": checks,
        "residuals": residual_rows(res),
        "parameters": rows,
        "legend": list(LEGEND) + ([PREDICTION_LEGEND] if predictions else []),
    }


# --------------------------------------------------------------------------------------------------------------
# Markdown

def _eye_text(row: dict) -> str:
    return ", ".join(e["verdict"] for e in row["eye"]) or "—"


def _d_text(row: dict) -> str:
    """d in a sentence: as the table prints it (C43), with a dash when there is none."""
    return d_cell(row) or "—"


def d_cell(row: dict) -> str:
    """The ``d`` column: two decimals, ``inf``, or nothing when there is no distance (the one format of d, ``text.format_d``)."""
    return format_d(row["d"])


def since_text(row: dict) -> str:
    """``since it1`` or ``since it1 (it3 not judged)``: the iterations inside the run where the parameter was not judged."""
    gaps = row.get("outside_gaps") or []
    return f"since {row['outside_since']}" + (f" ({', '.join(gaps)} not judged)" if gaps else "")


def trend_cell(row: dict) -> str:
    rng = trend_range_text(row["trend_range"])
    return f"{row['trend_text']} {rng}" if rng else row["trend_text"]


def attention_line(row: dict) -> str:
    if row["attention"] == "outside_not_judged":
        parts = [f"- `{row['id']}` — **outside, not judged** (no significance rule): outside its expectation {since_text(row)}, d = {_d_text(row)}; nothing judges it until a rule is set."]
    elif row["attention"] == "still_outside":
        parts = [f"- `{row['id']}` — **still outside** ({row['verdict']}, {row['reason']}): outside its expectation {since_text(row)}, d = {_d_text(row)}."]
    else:
        parts = [f"- `{row['id']}` — **{row['verdict']}** ({row['reason']}): {row['reason_text']}."]
        if row["still_outside"]:
            parts.append(f"Outside its expectation {since_text(row)}, d = {_d_text(row)}.")
    if row["disagreement"]:
        looked = "; ".join(
            f"`{e['verdict']}` by {e['by']} ({'had seen' if e['seen_computed'] else 'had not seen'} the computed verdict)" for e in row["eye"]
        )
        parts.append(f"Eye disagrees with the computed `{row['verdict']}`: the eye said {looked}.")
    if row["detail"]:
        parts.append(f"Detail: {row['detail']}.")
    if row["verdict"] == "unexpected":
        parts.append(f"On unexpected: {row['on_unexpected'] or NO_ON_UNEXPECTED}.")
    if row["hint"]:
        parts.append(f"Hint: {row['hint']}.")
    return " ".join(" ".join(parts).split())


def _targets_text(h: dict) -> str:
    if not h["targets_outcome"]:
        return NO_TARGETS
    predicted = any(t.get("prediction") for t in h["targets_outcome"])  # only then does the outcome join the line

    def one(t: dict) -> str:
        text = f"{t['param']}: {t['verdict'] or '(not in the watch list)'}"
        if predicted:
            text += f" — {t['outcome']}" + (f" [{t['prediction']}]" if t["prediction"] else "")
        return text

    return ", ".join(one(t) for t in h["targets_outcome"])


def _eye_summary_text(h: dict) -> str:
    s = h["eye_summary"]
    if not s["count"]:
        return "Eye verdicts recorded for this iteration: none recorded"
    who = ", ".join(b["name"] if b["count"] == 1 else f"{b['name']} ×{b['count']}" for b in s["by"])
    return f"Eye verdicts recorded for this iteration: {s['count']} (by {who})"


def _check_counts_text(c: dict) -> str:
    if not c["fail"] and not c["warn"]:
        return "none failed or warned"
    return f"{c['fail']} failed, {c['warn']} warned (see Checks)"


def _figures_text(h: dict) -> str:
    f = h["figures"]
    if f["skipped"]:
        return "not rendered (viz build --no-figures)"
    if not f["rendered"]:
        return "none rendered"
    over = f" (overview: {', '.join(f['overview'])})" if f["overview"] else ""
    return f"{len(f['rendered'])} under `{f['directory']}/`{over}; `viz show <id>` prints one"


def attention_block(card: dict) -> List[str]:
    """The lines under "## Attention": one per row up to "still outside", in the order of the scorecard, or the sentence that says nothing
    needs it. ``INDEX.md`` repeats this block verbatim (step 4-1)."""
    by_id = {row["id"]: row for row in card["parameters"]}
    if card["attention"]:
        return [attention_line(by_id[pid]) for pid in card["attention"]]
    return ["Nothing needs attention: no parameter is unexpected, worse, unknown or still outside its expectation, none is outside an expectation without a rule to judge it, and the eye agrees everywhere."]


def checks_block(card: dict) -> List[str]:
    """The lines under "## Checks" (``INDEX.md`` repeats them verbatim)."""
    return [check_line(c) for c in card["checks"]] if card["checks"] else ["No check failed or warned."]


def header_lines(card: dict) -> List[str]:
    """The header facts of the scorecard, one ``- **name:** value`` line each (SCORECARD.md prints them; the PDF renders the same lines)."""
    h = card["header"]
    counts = " · ".join(f"{k} {h['verdict_counts'][k]}" for k in COUNT_ORDER)
    return [
        f"- **project:** {h['project']}",
        f"- **iteration:** {h['iteration']}",
        f"- **step:** {h['step'] or '—'}",
        f"- **question:** {h['question'] or '—'}",
        f"- **hypothesis:** {' '.join(h['hypothesis'].split())}",
        f"- **targets:** {_targets_text(h)}",
        f"- **previous iteration:** {h['previous_iteration'] or 'none'}",
        f"- **locked baseline:** {h['baseline_iteration'] or 'none'}",
        f"- **built_at:** {h['built_at']}",
        f"- **verdicts:** {counts}",
        f"- **eye–computation disagreements:** {h['disagreements']}",
        f"- {_eye_summary_text(h)}",
        f"- **trend window:** Trend covers {h['trend_window']['first']} … {h['trend_window']['last']}, oldest → newest",
        f"- **figures:** {_figures_text(h)}",
        f"- **checks:** {_check_counts_text(h['check_counts'])}",
        *([f"- **closed with failing checks:** {'; '.join(c['check'] + ' on ' + c['where'] for c in h['closed_with_failing_checks'])}"] if h.get("closed_with_failing_checks") else []),
    ]


def table_rows(card: dict) -> List[List[str]]:
    """One list of cells per parameter, under ``TABLE_HEADER`` (SCORECARD.md prints them; the PDF renders the same cells)."""
    rows = []
    for row in card["parameters"]:
        base = row["baseline"] if not row["baseline_marker"] else f"{row['baseline']} {row['baseline_marker']}"
        rows.append([f"`{row['id']}`", row["now"], row["previous"], base, row["expected"], d_cell(row), row["verdict"], _eye_text(row),
                     trend_cell(row), ", ".join(row["rendered_figures"]), row["reason_text"], row["hint"] or ""])
    return rows


def render_markdown(card: dict) -> str:
    h = card["header"]
    lines = [f"# SCORECARD — {h['project']} — iteration {h['iteration']}", ""]
    if h["reproducibility_warning"]:
        lines += [f"> **Warning:** {h['reproducibility_warning']}", ""]
    lines += header_lines(card) + ["", "## Attention", ""]
    lines += attention_block(card)
    lines += ["", "## Checks", ""]
    lines += checks_block(card)
    if card["residuals"]:
        lines += ["", "## Residuals", ""] + [residual_line(r) for r in card["residuals"]]
    lines += ["", "## Parameters", "", "| " + " | ".join(TABLE_HEADER) + " |", "|" + "|".join("---" for _ in TABLE_HEADER) + "|"]
    for cells in table_rows(card):
        lines.append("| " + " | ".join(md_cell(c) for c in cells) + " |")
    lines += ["", "---", "", f"{h['parameters']} parameter{'s' if h['parameters'] != 1 else ''}. Snapshot: `{h['snapshot']}`. Machine-readable: `{h['scorecard_json']}`.", "",
              "## How to read this scorecard", ""] + card["legend"] + [""]
    return "\n".join(lines)


def document(card: dict) -> List[dict]:
    """The scorecard as the blocks of ``doc`` (the PDF renders them): the same header, Attention, Checks, Residuals, table and legend."""
    from . import doc as D

    h = card["header"]
    blocks = [D.heading(1, f"SCORECARD — {h['project']} — iteration {h['iteration']}")]
    if h["reproducibility_warning"]:
        blocks.append(D.para(f"**Warning:** {h['reproducibility_warning']}"))
    blocks.append(D.bullets([ln[2:] for ln in header_lines(card)]))
    blocks += [D.heading(2, "Attention"), D.raw(attention_block(card)), D.heading(2, "Checks"), D.raw(checks_block(card))]
    if card["residuals"]:
        blocks += [D.heading(2, "Residuals"), D.table(RESIDUAL_HEADER, [residual_cells(r) for r in card["residuals"]])]
    blocks += [D.heading(2, "Parameters"), D.table(TABLE_HEADER, table_rows(card))]
    blocks += [D.para(f"{h['parameters']} parameter{'s' if h['parameters'] != 1 else ''}. Snapshot: `{h['snapshot']}`. Machine-readable: `{h['scorecard_json']}`."),
               D.heading(2, "How to read this scorecard"), D.bullets([ln[2:] if ln.startswith("- ") else ln for ln in card["legend"]])]
    return blocks


def mark_closed_with_failing_checks(project, iid: str, failing: List[dict]) -> None:
    """An iteration closed with ``--with-failing-checks`` says so in its scorecard header (SCORECARD.md and scorecard.json, and the copy
    under ``scorecards/``), as it does in STATUS.md (step 4, C18). The header is the only thing that changes."""
    copy = project.scorecards_dir / f"{iid}.json"
    if not copy.is_file():
        return
    card = json.loads(io.read_text_input(copy))
    card["header"]["closed_with_failing_checks"] = [dict(c) for c in failing]
    md = render_markdown(card)
    io.write_json(copy, card)
    io.atomic_write_text(project.scorecards_dir / f"{iid}.md", md)
    top = project.out_dir / "scorecard.json"
    if top.is_file() and json.loads(io.read_text_input(top))["header"]["iteration"] == iid:
        io.write_json(top, card)
        io.atomic_write_text(project.out_dir / "SCORECARD.md", md)


def write_scorecard(res: BuildResult, figures: Optional[FigureIndex] = None, checks: Optional[List[dict]] = None) -> dict:
    """Write SCORECARD.md and scorecard.json (and a copy per iteration under out/scorecards/). Returns the card."""
    card = make_card(res, figures, checks)
    md = render_markdown(card)
    project, iid = res.project, res.record["id"]
    io.atomic_write_text(project.out_dir / "SCORECARD.md", md)
    io.write_json(project.out_dir / "scorecard.json", card)
    io.atomic_write_text(project.scorecards_dir / f"{iid}.md", md)
    io.write_json(project.scorecards_dir / f"{iid}.json", card)
    return card
