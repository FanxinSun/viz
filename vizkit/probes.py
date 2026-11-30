"""Probes and scans (plan F3; step 3-1).

A project declares a probe in ``viz/probes.yaml``: one knob, the values it takes, the parameters to compute at each value, and the
command that does one run::

    - id: cut_scan
      knob: cut                       # a name, for labels
      values: [0.5, 0.8, 1.0, 1.2, 1.5]
      current: 1.0                    # optional: the knob's value in the current configuration
      params: [sel_eff, events_lost]
      runner: "python3 generate.py --config configs/it4.yaml --set cut={value} --out {out}"
      timeout_s: 120                  # required, per value; no default

``viz probe run <id> --yes`` runs the command once per value and nothing else: ``{value}`` and ``{out}`` (the directory
``viz/out/probes/<id>/<value>/``) are substituted into the words of the command line, which is split like a shell would split it and
run **without a shell**, from the project root, with the timeout. It then extracts the listed parameters from ``{out}`` (the products
root overridden), evaluates their expectations, and appends one record to ``viz/ledger/probes/<id>.yaml``. A run that fails (a
non-zero exit, a timeout, a parameter that cannot be extracted) is recorded as such and the scan goes on. Without ``--yes`` the
command only says what it would run: running a command is a compute decision (the compute rules of the projects apply).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from . import build, io, schemas
from .errors import Refused, ValidationError, VizError
from .figures.common import band_geometry
from .forms.base import plots_value
from .products import ProductSet

OK, FAILED, TIMEOUT = "ok", "failed", "timeout"


@dataclass(frozen=True)
class Probe:
    id: str
    knob: str
    values: tuple
    current: Optional[object]
    params: tuple
    runner: str
    timeout_s: float


def value_text(v) -> str:
    """The text of a knob value in a path and a command: ``0.5``, ``1.0``, ``fast``."""
    return str(v)


def numeric(values) -> bool:
    return all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values)


# --------------------------------------------------------------------------------------------------------------
# the declaration

def load_probes(project, watch) -> List[Probe]:
    """The probes of ``viz/probes.yaml`` (none when the file is absent), validated against the watch list."""
    path = project.probes_path
    if not path.is_file():
        return []
    data = io.read_yaml(path)
    data = [] if data is None else data
    schemas.validate("probes", data, path)
    seen, out = set(), []
    for item in data:
        pid = item["id"]
        if pid in seen:
            raise ValidationError(f"{path}: item '{pid}': field 'id': duplicate probe id")
        seen.add(pid)
        unknown = [q for q in item["params"] if q not in watch.by_id]
        if unknown:
            raise ValidationError(f"{path}: item '{pid}': field 'params': {unknown} are not in the watch list")
        for needed in ("{value}", "{out}"):
            if needed not in item["runner"]:
                raise ValidationError(f"{path}: item '{pid}': field 'runner': the command must contain {needed}")
        texts = [value_text(v) for v in item["values"]]
        if len(set(texts)) != len(texts):
            raise ValidationError(f"{path}: item '{pid}': field 'values': a value is listed twice ({', '.join(texts)})")
        try:
            shlex.split(item["runner"])
        except ValueError as exc:
            raise ValidationError(f"{path}: item '{pid}': field 'runner': {exc}") from None
        out.append(Probe(id=pid, knob=item["knob"], values=tuple(item["values"]), current=item.get("current"),
                         params=tuple(item["params"]), runner=item["runner"], timeout_s=float(item["timeout_s"])))
    return out


def find_probe(project, watch, pid: str) -> Probe:
    probes = load_probes(project, watch)
    for p in probes:
        if p.id == pid:
            return p
    raise Refused(f"no probe '{pid}' (declared in {project.rel(project.probes_path)}: {', '.join(p.id for p in probes) or 'none'})")


# --------------------------------------------------------------------------------------------------------------
# one run

def directory_names(probe: Probe) -> Dict[str, str]:
    """``{value text: directory name}``: the text with every character outside ``A-Za-z0-9._+-`` replaced, never empty, never starting
    with a dot, and distinct from the others."""
    names: Dict[str, str] = {}
    for v in probe.values:
        text = value_text(v)
        name = re.sub(r"[^A-Za-z0-9._+-]", "_", text)
        if not name or name.startswith("."):
            name = "v_" + name
        base, k = name, 1
        while name in names.values():
            k += 1
            name = f"{base}-{k}"
        names[text] = name
    return names


def command_line(project, probe: Probe, v, out_rel: str) -> List[str]:
    """The words of one run: the runner split first, then ``{value}`` and ``{out}`` substituted inside each word, so that a value
    with a space or a quote stays one word and nothing is ever interpreted by a shell."""
    words = [w.replace("{value}", value_text(v)).replace("{out}", out_rel) for w in shlex.split(probe.runner)]
    for w in words:
        if "/" in w or w.startswith("~"):
            path = Path(os.path.expanduser(w))
            io.guard_input_path(path if path.is_absolute() else project.root / path)  # nothing under a forbidden root
    return words


def _last_line(text: str, limit: int = 300) -> str:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    return (lines[-1] if lines else "")[:limit]


def _run_command(project, argv: List[str], timeout_s: float) -> dict:
    t0 = time.monotonic()
    try:
        done = subprocess.run(argv, cwd=project.root, capture_output=True, text=True, timeout=timeout_s, check=False)
    except subprocess.TimeoutExpired:
        return {"status": TIMEOUT, "exit_code": None, "seconds": round(time.monotonic() - t0, 2), "error": f"timed out after {timeout_s:g} s"}
    except OSError as exc:  # the program is not there, or may not be run
        return {"status": FAILED, "exit_code": None, "seconds": round(time.monotonic() - t0, 2), "error": f"cannot run {argv[0]!r}: {exc}"}
    seconds = round(time.monotonic() - t0, 2)
    if done.returncode != 0:
        why = _last_line(done.stderr) or _last_line(done.stdout) or "no output"
        return {"status": FAILED, "exit_code": done.returncode, "seconds": seconds, "error": f"exit {done.returncode}: {why}"}
    return {"status": OK, "exit_code": 0, "seconds": seconds, "error": None}


def _enc(x) -> Optional[object]:
    """A number for the ledger: None for None or NaN, the strings 'inf' / '-inf' for infinities."""
    if x is None:
        return None
    x = float(x)
    return None if x != x else io.enc_float(x)


def _extract(project, products, watch, probe: Probe, out_dir: Path, expectation: dict) -> Dict[str, dict]:
    """The listed parameters, extracted from ``out_dir`` with their expectations evaluated (``expectation`` collects what to shade)."""
    ps = ProductSet.for_project(project, products, out_dir)
    ex, expectations, evaluate = build.extract_with_residuals(project, watch, ps)
    found: Dict[str, dict] = {}
    for pid in probe.params:
        p = watch.by_id[pid]
        if pid not in ex.values:
            found[pid] = {"value": None, "unc": None, "display": None, "within": None, "d": None, "detail": None,
                          "error": ex.errors.get(pid, "no value was extracted")}
            continue
        value = ex.values[pid]
        expect, expect_error = expectations[pid] if pid in expectations else evaluate(p, value, ex.ctx)
        scalar = plots_value(p)
        if expect is not None and expectation[pid]["draw"] is None:
            lo, hi, kind, _ = band_geometry(p, expect, scalar)
            expectation[pid] = {"draw": kind, "lo": _enc(lo), "hi": _enc(hi), "expected": expect.ref_display}
        found[pid] = {
            "value": _enc(p.form.summary(value)) if scalar else None,
            "unc": _enc(value.get("unc")) if scalar and isinstance(value, dict) and value.get("unc") is not None else None,
            "display": p.form.display(value),
            "within": None if expect is None else expect.within,
            "d": None if expect is None else _enc(expect.d),
            "detail": (expect.detail if expect is not None else expect_error),
            "error": None,
        }
    return found


def run_probe(project, products, watch, probe: Probe) -> dict:
    """Run the scan: every value, in the order given. Appends the record to the probe's ledger and returns it."""
    names = directory_names(probe)
    commands = {}
    for v in probe.values:  # every command is checked before the first one runs
        out_rel = f"{project.rel(project.probes_dir / probe.id / names[value_text(v)])}/"
        commands[value_text(v)] = (out_rel, command_line(project, probe, v, out_rel))
    scan_dir = project.probes_dir / probe.id
    if scan_dir.exists():
        shutil.rmtree(scan_dir)  # a scan starts from empty directories: the earlier runs are in the ledger
    expectation = {pid: {"draw": None, "lo": None, "hi": None, "expected": None} for pid in probe.params}
    runs = []
    for v in probe.values:
        out_rel, argv = commands[value_text(v)]
        out_dir = project.root / out_rel
        out_dir.mkdir(parents=True, exist_ok=True)
        outcome = _run_command(project, argv, probe.timeout_s)
        params: Dict[str, dict] = {}
        if outcome["status"] == OK:
            try:
                params = _extract(project, products, watch, probe, out_dir, expectation)
            except VizError as exc:  # reading the products failed as a whole
                outcome = dict(outcome, status=FAILED, error=f"the products could not be read: {exc}")
        runs.append({"value": v, "out": out_rel.rstrip("/"), **outcome, "params": params})
    record = {"run_at": io.now_iso(), "code_digest": project.code_digest(products), "runner": probe.runner, "knob": probe.knob,
              "current": probe.current, "params": list(probe.params), "expectation": expectation, "values": runs}
    append_run(project, probe.id, record)
    return record


