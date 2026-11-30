"""The figure context: everything a view may draw about the parameters of one iteration.

It is made from a ``build.Gathered`` (extraction, expectations, comparisons) and, for an ordinary build, the verdicts that
were decided. A *blind* context is made without any verdict: no computed verdict, reason code, ``within`` or eye verdict
exists in it, so a blind view cannot leak one (sub-plan 2-1, 2-7). The distance ``d`` of an expectation is data, not a
verdict, and stays.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from .. import io
from ..errors import SnapshotError


@dataclass
class HistPoint:
    """One iteration of one parameter, as a trend point."""

    iteration: str
    known: bool  # a value was stored
    value: Optional[float] = None  # a scalar's value
    unc: Optional[float] = None
    d: Optional[float] = None
    within: Optional[bool] = None
    verdict: Optional[str] = None  # None in a blind context
    reason: Optional[str] = None
    chi2ndf: Optional[float] = None  # of the residuals of a curve, when it has them
    eye: List[dict] = field(default_factory=list)  # the eye verdicts recorded for this iteration (empty in a blind context)
    detail: Optional[str] = None  # why the value is unknown, or the build's detail (None in a blind context)

    @property
    def eye_disagrees(self) -> bool:
        from .. import eye as eyemod

        return bool(self.verdict is not None and eyemod.disagrees(self.verdict, self.eye))  # watch and unknown are not comparable (C9)


@dataclass
class ParamData:
    param: object  # watch.Param
    value: Optional[dict]
    expect: Optional[object]  # expect.Expect
    previous_id: Optional[str]
    previous_value: Optional[dict]  # P's value as the parameter's current form; None if absent or of another form
    baseline_id: Optional[str]
    baseline_value: Optional[dict]
    history: List[HistPoint]  # every closed iteration before this one, oldest first
    now: HistPoint
    eye: List[dict] = field(default_factory=list)  # [] in a blind context
    residual: Optional[object] = None  # residuals.ResidualResult of a curve with a residuals block
    residual_error: Optional[str] = None  # why it has none
    previous_residuals: Optional[dict] = None  # the stored residual statistics of P
    error: Optional[str] = None  # why the parameter has no value, when it has none
    inputs: List[str] = field(default_factory=list)  # files the parameter reads (extractor and references), project-relative

    @property
    def pid(self) -> str:
        return self.param.id


@dataclass
class FigureContext:
    project: object
    products: object  # ProductSet
    watch: object
    iteration: str
    blind: bool
    data: Dict[str, ParamData]
    iterations: List[str]  # oldest -> newest, this one last
    baseline_id: Optional[str]
    code_digest: Optional[str] = None
    series: object = None  # style.Series
    checks: List[dict] = field(default_factory=list)  # the checks of this build: {check, severity, what, where, params}
    _hashes: Dict[str, Optional[str]] = field(default_factory=dict)

    # ---- files ---------------------------------------------------------------------------------------------
    def rel(self, path) -> str:
        """A path relative to the project root when it is inside it (so that cards do not depend on where the project lives)."""
        try:
            r = os.path.relpath(path, self.project.root)
        except ValueError:  # pragma: no cover - another drive
            return str(path)
        return Path(r).as_posix() if not r.startswith("..") else str(path)

    def hash_file(self, rel_path: str) -> Optional[str]:
        """sha256 of a project-relative (or absolute) file; None when it does not exist."""
        if rel_path not in self._hashes:
            path = Path(rel_path) if os.path.isabs(rel_path) else self.project.root / rel_path
            self._hashes[rel_path] = io.sha256_file(path) if path.is_file() else None
        return self._hashes[rel_path]

    def input_entry(self, rel_path: str) -> dict:
        """The card's entry for one input file. An ordinary file is ``{path, sha256}``; the snapshot of an iteration is
        ``{path, values_sha256}``: the digest of its values without any time field, so that independent runs cite the same
        digest (C6)."""
        from .. import iterations

        path = Path(rel_path) if os.path.isabs(rel_path) else self.project.root / rel_path
        if path.parent == self.project.snapshots_dir and path.suffix == ".json":
            return {"path": rel_path, "values_sha256": iterations.snapshot_values_sha256(path)}
        return {"path": rel_path, "sha256": self.hash_file(rel_path)}

    def snapshot_files(self) -> List[str]:
        """The snapshots of the earlier iterations shown in a trend (project-relative). The iteration being drawn is not among them:
        its values come from the products of this very build, and its own snapshot file is rewritten by every build (so listing it
        would make two builds of the same inputs write different cards)."""
        from .. import iterations

        return [self.rel(iterations.snapshot_path(self.project, i)) for i in self.iterations[:-1]]

    # ---- the parameters ---------------------------------------------------------------------------------------
    def served(self, pids) -> List[ParamData]:
        return [self.data[p] for p in pids if p in self.data]

    def checks_for(self, pids) -> List[dict]:
        """The checks of this build that concern the given parameters (or a figure that names none)."""
        want = set(pids)
        return [c for c in self.checks if want & set(c.get("params", [])) or (not c.get("params") and not want)]


def _scalar_point(snap, p) -> tuple:
    """(value, unc) of a scalar-like stored value; (None, None) otherwise."""
    summary = snap.summary(p.id, p.form)
    if summary is None:
        return None, None
    raw = snap.params[p.id]["value"]
    unc = raw.get("unc") if isinstance(raw, dict) else None
    return summary, unc


def hist_point(snap, p, blind: bool, eye_records=()) -> HistPoint:
    eye = [] if blind else [e for e in eye_records if e["param"] == p.id and e["iteration"] == snap.id]
    if p.id not in snap or not snap.has_value(p.id):
        entry = snap.params.get(p.id)
        return HistPoint(iteration=snap.id, known=False, eye=eye, verdict=None if blind or entry is None else entry["verdict"],
                         reason=None if blind or entry is None else entry["reason"],
                         detail=None if blind or entry is None else entry["detail"])
    value, unc = _scalar_point(snap, p)
    entry = snap.params[p.id]
    stored = snap.residuals(p.id)
    return HistPoint(iteration=snap.id, known=True, value=value, unc=unc, d=snap.d(p.id),
                     within=None if blind else snap.within(p.id), verdict=None if blind else entry["verdict"],
                     reason=None if blind else entry["reason"],
                     chi2ndf=None if stored is None else io.dec_float(stored["chi2ndf"]), eye=eye,
                     detail=None if blind else entry["detail"])


def build_context(g, record: dict, *, blind: bool, results=None, eye_records=None, code_digest: Optional[str] = None,
                  series=None, checks=None) -> FigureContext:
    """The context of one iteration from a ``build.Gathered``. ``results`` (the ParamResults of an ordinary build) give the
    verdicts; a blind context takes none. ``eye_records`` are the eye verdicts of every iteration (default: the project's
    ledger); a blind context ignores them."""
    from .. import eye as eyemod
    from ..style import Series

    if blind:
        eye_records = []
    elif eye_records is None:
        eye_records = eyemod.load_eye(g.project)

    by_result = {r.param.id: r for r in (results or [])}
    iterations_ids = [s.id for s in g.history] + [record["id"]]
    data: Dict[str, ParamData] = {}
    tracked = g.extraction.ctx.tracker.by_param
    for it in g.items:
        p = it.param
        prev_value = base_value = None
        if it.previous is not None:
            try:
                prev_value = it.previous.value(p.id, p.form)
            except SnapshotError:
                raise
            except Exception:  # noqa: BLE001 - stored as another form: nothing to overlay
                prev_value = None
        if g.baseline is not None and g.baseline.has_value(p.id):
            try:
                base_value = g.baseline.value(p.id, p.form)
            except SnapshotError:
                raise
            except Exception:  # noqa: BLE001
                base_value = None
        res = by_result.get(p.id)
        current_eye = [e for e in eye_records if e["param"] == p.id and e["iteration"] == record["id"]]
        now = HistPoint(iteration=record["id"], known=it.value is not None, eye=current_eye)
        if it.residual is not None:
            now.chi2ndf = it.residual.chi2ndf
        if it.value is not None:
            summary = p.form.summary(it.value)
            now.value = summary
            now.unc = it.value.get("unc") if summary is not None and isinstance(it.value, dict) else None
            if it.expect is not None:
                now.d = it.expect.d
                if not blind:
                    now.within = it.expect.within
        if res is not None and not blind:
            now.verdict, now.reason = res.decision.verdict, res.decision.reason
            now.detail = res.detail
        inputs = set(tracked.get(p.id, ()))
        for prod in sorted(p.uses_products):
            try:
                inputs |= {str(f) for f in g.ps.files(prod)}
            except Exception:  # noqa: BLE001 - an ambiguous or unreadable product is reported by the build itself
                pass
        rel_inputs = sorted({io_rel(g.project, f) for f in inputs})
        data[p.id] = ParamData(
            param=p, value=it.value, expect=it.expect,
            previous_id=None if it.previous is None else it.previous.id, previous_value=prev_value,
            baseline_id=None if g.baseline is None else g.baseline.id, baseline_value=base_value,
            history=[hist_point(s, p, blind, eye_records) for s in g.history], now=now,
            eye=current_eye, inputs=rel_inputs,
            residual=it.residual, residual_error=it.residual_error, error=it.extract_error or it.sealed,
            previous_residuals=None if it.previous is None else it.previous.residuals(p.id),
        )
    return FigureContext(project=g.project, products=g.ps, watch=g.watch, iteration=record["id"], blind=blind, data=data,
                         iterations=iterations_ids, baseline_id=None if g.baseline is None else g.baseline.id,
                         code_digest=code_digest, series=series or Series.load(g.project), checks=list(checks or []))


def io_rel(project, path) -> str:
    try:
        r = os.path.relpath(path, project.root)
    except ValueError:  # pragma: no cover
        return str(path)
    return Path(r).as_posix() if not r.startswith("..") else str(path)
