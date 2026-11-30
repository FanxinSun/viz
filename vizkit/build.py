"""``viz build``: extract every value, evaluate the expectations, decide the verdicts, write the snapshot and the scorecard.

A build works on the open iteration only; a closed iteration's snapshot is append-only and a build on it is refused.
The previous iteration P of a parameter is read from the earlier snapshots (verified); verdicts of earlier
iterations are never recomputed. A build ends with exit code 2 when any value is unknown, otherwise 0.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from . import eye as eyemod
from . import io, iterations
from .errors import ReaderError, Refused, SnapshotError
from .expect import Expect, ExpectCtx
from .extract import error_text, extract_all
from .forms.base import Change
from .iterations import Snapshot
from .products import ProductSet
from .verdict import Decision, Facts, decide


@dataclass
class ParamResult:
    param: object  # watch.Param
    value: Optional[dict]
    expect: Optional[Expect]
    change: Optional[Change]
    previous: Optional[Snapshot]  # P: the newest closed earlier iteration in which the parameter has a value
    decision: Decision
    detail: str  # the labelled text: "expectation: …; change: …" (an extraction failure is the bare error)
    eye: List[dict]  # eye records for this parameter at this iteration (live from the ledger)
    earlier_snaps: List[Snapshot]  # every earlier closed iteration where the parameter has a value, oldest first
    expectation_detail: str = ""  # the part of ``detail`` about the expectation
    change_detail: str = ""  # the part of ``detail`` about the change from the previous iteration
    residual: Optional[object] = None  # residuals.ResidualResult, for a curve with a residuals block


@dataclass
class Item:
    """What a build learns about one parameter before it decides a verdict (shared by ``viz build``, ``viz blind`` and
    ``viz check``)."""

    param: object  # watch.Param
    value: Optional[dict]
    extract_error: Optional[str]
    expect: Optional[Expect]
    expect_error: Optional[str]
    change: Optional[Change]  # the comparison with the previous iteration (None without a rule or without a previous)
    compare_error: Optional[str]
    previous: Optional[Snapshot]  # P: the newest closed earlier iteration in which the parameter has a known value
    known_before: List[Snapshot]  # every earlier closed iteration where the parameter has a value, oldest first
    residual: Optional[object] = None  # residuals.ResidualResult of a curve with a residuals block
    residual_error: Optional[str] = None  # why it has none
    reader_notes: List[str] = field(default_factory=list)  # what a reader said without failing (a file read only in part)
    sealed: Optional[str] = None  # why nothing was read: it reads a product sealed until its step closes (C37)


@dataclass
class Gathered:
    """Extraction, expectation and comparison for every parameter of one iteration; no verdict has been decided."""

    project: object
    watch: object
    ps: ProductSet
    extraction: object  # extract.Extraction
    items: List[Item]
    history: List[Snapshot]  # every closed iteration before this one, oldest first
    baseline: Optional[Snapshot]


@dataclass
class BuildResult:
    project: object
    record: dict
    built_at: str
    results: List[ParamResult]
    snapshot: dict
    previous_iteration: Optional[str]  # the newest closed iteration (whatever the parameters did there)
    baseline: Optional[Snapshot]
    history: List[Snapshot]  # every earlier closed iteration's snapshot, oldest first
    exit_code: int
    eye_records: List[dict] = field(default_factory=list)  # the eye records of this iteration, in the order they were recorded
    gathered: Optional[Gathered] = None
    products: Optional[ProductSet] = None
    code_digest: Optional[str] = None
    sealed_before: Dict[str, str] = field(default_factory=dict)  # the products the newest snapshot before this build recorded as sealed, with their steps (C37)


def target_record(records: List[dict], iteration_id: Optional[str]) -> dict:
    current = iterations.open_record(records)
    if iteration_id is not None:
        rec = iterations.find_record(records, iteration_id)
        if rec["closed"] is not None:
            raise Refused(f"iteration '{rec['id']}' is closed: its snapshot is append-only, so viz build is refused")
        return rec
    if current is None:
        raise Refused("no iteration is open; run viz iter open first (viz build builds the open iteration)")
    return current


def extract_with_residuals(project, watch, ps: ProductSet, history: List[Snapshot] = ()) -> tuple:
    """Extract every value, and compute the residuals of each curve that has a residuals block as soon as it is read (so that the
    statistics promoted from them, which come later in the evaluation order, can be read). Returns ``(extraction, expectations,
    evaluate)``: the expectations evaluated early for those curves, and the function that evaluates one parameter's expectation.
    ``viz iter reproduce`` extracts through this too, so a promoted statistic reproduces like any other value."""

    def known_of(p) -> List[Snapshot]:
        return [s for s in history if s.known(p.id)]  # P is the newest of these, whatever its verdict

    def evaluate(p, value, read_ctx):
        """(Expect or None, error text or None) of one parameter's expectation."""
        ref_ctx = read_ctx.derive("project")

        def read_reference(spec, form):
            info = project.extractor(spec["reader"])
            if info.validate is not None:
                info.validate(spec, form)
            return info.func(spec, form, ref_ctx)

        ctx = ExpectCtx(pid=p.id, V=read_ctx.V, U=read_ctx.U, P=read_ctx.P, history=[s.entry(p.id) for s in known_of(p)],
                        reader=read_reference, forms=project.form, symbol=p.symbol)
        read_ctx.tracker.begin(p.id)  # the references the expectation reads belong to this parameter
        try:
            return p.kind.func(p.form, value, p.expectation, ctx), None
        except Exception as exc:  # noqa: BLE001 - a failing expectation makes the verdict unknown (1c), never the build fail
            return None, f"the expectation of kind '{p.kind.name}' could not be evaluated: {error_text(exc)}"

    expectations = {}  # parameter id -> (Expect, error), evaluated early for a curve whose residuals are wanted

    def after_extract(p, value, read_ctx):
        if p.residuals is None:
            return
        from . import residuals as res_mod

        expectations[p.id] = evaluate(p, value, read_ctx)
        expect = expectations[p.id][0]
        try:
            against = p.residuals.get("against")
            if against is not None:
                info = project.extractor(against["reader"])
                if info.validate is not None:
                    info.validate(against, p.form)
                ref = p.form.normalize(info.func(against, p.form, read_ctx.derive("project")))
            elif expect is not None and expect.geometry is not None and expect.geometry.get("ref") is not None:
                ref = expect.geometry["ref"]
            else:
                raise ReaderError("no reference curve: the expectation could not be evaluated, or has none")
            outside = None if expect is None or expect.geometry is None else expect.geometry.get("outside")
            read_ctx.residuals[p.id] = res_mod.compute(value, ref, p.form, pattern_p=p.residuals.get("pattern_p"),
                                                       regions=p.residuals.get("regions"), outside=outside)
        except Exception as exc:  # noqa: BLE001 - a parameter without residuals is reported, the build goes on
            read_ctx.residual_errors[p.id] = error_text(exc)

    ex = extract_all(project, watch, ps, after_extract=after_extract)
    return ex, expectations, evaluate


