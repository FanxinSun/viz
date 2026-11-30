"""Drives the synthetic project through bin/viz in a temporary copy: the five iterations of sub-plan 1-7, the sixth of 3-5 and the probe.

    run = SyntheticRun(some_empty_directory)
    run.run_all()          # it1 ... it5, with the eye verdicts at it2 and the baseline lock after it2; it6 (left open); the probe cut_scan
    run.cards["it3"]       # the parsed scorecard.json of the (last) build of it3
    run.mds["it3"]         # its SCORECARD.md
    run.build_codes        # {"it1": [0], "it2": [0, 0], "it3": [2], ..., "it6": [3]}
    run.status_md["it6"]   # the STATUS.md of the (last) build of it6; run.status_json["it6"] its status.json (parsed)
    run.status_after_probe_md   # the STATUS.md after the probe run (a command that writes a ledger refreshes it); run.status_after_probe_json
    run.blocker_records["it6"]  # the records of viz/ledger/blockers.yaml after that build
    run.probe_output, run.probe_ledger, run.probe_card   # `viz probe run cut_scan --yes`: the process, the ledger file, the F3 card
    run.figure_cards["it4"]   # {figure id: parsed card} of the (last) build of it4; run.figure_files["it4"] the file names
    run.blind_outputs["it3"]  # the CompletedProcess of `viz blind` at it3 (also "it4"); the sheets stay under viz/out/blind/
    run.figure_hashes["it5"]  # {file name: sha256} of the figures after the last build of it5; run.first_build_hashes after the first

    run.run_pdf()          # `viz pdf` at it6 (needs xelatex): run.pdf_output, run.pdf_path; pdf_run() is a copy of the shared run with that done

    python3 tests/synth_driver.py /tmp/viz-step4-demo    # builds the demo copy: the state after it6, the probe and `viz pdf`, in that directory

Every viz command of the run sees the frozen clock ``VIZ_NOW`` (``NOW``): the shipped blockers' ages (10 and 3 days) are exact against it.
"""

from __future__ import annotations

import argparse
import atexit
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import yaml

from common import SYNTHETIC, run_viz

PYTHON = "/usr/bin/python3"
NOW = "2026-11-11T09:00:00"  # the frozen clock (VIZ_NOW) of every viz command of the run
PLANTED_LEDGERS = ("steps.yaml", "questions.yaml", "blockers.yaml")  # the only files of viz/ledger that the example itself ships with
HIDDEN_STATE = ("it5", "it6")  # the iterations whose products are generated under SYNTH_HIDDEN_STATE=1

ITERATIONS = [
    dict(id="it1", hypothesis="first measurement", targets=[], step="s2"),
    dict(id="it2", hypothesis="improve the calibration and the cost", targets=["calib_offset", "cost_per_event"], step="s2"),
    dict(id="it3", hypothesis="tighten the selection", targets=["sel_eff"], step="s2"),
    dict(id="it4", hypothesis="fix the dropped events, new spectrum and fit model, add run 107",
         targets=["spectrum", "fit_corr", "events_lost", "flagged_runs"], step="s3"),
    dict(id="it5", hypothesis="re-run it4 for reproducibility", targets=[], step="s3"),
]  # (each names a step of the synthetic project's own steps ledger, C30: s2 is the third step, s3 the one sent back, s5 the open one)
IT6 = dict(id="it6", hypothesis="a corrupted noise product", targets=[], step="s5", question="Q3", executor="step 3 acceptance run", close=False)
ALL_ITERATIONS = ITERATIONS + [IT6]  # ITERATIONS stays the five of steps 1 and 2; it6 is left open: its build fails a check (exit 3)
REASONS = {
    "it1": "baseline measurement of the toy pipeline",
    "it2": "calibration and cost improved as intended; peak_width moved too, a side effect",
    "it3": "selection tightened, efficiency fell; the skim silently lost events and aux.json was not written",
    "it4": "events no longer lost; the spectrum and the fit correlation left their expectations",
    "it5": "re-run of it4: only repro_probe differs, so a hidden state is at work",
}


def ignore_run_artifacts(directory, names):
    """What a copy of examples/synthetic leaves out: bytecode, products, outputs, and every file of viz/ledger that a run in place may
    have left there except the three the example ships with."""
    skip = {n for n in names if n == "__pycache__" or n.startswith("work") or n == "out"}
    if Path(directory).name == "ledger":
        skip |= {n for n in names if n not in PLANTED_LEDGERS}
    return skip