# --------------------------------------------------------------------------------------------------------------
# the digest of a run record

#: the keys of a run record that hold a time: when it ran, and how long each value took
TIME_KEYS = ("run_at", "seconds")


def _without_times(obj):
    if isinstance(obj, dict):
        return {k: _without_times(v) for k, v in obj.items() if k not in TIME_KEYS}
    if isinstance(obj, list):
        return [_without_times(v) for v in obj]
    return obj


def record_digest(record: dict) -> str:
    """The sha256 of a run record's canonical JSON without any time (when it ran, how long each value took), as C6 does for snapshots
    (step 4-0, C19): two runs that gave the same values give the same digest, and so the same F3 card."""
    text = json.dumps(_without_times(record), sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------------------------------------------
# the ledger

def ledger_path(project, pid: str) -> Path:
    return project.probe_ledger_dir / f"{pid}.yaml"


def load_runs(project, pid: str) -> List[dict]:
    path = ledger_path(project, pid)
    if not path.is_file():
        return []
    data = io.read_yaml(path)
    data = [] if data is None else data
    schemas.validate("probe_runs", data, path)
    return data


def append_run(project, pid: str, record: dict) -> None:
    runs = load_runs(project, pid)
    runs.append(record)
    schemas.validate("probe_runs", io.plain(runs), ledger_path(project, pid))
    io.write_yaml(ledger_path(project, pid), runs)


def last_run(project, pid: str) -> Optional[dict]:
    runs = load_runs(project, pid)
    return runs[-1] if runs else None


def outside_values(record: dict) -> List[tuple]:
    """``[(knob value, parameter id, detail)]`` where a parameter is outside its expectation in a record, in scan order."""
    return [(v["value"], pid, e["detail"]) for v in record["values"] for pid, e in v["params"].items() if e["within"] is False]


def failed_values(record: dict) -> List[tuple]:
    """``[(knob value, why)]`` of the runs that failed, timed out or whose parameters could not be extracted."""
    out = []
    for v in record["values"]:
        if v["status"] != OK:
            out.append((v["value"], v["error"]))
        else:
            out += [(v["value"], f"{pid}: {e['error']}") for pid, e in v["params"].items() if e["error"]]
    return out


def exit_code(record: dict) -> int:
    """2 when any run failed or any parameter could not be extracted (the scan itself went on), else 0."""
    return 2 if failed_values(record) else 0


# --------------------------------------------------------------------------------------------------------------
# text

def summary_text(probe: Probe, record: Optional[dict]) -> str:
    if record is None:
        return "never run"
    n_ok = sum(1 for v in record["values"] if v["status"] == OK and not any(e["error"] for e in v["params"].values()))
    out = len(outside_values(record))
    return f"{record['run_at']}: {n_ok} of {len(record['values'])} runs ok" + (f", {out} parameter value{'s' if out != 1 else ''} outside" if out else "")


def show_text(probe: Probe, record: dict) -> str:
    """The latest run as a table: one row per knob value, one column per parameter."""
    from .text import table

    header = [probe.knob, "status"] + list(probe.params)
    rows = []
    for v in record["values"]:
        cells = [value_text(v["value"]) + (" (current)" if probe.current is not None and v["value"] == probe.current else ""), v["status"]]
        for pid in probe.params:
            e = v["params"].get(pid)
            if e is None:
                cells.append("—")
            elif e["error"]:
                cells.append(f"unknown: {e['error']}")
            else:
                d = io.dec_float(e["d"])
                where = "" if e["within"] is None else (" inside" if e["within"] else " OUTSIDE")
                shown = e["display"] if e["display"] is not None else "—"
                cells.append(f"{shown} (d {'inf' if d == float('inf') else format(d, '.3g')}{where})" if d is not None else f"{shown}{where}")
        rows.append(cells)
    lines = [f"probe {probe.id}: run at {record['run_at']}, code {record['code_digest']}", f"runner: {record['runner']}", table(header, rows)]
    for value, why in failed_values(record):
        lines.append(f"failed at {value_text(value)}: {why}")
    return "\n".join(lines)
