"""Iterations, snapshots, the locked baseline and the reproducibility check.

The ledger ``viz/ledger/iterations.yaml`` has one record per run that produced results. At most one iteration is
open at a time; the newest closed one is the *previous*; a user-designated closed one is the *locked baseline*.
A snapshot ``viz/out/snapshots/<id>.json`` holds every parameter's value and verdict for one iteration. It is a
draft while the iteration is open (any number of builds overwrite it) and append-only once closed: it is made
read-only, its sha256 is recorded in the ledger, and every reader verifies that hash. Verdicts of earlier
iterations are never recomputed. Samples live in sidecars ``viz/out/snapshots/<id>/<pid>.npz``.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import string
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from . import __version__, io, schemas
from . import predictions as predictions_mod
from .errors import FormError, Refused, SnapshotAltered, SnapshotError, SnapshotMissing, ValidationError
from .forms.base import fmt
from .products import ProductSet

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
VERDICT_ORDER = ("unexpected", "worse", "improved", "as_expected", "unchanged", "watch", "unknown")
RECORD_FIELDS = ("id", "opened", "closed", "step", "question", "hypothesis", "targets", "predictions", "config_files",
                 "config_digest", "code_digest", "inputs", "executor", "reason", "failing_checks", "snapshot_sha256", "baseline", "baseline_history")
#: written only when non-empty, read as empty when absent (ledgers older than step 3). ``failing_checks`` (step 4, C18): the checks that
#: failed in the newest build of an iteration that was closed with ``--with-failing-checks``: ``[{check, where}]``
OPTIONAL_FIELDS = {"predictions": dict, "failing_checks": list}
#: the keys of a snapshot that hold a time; ``values_sha256`` is computed without them (and without itself)
TIME_FIELDS = ("built_at", "opened", "closed", "at")


# --------------------------------------------------------------------------------------------------------------
# the ledger

def load_iterations(project) -> List[dict]:
    path = project.iterations_path
    if not path.is_file():
        return []
    data = io.read_yaml(path)
    data = [] if data is None else data
    schemas.validate("iterations", data, path)
    seen = set()
    for rec in data:
        if rec["id"] in seen:
            raise ValidationError(f"{path}: item '{rec['id']}': field 'id': duplicate iteration id")
        seen.add(rec["id"])
        for key, kind in OPTIONAL_FIELDS.items():
            rec.setdefault(key, kind())
    return data


def save_iterations(project, records: List[dict]) -> None:
    io.write_yaml(project.iterations_path, [{k: r[k] for k in RECORD_FIELDS if k not in OPTIONAL_FIELDS or r.get(k)} for r in records])


def find_record(records: List[dict], iid: str) -> dict:
    for r in records:
        if r["id"] == iid:
            return r
    raise Refused(f"no iteration '{iid}' (known: {', '.join(r['id'] for r in records) or 'none'})")


def open_record(records: List[dict]) -> Optional[dict]:
    opens = [r for r in records if r["closed"] is None]
    return opens[0] if opens else None


def closed_before(records: List[dict], iid: str) -> List[dict]:
    """Closed iterations that precede ``iid`` in the ledger, oldest first (ledger order is open order)."""
    out = []
    for r in records:
        if r["id"] == iid:
            break
        if r["closed"] is not None:
            out.append(r)
    return out


def baseline_record(records: List[dict]) -> Optional[dict]:
    for r in records:
        if r["baseline"]:
            return r
    return None


def default_target_record(records: List[dict]) -> Optional[dict]:
    """The iteration a command acts on by default: the open one, else the newest closed one."""
    return open_record(records) or (records[-1] if records else None)


# --------------------------------------------------------------------------------------------------------------
# digests

def resolve_config(project, given: str) -> Path:
    p = Path(given)
    candidates = [p] if p.is_absolute() else [Path.cwd() / p, project.root / p]
    for c in candidates:
        if c.is_file():
            return c
    raise Refused(f"config file {given!r} not found (looked in: {', '.join(str(c.parent) for c in candidates)})")


def config_digest(project, config_files: List[str]) -> str:
    """sha256 of the sorted content hashes of the config files; the paths do not matter."""
    return io.sha256_lines(sorted(io.sha256_file(resolve_config(project, f)) for f in config_files))


def default_id(records: List[dict]) -> str:
    """``YYYY-MM-DD-<a..z>``: the first letter not yet used today."""
    day = io.today()
    used = {r["id"] for r in records}
    for letter in string.ascii_lowercase:
        if f"{day}-{letter}" not in used:
            return f"{day}-{letter}"
    raise Refused(f"all 26 default ids of {day} are taken; pass --id")


# --------------------------------------------------------------------------------------------------------------
# open / close / lock

def check_step(project, step: Optional[str]) -> None:
    """C30: an iteration names a step of the project's steps ledger, when the project has one (a ledger with at least one record). The message
    lists the step ids it holds; a project with no steps ledger names any step, or none."""
    if step is None:
        return
    from . import steps as steps_mod

    known = sorted(r["id"] for r in steps_mod.load_steps(project))
    if known and step not in known:
        shown = ", ".join(known[:40]) + (f" ... and {len(known) - 40} more" if len(known) > 40 else "")
        raise Refused(f"--step {step!r} is not a step of the steps ledger; it holds: {shown} (viz ledger list shows them, viz ledger open adds one)")


def open_iteration(project, hypothesis: str, *, iid: Optional[str] = None, step: Optional[str] = None,
                   question: Optional[str] = None, targets=(), config_files=(), executor: Optional[str] = None,
                   watch=None, predictions: Optional[Dict[str, str]] = None) -> dict:
    records = load_iterations(project)
    current = open_record(records)
    if current is not None:
        raise Refused(f"iteration '{current['id']}' is still open; close it (viz iter close --reason ...) before opening another")
    if not hypothesis or not hypothesis.strip():
        raise Refused("an iteration needs a hypothesis: what was changed and why")
    iid = iid or default_id(records)
    if not ID_RE.match(iid):
        raise Refused(f"invalid iteration id {iid!r}: letters, digits, '_', '.', '-' (not starting with '.' or '-')")
    if any(r["id"] == iid for r in records):
        raise Refused(f"iteration '{iid}' already exists")
    check_step(project, step)
    targets = list(dict.fromkeys(t for t in targets if t))
    if watch is not None:
        unknown = [t for t in targets if t not in watch.by_id]
        if unknown:
            raise Refused(f"targets {unknown} are not in the watch list")
    predictions = predictions_mod.validate(predictions or {}, targets, watch)
    config_files = list(config_files)
    record = {
        "id": iid,
        "opened": io.now_iso(),
        "closed": None,
        "step": step,
        "question": question,
        "hypothesis": hypothesis.strip(),
        "targets": targets,
        "predictions": predictions,
        "config_files": config_files,
        "config_digest": config_digest(project, config_files),
        "code_digest": project.code_digest(),
        "inputs": {},
        "executor": executor,
        "reason": None,
        "snapshot_sha256": None,
        "baseline": False,
        "baseline_history": [],
    }
    records.append(record)
    save_iterations(project, records)
    return record


def update_open_record(project, iid: str, **changes) -> dict:
    """Update fields of the open iteration's record (digests and inputs are refreshed at every build)."""
    records = load_iterations(project)
    rec = find_record(records, iid)
    if rec["closed"] is not None:
        raise Refused(f"iteration '{iid}' is closed; its record is append-only")
    rec.update(changes)
    save_iterations(project, records)
    return rec