def load_truth():
    """{param: {iteration: (verdict, reason)}} and the list of (param, iteration) eye disagreements."""
    doc = yaml.safe_load((SYNTHETIC / "expected_verdicts.yaml").read_text(encoding="utf-8"))
    truth = {p: {it: tuple(s.strip() for s in cell.split("/")) for it, cell in cells.items()} for p, cells in doc["verdicts"].items()}
    return truth, [(e["param"], e["iteration"]) for e in doc["eye_disagreements"]]


class SyntheticRun:
    def __init__(self, dest, name="synthetic"):
        """The project is ``dest/name``, or ``dest`` itself when ``name`` is empty (a directory that does not exist yet)."""
        self.dest = Path(dest) / name if name else Path(dest)
        shutil.copytree(SYNTHETIC, self.dest, ignore=ignore_run_artifacts)
        self.elapsed = None  # seconds the six iterations and the probe took
        self.build_codes = {}
        self.cards = {}
        self.mds = {}
        self.first_cards = {}  # the scorecard of the first build of it2, before the eye verdicts were recorded
        self.first_mds = {}
        self.figure_cards = {}  # iteration -> {figure id: card} of the (last) build of the iteration
        self.figure_files = {}  # iteration -> the sorted file names in viz/out/figures after that build
        self.blind_outputs = {}  # iteration -> CompletedProcess of `viz blind --iteration` at it3 and it4 (serves the sheet kept at the close)
        self.close_outputs = {}  # iteration -> CompletedProcess of `viz iter close`
        self.figure_hashes = {}  # iteration -> {file name: sha256} of viz/out/figures after the last build of the iteration
        self.figure_csv = {}  # iteration -> {figure id: the text of its csv} (to compare the blind figures with these)
        self.first_build_hashes = None  # the hashes of it5 after its first build; it5 is built a second time (the determinism check)
        self.rebuild_code = None  # and that build's exit code
        self.outputs = {}  # (iteration, label) -> CompletedProcess of the viz commands
        self.status_md = {}  # iteration -> STATUS.md after the (last) build of the iteration
        self.status_json = {}  # iteration -> status.json (parsed) after that build
        self.status_after_probe_md = self.status_after_probe_json = None  # STATUS.md and status.json after `viz probe run` (which refreshes the page, C21)
        self.blocker_records = {}  # iteration -> the records of viz/ledger/blockers.yaml after that build
        self.probe_output = self.probe_ledger = self.probe_card = None  # `viz probe run cut_scan --yes` (see run_probe)
        self.pdf_output = self.pdf_path = None  # `viz pdf` (see run_pdf)

    # ---- plumbing -----------------------------------------------------------------------------------------------
    def viz(self, *args, env=None):
        proc = run_viz(*args, cwd=self.dest, env={"VIZ_NOW": NOW, **(env or {})})
        return proc

    def generate(self, config, out="work", hidden=False):
        env = dict(os.environ)
        env.pop("SYNTH_HIDDEN_STATE", None)
        if hidden:
            env["SYNTH_HIDDEN_STATE"] = "1"
        proc = subprocess.run([PYTHON, "-P", "generate.py", "--config", f"configs/{config}.yaml", "--out", out],
                              cwd=self.dest, env=env, capture_output=True, text=True, check=False)
        if proc.returncode:
            raise RuntimeError(f"generate.py failed: {proc.stderr}")

    def read_card(self, iid):
        out = self.dest / "viz" / "out"
        self.cards[iid] = json.loads((out / "scorecard.json").read_text(encoding="utf-8"))
        self.mds[iid] = (out / "SCORECARD.md").read_text(encoding="utf-8")
        figures = out / "figures"
        names = sorted(p.name for p in figures.iterdir()) if figures.is_dir() else []
        self.figure_files[iid] = names
        self.figure_hashes[iid] = self.hash_figures()
        self.status_md[iid] = (out / "STATUS.md").read_text(encoding="utf-8")
        self.status_json[iid] = json.loads((out / "status.json").read_text(encoding="utf-8"))
        self.blocker_records[iid] = yaml.safe_load((self.dest / "viz" / "ledger" / "blockers.yaml").read_text(encoding="utf-8"))
        self.figure_cards[iid] = {}
        self.figure_csv[iid] = {}
        for name in names:
            if name.endswith(".json"):
                card = json.loads((figures / name).read_text(encoding="utf-8"))
                self.figure_cards[iid][card["id"]] = card
            elif name.endswith(".csv"):
                self.figure_csv[iid][name[:-4]] = (figures / name).read_text(encoding="utf-8")

    def hash_figures(self):
        figures = self.dest / "viz" / "out" / "figures"
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(figures.iterdir())} if figures.is_dir() else {}

    def must(self, proc, what):
        if proc.returncode != 0:
            raise RuntimeError(f"{what} failed ({proc.returncode}): {proc.stdout}{proc.stderr}")
        return proc

    # ---- the iterations ---------------------------------------------------------------------------------------------
    def run_iteration(self, spec):
        iid = spec["id"]
        self.generate(iid, hidden=(iid in HIDDEN_STATE))
        args = ["iter", "open", spec["hypothesis"], "--id", iid, "--step", spec["step"],
                "--question", spec.get("question", "does the toy pipeline behave?"), "--config", f"configs/{iid}.yaml",
                "--executor", spec.get("executor", "step 1 acceptance run")]
        if spec["targets"]:
            args += ["--targets", ",".join(spec["targets"])]
        self.must(self.viz(*args), f"open {iid}")
        self.build_codes[iid] = []
        proc = self.viz("build")
        self.build_codes[iid].append(proc.returncode)
        self.outputs[(iid, "build")] = proc
        if iid == "it2":
            self.read_card(iid)
            self.first_cards[iid], self.first_mds[iid] = self.cards[iid], self.mds[iid]
            # the eye looks before the computed verdict is read; then the build is repeated so the scorecard shows it
            self.must(self.viz("eye", "noise_level", "worse", "--by", "user (synthetic)", "--note", "the noise looks higher to me"), "eye 1")
            self.must(self.viz("eye", "calib_offset", "improved", "--by", "agent (synthetic)"), "eye 2")
            proc = self.viz("build")
            self.build_codes[iid].append(proc.returncode)
            self.outputs[(iid, "build2")] = proc
        self.read_card(iid)
        if iid == "it5":  # build the same open iteration a second time: the figures must come out byte for byte the same
            self.first_build_hashes = self.figure_hashes[iid]
            self.rebuild_code = self.viz("build").returncode
            self.read_card(iid)  # the scorecard, the cards and the hashes now are those of the last build
        if not spec.get("close", True):
            return  # it6: a build that fails a check is not closed; the iteration stays open
        self.close_outputs[iid] = self.must(self.viz("iter", "close", "--reason", REASONS[iid]), f"close {iid}")  # keeps the figures and the blind sheet
        if iid == "it2":
            self.must(self.viz("lock-baseline", "it2"), "lock-baseline it2")
        if iid in ("it3", "it4"):  # the sheet kept at the close is what `viz blind` serves, also later, when the products have moved on
            self.blind_outputs[iid] = self.must(self.viz("blind", "--iteration", iid), f"blind {iid}")

    def run_probe(self):
        """`viz probe run cut_scan --yes`: five runs of the generator at the knob values; the ledger record and the F3 figure."""
        self.probe_output = self.must(self.viz("probe", "run", "cut_scan", "--yes"), "probe run cut_scan")
        self.probe_ledger = yaml.safe_load((self.dest / "viz" / "ledger" / "probes" / "cut_scan.yaml").read_text(encoding="utf-8"))
        self.probe_card = json.loads((self.dest / "viz" / "out" / "probes" / "cut_scan" / "F3-cut_scan.json").read_text(encoding="utf-8"))
        self.status_after_probe_md = (self.dest / "viz" / "out" / "STATUS.md").read_text(encoding="utf-8")
        self.status_after_probe_json = json.loads((self.dest / "viz" / "out" / "status.json").read_text(encoding="utf-8"))

    def run_pdf(self):
        """`viz pdf` at the state the run is in (it6, after the probe): ``viz/out/snapshot.pdf`` from the status page, the scorecard and the
        figures on disk. Not part of ``run_all``: it needs xelatex, and most tests do not need the PDF."""
        self.pdf_output = self.must(self.viz("pdf"), "pdf")
        self.pdf_path = self.dest / "viz" / "out" / "snapshot.pdf"

    def run_all(self):
        t0 = time.time()
        for spec in ALL_ITERATIONS:
            self.run_iteration(spec)
        self.run_probe()
        self.elapsed = time.time() - t0
        return self

    # ---- views -------------------------------------------------------------------------------------------------
    def cell(self, param, iid):
        row = {r["id"]: r for r in self.cards[iid]["parameters"]}[param]
        return row["verdict"], row["reason"]

    def table(self):
        """{param: {iteration: (verdict, reason)}} as produced."""
        params = [r["id"] for r in self.cards["it1"]["parameters"]]
        return {p: {it: self.cell(p, it) for it in self.cards} for p in sorted(params)}