def gather(project, watch, ps: ProductSet, history: List[Snapshot], baseline: Optional[Snapshot]) -> Gathered:
    """Extract every value, evaluate every expectation and compare with the previous iteration. Decides no verdict, writes
    nothing."""

    def known_of(p) -> List[Snapshot]:
        return [s for s in history if s.known(p.id)]

    ex, expectations, evaluate = extract_with_residuals(project, watch, ps, history)

    items: List[Item] = []
    for p in watch:
        value = ex.values.get(p.id)
        known_before = known_of(p)
        previous = known_before[-1] if known_before else None
        expect: Optional[Expect] = None
        change: Optional[Change] = None
        expect_error: Optional[str] = None
        compare_error: Optional[str] = None
        if value is not None:
            expect, expect_error = expectations[p.id] if p.id in expectations else evaluate(p, value, ex.ctx)
            if previous is not None and p.significance is not None:
                try:
                    prev_value = previous.value(p.id, p.form)
                except SnapshotError:
                    raise  # an altered or missing sidecar is an integrity problem, not a failed comparison
                except Exception as exc:  # noqa: BLE001 - the stored value is not of the parameter's current form
                    compare_error = f"the value of iteration '{previous.id}' cannot be read as a {p.form_name}: {error_text(exc)}"
                else:
                    try:
                        change = p.form.change(prev_value, value, p.significance)
                    except Exception as exc:  # noqa: BLE001 - for example a curve whose binning changed (1b)
                        compare_error = f"comparison with iteration '{previous.id}' failed: {error_text(exc)}"
        items.append(Item(param=p, value=value, extract_error=ex.errors.get(p.id), expect=expect, expect_error=expect_error,
                          change=change, compare_error=compare_error, previous=previous, known_before=known_before,
                          residual=ex.ctx.residuals.get(p.id), residual_error=ex.ctx.residual_errors.get(p.id),
                          reader_notes=list(ex.ctx.notes.get(p.id, [])), sealed=ex.sealed.get(p.id)))
    return Gathered(project=project, watch=watch, ps=ps, extraction=ex, items=items, history=history, baseline=baseline)


def load_history(project, records: List[dict], iid: str) -> tuple:
    """(earlier records, their snapshots, the locked baseline's snapshot or None) for iteration ``iid``. Each closed snapshot is
    verified as it is read."""
    earlier = iterations.closed_before(records, iid)
    history = [iterations.load_snapshot(project, r) for r in earlier]
    base_rec = iterations.baseline_record(records)
    baseline = next((s for s in history if base_rec and s.id == base_rec["id"]), None)
    return earlier, history, baseline


