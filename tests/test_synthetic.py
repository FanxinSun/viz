"""The acceptance tests of step 1 (sub-plan 1-8), of step 2 (sub-plan 2-9), of step 3 (sub-plan 3-6) and of step 4 (sub-plan 4-4).

It copies examples/synthetic/ to a temporary directory and drives it only through bin/viz (subprocess): the five
iterations of sub-plan 1-7, the sixth of 3-5 (left open) and the probe, then the checks below. The read-only assertions share
one run; the assertions that change something work on a private copy of that run. The assertions of steps 1 and 2 hold for
it1 to it5 (``IDS``); ``StepTwo`` (2-9) reads the same run for the figures, the residuals, the marks, the blind sheets and the
eye report; ``StepThree`` (3-6) checks the 114 cells, the probe, the ledgers, the blocker board and the predictions; ``StepFour`` (4-4)
checks the pages of it6 (the crawl, the agreement of status.html with STATUS.md) and, on a copy that `viz pdf` has been run on, the PDF;
``Timing`` keeps the run inside its share of the time budget.
"""

import csv
import hashlib
import io as _io
import json
import os
import re
import shutil
import stat
import subprocess
import time
import unittest
from pathlib import Path

import yaml

from common import BIN_VIZ, SYNTHETIC, REPO, TempCase, md_lines, run_viz

from rebin_driver import assert_rebinning_outcome, make_rebinning_project, run_rebinning

from synth_driver import ALL_ITERATIONS, ITERATIONS, NOW, PYTHON, SyntheticRun, closed_run, copy_of, ignore_run_artifacts, load_truth, pdf_run, shared_run
from test_pages import scan
from vizkit import cards as vizcards, io
from vizkit.verdict import CODES

IDS = [spec["id"] for spec in ITERATIONS]  # it1 to it5: what steps 1 and 2 assert
IDS6 = [spec["id"] for spec in ALL_ITERATIONS]  # and it6, which step 3 added (left open)
PARAMS = ["calib_offset", "sel_eff", "peak_width", "noise_level", "cost_per_event", "raw_events", "mean_pt", "bkg_ratio",
          "spectrum", "fit_corr", "fit_params", "pt_sample", "events_lost", "aux_ratio", "flagged_runs", "repro_probe",
          "model_pattern", "model_noise", "res.model_pattern.runs_p"]


def table_rows(md):
    """The parameter table of a SCORECARD.md as {id: [cells]} in the order of the rows, plus that order."""
    rows = [[c.strip() for c in line.strip().strip("|").split(" | ")] for line in md.splitlines() if line.startswith("| `")]
    return {r[0].strip("`"): r for r in rows}, [r[0].strip("`") for r in rows]


def attention_ids(md):
    block = md.split("## Attention")[1].split("\n## ")[0]
    return [re.match(r"- `([\w.]+)`", line).group(1) for line in block.splitlines() if line.startswith("- `")]


def attention_lines(md):
    """{id: the Attention line} in the order of the list."""
    block = md.split("## Attention")[1].split("\n## ")[0]
    return {re.match(r"- `([\w.]+)`", line).group(1): line for line in block.splitlines() if line.startswith("- `")}


class Acceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t0 = time.time()
        cls.synth = shared_run()
        cls.truth, cls.eye_truth = load_truth()

    def viz(self, *args, root=None):
        return run_viz("--project", str(root or self.synth.dest), *args)

    def closed_copy(self, tmp):
        """A private copy of the shared run in which it6 is closed too (the shared run leaves it open): no iteration is open in it."""
        return copy_of(closed_run(), tmp)

    # ---- 1. ground truth ------------------------------------------------------------------------------------------
    def test_1_every_cell_of_the_ground_truth_matches(self):
        produced = self.synth.table()
        cells = 0
        for param, by_it in self.truth.items():
            for it, (verdict, reason) in by_it.items():
                if it not in IDS:
                    continue  # the 19 cells of it6 are checked in StepThree
                cells += 1
                self.assertEqual(produced[param][it], (verdict, reason), f"{param} at {it}")
        self.assertEqual(cells, 95)  # the 80 cells of step 1 and the 15 of the three parameters added in step 2: it1 to it5
        self.assertEqual(sorted(produced), sorted(PARAMS))
        for it in IDS:
            self.assertEqual(len(self.synth.cards[it]["parameters"]), 19, it)

    def test_1_the_five_iterations_ran_exactly_as_listed(self):
        proc = self.viz("iter", "list")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = proc.stdout.splitlines()
        self.assertEqual([l.split()[0] for l in lines[1:]], IDS6)  # the five of steps 1 and 2, and it6
        records = io.read_yaml(self.synth.dest / "viz" / "ledger" / "iterations.yaml")
        for rec, spec in zip(records, ITERATIONS):
            self.assertEqual((rec["id"], rec["hypothesis"], rec["targets"]), (spec["id"], spec["hypothesis"], spec["targets"]))
            self.assertIsNotNone(rec["closed"])
            self.assertEqual(rec["config_files"], [f"configs/{rec['id']}.yaml"])
        self.assertEqual(records[3]["config_digest"], records[4]["config_digest"])  # it5 re-runs it4
        self.assertEqual(len({r["config_digest"] for r in records[:5]}), 4)
        self.assertEqual(len({r["config_digest"] for r in records}), 5)  # it6's config differs from it5's by one line
        self.assertEqual((records[5]["id"], records[5]["hypothesis"], records[5]["closed"]), ("it6", "a corrupted noise product", None))  # left open

    # ---- 2. the eye -------------------------------------------------------------------------------------------------
    def test_2_noise_level_is_a_disagreement_at_it2_and_calib_offset_is_not(self):
        card, md = self.synth.cards["it2"], self.synth.mds["it2"]
        rows = {r["id"]: r for r in card["parameters"]}
        self.assertTrue(rows["noise_level"]["disagreement"])
        self.assertFalse(rows["calib_offset"]["disagreement"])
        self.assertEqual(self.eye_truth, [("noise_level", "it2")])
        self.assertEqual([(r["id"]) for r in card["parameters"] if r["disagreement"]], ["noise_level"])
        self.assertEqual(card["header"]["disagreements"], 1)
        # the computed verdicts that the eye is compared with
        self.assertEqual((rows["noise_level"]["verdict"], rows["calib_offset"]["verdict"]), ("as_expected", "improved"))
        self.assertEqual([e["verdict"] for e in rows["noise_level"]["eye"]], ["worse"])
        self.assertEqual([e["verdict"] for e in rows["calib_offset"]["eye"]], ["improved"])
        self.assertEqual(rows["noise_level"]["eye"][0]["by"], "user (synthetic)")
        self.assertFalse(rows["noise_level"]["eye"][0]["seen_computed"])

    def test_2_the_disagreement_row_has_rank_1_in_the_scorecard(self):
        card, md = self.synth.cards["it2"], self.synth.mds["it2"]
        rows = {r["id"]: r for r in card["parameters"]}
        self.assertEqual(rows["noise_level"]["rank"], 1)
        self.assertEqual(rows["peak_width"]["rank"], 0)  # the unexpected side effect comes first
        cells, order = table_rows(md)
        self.assertEqual(order[:2], ["peak_width", "noise_level"])  # rank 0, then rank 1, then the improved ones
        self.assertEqual(cells["noise_level"][6:8], ["as_expected", "worse"])  # computed and eye side by side
        self.assertEqual(cells["calib_offset"][6:8], ["improved", "improved"])
        self.assertEqual([r["rank"] for r in card["parameters"]], sorted(r["rank"] for r in card["parameters"]))
        # calib_offset's eye agrees with the computed verdict: not in Attention; bkg_ratio is still outside (since it1)
        self.assertEqual(attention_ids(md), ["peak_width", "noise_level", "bkg_ratio", "res.model_pattern.runs_p"])
        self.assertIn("Eye disagrees with the computed `as_expected`", md)
        self.assertIn("**eye–computation disagreements:** 1", md)

    def test_2_before_the_eye_was_recorded_the_first_build_showed_no_disagreement(self):
        card = self.synth.first_cards["it2"]
        self.assertEqual(card["header"]["disagreements"], 0)
        rows = {r["id"]: r for r in card["parameters"]}
        self.assertEqual(rows["noise_level"]["eye"], [])
        self.assertEqual(rows["noise_level"]["rank"], 6)  # an as_expected row
        # peak_width is unexpected; bkg_ratio is still outside its expectation (since it1)
        self.assertEqual(attention_ids(self.synth.first_mds["it2"]), ["peak_width", "bkg_ratio", "res.model_pattern.runs_p"])

    def test_2_no_other_iteration_has_a_disagreement(self):
        for it in ("it1", "it3", "it4", "it5"):
            self.assertEqual(self.synth.cards[it]["header"]["disagreements"], 0, it)

    # ---- 3. exit codes ----------------------------------------------------------------------------------------------
    def test_3_build_exits_2_at_it3_and_0_at_the_other_four(self):
        self.assertEqual({it: self.synth.build_codes[it] for it in IDS}, {"it1": [0], "it2": [0, 0], "it3": [2], "it4": [0], "it5": [0]})
        self.assertIn("some values are unknown", self.synth.outputs[("it3", "build")].stdout)
        unknown = {it: [r["id"] for r in self.synth.cards[it]["parameters"] if r["verdict"] == "unknown"] for it in IDS}
        self.assertEqual(unknown, {"it1": [], "it2": [], "it3": ["aux_ratio"], "it4": [], "it5": []})

    # ---- 4. baseline and compare ----------------------------------------------------------------------------------------
    def test_4_lock_baseline_and_the_baseline_column(self):
        records = {r["id"]: r for r in io.read_yaml(self.synth.dest / "viz" / "ledger" / "iterations.yaml")}
        self.assertEqual({k: v["baseline"] for k, v in records.items()}, {"it1": False, "it2": True, "it3": False, "it4": False, "it5": False, "it6": False})
        lines = self.viz("iter", "list").stdout.splitlines()
        self.assertEqual([l.split()[0] for l in lines if re.search(r"\byes\b", l)], ["it2"])
        for it in ("it1", "it2"):  # built before the lock
            self.assertIsNone(self.synth.cards[it]["header"]["baseline_iteration"], it)
            self.assertEqual({r["baseline"] for r in self.synth.cards[it]["parameters"]}, {"—"}, it)
        it2 = {r["id"]: r for r in self.synth.cards["it2"]["parameters"]}
        for it in ("it3", "it4", "it5"):
            card = self.synth.cards[it]
            self.assertEqual(card["header"]["baseline_iteration"], "it2")
            cells, _ = table_rows(self.synth.mds[it])
            for pid in PARAMS:
                baseline_cell = re.sub(r" [=≠]$", "", cells[pid][3])  # the baseline value, without its = / ≠ marker
                self.assertEqual(baseline_cell, it2[pid]["now"], f"baseline of {pid} at {it}")
            self.assertIn("- **locked baseline:** it2", self.synth.mds[it])

    def test_4_a_second_lock_moves_the_baseline_and_keeps_the_history(self):
        import shutil, tempfile

        tmp = Path(tempfile.mkdtemp(prefix="vizkit-lock-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        root = copy_of(self.synth, tmp)
        self.assertEqual(self.viz("lock-baseline", "it2", root=root).returncode, 1)  # already the baseline
        proc = self.viz("lock-baseline", "it4", root=root)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("replacing it2", proc.stdout)
        records = {r["id"]: r for r in io.read_yaml(root / "viz" / "ledger" / "iterations.yaml")}
        self.assertEqual((records["it2"]["baseline"], records["it4"]["baseline"], records["it4"]["baseline_history"]), (False, True, ["it2"]))
        self.assertEqual(self.viz("lock-baseline", "nope", root=root).returncode, 1)

    def test_4_compare_it2_it4_lists_all_19_parameters(self):
        proc = self.viz("compare", "it2", "it4")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = proc.stdout.splitlines()
        self.assertIn("compare it2 -> it4", lines[0])
        rows = {l.split()[0]: l for l in lines[2:]}
        self.assertEqual(list(rows), PARAMS)
        self.assertEqual(len(rows), 19)
        self.assertRegex(rows["spectrum"], r"curve\[10 bins\]\s+curve\[10 bins\]\s+chi2 \S+\s+yes\s+yes → no")
        self.assertRegex(rows["fit_corr"], r"matrix 3×3\s+matrix 3×3\s+chi2 \S+\s+yes\s+yes → no\s+0\.00 → 1\.06")
        self.assertRegex(rows["flagged_runs"], r"\{104\}\s+\{104, 107\}\s+n_changed 1\s+yes\s+yes → yes")
        self.assertRegex(rows["events_lost"], r"events_lost\s+0\s+0\s+abs 0\s+no\s+yes → yes")
        self.assertRegex(rows["raw_events"], r"5000\s+5000\s+—\s+no rule")
        self.assertRegex(rows["calib_offset"], r"0\.1 ± 0\.05\s+0\.09 ± 0\.05\s+z 0\.\d+\s+no")

    def test_4_compare_across_the_iteration_with_the_unknown_value(self):
        rows = {l.split()[0]: l for l in self.viz("compare", "it2", "it3").stdout.splitlines()[2:]}
        self.assertEqual(len(rows), 19)
        self.assertRegex(rows["aux_ratio"], r"aux_ratio\s+1 ± 0\.02\s+unknown\s+—\s+—")

    def test_4_previous_names_the_iteration_when_it_skipped_one(self):
        cells, _ = table_rows(self.synth.mds["it4"])
        self.assertEqual(cells["aux_ratio"][2], "1 ± 0.02 (it2)")  # it3 had no value
        self.assertEqual(cells["calib_offset"][2], "0.12 ± 0.05")

    # ---- 5. reproduce -------------------------------------------------------------------------------------------------
    def result_lines(self, proc):
        out = {}
        for line in proc.stdout.splitlines():
            pid, _, status = line.partition(": ")
            out[pid] = status
        return out

    def regenerated(self, tmp, root, it, hidden=False):
        """Re-run the generator for one iteration into a fresh directory; returns that directory."""
        runner = SyntheticRun.__new__(SyntheticRun)
        runner.dest = root
        out = tmp / f"fresh_{it}"
        runner.generate(it, out=str(out), hidden=hidden)
        return out

    def test_5_every_closed_iteration_regenerated_into_a_fresh_directory_reproduces_its_snapshot(self):
        import shutil, tempfile

        tmp = Path(tempfile.mkdtemp(prefix="vizkit-repro-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        root = copy_of(self.synth, tmp)
        for it in IDS:
            fresh = self.regenerated(tmp, root, it, hidden=(it == "it5"))  # it5 was run under the hidden state
            proc = self.viz("iter", "reproduce", it, "--products-root", str(fresh), root=root)
            self.assertEqual(proc.returncode, 0, f"{it}: {proc.stdout}{proc.stderr}")
            lines = self.result_lines(proc)
            self.assertEqual(list(lines), PARAMS, it)
            expected_unknown = {"aux_ratio"} if it == "it3" else set()
            self.assertEqual({p for p, st in lines.items() if "unknown in both" in st}, expected_unknown, it)
            self.assertEqual({st for p, st in lines.items() if p not in expected_unknown}, {"reproduced"}, it)

    def test_5_it2_does_not_reproduce_from_the_products_of_it5(self):
        # the default products root holds the products of it5 (the last iteration that ran)
        proc = self.viz("iter", "reproduce", "it2")
        self.assertEqual(proc.returncode, 1)
        lines = self.result_lines(proc)
        self.assertIn("differs", lines["calib_offset"])
        self.assertEqual(lines["raw_events"], "reproduced")  # the inputs never changed

    def test_5_it4_with_the_hidden_state_differs_in_repro_probe_only(self):
        import shutil, tempfile

        tmp = Path(tempfile.mkdtemp(prefix="vizkit-hidden-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        root = copy_of(self.synth, tmp)
        runner = SyntheticRun.__new__(SyntheticRun)
        runner.dest = root
        runner.generate("it5", out="work", hidden=True)  # the default products root holds it5's products again (the shared run moved on to it6)
        hidden = self.regenerated(tmp, root, "it4", hidden=True)
        for args in (("--products-root", str(hidden)), ()):  # explicit, and the default root (it5's products)
            proc = self.viz("iter", "reproduce", "it4", *args, root=root)
            self.assertNotEqual(proc.returncode, 0)
            lines = self.result_lines(proc)
            differs = [pid for pid, status in lines.items() if not status.startswith("reproduced")]
            self.assertEqual(differs, ["repro_probe"], proc.stdout)  # the promoted res.* parameter reproduces like every other value
            self.assertIn("max deviation 0.2", lines["repro_probe"])
        # the control: it4 regenerated without the hidden state reproduces completely
        clean = self.regenerated(tmp, root, "it4")
        proc = self.viz("iter", "reproduce", "it4", "--products-root", str(clean), root=root)
        self.assertEqual(proc.returncode, 0, proc.stdout)

    def test_5_reproduce_writes_nothing(self):
        import shutil, tempfile

        tmp = Path(tempfile.mkdtemp(prefix="vizkit-nowrite-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        root = copy_of(self.synth, tmp)

        def fingerprint():
            return sorted((str(p.relative_to(root)), io.sha256_file(p), p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file())

        before = fingerprint()
        self.viz("iter", "reproduce", "it4", root=root)
        self.viz("iter", "reproduce", "it3", root=root)
        self.assertEqual(fingerprint(), before)

    def test_5_a_value_that_exists_now_but_not_in_the_snapshot_differs(self):
        proc = self.viz("iter", "reproduce", "it3")  # the default root holds it5's products, where aux.json exists
        lines = self.result_lines(proc)
        self.assertTrue(lines["aux_ratio"].startswith("differs: the snapshot has no value"))

    # ---- 6. append-only ---------------------------------------------------------------------------------------------------
    def test_6_building_a_closed_iteration_is_refused(self):
        import shutil, tempfile

        tmp = Path(tempfile.mkdtemp(prefix="vizkit-closed-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        root = self.closed_copy(tmp)  # with it6 open, `viz build` would build it6 again: so the refusal is shown where nothing is open
        proc = self.viz("build", root=root)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("no iteration is open", proc.stderr)
        for it in IDS6:
            proc = self.viz("build", "--iteration", it, root=root)
            self.assertEqual(proc.returncode, 1, it)
            self.assertIn("is closed", proc.stderr)

    def test_6_closed_snapshots_are_read_only_and_their_hashes_are_recorded(self):
        records = io.read_yaml(self.synth.dest / "viz" / "ledger" / "iterations.yaml")
        self.assertEqual([r["id"] for r in records if r["closed"] is None], ["it6"])  # the open iteration's snapshot is still written by each build
        for rec in (r for r in records if r["closed"] is not None):
            snap = self.synth.dest / "viz" / "out" / "snapshots" / f"{rec['id']}.json"
            self.assertEqual(stat.S_IMODE(snap.stat().st_mode), 0o444)
            self.assertEqual(io.sha256_file(snap), rec["snapshot_sha256"])
        side = self.synth.dest / "viz" / "out" / "snapshots" / "it1" / "pt_sample.npz"
        self.assertEqual(stat.S_IMODE(side.stat().st_mode), 0o444)

    def test_6_altering_a_closed_snapshot_by_one_byte_is_detected(self):
        import shutil, tempfile

        tmp = Path(tempfile.mkdtemp(prefix="vizkit-tamper-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        root = self.closed_copy(tmp)  # it6 closed first: the extra iteration of this test is it7
        self.assertEqual(self.viz("iter", "list", root=root).returncode, 0)
        snap = root / "viz" / "out" / "snapshots" / "it3.json"
        os.chmod(snap, 0o644)
        data = bytearray(snap.read_bytes())
        i = data.index(b"unexpected")
        data[i] ^= 0x01  # one byte
        snap.write_bytes(bytes(data))
        for cmd in (("iter", "list"), ("why", "events_lost"), ("compare", "it2", "it3"), ("iter", "reproduce", "it3"), ("compare", "it3", "it4")):
            proc = self.viz(*cmd, root=root)
            self.assertEqual(proc.returncode, 1, cmd)
            self.assertIn("altered", proc.stdout + proc.stderr, cmd)
        # an operation on other iterations still works
        self.assertEqual(self.viz("compare", "it1", "it2", root=root).returncode, 0)
        # and the next build refuses to go on over an altered history
        proc = self.viz("iter", "open", "after the tampering", "--id", "it7", "--config", "configs/it5.yaml", root=root)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = self.viz("build", root=root)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("altered", proc.stderr)

    def test_6_altering_a_sample_sidecar_is_detected_too(self):
        import shutil, tempfile

        tmp = Path(tempfile.mkdtemp(prefix="vizkit-sidecar-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        root = copy_of(self.synth, tmp)
        side = root / "viz" / "out" / "snapshots" / "it2" / "pt_sample.npz"
        os.chmod(side, 0o644)
        data = bytearray(side.read_bytes())
        data[-30] ^= 0x01
        side.write_bytes(bytes(data))
        proc = self.viz("compare", "it1", "it2", root=root)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("altered", proc.stderr)

    # ---- 7. viz why -----------------------------------------------------------------------------------------------------
    def test_7_why_events_lost_shows_every_iteration_with_its_verdict(self):
        proc = self.viz("why", "events_lost")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = proc.stdout
        for needle in ("events_lost — events lost without a cut", "DEFINITION", "EXPECTATION", "HISTORY", "FIGURES",
                       "stage_consistency", "significance: abs 0.5", "on_unexpected: stop and find the stage that drops events",
                       "- [when worse, unexpected] compare the skim with the cutflow"):
            self.assertIn(needle, out)
        rows = [l for l in out.splitlines() if re.match(r"it\d\s", l)]
        self.assertEqual([l.split()[0] for l in rows], IDS6)
        for line, it in zip(rows, IDS6):
            verdict, reason = self.truth["events_lost"][it]
            self.assertRegex(line, rf"\s{verdict}\s+{reason}(\s|$)", it)
        self.assertRegex(rows[2], r"it3\s+120\s+no\s+inf\s+unexpected\s+side_effect")
        self.assertRegex(rows[3], r"it4\s+0\s+yes\s+0\.00\s+improved\s+closer")

    def test_7_why_shows_the_symbol_and_the_conditions_of_the_hints(self):
        out = self.viz("why", "fit_corr").stdout
        self.assertIn("symbol: ρ (names an element of this matrix in messages", out)
        self.assertIn("- [when unexpected, outside_no_change, outside_moved] reparametrise the two correlated parameters", out)
        self.assertIn("[when …] only when the verdict or reason code is listed", out)
        out = self.viz("why", "noise_level").stdout
        self.assertIn("    - re-check the noise calibration", out)  # a plain hint has no condition

    def test_7_why_shows_the_eye_verdicts_live(self):
        out = self.viz("why", "noise_level").stdout
        row = [l for l in out.splitlines() if l.startswith("it2")][0]
        self.assertIn("worse (disagrees)", row)
        out = self.viz("why", "calib_offset").stdout
        row = [l for l in out.splitlines() if l.startswith("it2")][0]
        self.assertTrue(row.rstrip().endswith("improved"))
        self.assertNotIn("disagrees", row)

    # ---- what a fresh agent reads --------------------------------------------------------------------------------------------
    def test_the_scorecards_say_what_to_investigate_and_why(self):
        it3, it5 = self.synth.mds["it3"], self.synth.mds["it5"]
        self.assertEqual(attention_ids(it3), ["events_lost", "sel_eff", "aux_ratio", "bkg_ratio", "res.model_pattern.runs_p"])
        self.assertEqual(attention_ids(it5), ["repro_probe", "bkg_ratio", "spectrum", "fit_corr", "res.model_pattern.runs_p"])
        self.assertIn("**unexpected** (non_reproducible): changed significantly although configuration, code and inputs are identical to the previous iteration", it5)
        self.assertIn("find the hidden state before trusting any result of this iteration", it5)
        self.assertIn("**unexpected** (side_effect)", it3)
        self.assertIn("stop and find the stage that drops events", it3)
        self.assertIn("**unknown** (extract_failed)", it3)
        self.assertIn("product 'aux' expected to exist but is missing", it3)
        for md in (it3, it5):
            self.assertNotIn("/tmp/", md)  # no machine-specific path
            self.assertNotIn(str(self.synth.dest), md)

    def test_the_scorecard_copy_per_iteration_is_the_scorecard_of_that_build(self):
        out = self.synth.dest / "viz" / "out"
        for it in IDS6:
            self.assertEqual((out / "scorecards" / f"{it}.md").read_text(), self.synth.mds[it])
            self.assertEqual(json.loads((out / "scorecards" / f"{it}.json").read_text()), self.synth.cards[it])
        self.assertEqual((out / "SCORECARD.md").read_text(), self.synth.mds["it6"])  # the last build

    def test_scorecard_json_and_markdown_agree_at_every_iteration(self):
        for it in IDS:
            card, md = self.synth.cards[it], self.synth.mds[it]
            cells, order = table_rows(md)
            self.assertEqual(order, [r["id"] for r in card["parameters"]], it)
            for r in card["parameters"]:
                unescaped = [c.replace("\\|", "|") for c in cells[r["id"]]]  # a pipe is escaped inside a Markdown table cell
                self.assertEqual((unescaped[6], unescaped[1], unescaped[4]), (r["verdict"], r["now"], r["expected"]), (it, r["id"]))
            self.assertEqual(attention_ids(md), card["attention"], it)


class SecondPass(unittest.TestCase):
    """Step 1-12: the acceptance run of the second pass. Everything of 1-8 still holds (Acceptance above); this adds the
    Attention classes, the details, the hints, the baseline marker and the rebinning sequence."""

    @classmethod
    def setUpClass(cls):
        cls.synth = shared_run()

    def line(self, it, pid):
        return attention_lines(self.synth.mds[it])[pid]

    def row(self, it, pid):
        return {r["id"]: r for r in self.synth.cards[it]["parameters"]}[pid]

    # ---- 2. Attention at it3 ------------------------------------------------------------------------------------------------
    def test_2_attention_at_it3(self):
        card = self.synth.cards["it3"]
        self.assertEqual([(pid, self.row("it3", pid)["attention"]) for pid in card["attention"]], [
            ("events_lost", "unexpected"), ("sel_eff", "worse"), ("aux_ratio", "unknown"), ("bkg_ratio", "still_outside"),
            ("res.model_pattern.runs_p", "still_outside")])
        self.assertEqual(list(attention_lines(self.synth.mds["it3"])), ["events_lost", "sel_eff", "aux_ratio", "bkg_ratio", "res.model_pattern.runs_p"])
        self.assertEqual(self.row("it3", "events_lost")["reason"], "side_effect")
        self.assertEqual((self.row("it3", "aux_ratio")["verdict"], self.row("it3", "aux_ratio")["reason"]), ("unknown", "extract_failed"))
        bkg = self.row("it3", "bkg_ratio")
        self.assertEqual((bkg["verdict"], bkg["reason"], bkg["outside_since"]), ("unchanged", "outside_no_change", "it1"))
        self.assertIn("**still outside** (unchanged, outside_no_change): outside its expectation since it1, d = 2.99.", self.line("it3", "bkg_ratio"))

    # ---- 3. Attention at it5 and the reproducibility warning -------------------------------------------------------------------
    def test_3_attention_at_it5(self):
        card = self.synth.cards["it5"]
        self.assertEqual([(pid, self.row("it5", pid)["attention"], self.row("it5", pid)["outside_since"]) for pid in card["attention"]], [
            ("repro_probe", "unexpected", None), ("bkg_ratio", "still_outside", "it1"),
            ("spectrum", "still_outside", "it4"), ("fit_corr", "still_outside", "it4"), ("res.model_pattern.runs_p", "still_outside", "it1")])
        lines = attention_lines(self.synth.mds["it5"])
        self.assertEqual(list(lines), ["repro_probe", "bkg_ratio", "spectrum", "fit_corr", "res.model_pattern.runs_p"])
        self.assertIn("outside its expectation since it1", lines["bkg_ratio"])
        self.assertIn("outside its expectation since it4", lines["spectrum"])
        self.assertIn("outside its expectation since it4", lines["fit_corr"])
        self.assertEqual(self.row("it5", "repro_probe")["reason"], "non_reproducible")

    def test_3_the_reproducibility_warning_is_in_the_header_of_it5_only(self):
        warning = "This iteration did not reproduce it4: treat its values with caution until the cause is found."
        self.assertEqual(self.synth.cards["it5"]["header"]["reproducibility_warning"], warning)
        md = self.synth.mds["it5"]
        self.assertIn("> **Warning:** " + warning, md)
        self.assertLess(md.index(warning), md.index("## Attention"))
        for it in ("it1", "it2", "it3", "it4"):
            self.assertIsNone(self.synth.cards[it]["header"]["reproducibility_warning"], it)
            self.assertNotIn("This iteration did not reproduce", self.synth.mds[it], it)

    # ---- 4. details --------------------------------------------------------------------------------------------------------
    def test_4_details_at_it4_name_the_worst_element(self):
        spectrum = self.row("it4", "spectrum")["detail"]
        self.assertIn("bin 7 [7, 8):", spectrum)
        self.assertRegex(spectrum, r"bin 7 \[7, 8\): [\d.]+ outside \[[\d.]+, [\d.]+\]")
        self.assertIn("largest", spectrum)  # the chi-square comparison with the previous iteration is there too
        corr = self.row("it4", "fit_corr")["detail"]
        self.assertIn("ρ[0,1] = 0.95 > 0.9 (off-diagonal bound)", corr)
        # and they are on the Attention lines of it4
        lines = attention_lines(self.synth.mds["it4"])
        self.assertIn("bin 7 [7, 8)", lines["spectrum"])
        self.assertIn("ρ[0,1]", lines["fit_corr"])

    # ---- 5. hints -------------------------------------------------------------------------------------------------------------
    def test_5_hints_appear_only_where_they_apply(self):
        self.assertIsNone(self.row("it5", "aux_ratio")["hint"])
        self.assertEqual(table_rows(self.synth.mds["it5"])[0]["aux_ratio"][11], "")
        self.assertEqual(self.row("it3", "aux_ratio")["hint"], "restore aux.json")
        self.assertEqual(table_rows(self.synth.mds["it3"])[0]["aux_ratio"][11], "restore aux.json")
        self.assertIn("Hint: restore aux.json.", self.line("it3", "aux_ratio"))
        # more of the same: the hint of a healthy row is empty, a plain hint appears only on a row in Attention
        self.assertIsNone(self.row("it5", "events_lost")["hint"])
        self.assertEqual(self.row("it3", "events_lost")["hint"], "compare the skim with the cutflow")
        self.assertEqual(self.row("it2", "noise_level")["hint"], "re-check the noise calibration")  # in Attention: the eye disagrees
        self.assertIsNone(self.row("it3", "noise_level")["hint"])  # not in Attention
        self.assertEqual(self.row("it5", "repro_probe")["hint"], "re-run with a clean environment")
        self.assertEqual(self.row("it5", "spectrum")["hint"], "look at the bin named in the detail first")
        self.assertIsNone(self.row("it2", "calib_offset")["hint"])  # improved: the hint is for worse / unexpected

    # ---- 6. baseline marker ---------------------------------------------------------------------------------------------------
    def test_6_baseline_marker_at_it5(self):
        cells = table_rows(self.synth.mds["it5"])[0]
        self.assertEqual(cells["flagged_runs"][3], "{104} ≠")  # it2's {104} against {104, 107}
        self.assertEqual(cells["calib_offset"][3], "0.1 ± 0.05 =")
        self.assertEqual(self.row("it5", "flagged_runs")["baseline_marker"], "≠")
        self.assertEqual(self.row("it5", "calib_offset")["baseline_marker"], "=")
        # the others, as they follow from the two stored values under each rule
        markers = {r["id"]: r["baseline_marker"] for r in self.synth.cards["it5"]["parameters"]}
        self.assertEqual(markers, {
            "calib_offset": "=", "sel_eff": "≠", "peak_width": "=", "noise_level": "=", "cost_per_event": "=", "raw_events": None, "mean_pt": None,
            "bkg_ratio": "=", "spectrum": "≠", "fit_corr": "≠", "fit_params": "=", "pt_sample": "=", "events_lost": "=", "aux_ratio": "=",
            "flagged_runs": "≠", "repro_probe": "≠", "model_pattern": "=", "model_noise": "=", "res.model_pattern.runs_p": "="})
        # no baseline before it2 was locked
        self.assertEqual({r["baseline_marker"] for r in self.synth.cards["it2"]["parameters"]}, {None})

    # ---- 7. the rebinning sequence, through bin/viz ---------------------------------------------------------------------------
    def test_7_the_rebinning_sequence_through_bin_viz(self):
        import shutil, tempfile

        tmp = Path(tempfile.mkdtemp(prefix="vizkit-rebin-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        root = make_rebinning_project(tmp)

        def run(*args):
            proc = run_viz("--project", str(root), *args)
            return proc.returncode, proc.stdout, proc.stderr

        assert_rebinning_outcome(self, run_rebinning(root, run))

    # ---- the other additions of 1-11, in the real scorecards ------------------------------------------------------------------
    def test_header_and_legend_in_every_scorecard(self):
        for it in IDS:
            md, card = self.synth.mds[it], self.synth.cards[it]
            self.assertIn("## How to read this scorecard", md)
            self.assertEqual(card["legend"], md.split("## How to read this scorecard\n\n")[1].rstrip().splitlines())
            self.assertIn("Trend covers it1 … " + it + ", oldest → newest", md)
        self.assertIn("- **targets:** sel_eff: worse", self.synth.mds["it3"])
        self.assertIn("- **targets:** calib_offset: improved, cost_per_event: improved", self.synth.mds["it2"])
        self.assertIn("- **targets:** none declared: side effects cannot be judged", self.synth.mds["it5"])
        self.assertIn("- Eye verdicts recorded for this iteration: 2 (by user (synthetic), agent (synthetic))", self.synth.mds["it2"])
        self.assertIn("- Eye verdicts recorded for this iteration: none recorded", self.synth.mds["it3"])
        # the first build of it2, before the eye verdicts, said none recorded
        self.assertIn("none recorded", self.synth.first_mds["it2"])

    def test_the_demo_style_scorecards_carry_no_machine_specific_path(self):
        for it in IDS:
            self.assertNotIn(str(self.synth.dest), self.synth.mds[it])
            self.assertNotIn("/tmp/", self.synth.mds[it])


FIGURE_EXTS = ("png", "pdf", "csv", "json", "txt")
PAGE_EXTS = FIGURE_EXTS + ("html",)  # a build also writes the page of each figure next to its five files (step 4-2)
#: the columns of a figure's csv that carry a computed verdict, a mark or an eye verdict: a blind figure has none of them
VERDICT_COLUMNS = {"outside", "lost", "verdict", "reason", "within", "eye", "eye_disagrees"}


def expected_inventory():
    """The default figure ids of the synthetic project (sub-plan 2-1), derived here from its yaml files and not from the
    code that plans them: F2-panel; F2-<p> for every parameter; F1-<p> for the curve, vector, matrix and sample parameters
    that have a reference, band, bound or shape expectation; F1R-<p> for the parameters with a residuals block, and F1R-map and
    F1R-trend once; F0-<product> for every product; F0-flow when stages are declared."""
    watch = yaml.safe_load((SYNTHETIC / "viz" / "watch.yaml").read_text(encoding="utf-8"))
    products = yaml.safe_load((SYNTHETIC / "viz" / "products.yaml").read_text(encoding="utf-8"))
    project = yaml.safe_load((SYNTHETIC / "viz" / "project.yaml").read_text(encoding="utf-8"))
    ids = ["F2-panel"]
    for w in watch:
        ids.append(f"F2-{w['id']}")
        if w["form"] in ("curve", "vector", "matrix", "sample") and w["expectation"]["kind"] in ("reference", "band", "bound", "shape"):
            ids.append(f"F1-{w['id']}")
        if w.get("residuals") is not None:
            ids.append(f"F1R-{w['id']}")
    if any(w.get("residuals") is not None for w in watch):
        ids += ["F1R-map", "F1R-trend"]
    ids += [f"F0-{p['id']}" for p in products]
    if project.get("stages"):
        ids.append("F0-flow")
    return ids


def csv_rows(text):
    return list(csv.DictReader(_io.StringIO(text)))


class StepTwo(unittest.TestCase):
    """Sub-plan 2-9: the acceptance of step 2. It reads the shared run of the five iterations (driven through bin/viz only):
    items 1 to 6 of 2-9 here; item 7 (readers) in the reader test modules, which ``test_7_*`` checks cover by name; item 8 in
    ``Timing`` and in test_zz_budget."""

    @classmethod
    def setUpClass(cls):
        cls.synth = shared_run()
        cls.doc = yaml.safe_load((SYNTHETIC / "expected_verdicts.yaml").read_text(encoding="utf-8"))
        cls.truth, cls.eye_truth = load_truth()
        cls.inventory = sorted(expected_inventory())

    def viz(self, *args):
        return run_viz("--project", str(self.synth.dest), *args)

    # ---- 1. ground truth and exit codes -----------------------------------------------------------------------------
    def test_s2_1_all_95_cells_match_and_the_builds_exit_0_0_2_0_0(self):
        cells = [(p, it) for p, by_it in self.truth.items() for it in by_it if it in IDS]  # it1 to it5: the 95 cells of steps 1 and 2
        self.assertEqual(len(cells), 95)
        produced = self.synth.table()
        wrong = [(p, it, produced[p][it], self.truth[p][it]) for p, it in cells if produced[p][it] != self.truth[p][it]]
        self.assertEqual(wrong, [])
        self.assertEqual([self.synth.build_codes[it][-1] for it in IDS], [0, 0, 2, 0, 0])
        for it in IDS:
            self.assertEqual(self.synth.cards[it]["header"]["check_counts"], {"fail": 0, "warn": 0}, it)  # and no check failed or warned

    # ---- 2. residual labels and Attention ---------------------------------------------------------------------------
    def test_s2_2_the_residual_labels_are_pattern_and_noise_at_every_iteration(self):
        want = self.doc["residual_labels"]
        self.assertEqual(want, {"model_pattern": "pattern", "model_noise": "noise"})
        for it in IDS:
            self.assertEqual({r["param"]: r["label"] for r in self.synth.cards[it]["residuals"]}, want, it)
            block = self.synth.mds[it].split("## Residuals")[1].split("\n## ")[0]
            for param, label in want.items():
                line = next(l for l in block.splitlines() if l.startswith(f"- `{param}`"))
                other = "noise" if label == "pattern" else "pattern"
                self.assertIn(f"**{label}**", line, (it, param))
                self.assertNotIn(f"**{other}**", line, (it, param))

    def test_s2_2_the_attention_lists_at_it3_and_it5_follow_the_ground_truth(self):
        self.assertEqual(sorted(self.doc["attention"]), ["it3", "it5"])
        for it, entries in self.doc["attention"].items():
            ids = [e["param"] for e in entries]
            self.assertEqual(self.synth.cards[it]["attention"], ids, it)
            lines = attention_lines(self.synth.mds[it])
            self.assertEqual(list(lines), ids, it)
            for e in entries:
                if "since" in e:
                    self.assertIn(f"outside its expectation since {e['since']}", lines[e["param"]], (it, e["param"]))

    # ---- 3. marks ---------------------------------------------------------------------------------------------------
    def test_s2_3_the_marks_of_the_f1_f1r_and_f0_cards_follow_the_ground_truth(self):
        listed_somewhere = {fid for per_it in self.doc["marks"].values() for fid in per_it}
        self.assertEqual(listed_somewhere, {"F0-flow", "F1-spectrum", "F1-fit_corr"})
        for it in IDS:
            want = self.doc["marks"].get(it, {})
            cards = self.synth.figure_cards[it]
            self.assertTrue(set(want) <= set(cards), it)
            for fid, card in cards.items():
                if card["family"] == "F2":
                    continue
                listed = want.get(fid, [])
                self.assertEqual(sorted((m["element"], m["label"]) for m in card["marked"]),
                                 sorted((str(w["element"]), w["label"]) for w in listed), (it, fid))
                for w in listed:
                    reason = next(m["reason"] for m in card["marked"] if m["element"] == str(w["element"]))
                    self.assertIn(w["reason_has"] if "reason_has" in w else "", reason, (it, fid))

    def test_s2_3_the_trend_figures_mark_the_unknown_values_and_the_eye_disagreements(self):
        self.assertEqual(self.eye_truth, [("noise_level", "it2")])
        for n, it in enumerate(IDS):
            history = IDS[: n + 1]
            panel = []
            for param, by_it in self.truth.items():
                want = [(j, "unknown") for j in history if by_it[j][0] == "unknown"]
                want += [(j, "eye disagrees") for (p, j) in self.eye_truth if p == param and j in history]
                panel += [(f"{param}@{j}", label) for j, label in want]
                got = [(m["element"], m["label"]) for m in self.synth.figure_cards[it][f"F2-{param}"]["marked"]]
                self.assertEqual(sorted(got), sorted(want), (it, param))
            got_panel = [(m["element"], m["label"]) for m in self.synth.figure_cards[it]["F2-panel"]["marked"]]
            self.assertEqual(sorted(got_panel), sorted(panel), it)

    # ---- 4. the figures ---------------------------------------------------------------------------------------------
    def test_s2_4_every_iteration_has_the_full_inventory_with_five_files_each(self):
        self.assertEqual(len(self.inventory), 43)
        want_files = sorted(f"{fid}.{ext}" for fid in self.inventory for ext in PAGE_EXTS)
        for it in IDS:
            self.assertEqual(sorted(self.synth.figure_cards[it]), self.inventory, it)
            self.assertEqual(self.synth.figure_files[it], want_files, it)  # these five files per figure, its page, and nothing else
            info = self.synth.cards[it]["header"]["figures"]
            self.assertEqual((sorted(info["rendered"]), info["skipped"]), (self.inventory, False), it)
            self.assertEqual(info["overview"], ["F2-panel", "F1R-map", "F1R-trend", "F0-flow"], it)
            self.assertIn("43 under `viz/out/figures/`", self.synth.mds[it])

    def test_s2_4_every_card_is_valid_and_says_what_the_scorecard_says(self):
        for it in IDS:
            for fid, card in self.synth.figure_cards[it].items():
                vizcards.validate_card(card, f"card of {fid} at {it}")  # the card schema
                self.assertEqual((card["id"], card["iteration"]), (fid, it))
                for ext in ("png", "pdf", "csv", "txt"):
                    self.assertEqual(card["links"][ext], f"viz/out/figures/{fid}.{ext}")
                self.assertEqual(card["links"]["show"], f"viz show {fid}")
                self.assertEqual(sorted(card["verdicts"]), sorted(card["params_served"]), (it, fid))
                for pid, v in card["verdicts"].items():
                    self.assertEqual(v["computed"], self.truth[pid][it][0], (it, fid, pid))
        eye = {pid: [e["verdict"] for e in self.synth.figure_cards["it2"][f"F2-{pid}"]["verdicts"][pid]["eye"]]
               for pid in ("noise_level", "calib_offset", "sel_eff")}
        self.assertEqual(eye, {"noise_level": ["worse"], "calib_offset": ["improved"], "sel_eff": []})

    def test_s2_4_the_inputs_named_in_the_cards_are_the_files_the_figures_were_drawn_from(self):
        checked = snapshots = 0
        for fid, card in self.synth.figure_cards["it6"].items():  # the products on disk are those of the last build
            for item in card["inputs"]:
                path = self.synth.dest / item["path"]
                self.assertTrue(path.is_file(), (fid, item["path"]))
                if "values_sha256" in item:  # the snapshot of an earlier iteration is cited by its time-free digest (C6)
                    stored = json.loads(path.read_text(encoding="utf-8"))["values_sha256"]
                    self.assertEqual(item["values_sha256"], stored, (fid, item["path"]))
                    self.assertNotIn("sha256", item)
                    snapshots += 1
                else:
                    self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), item["sha256"], (fid, item["path"]))
                checked += 1
        self.assertGreater(checked, 40)
        self.assertGreater(snapshots, 40)  # 20 trend figures cite four earlier snapshots each

    def test_s2_4_viz_show_prints_the_text_rendering_of_a_figure(self):
        proc = self.viz("show", "F1-model_pattern")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text = (self.synth.dest / "viz" / "out" / "figures" / "F1-model_pattern.txt").read_text(encoding="utf-8")
        self.assertTrue(proc.stdout.startswith(text.rstrip("\n")), proc.stdout[:200])

    # ---- 5. determinism ---------------------------------------------------------------------------------------------
    def test_s2_5_building_it5_twice_gives_byte_identical_figures(self):
        self.assertEqual(self.synth.rebuild_code, 0)
        first, second = self.synth.first_build_hashes, self.synth.figure_hashes["it5"]
        self.assertEqual(len(first), 43 * 6)  # five files and the page of each figure
        self.assertEqual(sorted(first), sorted(second))
        self.assertEqual([n for n in first if first[n] != second[n]], [])
        for ext in PAGE_EXTS:
            self.assertEqual(sum(n.endswith("." + ext) for n in first), 43, ext)

    def test_s2_5_the_comparison_is_not_vacuous_because_another_iteration_gives_other_files(self):
        h3, h4 = self.synth.figure_hashes["it3"], self.synth.figure_hashes["it4"]
        for ext in FIGURE_EXTS:
            self.assertNotEqual(h3[f"F1-spectrum.{ext}"], h4[f"F1-spectrum.{ext}"], ext)
        self.assertNotEqual(self.synth.figure_hashes["it4"]["F2-panel.png"], self.synth.figure_hashes["it5"]["F2-panel.png"])

    # ---- 6. blind sheets and the eye report -------------------------------------------------------------------------
    def blind_dir(self, it):
        return self.synth.dest / "viz" / "out" / "blind" / it

    def test_s2_6_a_blind_sheet_holds_every_figure_and_no_computed_verdict(self):
        for it in ("it3", "it4"):
            proc = self.synth.blind_outputs[it]
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn(f"blind sheet of iteration {it}: 43 figures", proc.stdout)
            d = self.blind_dir(it)
            self.assertEqual(sorted(p.name for p in d.iterdir()),
                             sorted([f"{fid}.{ext}" for fid in self.inventory for ext in FIGURE_EXTS] + ["eye-sheet.md", "eye-sheet.pdf"]), it)
            raw = (d / "eye-sheet.pdf").read_bytes()
            self.assertEqual(len(re.findall(rb"/Type /Page\b(?!s)", raw)), 43, it)  # one page per figure
            md = (d / "eye-sheet.md").read_text(encoding="utf-8")
            self.assertEqual(re.findall(r"^## \d+\. (\S+) —", md, re.M), self.synth.cards[it]["header"]["figures"]["rendered"], it)  # in the build's order
            for fid in self.inventory:
                self.assertIn(f"![{fid}]({fid}.png)", md)
                card = json.loads((d / f"{fid}.json").read_text(encoding="utf-8"))
                vizcards.validate_card(card, f"blind card of {fid} at {it}")
                self.assertEqual((card["iteration"], card["verdicts"], card["marked"], card["checks"]), (it, {}, [], []), fid)
                self.assertFalse({"show", "why"} & set(card["links"]), fid)
                self.assertEqual(card["links"]["png"], f"viz/out/blind/{it}/{fid}.png")
                header = (d / f"{fid}.csv").read_text(encoding="utf-8").splitlines()[0].split(",")
                self.assertEqual(VERDICT_COLUMNS & set(header), set(), (it, fid, header))
                txt = (d / f"{fid}.txt").read_text(encoding="utf-8")
                self.assertIn("marked: none", txt, fid)
                self.assertNotIn("verdicts:", txt, fid)
            for p in sorted(d.iterdir()):  # no reason code anywhere
                if p.suffix in (".json", ".csv", ".txt", ".md"):
                    text = p.read_text(encoding="utf-8")
                    self.assertEqual([c for c in CODES if re.search(rf"\b{c}\b", text)], [], p.name)
            for line in md.splitlines():  # the sheet's instructions name the verdict words; its parameter lines never name a computed one
                if line.startswith(("Parameters:", "Caption:", "What to look for:")):
                    self.assertNotRegex(line, r"\b(as_expected|within_first|outside_at_first)\b")

    def test_s2_6_a_blind_figure_is_the_verdict_aware_figure_without_its_verdict_columns(self):
        for it in ("it3", "it4"):
            for fid in self.inventory:
                blind = csv_rows((self.blind_dir(it) / f"{fid}.csv").read_text(encoding="utf-8"))
                full = csv_rows(self.synth.figure_csv[it][fid])
                blind_cols = list(blind[0]) if blind else []
                self.assertEqual(len(blind), len(full), (it, fid))
                for b, f in zip(blind, full):
                    self.assertEqual(b, {c: f[c] for c in blind_cols}, (it, fid))  # the same numbers, in fewer columns
                    self.assertTrue(set(f) - set(b) <= VERDICT_COLUMNS, (it, fid, set(f) - set(b)))

    def test_s2_6_the_blind_sheet_of_a_closed_iteration_is_the_one_kept_when_it_closed(self):
        """Step 2 refused this once the products had moved on; since 3-0 (C8) the sheet is written at the close and `viz blind` serves it."""
        before = {p.name: p.read_bytes() for p in self.blind_dir("it4").iterdir()}
        proc = self.viz("blind", "--iteration", "it4")  # the products on disk are those of it5 (hidden state): they do not give it4's values
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("blind sheet of iteration it4: 43 figures (kept when the iteration closed)", proc.stdout)
        self.assertIn("viz/out/blind/it4/", proc.stdout)
        self.assertEqual({p.name: p.read_bytes() for p in self.blind_dir("it4").iterdir()}, before)  # served, not rewritten
        self.assertEqual(sorted(before), sorted([f"{fid}.{ext}" for fid in self.inventory for ext in FIGURE_EXTS] + ["eye-sheet.md", "eye-sheet.pdf"]))

    def test_s2_6_the_eye_report_of_it2_shows_the_planted_disagreement(self):
        proc = self.viz("eye", "report", "--iteration", "it2")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = proc.stdout
        self.assertIn("noise_level: computed as_expected; eye worse (user (synthetic))", out)
        self.assertEqual(out.count("DISAGREE"), 1)
        self.assertRegex(out, r"calib_offset\s+improved\s+improved \(agent \(synthetic\)\)\s+agree")
        self.assertIn("agent (synthetic): 1 of 1 agree (100%)", out)
        self.assertIn("user (synthetic): 0 of 1 agree (0%)", out)
        for it in ("it1", "it3", "it4", "it5"):
            other = self.viz("eye", "report", "--iteration", it)
            self.assertEqual(other.returncode, 0, other.stderr)
            self.assertNotIn("DISAGREE", other.stdout, it)

    # ---- 7. readers (the round trips are in the reader test modules) ------------------------------------------------
    def test_s2_7_every_registered_reader_is_named_in_a_round_trip_test_module(self):
        from readers_common import make_ctx
        from vizkit import registry

        import tempfile

        with tempfile.TemporaryDirectory(prefix="vizkit-readers-") as tmp:
            make_ctx(tmp)  # loading a project registers the built-in readers
            readers = registry.names("extractor")
        self.assertEqual(readers, ["csv", "expr", "hdf5", "hepdata_csv", "hepdata_json", "json", "manifest", "npz", "process", "product",
                                   "pyhf_workspace", "regex", "residual", "root", "tsv", "yoda"])  # process: the statistics of the ledgers (step 3-2)
        text = "\n".join(p.read_text(encoding="utf-8") for p in sorted((REPO / "tests").glob("test_re*.py")) + [REPO / "tests" / "test_steps.py"])
        for name in readers:
            self.assertRegex(text, rf"""["']{re.escape(name)}["']|reader: {re.escape(name)}\b""", name)


class StepThree(unittest.TestCase):
    """Sub-plan 3-6: the acceptance of step 3. It reads the shared run (it1 to it6 and the probe), driven through bin/viz only:
    items 1 to 5 of 3-6 here (item 6, the earlier assertions, is the rest of this module; item 7 is ``Timing`` and test_zz_budget)."""

    FORBIDDEN = ("order", "sequence", "seq", "next", "previous_step", "after", "before", "then", "priority", "rank", "position", "step_number")
    FIVE_SECTIONS = [("1", "Where we are"), ("2", "What still disagrees"), ("3", "What progressed"), ("4", "What is blocked"), ("5", "The instrument panel")]

    @classmethod
    def setUpClass(cls):
        cls.synth = shared_run()
        cls.doc = yaml.safe_load((SYNTHETIC / "expected_verdicts.yaml").read_text(encoding="utf-8"))
        cls.truth, cls.eye_truth = load_truth()

    def viz(self, *args, root=None):
        return run_viz("--project", str(root or self.synth.dest), *args, env={"VIZ_NOW": NOW})

    @staticmethod
    def section(md, title):
        parts = re.split(r"^## ", md, flags=re.M)[1:]
        return {p.split("\n", 1)[0]: p.split("\n", 1)[1] for p in parts}[title]

    # ---- 1. ground truth --------------------------------------------------------------------------------------------
    def test_s3_1_all_114_cells_match_and_the_builds_exit_0_0_2_0_0_3(self):
        cells = [(p, it) for p, by_it in self.truth.items() for it in by_it]
        self.assertEqual(len(cells), 114)  # nineteen parameters at six iterations
        produced = self.synth.table()
        wrong = [(p, it, produced[p][it], self.truth[p][it]) for p, it in cells if produced[p][it] != self.truth[p][it]]
        self.assertEqual(wrong, [])
        self.assertEqual(sorted(produced), sorted(PARAMS))
        self.assertEqual([self.synth.build_codes[it][-1] for it in IDS6], [0, 0, 2, 0, 0, 3])
        self.assertEqual(self.synth.build_codes, {"it1": [0], "it2": [0, 0], "it3": [2], "it4": [0], "it5": [0], "it6": [3]})  # it2 is built twice

    def test_s3_1_it6_fails_exactly_one_check_the_nan_of_noise_level_and_no_row_is_unexpected(self):
        card = self.synth.cards["it6"]
        self.assertEqual(card["header"]["check_counts"], {"fail": 1, "warn": 0})
        self.assertEqual([(c["severity"], c["check"], c["params"]) for c in card["checks"]], [("fail", "non_finite", ["noise_level"])])
        self.assertIn("NaN", card["checks"][0]["what"])
        self.assertIn("a check failed (exit 3)", self.synth.outputs[("it6", "build")].stdout)
        self.assertEqual([r["id"] for r in card["parameters"] if r["verdict"] == "unknown"], ["noise_level"])
        self.assertEqual([r["id"] for r in card["parameters"] if r["verdict"] == "unexpected"], [])
        self.assertEqual(card["header"]["verdict_counts"], {"as_expected": 11, "improved": 0, "unchanged": 5, "unexpected": 0, "unknown": 1, "watch": 2, "worse": 0})

    # ---- 2. the probe -----------------------------------------------------------------------------------------------
    def test_s3_2_the_probe_run_wrote_its_ledger_record_and_the_f3_figure(self):
        proc = self.synth.probe_output
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("wrote viz/ledger/probes/cut_scan.yaml and viz/out/probes/cut_scan/F3-cut_scan.*", proc.stdout)
        declared = yaml.safe_load((self.synth.dest / "viz" / "probes.yaml").read_text(encoding="utf-8"))[0]
        self.assertEqual(len(self.synth.probe_ledger), 1)
        rec = self.synth.probe_ledger[0]
        self.assertEqual((rec["knob"], rec["current"], rec["params"], rec["runner"]), ("cut", 1.0, ["sel_eff", "events_lost"], declared["runner"]))
        iterations = io.read_yaml(self.synth.dest / "viz" / "ledger" / "iterations.yaml")
        self.assertEqual(rec["code_digest"], iterations[-1]["code_digest"])  # the code that ran is the code of the open iteration
        want = self.doc["probes"]["cut_scan"]
        self.assertEqual([v["value"] for v in rec["values"]], want["values"])
        for v in rec["values"]:
            self.assertEqual((v["status"], v["exit_code"], v["error"]), ("ok", 0, None))
            self.assertEqual(v["out"], f"viz/out/probes/cut_scan/{v['value']}")
            self.assertTrue((self.synth.dest / v["out"] / "scalars.json").is_file())
        sel = [v["params"]["sel_eff"] for v in rec["values"]]
        lost = [v["params"]["events_lost"] for v in rec["values"]]
        self.assertEqual([round(x["value"], 3) for x in sel], [0.806, 0.785, 0.771, 0.757, 0.736])
        self.assertTrue(all(a["value"] > b["value"] for a, b in zip(sel, sel[1:])), "sel_eff must fall strictly as the cut rises")
        self.assertEqual([x["within"] for x in sel], [want["sel_eff"]["within"][str(v)] for v in want["values"]])  # inside up to 1.0 (and 1.2), outside at 1.5
        self.assertEqual([x["within"] for x in sel], [True, True, True, True, False])
        self.assertEqual([x["value"] for x in lost], [want["events_lost"]["value"]] * 5)
        self.assertTrue(all(x["within"] for x in lost))

    def test_s3_2_the_f3_card_marks_the_knob_values_outside_the_expectation(self):
        card = self.synth.probe_card
        vizcards.validate_card(card, "card of F3-cut_scan")
        self.assertEqual((card["id"], card["family"], card["iteration"], card["params_served"]), ("F3-cut_scan", "F3", None, ["sel_eff", "events_lost"]))
        self.assertEqual([(m["element"], m["label"]) for m in card["marked"]], [(x, "outside") for x in self.doc["probes"]["cut_scan"]["marked"]])
        self.assertIn("sel_eff", card["marked"][0]["reason"])
        d = self.synth.dest / "viz" / "out" / "probes" / "cut_scan"
        self.assertEqual(sorted(p.name for p in d.glob("F3-cut_scan.*")), [f"F3-cut_scan.{e}" for e in ("csv", "html", "json", "pdf", "png", "txt")])  # and its page (4-4)
        self.assertEqual((d / "F3-cut_scan.png").read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        proc = self.viz("show", "F3-cut_scan")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(proc.stdout.startswith((d / "F3-cut_scan.txt").read_text(encoding="utf-8").rstrip("\n")))

    def test_s3_2_probe_list_and_show_and_the_yes_gate(self):
        shown = self.viz("probe", "show", "cut_scan")
        self.assertEqual(shown.returncode, 0, shown.stderr)
        rows = [l for l in shown.stdout.splitlines() if re.match(r"^\d", l)]
        self.assertEqual([l.split()[0] for l in rows], ["0.5", "0.8", "1.0", "1.2", "1.5"])
        self.assertIn("(current)", rows[2])
        self.assertEqual([("OUTSIDE" in l) for l in rows], [False, False, False, False, True])
        listed = self.viz("probe", "list")
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertRegex(listed.stdout, r"cut_scan\s+cut\s+5\s+sel_eff, events_lost\s+120 s\s+\S+: 5 of 5 runs ok, 1 parameter value outside")
        ledger = self.synth.dest / "viz" / "ledger" / "probes" / "cut_scan.yaml"
        before = ledger.read_bytes()
        gate = self.viz("probe", "run", "cut_scan")  # no --yes: it says what it would run, and runs nothing
        self.assertEqual(gate.returncode, 1)
        self.assertIn("5 runs of:", gate.stdout)
        self.assertIn("confirm with --yes", gate.stdout)
        self.assertEqual(ledger.read_bytes(), before)

    # ---- 3. no ordering ---------------------------------------------------------------------------------------------
    def fresh_project(self, tmp):
        root = Path(tmp) / "synthetic"
        shutil.copytree(SYNTHETIC, root, ignore=ignore_run_artifacts)
        return root

    def test_s3_3_the_validators_reject_a_file_carrying_any_forbidden_ordering_key(self):
        import tempfile

        tmp = Path(tempfile.mkdtemp(prefix="vizkit-noorder-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        root = self.fresh_project(tmp)
        for command, rel, nested in (("ledger", "viz/ledger/steps.yaml", "compute_s"), ("question", "viz/ledger/questions.yaml", "evidence"),
                                     ("block", "viz/ledger/blockers.yaml", "blocks")):
            path = root / rel
            original = yaml.safe_load(path.read_text(encoding="utf-8"))
            self.assertEqual(self.viz(command, "list", root=root).returncode, 0, rel)  # the shipped file is valid
            keys = self.FORBIDDEN + ("Priority",)  # the match ignores case
            for key in keys:  # each key on its own, in a record
                data = yaml.safe_load(yaml.safe_dump(original))
                data[-1][key] = 1
                path.write_text(yaml.safe_dump(data), encoding="utf-8")
                proc = self.viz(command, "list", root=root)
                self.assertEqual(proc.returncode, 1, (rel, key))
                self.assertIn(f"the key '{key}' is an ordering", proc.stderr, (rel, key))
                self.assertIn("carries no ordering", proc.stderr)
            data = yaml.safe_load(yaml.safe_dump(original))  # and all of them at once, nested in a field: every one is found
            next(r for r in data if isinstance(r.get(nested), dict))[nested].update({k: 1 for k in keys})
            path.write_text(yaml.safe_dump(data), encoding="utf-8")
            proc = self.viz(command, "list", root=root)
            self.assertEqual(proc.returncode, 1, rel)
            self.assertIn(f"(and {len(keys) - 1} more)", proc.stderr, rel)
            path.write_text(yaml.safe_dump(original), encoding="utf-8")
            self.assertEqual(self.viz(command, "list", root=root).returncode, 0, rel)

    def test_s3_3_the_writer_stores_the_records_sorted_by_id_so_that_position_means_nothing(self):
        import tempfile

        tmp = Path(tempfile.mkdtemp(prefix="vizkit-sorted-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        root = self.fresh_project(tmp)
        path = root / "viz" / "ledger" / "steps.yaml"
        shuffled = list(reversed(yaml.safe_load(path.read_text(encoding="utf-8"))))
        path.write_text(yaml.safe_dump(shuffled, sort_keys=False), encoding="utf-8")
        self.assertEqual([r["id"] for r in yaml.safe_load(path.read_text(encoding="utf-8"))], ["s6", "s5", "s4", "s3", "s2", "s1", "s0"])
        self.assertEqual(self.viz("ledger", "note", "s5", "a note", root=root).returncode, 0)
        ids = [r["id"] for r in yaml.safe_load(path.read_text(encoding="utf-8"))]
        self.assertEqual(ids, sorted(ids))

    # ---- 4. the blockers and the status page ----------------------------------------------------------------------------
    def test_s3_4_status_at_it6_shows_the_blocker_board_of_the_manager_in_order_with_its_owners_ages_and_notes(self):
        md, js = self.synth.status_md["it6"], self.synth.status_json["it6"]
        truth = self.doc["blocker_board"]["it6"]
        want = [(w["id"], w["kind"], w["owner"], w["age_days"]) for w in truth]
        self.assertEqual(len(want), 12)  # sub-plan 4-0
        board = js["blocked"]["board"]
        self.assertEqual([(b["id"], b["kind"], b["owner"], b["age_days"]) for b in board], want)
        rows = [[c.strip() for c in l.strip("|").split(" | ")] for l in self.section(md, "4. What is blocked").splitlines()
                if l.startswith("| ") and not l.startswith("| Blocker")]
        self.assertEqual([(r[0], r[3], r[4], int(r[5].split()[0])) for r in rows], want)  # STATUS.md: the same rows in the same order
        for r, w in zip(rows, truth):  # and each row shows what the manager lists with it
            if w["shown_with"]:
                self.assertIn(w["shown_with"], " | ".join(r), w["id"])
        self.assertEqual(rows[2][2], "steps: s5; plan point U2")  # B2 tracks U2 and blocks s5: one row, no automatic blocker for U2
        self.assertNotIn("auto-open-point-U2", md)
        self.assertEqual([b["auto"] for b in board], [True, True, False, True, True, True, True, True, False, True, True, True])
        self.assertEqual(js["blocked"]["resolved_since"], [])

    def test_s3_4_the_next_decisions_are_rows_1_to_8_in_that_order_and_the_page_has_the_lines_of_4_0(self):
        js = self.synth.status_after_probe_json
        md = self.synth.status_after_probe_md
        lines = self.doc["status_lines"]["it6"]
        self.assertEqual([x["id"] for x in js["where"]["decisions_for_user"]], lines["decisions_for_user"])
        self.assertEqual(lines["decisions_for_user"], [w["id"] for w in self.doc["blocker_board"]["it6"]][:8])
        where, dis, prog = self.section(md, "1. Where we are"), self.section(md, "2. What still disagrees"), self.section(md, "3. What progressed")
        qt = lines["question_under_test"]
        self.assertIn(f"**Question under test:** {qt['id']} ({qt['state']}) — is the noise level stable from one iteration to the next?", where)
        self.assertIn("**Also under test:** Q2 (under_test) — does the new spectrum model describe bin 7?", where)
        self.assertIn("**Newest build of it6:** exit 3 (a check failed): non_finite on parameter noise_level; 1 value unknown (noise_level)", where)
        self.assertEqual((lines["build"]["exit"], js["where"]["open_iteration"]["build"]["exit"], js["where"]["open_iteration"]["build"]["unknown"]), (3, 3, ["noise_level"]))
        self.assertIn("**Cannot be judged now:**\n\n- `noise_level` — unknown (extract_failed)", dis)
        self.assertIn("- `noise_level` at it2 — eye worse, computed as_expected", dis)
        self.assertIn("blocker auto-eye-noise_level-it2 is open (no longer seen since it3)", dis)
        c = lines["compute"]
        self.assertIn(f"**Compute:** {c['used_s']} s used of {c['approved_s']} s approved in all; over its approval: s2: 900 s of 600 s, 300 s over;", prog)
        self.assertIn("- **Probe cut_scan:** 5 values of cut (0.5, 0.8, 1.0, 1.2, 1.5), outside at 1.5", prog)  # after the probe
        self.assertIn("Since the previous status (the build of it5, ", prog)
        self.assertNotIn("Probe cut_scan", self.synth.status_md["it6"])  # the page of the build itself, before the probe

    def test_s3_4_q3_is_under_test_with_it6_in_its_evidence_and_the_other_questions_are_as_shipped(self):
        from vizkit import questions
        from vizkit.project import Project

        qs = {q["id"]: q for q in questions.load_questions(Project(self.synth.dest).load())}
        self.assertEqual((qs["Q3"]["state"], qs["Q3"]["evidence"]["iterations"]), ("under_test", ["it6"]))
        self.assertEqual((qs["Q2"]["state"], qs["Q2"]["evidence"]["iterations"], qs["Q2"]["evidence"]["params"]), ("under_test", ["it4"], ["spectrum"]))
        self.assertEqual((qs["Q1"]["state"], qs["Q1"]["evidence"]["iterations"]), ("answered", ["it2"]))

    def test_s3_4_the_five_sections_come_in_the_order_of_3_4_and_both_forms_come_from_one_structure(self):
        md, js = self.synth.status_md["it6"], self.synth.status_json["it6"]
        self.assertEqual(re.findall(r"^## (\d)\. (.+)$", md, flags=re.M), self.FIVE_SECTIONS)
        self.assertTrue(md.startswith(f"# STATUS — synthetic — built {NOW}"))
        self.assertEqual(sorted(k for k in ("where", "disagree", "progress", "blocked", "panel") if k in js), ["blocked", "disagree", "panel", "progress", "where"])
        self.assertEqual((js["project"], js["built_at"], js["iteration"]), ("synthetic", NOW, "it6"))
        where = self.section(md, "1. Where we are")
        self.assertIn("**Current step:** s5 — measure again with the new spectrum model (open, since 2026-11-09)", where)
        self.assertIn("**Open iteration:** it6 — a corrupted noise product; targets: none declared", where)
        self.assertRegex(where, r"\*\*Last closed iteration:\*\* it5 — .*; reason: re-run of it4")
        self.assertIn("- `bkg_ratio` — still outside (outside_no_change) since it1", self.section(md, "2. What still disagrees"))
        self.assertIn("**The whole project:** 3 of 7 steps closed (1 open, 1 blocked, 1 sent back, 1 planned), 4 passes, 5 iterations closed; questions: under_test 2, answered 1; blockers: 12 open, 0 resolved",
                      self.section(md, "3. What progressed"))
        self.assertIn("1200 s used of 1200 s approved in all; over its approval: s2: 900 s of 600 s, 300 s over", self.section(md, "3. What progressed"))
        self.assertIn("![instrument panel](figures/F2-panel.png)", self.section(md, "5. The instrument panel"))
        self.assertIn("Verdicts at it6: unexpected 0 · worse 0 · improved 0 · as_expected 11 · unchanged 5 · watch 2 · unknown 1", md)

    def test_s3_4_the_page_on_disk_is_the_one_the_probe_run_left_and_viz_status_agrees(self):
        out = self.synth.dest / "viz" / "out"
        self.assertEqual((out / "STATUS.md").read_text(encoding="utf-8"), self.synth.status_after_probe_md)  # `viz probe run` refreshed the page (C21)
        self.assertEqual(json.loads((out / "status.json").read_text(encoding="utf-8")), self.synth.status_after_probe_json)
        proc = self.viz("status")  # nothing changed since: no note, and the page it prints is the page it wrote
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(proc.stdout.startswith("note:"))
        self.assertEqual(proc.stdout.rstrip("\n"), self.synth.status_after_probe_md.rstrip("\n"))
        self.assertNotIn("status_stale", self.viz("check").stdout)
        self.assertIn("refreshed viz/out/STATUS.md, status.json, status.html, index.html, INDEX.md and index.json (a ledger changed)", self.synth.probe_output.stdout)
        # the two pages differ in what the probe added and nothing else
        before, after = self.synth.status_md["it6"].splitlines(), self.synth.status_after_probe_md.splitlines()
        self.assertEqual([l for l in after if l not in before], ["- **Probe cut_scan:** 5 values of cut (0.5, 0.8, 1.0, 1.2, 1.5), outside at 1.5"])
        self.assertEqual([l for l in before if l not in after], ["- **Probes run:** none"])

    def test_s3_4_the_decisions_asked_stay_open_through_the_run_with_a_note_when_their_cause_goes(self):
        records = {it: {b["id"]: b for b in self.synth.blocker_records[it]} for it in IDS6}

        def opened(it):
            return sorted(i for i, b in records[it].items() if not b.get("resolved"))

        def notes(it):
            return {i: b["note"] for i, b in records[it].items() if b.get("note")}

        steady = ["B1", "B2", "auto-open-point-U4", "auto-open-point-U5", "auto-step-s3-sent_back", "auto-step-s4-blocked"]  # no blocker for U2: B2 tracks it
        for it in IDS6:  # nothing the build raised is ever resolved by the build for these: no check passed, no step left its state, no point was closed
            self.assertEqual([i for i, b in records[it].items() if b.get("resolved")], [], it)
        self.assertEqual(opened("it1"), sorted(steady + ["auto-unexpected-bkg_ratio-it1", "auto-unexpected-res.model_pattern.runs_p-it1"]))  # (no on_unexpected there)
        self.assertEqual(notes("it1"), {})
        self.assertEqual(opened("it2"), sorted(steady + ["auto-unexpected-bkg_ratio-it1", "auto-unexpected-res.model_pattern.runs_p-it1", "auto-eye-noise_level-it2"]))
        self.assertEqual(notes("it2"), {"auto-unexpected-bkg_ratio-it1": "no longer seen since it2", "auto-unexpected-res.model_pattern.runs_p-it1": "no longer seen since it2"})
        self.assertEqual(notes("it3")["auto-eye-noise_level-it2"], "no longer seen since it3")
        # (peak_width, events_lost and repro_probe are unexpected too, at it2, it3 and it5, but they have an on_unexpected: no blocker)
        self.assertFalse([i for i in opened("it5") if "peak_width" in i or "events_lost" in i or "repro_probe" in i])
        self.assertEqual(opened("it4"), sorted(opened("it3") + ["auto-unexpected-fit_corr-it4", "auto-unexpected-spectrum-it4"]))
        self.assertEqual({k: v for k, v in notes("it5").items() if k.endswith("-it4")}, {"auto-unexpected-fit_corr-it4": "no longer seen since it5", "auto-unexpected-spectrum-it4": "no longer seen since it5"})
        self.assertEqual(opened("it6"), sorted(opened("it5") + ["auto-check-non_finite-parameter-noise_level"]))
        self.assertEqual(len(opened("it6")), 12)
        for it in IDS6:  # the two shipped blockers are never touched by a build; B2 keeps its plan point
            self.assertEqual((str(records[it]["B1"]["since"]), str(records[it]["B2"]["since"]), records[it]["B2"]["plan_point"]), ("2026-11-01", "2026-11-08", "U2"))

    def test_s3_4_the_step_board_shows_b2_under_s5(self):
        import csv

        with open(self.synth.dest / "viz" / "out" / "process" / "F4-board.csv", newline="", encoding="utf-8") as fh:
            rows = {r["id"]: r for r in csv.DictReader(fh)}
        self.assertEqual(rows["s5"]["blocked_by"], "B2: approve the compute for step s5 (user_decision, user)")  # C17: an open step, with the blocker that names it
        self.assertIn("auto-step-s4-blocked", rows["s4"]["blocked_by"])
        self.assertIn("auto-step-s3-sent_back", rows["s3"]["blocked_by"])

    def test_s3_4_closing_it6_without_the_flag_is_refused_and_with_it_the_close_record_carries_the_failing_check(self):
        import tempfile

        tmp = Path(tempfile.mkdtemp(prefix="vizkit-failedclose-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        root = copy_of(self.synth, tmp)
        proc = self.viz("iter", "close", "--reason", "r", root=root)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("the newest build of 'it6' failed a check (non_finite on parameter noise_level)", proc.stderr)
        self.assertIsNone([r for r in io.read_yaml(root / "viz" / "ledger" / "iterations.yaml") if r["id"] == "it6"][0]["closed"])
        closed = closed_run().dest  # closed once per test process, with the flag
        rec = [r for r in io.read_yaml(closed / "viz" / "ledger" / "iterations.yaml") if r["id"] == "it6"][0]
        self.assertEqual(rec["failing_checks"], [{"check": "non_finite", "where": "parameter noise_level"}])
        self.assertIn("- **closed with failing checks:** non_finite on parameter noise_level", (closed / "viz" / "out" / "SCORECARD.md").read_text(encoding="utf-8"))
        self.assertIn("**closed with failing checks:** non_finite on parameter noise_level", (closed / "viz" / "out" / "STATUS.md").read_text(encoding="utf-8"))

    def test_s3_4_every_build_kept_what_it_saw_and_every_close_kept_its_figures(self):
        out = self.synth.dest / "viz" / "out"
        names = sorted(p.stem for p in (out / "status-history").glob("*.json"))
        self.assertEqual(len(names), 8)  # one per build: it1, it2 twice, it3, it4, it5 twice (the determinism check), it6
        self.assertEqual(sorted(names)[0], "2026-11-11T09-00-00")  # the frozen clock: the later ones in the same second are -2, -3, ...
        for it in IDS:  # kept when the iteration was closed (C8)
            self.assertTrue((out / "history" / it / "figures" / "F2-panel.png").is_file(), it)
        self.assertFalse((out / "history" / "it6").exists())  # it6 is open

    def test_s3_4_the_process_figures_of_the_ledgers_are_drawn_with_every_build(self):
        d = self.synth.dest / "viz" / "out" / "process"
        want = [f"F4-{n}.{e}" for n in ("blockers", "board", "burnup", "compute", "passes") for e in ("csv", "html", "json", "pdf", "png", "txt")]  # (and the page of each)
        self.assertEqual(sorted(p.name for p in d.iterdir()), want)
        for n in ("blockers", "board", "burnup", "compute", "passes"):
            card = json.loads((d / f"F4-{n}.json").read_text(encoding="utf-8"))
            vizcards.validate_card(card, f"card of F4-{n}")
            self.assertEqual((card["id"], card["family"]), (f"F4-{n}", "F4"))

    # ---- 5. predictions ----------------------------------------------------------------------------------------------
    def test_s3_5_an_extra_iteration_opened_with_predictions_says_as_predicted_and_against_prediction(self):
        import subprocess, tempfile

        tmp = Path(tempfile.mkdtemp(prefix="vizkit-predict-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        root = copy_of(closed_run(), tmp)  # it6 closed: nothing is open
        text = (root / "configs" / "it5.yaml").read_text(encoding="utf-8")
        new = text.replace("peak_width: {value: 10.60, unc: 0.05}", "peak_width: {value: 10.20, unc: 0.05}") + "cut: 1.2\n"
        self.assertNotEqual(new, text)  # a seventh iteration: the selection cut is tightened (sel_eff falls) and the peak is narrowed (peak_width falls)
        (root / "configs" / "it7.yaml").write_text(new, encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k != "SYNTH_HIDDEN_STATE"}
        gen = subprocess.run([PYTHON, "-P", "generate.py", "--config", "configs/it7.yaml", "--out", "work"], cwd=root, env=env, capture_output=True, text=True)
        self.assertEqual(gen.returncode, 0, gen.stderr)
        proc = self.viz("iter", "open", "tighten the cut and narrow the peak", "--id", "it7", "--config", "configs/it7.yaml",
                        "--targets", "sel_eff,peak_width,calib_offset,cost_per_event,bkg_ratio",
                        "--predict", "sel_eff:lower,peak_width:higher,calib_offset:unchanged,cost_per_event:higher", root=root)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        proc = self.viz("build", root=root)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        out = root / "viz" / "out"
        card = json.loads((out / "scorecard.json").read_text(encoding="utf-8"))
        got = {t["param"]: (t["prediction"], t["outcome"]) for t in card["header"]["targets_outcome"]}
        self.assertEqual(got, {"sel_eff": ("lower", "as predicted"), "peak_width": ("higher", "against prediction"), "calib_offset": ("unchanged", "as predicted"),
                               "cost_per_event": ("higher", "not significant"), "bkg_ratio": (None, "no prediction")})
        verdicts = {r["id"]: r["verdict"] for r in card["parameters"]}
        self.assertEqual((verdicts["sel_eff"], verdicts["bkg_ratio"]), ("worse", "unchanged"))  # the verdicts are the engine's: a prediction never feeds into them
        md = (out / "SCORECARD.md").read_text(encoding="utf-8")
        header = next(l for l in md.splitlines() if l.startswith("- **targets:**"))
        self.assertIn("sel_eff: worse — as predicted [lower]", header)
        self.assertIn("peak_width: ", header)
        self.assertIn("— against prediction [higher]", header)
        self.assertIn("bkg_ratio: unchanged — no prediction", header)
        record = next(r for r in io.read_yaml(root / "viz" / "ledger" / "iterations.yaml") if r["id"] == "it7")
        self.assertEqual(record["predictions"], {"sel_eff": "lower", "peak_width": "higher", "calib_offset": "unchanged", "cost_per_event": "higher"})
        status = (out / "STATUS.md").read_text(encoding="utf-8")  # the status page of that build carries the outcomes too
        self.assertIn("sel_eff: worse — as predicted", self.section(status, "1. Where we are"))
        self.assertIn("— against prediction", self.section(status, "1. Where we are"))


def tree_hashes(root: Path) -> dict:
    """{relative path: sha256} of every file under ``root`` (to show that a command wrote nothing)."""
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}


HAVE_PDF_TOOLS = shutil.which("xelatex") is not None and shutil.which("pdftotext") is not None


class StepFour(unittest.TestCase):
    """Sub-plan 4-4: the acceptance of step 4, driven through bin/viz only, on the state the shared run ends in (it6, open, after the probe).

    Item 1 of 4-4 (the earlier steps) is the rest of this module, which runs against the same project; the first test here ties it to the
    board, the questions and the status lines of 4-0 as the user's page shows them. Items 2 and 3 (the pages, the crawl, the agreement of
    ``status.html`` with ``STATUS.md``) are here; item 4 (the PDF) is ``StepFourPdf``; item 5 is ``Timing`` and test_zz_budget."""

    SECTIONS = ["1. Where we are", "2. What still disagrees", "3. What progressed", "4. What is blocked", "5. The instrument panel"]
    PAGES = ("INDEX.md", "index.json", "index.html", "status.html", "panel.html", "changes.html")

    @classmethod
    def setUpClass(cls):
        cls.synth = shared_run()
        cls.out = cls.synth.dest / "viz" / "out"
        cls.doc = yaml.safe_load((SYNTHETIC / "expected_verdicts.yaml").read_text(encoding="utf-8"))
        cls.truth, _ = load_truth()

    def viz(self, *args, root=None):
        return run_viz("--project", str(root or self.synth.dest), *args, env={"VIZ_NOW": NOW})

    def html_pages(self):
        return sorted(p for p in self.out.rglob("*.html") if not {"history", "blind"} & set(p.relative_to(self.out).parts))

    def figure_cards(self):
        return sorted(self.out.glob("figures/*.json")) + sorted(self.out.glob("probes/*/F3-*.json")) + sorted(self.out.glob("process/F4-*.json"))

    # ---- 1. the earlier steps ---------------------------------------------------------------------------------------------
    def test_s4_1_the_earlier_steps_hold_and_the_user_page_shows_the_board_the_questions_and_the_status_lines_of_4_0(self):
        cells = [(p, it) for p, by_it in self.truth.items() for it in by_it]
        self.assertEqual(len(cells), 114)
        produced = self.synth.table()
        self.assertEqual([(p, it, produced[p][it], self.truth[p][it]) for p, it in cells if produced[p][it] != self.truth[p][it]], [])
        self.assertEqual(self.synth.build_codes, {"it1": [0], "it2": [0, 0], "it3": [2], "it4": [0], "it5": [0], "it6": [3]})
        self.assertEqual([self.synth.build_codes[it][-1] for it in IDS6], [0, 0, 2, 0, 0, 3])
        rec = self.synth.probe_ledger[0]  # the probe
        self.assertEqual([v["value"] for v in rec["values"]], self.doc["probes"]["cut_scan"]["values"])
        self.assertEqual([v["params"]["sel_eff"]["within"] for v in rec["values"]], [True, True, True, True, False])
        # what the user reads, status.html: the board of 4-0 in the manager's order with its owners and ages, and the status lines
        lines = scan(self.out / "status.html").main_lines
        a, b = lines.index("4. What is blocked"), lines.index("5. The instrument panel")
        rows = [l.split(" | ") for l in lines[a + 1:b] if " | " in l and not l.startswith("Blocker | ")]
        want = [(w["id"], w["kind"], w["owner"], w["age_days"]) for w in self.doc["blocker_board"]["it6"]]
        self.assertEqual([(r[0], r[3], r[4], int(r[5].split()[0])) for r in rows], want)
        for r, w in zip(rows, self.doc["blocker_board"]["it6"]):
            self.assertIn(w["shown_with"], " | ".join(r), w["id"])
        truth = self.doc["status_lines"]["it6"]
        c, d = lines.index("1. Where we are"), lines.index("2. What still disagrees")
        where = lines[c + 1:d]
        decisions = where[where.index(next(l for l in where if l.startswith("Next decisions asked of the user"))) + 1:]
        self.assertEqual([l.split(" (", 1)[0] for l in decisions], truth["decisions_for_user"])
        qt = truth["question_under_test"]
        self.assertTrue(any(l.startswith(f"Question under test: {qt['id']} ({qt['state']}) — ") for l in where))
        self.assertTrue(any(l.startswith("Also under test: Q2 (under_test) — ") for l in where))
        self.assertTrue(any(l.startswith("Newest build of it6: exit 3 (a check failed): non_finite on parameter noise_level; 1 value unknown (noise_level)") for l in where))
        self.assertIn("unknown (extract_failed)", " ".join(lines[d + 1:a]))  # "cannot be judged now"

    # ---- 2. the pages -----------------------------------------------------------------------------------------------------
    def test_s4_2_the_pages_of_it6_exist_and_every_figure_has_its_page(self):
        for name in self.PAGES:
            self.assertTrue((self.out / name).is_file(), name)
        cards = self.figure_cards()
        ids = [json.loads(c.read_text(encoding="utf-8"))["id"] for c in cards]
        self.assertIn("F3-cut_scan", ids)  # the probe's figure has its page too
        self.assertTrue(any(i.startswith("F4-") for i in ids))  # and the process figures
        self.assertGreater(len(cards), 40)
        pages = {p.relative_to(self.out).as_posix() for p in self.html_pages()}
        for card in cards:
            self.assertIn(card.with_suffix(".html").relative_to(self.out).as_posix(), pages, card.name)  # next to its five files
        self.assertEqual(len(pages), len(cards) + 4)  # and the four pages that are no figure's: index, status, panel, changes
        self.assertEqual(len(pages), 53)  # 43 figures, 5 process figures, the probe's, and those four: what the README of the bed says
        head = (self.out / "INDEX.md").read_text(encoding="utf-8").split("## Attention")[0]
        self.assertIn("[status.html](status.html), [index.html](index.html).", head)  # INDEX.md links the pages that exist (no snapshot.pdf in this run)

    def test_s4_2_a_crawl_from_index_and_status_reaches_every_page_and_every_link_resolves_inside_viz_out(self):
        base = self.out.resolve()
        seen, queue, refs = set(), [self.out / "index.html", self.out / "status.html"], 0
        while queue:
            page = queue.pop()
            if page in seen:
                continue
            seen.add(page)
            s = scan(page)
            self.assertEqual(s.errors, [], page.name)
            self.assertEqual(s.scripts, 0, page.name)
            for ref in s.links + s.srcs:
                refs += 1
                self.assertFalse(ref.startswith(("/", "http:", "https:", "ftp:", "file:", "//", "mailto:")), (page.name, ref))
                target = page if ref.startswith("#") else (page.parent / ref.split("#")[0]).resolve()
                self.assertTrue(target.is_relative_to(base), (page.name, ref))  # nothing points outside viz/out/
                self.assertTrue(target.is_file(), (page.relative_to(self.out).as_posix(), ref))
                if target.suffix == ".html":
                    queue.append(self.out / target.relative_to(base))
        self.assertEqual({p.relative_to(self.out).as_posix() for p in seen}, {p.relative_to(self.out).as_posix() for p in self.html_pages()})
        self.assertGreater(refs, 500)  # a crawl that found nothing would prove nothing
        for page in self.html_pages():  # and nothing is fetched from the network or named by an absolute path of this machine
            text = page.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"https?://|ftp://|//cdn|@import|url\(", page.name)
            self.assertNotIn(str(self.synth.dest), text, page.name)
            self.assertNotIn("/home/", text, page.name)

    # ---- 3. agreement -----------------------------------------------------------------------------------------------------
    def test_s4_3_status_html_and_status_md_carry_the_same_text_after_the_probe_too(self):
        md = md_lines((self.out / "STATUS.md").read_text(encoding="utf-8"))
        html = scan(self.out / "status.html").main_lines
        self.assertEqual(html, md)  # the same sections, rows and numbers, line by line
        self.assertEqual([l for l in md if l in self.SECTIONS], self.SECTIONS)
        self.assertGreater(len(md), 60)
        # the probe ran after the last build, and both forms carry it: the page followed the ledger, not only the build
        self.assertIn("Probe cut_scan: 5 values of cut (0.5, 0.8, 1.0, 1.2, 1.5), outside at 1.5", html)
        self.assertEqual((self.out / "STATUS.md").read_text(encoding="utf-8"), self.synth.status_after_probe_md)

    def test_s4_3_a_ledger_command_moves_the_html_pages_with_the_markdown_ones(self):
        import tempfile

        with tempfile.TemporaryDirectory(prefix="vizkit-s4-") as tmp:
            root = copy_of(self.synth, tmp)
            before = tree_hashes(root / "viz" / "out")
            proc = self.viz("block", "add", "approve the second scan", "--kind", "user_decision", "--owner", "user", "--id", "B7", root=root)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("refreshed viz/out/STATUS.md, status.json, status.html, index.html, INDEX.md and index.json (a ledger changed)", proc.stdout)
            after = tree_hashes(root / "viz" / "out")
            changed = sorted(n for n in after if before.get(n) != after[n])
            self.assertEqual(changed, ["INDEX.md", "STATUS.md", "index.html", "index.json", "status.html", "status.json"])  # the panel, the changes and the figure pages stay
            out = root / "viz" / "out"
            html = scan(out / "status.html").main_lines
            self.assertEqual(html, md_lines((out / "STATUS.md").read_text(encoding="utf-8")))
            self.assertTrue(any(l.startswith("B7 (user_decision, the user, 0 days)") for l in html))  # on the user's page, in the next decisions
            self.assertIn("**Open blockers by owner:** user 9, agent 3, external 1", (out / "INDEX.md").read_text(encoding="utf-8"))
            self.assertEqual(self.viz("status", root=root).returncode, 0)  # and viz status changes nothing further
            self.assertEqual(tree_hashes(out), after)

    def test_s4_reading_commands_write_nothing(self):
        before = tree_hashes(self.synth.dest / "viz")
        for args, code in ((("show", "F2-panel"), 0), (("why", "sel_eff"), 0), (("compare", "it2", "it4"), 0), (("ledger", "list"), 0), (("question", "list"), 0),
                           (("block", "list"), 0), (("probe", "list"), 0), (("probe", "show", "cut_scan"), 0), (("iter", "list"), 0), (("check",), 3)):
            proc = self.viz(*args)
            self.assertEqual(proc.returncode, code, (args, proc.stderr))
        self.assertEqual(tree_hashes(self.synth.dest / "viz"), before)


@unittest.skipUnless(HAVE_PDF_TOOLS, "xelatex or pdftotext is not installed (the PDF is made locally with xelatex and read with pdftotext)")
class StepFourPdf(unittest.TestCase):
    """Item 4 of 4-4: `viz pdf` at it6 builds ``snapshot.pdf``, whose text holds the status sections in order and all 19 parameter ids. It runs
    on a copy of the shared run (``pdf_run``), so the other tests do not pay for xelatex."""

    @classmethod
    def setUpClass(cls):
        cls.pdfrun = pdf_run()
        cls.pdf = cls.pdfrun.pdf_path
        cls.text = subprocess.run(["pdftotext", str(cls.pdf), "-"], capture_output=True, text=True, check=True).stdout

    def test_s4_4_viz_pdf_at_it6_builds_snapshot_pdf(self):
        out = self.pdfrun.pdf_output.stdout
        m = re.match(r"wrote viz/out/snapshot\.pdf \((\d+) pages, iteration it6, (\d+) figures from the current build\); sources in viz/out/snapshot/\n$", out)
        self.assertIsNotNone(m, out)
        pages = int(m.group(1))
        self.assertGreater(pages, 20)
        self.assertEqual(self.pdf.read_bytes()[:5], b"%PDF-")
        self.assertEqual(self.text.count("\f"), pages)  # pdftotext ends every page with a form feed
        self.assertGreater(int(m.group(2)), 40)  # the figures of the current build, the probe's and the process figures among them
        self.assertTrue((self.pdfrun.dest / "viz" / "out" / "snapshot" / "snapshot.tex").is_file())  # the sources stay, to remake the PDF by hand

    def test_s4_4_the_text_holds_the_status_sections_in_order_and_all_19_parameter_ids(self):
        text = re.sub(r"\s+", " ", self.text)
        at = -1
        for title in StepFour.SECTIONS:
            pos = text.find(title, at + 1)
            self.assertGreater(pos, at, title)
            at = pos
        self.assertEqual(len(PARAMS), 19)
        flat = re.sub(r"\s+", "", self.text)  # (an identifier may break across two lines in a narrow table cell)
        self.assertEqual([p for p in PARAMS if p not in flat], [])
        first = self.text.split("\f")[0]
        self.assertIn("STATUS", first)  # the status page comes first
        self.assertIn("1. Where we are", first)

    def test_s5_c26_no_id_of_the_blocker_table_or_the_residual_table_is_broken_inside_a_word(self):
        status = json.loads((self.pdfrun.dest / "viz" / "out" / "status.json").read_text(encoding="utf-8"))
        ids = [b["id"] for b in status["blocked"]["board"]] + [r["param"] for r in status["disagree"]["residuals"]]
        self.assertEqual(len(ids), 14)  # the twelve rows of the board and the two curves of the residual list
        raw = subprocess.run(["pdftotext", "-raw", str(self.pdf), "-"], capture_output=True, text=True, check=True).stdout
        joined = re.sub(r"([-_.])[ \t]*\n[ \t]*", r"\1", raw)  # a line may end after - _ . : join those lines
        self.assertEqual([i for i in ids if i not in joined], [])  # every id is whole once they are joined: no break inside a word
        from vizkit import pdf as vizpdf

        def broken_after_a_separator(i):
            pieces = vizpdf.id_pieces(i)
            return any("".join(pieces[:k]) + "\n" + "".join(pieces[k:]) in raw for k in range(1, len(pieces)))
        self.assertTrue([i for i in ids if broken_after_a_separator(i)], "no id broke at all: this check would prove nothing")  # (the long ones do)

    def test_s4_4_the_pdf_changes_nothing_but_the_links_of_index_md(self):
        shared = shared_run()
        for name in ("STATUS.md", "status.json", "status.html", "index.html", "panel.html", "changes.html", "SCORECARD.md", "scorecard.json"):
            self.assertEqual((self.pdfrun.dest / "viz" / "out" / name).read_bytes(), (shared.dest / "viz" / "out" / name).read_bytes(), name)
        before = (shared.dest / "viz" / "out" / "INDEX.md").read_text(encoding="utf-8").splitlines()
        after = (self.pdfrun.dest / "viz" / "out" / "INDEX.md").read_text(encoding="utf-8").splitlines()
        self.assertEqual([l for l in before if l not in after], [l for l in before if l.startswith("Read next:")])
        self.assertEqual([l for l in after if l not in before], [before[[i for i, l in enumerate(before) if l.startswith("Read next:")][0]].rstrip(".") + ", [snapshot.pdf](snapshot.pdf)."])
        index = json.loads((self.pdfrun.dest / "viz" / "out" / "index.json").read_text(encoding="utf-8"))
        self.assertEqual([x["path"] for x in index["surfaces"]][-1], "snapshot.pdf")


class StepFive(unittest.TestCase):
    """Sub-plan 5-0 on the synthetic project, through bin/viz: C27 (the plan document behind the ledger), C29 (the wordings of the fresh reader)
    and C30 (the step an iteration names). The rest of 5-0 is in test_step5_carried.py and test_pdf.py."""

    @classmethod
    def setUpClass(cls):
        cls.synth = shared_run()
        cls.out = cls.synth.dest / "viz" / "out"
        cls.doc = yaml.safe_load((SYNTHETIC / "expected_verdicts.yaml").read_text(encoding="utf-8"))

    def viz(self, *args, root=None):
        return run_viz("--project", str(root or self.synth.dest), *args, env={"VIZ_NOW": NOW})

    def test_s5_c27_resolving_b2_makes_the_status_page_say_that_the_plan_document_is_behind_the_ledger(self):
        import tempfile

        line = "**The plan document is behind the ledger:** it still lists U2 as open; B2 was resolved on 2026-11-11."
        self.assertNotIn("behind the ledger", (self.out / "STATUS.md").read_text(encoding="utf-8"))  # B2 is open in the shared run
        with tempfile.TemporaryDirectory(prefix="vizkit-s5-") as tmp:
            root = copy_of(self.synth, tmp)
            exit_before = self.viz("check", root=root).returncode  # it6 fails a check: 3
            proc = self.viz("block", "resolve", "B2", "approved by the user", root=root)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out = root / "viz" / "out"
            md = (out / "STATUS.md").read_text(encoding="utf-8")
            self.assertIn(line, md)
            blocked = md.split("## 4. What is blocked")[1].split("\n## ")[0]
            self.assertLess(blocked.index("| Blocker |"), blocked.index(line))  # under the board
            self.assertEqual(scan(out / "status.html").main_lines, md_lines(md))  # the two forms say the same
            ids = [b["id"] for b in yaml.safe_load((root / "viz" / "ledger" / "blockers.yaml").read_text(encoding="utf-8"))]
            self.assertNotIn("auto-open-point-U2", ids)  # no blocker is raised for it
            self.assertEqual((exit_before, self.viz("check", root=root).returncode), (3, 3))  # and no exit code changes
            doc = root / "docs" / "open-points.md"  # the document catches up: the line goes
            doc.write_text(doc.read_text(encoding="utf-8").replace("on the user's yes.", "on the user's yes. *Closed:* approved."), encoding="utf-8")
            self.assertEqual(self.viz("status", root=root).returncode, 0)
            self.assertNotIn("behind the ledger", (out / "STATUS.md").read_text(encoding="utf-8"))

    def test_s5_c29_the_whole_project_names_every_state_that_has_steps(self):
        md = (self.out / "STATUS.md").read_text(encoding="utf-8")
        self.assertIn("- **The whole project:** 3 of 7 steps closed (1 open, 1 blocked, 1 sent back, 1 planned), ", md)  # the manager's own example

    def test_s5_c29_the_causes_note_says_no_longer_seen_since_and_the_board_follows_the_amended_ground_truth(self):
        md = (self.out / "STATUS.md").read_text(encoding="utf-8")
        self.assertNotIn("cause gone", md)
        js = json.loads((self.out / "status.json").read_text(encoding="utf-8"))
        self.assertNotIn("cause gone", json.dumps(js))
        want = {w["id"]: w["shown_with"] for w in self.doc["blocker_board"]["it6"] if w["shown_with"].startswith("no longer seen since")}
        self.assertEqual(want, {"auto-unexpected-bkg_ratio-it1": "no longer seen since it2", "auto-unexpected-fit_corr-it4": "no longer seen since it5",
                                "auto-unexpected-res.model_pattern.runs_p-it1": "no longer seen since it2",
                                "auto-unexpected-spectrum-it4": "no longer seen since it5", "auto-eye-noise_level-it2": "no longer seen since it3"})  # the manager's amendment
        rows = {b["id"]: b for b in js["blocked"]["board"]}
        for bid, text in want.items():
            self.assertEqual(rows[bid]["note"], text, bid)
            self.assertRegex(md, rf"\| {re.escape(bid)} \|[^\n]*\| {re.escape(text)}; ")  # on the board
        decisions = md.split("## 1. Where we are")[1].split("\n## ")[0]
        self.assertIn("— no longer seen since it2 —", decisions)  # in the next decisions
        self.assertIn("blocker auto-eye-noise_level-it2 is open (no longer seen since it3)", md)

    def test_s5_c29_cannot_be_judged_now_carries_the_unknowns_detail(self):
        md = (self.out / "STATUS.md").read_text(encoding="utf-8")
        disagree = md.split("## 2. What still disagrees")[1].split("\n## ")[0]
        self.assertIn("- `noise_level` — unknown (extract_failed): NaN or infinite value: 'value' has 1 NaN or infinite entry\n", disagree)

    def test_s5_c30_the_iterations_of_the_bed_name_steps_of_its_own_steps_ledger(self):
        records = yaml.safe_load((self.synth.dest / "viz" / "ledger" / "iterations.yaml").read_text(encoding="utf-8"))
        self.assertEqual({r["id"]: r["step"] for r in records}, {"it1": "s2", "it2": "s2", "it3": "s2", "it4": "s3", "it5": "s3", "it6": "s5"})
        known = {r["id"] for r in yaml.safe_load((self.synth.dest / "viz" / "ledger" / "steps.yaml").read_text(encoding="utf-8"))}
        self.assertTrue({r["step"] for r in records} <= known)
        import tempfile

        with tempfile.TemporaryDirectory(prefix="vizkit-s5-") as tmp:
            run = closed_run()  # no iteration open
            root = copy_of(run, tmp)
            proc = self.viz("iter", "open", "again", "--id", "it7", "--step", "3-5", root=root)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("'3-5' is not a step of the steps ledger; it holds: s0, s1, s2, s3, s4, s5, s6", proc.stderr)


class Timing(unittest.TestCase):
    def test_the_acceptance_run_stays_inside_its_share_of_the_budget(self):
        # six iterations through bin/viz with 43 figures each, five closes that keep their figures and blind sheets, a second build of it5
        # and the probe; the whole suite has 360 s (test_zz_budget.py checks the whole)
        run = shared_run()
        self.assertIsNotNone(run.elapsed)
        self.assertLess(run.elapsed, 120)


if __name__ == "__main__":
    unittest.main()