_SHARED = None


def shared_run() -> SyntheticRun:
    """One complete run of the five iterations, made once per test process in a temporary directory. Tests that
    only read it may share it; a test that changes anything works on ``copy_of(shared_run())``."""
    global _SHARED
    if _SHARED is None:
        tmp = tempfile.mkdtemp(prefix="vizkit-synth-")
        atexit.register(shutil.rmtree, tmp, True)
        _SHARED = SyntheticRun(tmp).run_all()
    return _SHARED


def copy_of(run: SyntheticRun, dest) -> Path:
    """A private copy of a finished run's project directory (ledgers, snapshots and products included)."""
    target = Path(dest) / "synthetic"
    shutil.copytree(run.dest, target)
    return target


_CLOSED = None


def closed_run() -> SyntheticRun:
    """A second finished run, made once per test process from a copy of the shared one, in which it6 is closed too (the shared run
    leaves it open: its build failed a check). Tests that need a project with no open iteration copy this one with ``copy_of``
    instead of closing it6 again (the close keeps 43 figures and a blind sheet: a few seconds each time)."""
    global _CLOSED
    if _CLOSED is None:
        tmp = tempfile.mkdtemp(prefix="vizkit-synth-closed-")
        atexit.register(shutil.rmtree, tmp, True)
        run = SyntheticRun.__new__(SyntheticRun)
        run.dest = copy_of(shared_run(), tmp)
        # it6's newest build failed a check: closing it takes the flag, and the close record keeps the failing check (step 4-0, C18)
        proc = run_viz("iter", "close", "--reason", "closed for the tests", "--with-failing-checks", cwd=run.dest, env={"VIZ_NOW": NOW})
        if proc.returncode != 0:
            raise RuntimeError(f"closing it6 failed ({proc.returncode}): {proc.stdout}{proc.stderr}")
        _CLOSED = run
    return _CLOSED