def run_build(project, products, watch, iteration_id: Optional[str] = None) -> BuildResult:
    records = iterations.load_iterations(project)
    rec = target_record(records, iteration_id)
    iid = rec["id"]
    earlier, history, baseline = load_history(project, records, iid)
    sealed_before = iterations.sealed_in_newest_snapshot(project, records, iid)  # read before this build writes its own snapshot over the draft

    ps = ProductSet.for_project(project, products)  # the seals of the steps that are closed are lifted (C37)
    config_digest = iterations.config_digest(project, rec["config_files"])
    code_digest = project.code_digest(products)
    inputs = ps.input_hashes()
    g = gather(project, watch, ps, history, baseline)
    eye_records = eyemod.load_eye(project)

    results: List[ParamResult] = []
    for it in g.items:
        p, value, previous, known_before = it.param, it.value, it.previous, it.known_before
        expect, change = it.expect, it.change
        expect_error, compare_error, extract_error = it.expect_error, it.compare_error, it.extract_error
        same_context = bool(previous is not None and previous.data["config_digest"] == config_digest
                            and previous.data["code_digest"] == code_digest and previous.data["inputs"] == inputs
                            and p.how.get("reader") != "process")  # a process statistic reads the ledgers, which no digest covers
        facts = Facts(
            pid=p.id,
            sealed=it.sealed is not None,
            extract_failed=value is None and it.sealed is None,
            compare_failed=compare_error is not None,
            expectation_failed=expect_error is not None,
            has_expectation=p.expectation["kind"] != "watch",
            is_direction=p.expectation["kind"] == "direction",
            better=p.expectation.get("better"),
            has_rule=p.significance is not None,
            has_previous=previous is not None,
            within=None if expect is None else expect.within,
            d=None if expect is None else expect.d,
            change=change,
            targets=tuple(rec["targets"]),
            same_context=same_context,
            prev_d=None if previous is None else previous.d(p.id),
            earlier_within=tuple(s.within(p.id) for s in known_before),
        )
        decision = decide(facts)
        expectation_part = change_part = ""
        if value is None:
            detail = it.sealed or extract_error or ""
        else:
            # two labelled parts, so that "chi2 = 0, p = 1" (no change) cannot be read as a statement about the expectation
            expectation_part = "; ".join(x for x in ((expect.detail if expect else None), expect_error) if x)
            change_notes = [x for x in ((change.detail if change else None), compare_error) if x]
            if decision.prev_distance_missing and previous is not None:
                change_notes.append(f"the previous distance is unavailable ({previous.id})")
            change_part = "; ".join(change_notes)
            reader_part = "; ".join(it.reader_notes)
            detail = "; ".join(x for x in (f"expectation: {expectation_part}" if expectation_part else "",
                                           f"change: {change_part}" if change_part else "",
                                           f"reader: {reader_part}" if reader_part else "") if x)
        results.append(ParamResult(
            param=p, value=value, expect=expect, change=change, previous=previous,
            decision=decision, detail=detail, eye=eyemod.eye_for(eye_records, p.id, iid), earlier_snaps=known_before,
            expectation_detail=expectation_part, change_detail=change_part, residual=it.residual,
        ))

    built_at = io.now_iso()
    entries: Dict[str, dict] = {}
    for r in results:
        entries[r.param.id] = dict(
            form=r.param.form,
            value=r.value,
            within=None if r.expect is None else r.expect.within,
            d=None if r.expect is None else r.expect.d,
            verdict=r.decision.verdict,
            reason=r.decision.reason,
            detail=r.detail,
            change=r.change,
            prev_iteration=None if r.previous is None else r.previous.id,
            eye=[eyemod.snapshot_form(e) for e in r.eye],
            residuals=None if r.residual is None else r.residual.stored(),
        )
    snapshot = iterations.write_snapshot(project, iid, built_at=built_at, config_digest=config_digest, code_digest=code_digest,
                                         inputs=inputs, entries=entries, product_hashes=ps.all_hashes(), sealed=ps.sealed())
    iterations.update_open_record(project, iid, inputs=inputs, config_digest=config_digest, code_digest=code_digest)
    unknown = any(r.decision.verdict == "unknown" for r in results)
    return BuildResult(
        project=project, record=rec, built_at=built_at, results=results, snapshot=snapshot,
        previous_iteration=earlier[-1]["id"] if earlier else None, baseline=baseline, history=history,
        exit_code=2 if unknown else 0,
        eye_records=[e for e in eye_records if e["iteration"] == iid],
        gathered=g, products=ps, code_digest=code_digest, sealed_before=sealed_before,
    )