def snapshot_path(project, iid: str) -> Path:
    return project.snapshots_dir / f"{iid}.json"


def _without_times(obj):
    if isinstance(obj, dict):
        return {k: _without_times(v) for k, v in obj.items() if k not in TIME_FIELDS and k != "values_sha256"}
    if isinstance(obj, list):
        return [_without_times(v) for v in obj]
    return obj


def values_digest(data: dict) -> str:
    """The sha256 of a snapshot's canonical JSON without any time field (``built_at``, ``opened``, ``closed``, ``at``) and without
    ``values_sha256`` itself (step 3-0, C6). Two independent runs that computed the same values give the same digest, whenever and
    wherever they ran; the file's own sha256 (recorded when an iteration closes) still guards the bytes."""
    text = json.dumps(_without_times(data), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def snapshot_values_sha256(path) -> Optional[str]:
    """The ``values_sha256`` of the snapshot file at ``path`` (computed from its content), or None when there is no such file."""
    path = Path(path)
    if not path.is_file():
        return None
    return values_digest(json.loads(path.read_text(encoding="utf-8")))


def sidecar_dir(project, iid: str) -> Path:
    return project.snapshots_dir / iid


def newest_failing_checks(project, iid: str) -> List[dict]:
    """``[{check, where}]``: the checks that failed in the newest build of iteration ``iid`` (the scorecard of that build says), else []."""
    path = project.out_dir / "scorecard.json"
    if not path.is_file():
        return []
    card = json.loads(io.read_text_input(path))
    if card["header"]["iteration"] != iid:
        return []
    return [{"check": c["check"], "where": c["where"]} for c in card.get("checks", []) if c["severity"] == "fail"]


def failing_text(failing: List[dict]) -> str:
    """``non_finite on parameter noise_level``, joined with ``; ``."""
    return "; ".join(f"{c['check']} on {c['where']}" for c in failing)


def close_iteration(project, reason: str, *, products=None, with_failing_checks: bool = False) -> dict:
    """Close the open iteration. With ``products`` (the project's declared products, as ``viz iter close`` passes them) it first
    checks that the products still equal the hashes the snapshot recorded, and refuses if not (step 3-0, C8); what is kept after
    the close is ``history.keep_iteration``'s business. An iteration whose newest build failed a check is not closed silently (step 4,
    C18): it is refused unless ``with_failing_checks``, and then the failing checks (name and place) are in the close record."""
    records = load_iterations(project)
    rec = open_record(records)
    if rec is None:
        raise Refused("no iteration is open")
    if not reason or not reason.strip():
        raise Refused("closing an iteration needs a reason: why the verdicts came out as they did")
    snap = snapshot_path(project, rec["id"])
    if not snap.is_file():
        raise Refused(f"iteration '{rec['id']}' has not been built; run viz build first (a build with unknown values counts)")
    if products is not None:
        from . import history

        history.check_products_unchanged(project, products, json.loads(io.read_text_input(snap)), rec["id"])
    failing = newest_failing_checks(project, rec["id"])
    if failing and not with_failing_checks:
        raise Refused(f"the newest build of '{rec['id']}' failed a check ({failing_text(failing)}): fix it and build again, or close the iteration "
                      "anyway with --with-failing-checks (the close record then keeps the failing checks)")
    sha = io.sha256_file(snap)
    os.chmod(snap, 0o444)
    sdir = sidecar_dir(project, rec["id"])
    if sdir.is_dir():
        for f in sdir.iterdir():
            os.chmod(f, 0o444)
    rec["closed"] = io.now_iso()
    rec["reason"] = reason.strip()
    rec["failing_checks"] = failing
    rec["snapshot_sha256"] = sha
    save_iterations(project, records)
    return rec


def lock_baseline(project, iid: str) -> dict:
    records = load_iterations(project)
    rec = find_record(records, iid)
    if rec["closed"] is None:
        raise Refused(f"iteration '{iid}' is still open; only a closed iteration can be the baseline")
    if rec["baseline"]:
        raise Refused(f"iteration '{iid}' is already the locked baseline")
    old = baseline_record(records)
    history = []
    if old is not None:
        old["baseline"] = False
        history = list(old["baseline_history"]) + [old["id"]]
    rec["baseline"] = True
    rec["baseline_history"] = history
    save_iterations(project, records)
    return rec


# --------------------------------------------------------------------------------------------------------------
# snapshots

class Snapshot:
    """A snapshot read from disk (verified when its iteration is closed)."""

    def __init__(self, project, record: dict, data: dict):
        self.project = project
        self.record = record
        self.data = data
        self.id = record["id"]
        self.params: Dict[str, dict] = data["parameters"]

    def __contains__(self, pid: str) -> bool:
        return pid in self.params

    @property
    def values_sha256(self) -> str:
        """The time-free digest of this snapshot's values (stored by builds since step 3, computed for older ones)."""
        return self.data.get("values_sha256") or values_digest(self.data)

    def entry(self, pid: str) -> dict:
        return self.params[pid]

    def has_value(self, pid: str) -> bool:
        """A value was stored (also for a parameter whose verdict is unknown because its comparison or expectation failed)."""
        return pid in self.params and self.params[pid]["value"] is not None

    def known(self, pid: str) -> bool:
        """A known value, whatever its verdict: a value extracted under rule 1b or 1c still counts, so the newest closed
        iteration that has one is the previous (P) of the parameter. (Skipping them kept a rebinned curve unknown for ever.)"""
        return self.has_value(pid)

    def value(self, pid: str, form):
        """The parameter's value dict as the form reads it back (samples from their sidecar), or None."""
        raw = self.params[pid]["value"]
        return None if raw is None else form.from_json(raw, sidecar_dir(self.project, self.id))

    def display(self, pid: str, form) -> str:
        """The stored value as ``form`` shows it; "unknown" when no value was stored; "(stored as X)" when the stored value
        is not of that form (the parameter changed form since). A damaged sidecar is not hidden: it raises."""
        if not self.has_value(pid):
            return "unknown"
        try:
            return form.display(self.value(pid, form))
        except SnapshotError:
            raise
        except FormError:
            return f"(stored as {self.params[pid]['form']})"

    def summary(self, pid: str, form) -> Optional[float]:
        """The form's one-number summary of the stored value, None if there is none or it is not of that form."""
        if not self.has_value(pid):
            return None
        try:
            return form.summary(self.value(pid, form))
        except SnapshotError:
            raise
        except FormError:
            return None

    def d(self, pid: str) -> Optional[float]:
        return io.dec_float(self.params[pid]["d"])

    def residuals(self, pid: str) -> Optional[dict]:
        """The stored residual statistics of a curve parameter, or None."""
        return self.params[pid].get("residuals") if pid in self.params else None

    def within(self, pid: str) -> Optional[bool]:
        return self.params[pid]["within"]


def load_snapshot(project, record: dict) -> Snapshot:
    """Read a snapshot. A closed iteration's snapshot must still have the sha256 recorded when it closed."""
    path = snapshot_path(project, record["id"])
    if not path.is_file():
        where = project.rel(path)
        if record["closed"] is not None:
            raise SnapshotMissing(f"the snapshot of the closed iteration '{record['id']}' is missing ({where}); it was deleted")
        raise SnapshotMissing(f"iteration '{record['id']}' has no snapshot ({where}); it was never built")
    if record["closed"] is not None:
        actual = io.sha256_file(path)
        if actual != record["snapshot_sha256"]:
            raise SnapshotAltered(
                f"snapshot of iteration '{record['id']}' was altered after the iteration closed: "
                f"sha256 {actual[:12]}... does not match the recorded {str(record['snapshot_sha256'])[:12]}... ({project.rel(path)})"
            )
    try:
        data = json.loads(io.read_text_input(path))
    except json.JSONDecodeError as exc:
        raise SnapshotError(f"{path}: not valid JSON: {exc}") from None
    schemas.validate("snapshot", data, path)
    if data["iteration"] != record["id"]:
        raise SnapshotError(f"{path}: the snapshot says it is iteration '{data['iteration']}', the ledger says '{record['id']}'")
    return Snapshot(project, record, data)


def encode_change(change) -> Optional[dict]:
    if change is None:
        return None
    return {"significant": bool(change.significant), "statistic": io.enc_float(change.statistic),
            "stat_kind": change.stat_kind, "direction": change.direction}


def sealed_in_newest_snapshot(project, records: List[dict], iid: str) -> Dict[str, str]:
    """C37: the products the newest snapshot before a build of iteration ``iid`` recorded as sealed (``{product id: step}``): the draft of ``iid``
    itself when an earlier build of it left one (the build is about to write over it), else the newest closed iteration's. A snapshot that
    recorded none gives ``{}``. Read as plain JSON: a snapshot that cannot be read has recorded nothing."""
    path = snapshot_path(project, iid)
    if not path.is_file():
        earlier = closed_before(records, iid)
        path = snapshot_path(project, earlier[-1]["id"]) if earlier else None
    if path is None or not path.is_file():
        return {}
    try:
        data = json.loads(io.read_text_input(path))
    except (OSError, ValueError):
        return {}
    sealed = data.get("sealed") if isinstance(data, dict) else None
    return {str(k): str(v) for k, v in sealed.items()} if isinstance(sealed, dict) else {}


def write_snapshot(project, iid: str, *, built_at: str, config_digest: Optional[str], code_digest: Optional[str],
                   inputs: Dict[str, Optional[str]], entries: Dict[str, dict],
                   product_hashes: Optional[Dict[str, Optional[str]]] = None, sealed: Optional[Dict[str, str]] = None) -> dict:
    """Write the draft snapshot of an open iteration.

    ``product_hashes`` is the sha256 of every declared product when the build ran (``viz iter close`` checks that the products
    still equal them, C8); ``inputs`` stays what the verdict engine compares, the products with role input. ``sealed`` names the products
    that were sealed (a blinded product is never hashed: its hash is null) with the step that lifts the seal; the key is written only when
    there is one, so a project without a sealed product has the snapshots it always had.

    ``entries[pid]`` has ``form`` (the form object), ``value`` (value dict or None), ``within``, ``d``, ``verdict``,
    ``reason``, ``detail``, ``change`` (a Change or None), ``prev_iteration`` and ``eye`` (list of dicts).
    The JSON is written last, so an interrupted build leaves no snapshot to close.
    """
    path = snapshot_path(project, iid)
    sdir = sidecar_dir(project, iid)
    if path.is_file():
        os.chmod(path, 0o644)
        path.unlink()
    if sdir.is_dir():
        for f in sdir.iterdir():
            f.unlink()
    params = {}
    for pid, e in entries.items():
        value = e["value"]
        params[pid] = {
            "form": e["form"].name,
            "value": None if value is None else e["form"].to_json(value, sdir, pid),
            "within": e["within"],
            "d": None if e["d"] is None else io.enc_float(e["d"]),
            "verdict": e["verdict"],
            "reason": e["reason"],
            "detail": e["detail"],
            "change": encode_change(e["change"]),
            "prev_iteration": e["prev_iteration"],
            "eye": e["eye"],
        }
        if e.get("residuals") is not None:
            params[pid]["residuals"] = e["residuals"]
    snap = {
        "iteration": iid,
        "built_at": built_at,
        "tools_version": __version__,
        "project": project.name,
        "config_digest": config_digest,
        "code_digest": code_digest,
        "inputs": inputs,
        "parameters": params,
    }
    if product_hashes is not None:
        snap["product_hashes"] = product_hashes
    if sealed:
        snap["sealed"] = dict(sealed)
    snap["values_sha256"] = values_digest(json.loads(io.dumps_json(snap)))
    schemas.validate("snapshot", json.loads(io.dumps_json(snap)), path)
    io.write_json(path, snap)
    return snap


# --------------------------------------------------------------------------------------------------------------
# listing

def verdict_counts(snapshot: Snapshot) -> Dict[str, int]:
    counts = {v: 0 for v in VERDICT_ORDER}
    for e in snapshot.params.values():
        counts[e["verdict"]] += 1
    return counts


def counts_text(counts: Dict[str, int]) -> str:
    return " ".join(f"{k}={counts[k]}" for k in VERDICT_ORDER if counts[k]) or "none"


# --------------------------------------------------------------------------------------------------------------
# reproduce

def compare_json(old: Any, new: Any, path: str = "") -> tuple:
    """(max deviation, note). Integers and strings exactly; floats within 1e-9 * max(1, |old|); lists elementwise.

    ``note`` is None when the values agree, else a short description of the first structural difference or the
    deviation that exceeds the tolerance.
    """
    if isinstance(old, dict) and isinstance(new, dict):
        if set(old) != set(new):
            return math.inf, f"{path or 'value'}: fields differ ({sorted(set(old) ^ set(new))})"
        worst, note = 0.0, None
        for k in old:
            dev, n = compare_json(old[k], new[k], f"{path}.{k}" if path else k)
            if n and note is None:
                note = n
            worst = max(worst, dev)
        return worst, note
    if isinstance(old, (list, tuple)) and isinstance(new, (list, tuple)):
        if len(old) != len(new):
            return math.inf, f"{path or 'value'}: length {len(old)} became {len(new)}"
        worst, note = 0.0, None
        for i, (a, b) in enumerate(zip(old, new)):
            dev, n = compare_json(a, b, f"{path}[{i}]")
            if n and note is None:
                note = n
            worst = max(worst, dev)
        return worst, note
    if isinstance(old, bool) or isinstance(new, bool) or isinstance(old, str) or isinstance(new, str) or old is None or new is None:
        same = old == new and isinstance(old, bool) == isinstance(new, bool)  # True is not 1
        return (0.0, None) if same else (math.inf, f"{path or 'value'}: {old!r} became {new!r}")
    if isinstance(old, int) and isinstance(new, int):
        return (0.0, None) if old == new else (abs(new - old), f"{path or 'value'}: integer {old} became {new}")
    dev = abs(float(new) - float(old))
    if dev <= 1e-9 * max(1.0, abs(float(old))):
        return dev, None
    return dev, f"{path or 'value'}: {old!r} became {new!r}"


def _sample_to_json(value: dict) -> dict:
    return {"values": np.sort(np.asarray(value["values"], dtype=float)).tolist()}


def comparable(form, value: dict) -> dict:
    """A value dict as plain JSON data for comparison (samples are sorted)."""
    if form.name == "sample":
        return _sample_to_json(value)
    return json.loads(io.dumps_json(form.to_json(value, None, "_")))


def reproduce(project, watch, products, record: dict, products_root: Optional[str] = None) -> List[tuple]:
    """Recompute every parameter from the products found at ``products_root`` and compare with the snapshot.

    Returns ``[(pid, reproduced: bool, text)]`` in watch-list order (then any snapshot-only parameters). Writes nothing.
    """
    from .build import extract_with_residuals

    snap = load_snapshot(project, record)
    ps = ProductSet.for_project(project, products, project.products_root(products_root))
    ex, _, _ = extract_with_residuals(project, watch, ps)
    out: List[tuple] = []
    for p in watch:
        if p.id not in snap:
            out.append((p.id, False, f"differs: the parameter is not in the snapshot of '{record['id']}'"))
            continue
        if p.how.get("reader") == "process":  # it reads the ledgers as they are now, which move on by design
            out.append((p.id, True, "not re-derived: a process statistic reads the ledgers as they are now"))
            continue
        old_known = snap.has_value(p.id)
        new_known = p.id in ex.values
        if not old_known and not new_known:
            out.append((p.id, True, "reproduced (unknown in both)"))
        elif old_known != new_known:
            what = f"now unknown: {ex.errors[p.id]}" if old_known else "the snapshot has no value but one was read now"
            out.append((p.id, False, f"differs: {what}"))
        else:
            try:
                old = comparable(p.form, snap.value(p.id, p.form))
            except SnapshotError:
                raise
            except FormError as exc:
                out.append((p.id, False, f"differs: the stored value is not a {p.form_name} ({exc})"))
                continue
            new = comparable(p.form, ex.values[p.id])
            dev, note = compare_json(old, new)
            if note is None:
                out.append((p.id, True, "reproduced"))
            else:
                out.append((p.id, False, f"differs: max deviation {fmt(dev)} ({note})"))
    for pid in snap.params:
        if pid not in watch.by_id:
            out.append((pid, False, "differs: the parameter is no longer in the watch list"))
    return out