_PDF = None


def pdf_run():
    """A third finished run, made once per test process from a copy of the shared one, on which ``viz pdf`` has been run (the state at
    it6 after the probe, plus ``snapshot.pdf``); ``None`` when xelatex is not installed. The shared run itself stays without the PDF:
    xelatex runs twice, which is some fifteen seconds that only the tests of the PDF need."""
    global _PDF
    if _PDF is None:
        if shutil.which("xelatex") is None:
            return None
        tmp = tempfile.mkdtemp(prefix="vizkit-synth-pdf-")
        atexit.register(shutil.rmtree, tmp, True)
        run = SyntheticRun.__new__(SyntheticRun)
        run.dest = copy_of(shared_run(), tmp)
        run.run_pdf()
        _PDF = run
    return _PDF


def main(argv=None) -> int:
    """Build the demo copy of the synthetic project: the six iterations (it6 open), the probe and, when xelatex is installed, `viz pdf`,
    all through bin/viz, in a directory that must not exist yet (e.g. /tmp/viz-step4-demo). Nothing is written elsewhere."""
    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("directory", help="the project directory to create")
    args = parser.parse_args(argv)
    target = Path(args.directory)
    if target.exists():
        print(f"{target} exists already: remove it first (the demo is always built from scratch)", file=sys.stderr)
        return 2
    target.parent.mkdir(parents=True, exist_ok=True)
    run = SyntheticRun(target, name="").run_all()
    if shutil.which("xelatex") is not None:
        run.run_pdf()
    print(f"built {target} in {run.elapsed:.1f} s; build exit codes {run.build_codes}" + (f"; {run.pdf_output.stdout.splitlines()[0]}" if run.pdf_output else "; no snapshot.pdf (xelatex is not installed)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
