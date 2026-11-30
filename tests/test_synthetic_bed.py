"""Tests of the synthetic test bed itself (sub-plan 1-7): files, generator, margins, local extensions."""

import datetime
import filecmp
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path

import numpy as np
import yaml

from common import SYNTHETIC, TempCase, run_viz

from synth_driver import ALL_ITERATIONS, ITERATIONS, PLANTED_LEDGERS, PYTHON, load_truth, shared_run
from vizkit import io
from vizkit.project import Project
from vizkit.verdict import CODES

IDS = ["it1", "it2", "it3", "it4", "it5"]
IDS6 = IDS + ["it6"]  # the sixth iteration was added in step 3
PARAMS = ["calib_offset", "sel_eff", "peak_width", "noise_level", "cost_per_event", "raw_events", "mean_pt", "bkg_ratio",
          "spectrum", "fit_corr", "fit_params", "pt_sample", "events_lost", "aux_ratio", "flagged_runs", "repro_probe",
          "model_pattern", "model_noise", "res.model_pattern.runs_p"]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def generate(cwd, config, out, hidden=False):
    env = dict(os.environ)
    env.pop("SYNTH_HIDDEN_STATE", None)
    if hidden:
        env["SYNTH_HIDDEN_STATE"] = "1"
    proc = subprocess.run([PYTHON, "-P", "generate.py", "--config", config, "--out", str(out)], cwd=cwd, env=env, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return proc


class BedFilesTests(unittest.TestCase):
    def test_it5_is_byte_identical_to_it4(self):
        self.assertEqual((SYNTHETIC / "configs" / "it5.yaml").read_bytes(), (SYNTHETIC / "configs" / "it4.yaml").read_bytes())
        for a, b in zip(IDS, IDS[1:-1]):  # and the others really differ
            self.assertNotEqual((SYNTHETIC / "configs" / f"{a}.yaml").read_bytes(), (SYNTHETIC / "configs" / f"{b}.yaml").read_bytes())

    def test_the_ground_truth_has_114_consistent_cells(self):
        truth, eye = load_truth()
        self.assertEqual(list(truth), PARAMS)
        self.assertEqual(sum(len(c) for c in truth.values()), 114)  # 16 parameters of step 1 (80 cells) + 3 of step 2 (15) + it6 (19)
        self.assertEqual(sum(len([i for i in c if i in IDS]) for c in truth.values()), 95)  # the cells of it1 to it5 are those of steps 1 and 2
        for param, cells in truth.items():
            self.assertEqual(list(cells), IDS6, param)
            for it, (verdict, reason) in cells.items():
                self.assertEqual(CODES[reason][0], verdict, f"{param} {it}: the reason code implies another verdict")
        self.assertEqual(eye, [("noise_level", "it2")])

    def test_watch_list_and_products_of_the_bed(self):
        watch = yaml.safe_load((SYNTHETIC / "viz" / "watch.yaml").read_text())
        self.assertEqual([w["id"] for w in watch], PARAMS)
        forms = {w["id"]: w["form"] for w in watch}
        self.assertEqual(forms["spectrum"], "curve")
        self.assertEqual(forms["fit_corr"], "matrix")
        self.assertEqual(forms["fit_params"], "vector")
        self.assertEqual(forms["pt_sample"], "sample")
        self.assertEqual(forms["flagged_runs"], "idset")
        self.assertEqual((forms["model_pattern"], forms["model_noise"]), ("curve", "curve"))
        self.assertEqual(sum(1 for f in forms.values() if f == "scalar"), 12)  # 11 of step 1 and the promoted residual statistic
        kinds = {w["id"]: w["expectation"]["kind"] for w in watch}
        self.assertEqual(kinds["events_lost"], "stage_consistency")
        self.assertEqual(kinds["flagged_runs"], "subset_of")
        self.assertEqual(kinds["raw_events"], "watch")
        self.assertNotIn("significance", next(w for w in watch if w["id"] == "mean_pt"))
        self.assertEqual(next(w for w in watch if w["id"] == "raw_events")["how"]["reader"], "product")
        self.assertEqual(next(w for w in watch if w["id"] == "events_lost")["how"]["reader"], "expr")
        products = yaml.safe_load((SYNTHETIC / "viz" / "products.yaml").read_text())
        self.assertEqual({p["id"] for p in products}, {"raw", "cutflow", "skim", "scalars", "spectrum", "fit", "aux", "runs", "pt_sample", "probe",
                                                       "model_pattern", "model_noise"})
        self.assertEqual([p["id"] for p in products if p["role"] == "input"], ["raw"])
        project = yaml.safe_load((SYNTHETIC / "viz" / "project.yaml").read_text())
        self.assertEqual((project["products_root"], project["code_paths"]), ("work", ["generate.py"]))

    def test_the_watch_list_shows_conditional_hints_and_a_symbol(self):
        watch = {w["id"]: w for w in yaml.safe_load((SYNTHETIC / "viz" / "watch.yaml").read_text())}
        self.assertEqual(watch["fit_corr"]["symbol"], "ρ")
        self.assertEqual(watch["aux_ratio"]["action_hints"], [{"when": ["extract_failed"], "text": "restore aux.json"}])
        self.assertEqual(watch["repro_probe"]["action_hints"], [{"when": ["non_reproducible"], "text": "re-run with a clean environment"}])
        self.assertEqual(watch["noise_level"]["action_hints"], ["re-check the noise calibration"])  # a plain hint: only on rows in Attention
        self.assertEqual(watch["cost_per_event"]["action_hints"][0]["when"], ["improved"])
        for pid, hints in ((p, w["action_hints"]) for p, w in watch.items() if "action_hints" in w):
            for h in hints:
                self.assertTrue(isinstance(h, str) or set(h) == {"when", "text"}, pid)
        # no ground-truth cell depends on a hint: the same 114 cells
        self.assertEqual(sum(len(c) for c in load_truth()[0].values()), 114)

    def test_the_readme_describes_every_planted_case(self):
        text = (SYNTHETIC / "README.md").read_text()
        for pid in PARAMS:
            self.assertIn(f"`{pid}`", text, pid)
        for needle in ("SYNTH_HIDDEN_STATE", "byte-identical", "expected_verdicts.yaml", "Margins"):
            self.assertIn(needle, text)

    def test_the_repository_copy_holds_no_run_artifacts(self):
        for name in ("work", "viz/out", "viz/ledger/iterations.yaml", "viz/ledger/eye.yaml", "viz/ledger/probes"):
            self.assertFalse((SYNTHETIC / name).exists(), name)
        # viz/ledger holds the three ledgers the example ships with (step 3), and nothing a run wrote
        self.assertEqual(sorted(p.name for p in (SYNTHETIC / "viz" / "ledger").iterdir()), sorted(PLANTED_LEDGERS))


class GeneratorTests(TempCase):
    def setUp(self):
        super().setUp()
        self.src = self.tmp / "src"
        shutil.copytree(SYNTHETIC, self.src, ignore=shutil.ignore_patterns("__pycache__"))

    def products(self, out):
        return {p.name: sha(p) for p in sorted(Path(out).iterdir())}

    def test_deterministic_for_every_config(self):
        for it in IDS6:
            generate(self.src, f"configs/{it}.yaml", self.tmp / "a")
            generate(self.src, f"configs/{it}.yaml", self.tmp / "b")
            self.assertEqual(self.products(self.tmp / "a"), self.products(self.tmp / "b"), it)

    def test_the_same_config_gives_the_same_bytes_in_a_fresh_directory(self):
        generate(self.src, "configs/it2.yaml", self.tmp / "x")
        generate(self.src, "configs/it2.yaml", self.tmp / "y" / "deeper")
        self.assertEqual(self.products(self.tmp / "x"), self.products(self.tmp / "y" / "deeper"))

    def test_stale_products_of_an_earlier_iteration_are_removed(self):
        generate(self.src, "configs/it2.yaml", self.tmp / "w")
        self.assertTrue((self.tmp / "w" / "aux.json").exists())
        generate(self.src, "configs/it3.yaml", self.tmp / "w")  # it3 does not write aux.json
        self.assertFalse((self.tmp / "w" / "aux.json").exists())
        self.assertEqual(self.products(self.tmp / "w"), self.products(self.tmp / "w"))
        generate(self.src, "configs/it4.yaml", self.tmp / "w")
        self.assertTrue((self.tmp / "w" / "aux.json").exists())

    def test_the_hidden_state_changes_only_the_probe(self):
        generate(self.src, "configs/it4.yaml", self.tmp / "clean")
        generate(self.src, "configs/it4.yaml", self.tmp / "hidden", hidden=True)
        a, b = self.products(self.tmp / "clean"), self.products(self.tmp / "hidden")
        self.assertEqual({k for k in a if a[k] != b[k]}, {"probe.json"})
        self.assertEqual(io.read_json(self.tmp / "clean" / "probe.json")["value"], 3.0)
        self.assertAlmostEqual(io.read_json(self.tmp / "hidden" / "probe.json")["value"], 3.2)

    def test_the_committed_references_can_be_regenerated_byte_for_byte(self):
        subprocess.run([PYTHON, "-P", "generate.py", "--write-refs", str(self.tmp / "refs2")], cwd=self.src, check=True)
        cmp = filecmp.dircmp(SYNTHETIC / "refs", self.tmp / "refs2")
        self.assertEqual((cmp.left_only, cmp.right_only, cmp.diff_files), ([], [], []))
        self.assertEqual(sorted(p.name for p in (SYNTHETIC / "refs").iterdir()), ["fit_reference.json", "model_ref.csv", "pt_reference.csv", "spectrum_band.csv"])

    def test_the_inputs_are_constant_across_iterations(self):
        hashes = set()
        for it in IDS6:
            generate(self.src, f"configs/{it}.yaml", self.tmp / "w")
            hashes.add(sha(self.tmp / "w" / "raw_events.csv"))
        self.assertEqual(len(hashes), 1)

    def test_the_model_curves_are_constant_across_iterations(self):
        import csv

        hashes = {"model_pattern.csv": set(), "model_noise.csv": set()}
        for it in IDS6:
            generate(self.src, f"configs/{it}.yaml", self.tmp / "w")
            for name in hashes:
                hashes[name].add(sha(self.tmp / "w" / name))
        self.assertEqual({k: len(v) for k, v in hashes.items()}, {"model_pattern.csv": 1, "model_noise.csv": 1})
        for name in hashes:
            with open(self.tmp / "w" / name) as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual([(float(r["x_lo"]), float(r["x_hi"])) for r in rows], [(float(i), float(i + 1)) for i in range(20)], name)

    def test_the_pattern_curve_runs_one_way_and_the_noise_curve_scatters(self):
        import csv

        generate(self.src, "configs/it1.yaml", self.tmp / "w")

        def pulls(name):
            def load(path):
                with open(path) as fh:
                    return list(csv.DictReader(fh))

            ref, model = load(SYNTHETIC / "refs" / "model_ref.csv"), load(self.tmp / "w" / name)
            return np.array([(float(m["y"]) - float(r["y"])) / math.hypot(float(m["unc"]), float(r["unc"])) for m, r in zip(model, ref)])

        pattern, noise = pulls("model_pattern.csv"), pulls("model_noise.csv")
        self.assertTrue(np.all(pattern[:10] > 0) and np.all(pattern[10:] < 0))  # positive below x = 10, negative above: two runs
        self.assertLessEqual(float(np.sum(pattern ** 2)) / 20, 1.6)
        self.assertLessEqual(float(np.sum(noise ** 2)) / 20, 1.6)
        self.assertGreaterEqual(float(np.sum(noise ** 2)) / 20, 0.6)
        self.assertGreater(int(np.sum(np.diff(np.sign(noise)) != 0)) + 1, 2)  # the noise changes sign many times

    def test_the_planted_products(self):
        generate(self.src, "configs/it3.yaml", self.tmp / "w3")
        cut = io.read_json(self.tmp / "w3" / "cutflow.json")
        skim_rows = len((self.tmp / "w3" / "skim.csv").read_text().splitlines()) - 1
        raw_rows = len((self.tmp / "w3" / "raw_events.csv").read_text().splitlines()) - 1
        self.assertEqual((raw_rows, cut["removed"], cut["events_out"], skim_rows), (5000, 1150, 3850, 3850 - 120))
        self.assertEqual(raw_rows - cut["removed"] - skim_rows, 120)  # the events lost without a cut
        self.assertFalse((self.tmp / "w3" / "aux.json").exists())
        generate(self.src, "configs/it4.yaml", self.tmp / "w4")
        cut = io.read_json(self.tmp / "w4" / "cutflow.json")
        skim_rows = len((self.tmp / "w4" / "skim.csv").read_text().splitlines()) - 1
        self.assertEqual(5000 - cut["removed"] - skim_rows, 0)
        self.assertEqual(io.read_json(self.tmp / "w4" / "runs.json"), {"flagged": [104, 107]})
        fit = io.read_json(self.tmp / "w4" / "fit.json")
        self.assertEqual((fit["corr"][0][1], fit["corr"][1][0]), (0.95, 0.95))
        self.assertEqual([fit["corr_unc"][i][j] for i in range(3) for j in range(3)], [0.0, 0.01, 0.01, 0.01, 0.0, 0.01, 0.01, 0.01, 0.0])

    def test_the_bump_is_in_bin_7_only_and_outside_the_band(self):
        import csv

        def spectrum(it):
            generate(self.src, f"configs/{it}.yaml", self.tmp / f"s{it}")
            with open(self.tmp / f"s{it}" / "spectrum.csv") as fh:
                return np.array([float(r["y"]) for r in csv.DictReader(fh)])

        with open(SYNTHETIC / "refs" / "spectrum_band.csv") as fh:
            band = [(float(r["lo"]), float(r["hi"])) for r in csv.DictReader(fh)]
        lo, hi = np.array([b[0] for b in band]), np.array([b[1] for b in band])
        for it in ("it1", "it2", "it3"):
            y = spectrum(it)
            self.assertTrue(np.all((y >= lo) & (y <= hi)), it)
        y3, y4 = spectrum("it3"), spectrum("it4")
        outside = np.where((y4 < lo) | (y4 > hi))[0]
        self.assertEqual(outside.tolist(), [7])
        self.assertTrue(np.array_equal(np.delete(y3, 7), np.delete(y4, 7)))  # the other bins are unchanged

    def test_the_pt_sample_is_compatible_with_its_reference(self):
        from scipy.stats import ks_2samp

        generate(self.src, "configs/it1.yaml", self.tmp / "w")
        sample = np.load(self.tmp / "w" / "pt_sample.npz")["pt"]
        ref = np.loadtxt(SYNTHETIC / "refs" / "pt_reference.csv", delimiter=",", skiprows=1)
        self.assertEqual((sample.size, ref.size), (2000, 2000))
        self.assertGreaterEqual(ks_2samp(sample, ref).pvalue, 0.05)

    def test_a_bad_config_is_refused(self):
        bad = self.tmp / "bad.yaml"
        bad.write_text((SYNTHETIC / "configs" / "it1.yaml").read_text() + "surprise: 1\n")
        proc = subprocess.run([PYTHON, "-P", "generate.py", "--config", str(bad), "--out", str(self.tmp / "o")], cwd=self.src, capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("unknown keys ['surprise']", proc.stderr)
        proc = subprocess.run([PYTHON, "-P", "generate.py"], cwd=self.src, capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)


class StepThreeBedTests(TempCase):
    """Sub-plan 3-5: what the sixth iteration, the knob ``cut``, ``--set``, the probe and the shipped ledgers add to the bed."""

    def setUp(self):
        super().setUp()
        self.src = self.tmp / "src"
        shutil.copytree(SYNTHETIC, self.src, ignore=shutil.ignore_patterns("__pycache__"))
        self.doc = yaml.safe_load((SYNTHETIC / "expected_verdicts.yaml").read_text(encoding="utf-8"))

    def gen(self, config, out, *extra, hidden=False):
        env = dict(os.environ)
        env.pop("SYNTH_HIDDEN_STATE", None)
        if hidden:
            env["SYNTH_HIDDEN_STATE"] = "1"
        return subprocess.run([PYTHON, "-P", "generate.py", "--config", f"configs/{config}.yaml", "--out", str(out), *extra], cwd=self.src, env=env,
                              capture_output=True, text=True)

    def products(self, out):
        return {p.name: sha(p) for p in sorted(Path(out).iterdir())}

    def project(self):
        return Project(self.src).load()

    def test_it6_is_it5_plus_the_one_line_nan_noise(self):
        it5, it6 = (SYNTHETIC / "configs" / "it5.yaml").read_bytes(), (SYNTHETIC / "configs" / "it6.yaml").read_bytes()
        self.assertEqual(it6, it5 + b"nan_noise: true\n")
        self.assertEqual(it5, (SYNTHETIC / "configs" / "it4.yaml").read_bytes())

    def test_nan_noise_changes_only_the_noise_level_in_scalars(self):
        self.assertEqual(self.gen("it5", self.tmp / "a", hidden=True).returncode, 0)
        self.assertEqual(self.gen("it6", self.tmp / "b", hidden=True).returncode, 0)
        a, b = self.products(self.tmp / "a"), self.products(self.tmp / "b")
        self.assertEqual({k for k in a if a[k] != b[k]}, {"scalars.json"})
        sa, sb = json.loads((self.tmp / "a" / "scalars.json").read_text()), json.loads((self.tmp / "b" / "scalars.json").read_text())
        self.assertTrue(math.isnan(sb["noise_level"]["value"]))
        self.assertEqual(sb["noise_level"]["unc"], 0.1)
        self.assertEqual({k: v for k, v in sa.items() if k != "noise_level"}, {k: v for k, v in sb.items() if k != "noise_level"})
        self.assertEqual(sa["noise_level"], {"value": 5.01, "unc": 0.1})

    def test_set_overrides_a_config_key_and_the_default_of_cut_changes_nothing(self):
        for it in IDS:
            self.assertEqual(self.gen(it, self.tmp / "plain").returncode, 0)
            self.assertEqual(self.gen(it, self.tmp / "set", "--set", "cut=1.0", "--set", "nan_noise=false").returncode, 0)
            self.assertEqual(self.products(self.tmp / "plain"), self.products(self.tmp / "set"), it)  # the knob's default is the current behaviour
        self.assertEqual(self.gen("it4", self.tmp / "eff", "--set", "selection_efficiency=0.80").returncode, 0)
        self.assertEqual(io.read_json(self.tmp / "eff" / "scalars.json")["sel_eff"]["value"], 0.8)
        self.assertEqual(self.gen("it4", self.tmp / "both", "--set", "cut=1.2", "--set", "nan_noise=true").returncode, 0)
        both = io.read_json(self.tmp / "both" / "scalars.json")
        self.assertEqual(both["sel_eff"]["value"], 0.757)
        self.assertTrue(math.isnan(both["noise_level"]["value"]))

    def test_a_bad_override_is_refused(self):
        for bad, needle in (("nonsense=1", "expected key=value"), ("cut", "expected key=value"), ("cut=20", "outside (0, 1]")):
            proc = self.gen("it4", self.tmp / "o", "--set", bad)
            self.assertNotEqual(proc.returncode, 0, bad)
            self.assertIn(needle, proc.stderr, bad)

    def test_the_cut_knob_gives_the_scan_its_shape_and_no_event_is_lost(self):
        probe = self.doc["probes"]["cut_scan"]
        values, sel = probe["values"], []
        for v in values:
            self.assertEqual(self.gen("it4", self.tmp / f"c{v}", "--set", f"cut={v}").returncode, 0, v)
            out = self.tmp / f"c{v}"
            cutflow = io.read_json(out / "cutflow.json")
            skim_rows = len((out / "skim.csv").read_text().splitlines()) - 1
            self.assertEqual(5000 - cutflow["removed"] - skim_rows, 0, v)  # events_lost: every removed event is in the cutflow
            sel.append(io.read_json(out / "scalars.json")["sel_eff"]["value"])
        self.assertEqual(sel, [0.806, 0.785, 0.771, 0.757, 0.736])
        self.assertTrue(all(a > b for a, b in zip(sel, sel[1:])), sel)  # strictly decreasing over the five values
        for v, s in zip(values, sel):
            d = abs(s - 0.8) / 0.05
            if probe["sel_eff"]["within"][str(v)]:
                self.assertLessEqual(d, 0.9, v)  # the margins of the other planted values
            else:
                self.assertGreaterEqual(d, 1.2, v)
        self.assertEqual([v for v in values if not probe["sel_eff"]["within"][str(v)]], [1.5])
        self.assertEqual(probe["marked"], ["1.5"])
        self.assertEqual(sel[2], 0.771)  # 1.0, the current value, is it4's efficiency

    def test_the_probe_declaration_is_the_one_3_5_asks_for(self):
        probes = yaml.safe_load((SYNTHETIC / "viz" / "probes.yaml").read_text(encoding="utf-8"))
        self.assertEqual(len(probes), 1)
        p = probes[0]
        self.assertEqual((p["id"], p["knob"], p["values"], p["current"], p["params"], p["timeout_s"]),
                         ("cut_scan", "cut", [0.5, 0.8, 1.0, 1.2, 1.5], 1.0, ["sel_eff", "events_lost"], 120))
        truth = self.doc["probes"]["cut_scan"]
        self.assertEqual((truth["knob"], truth["values"]), (p["knob"], p["values"]))
        self.assertTrue(p["runner"].startswith(PYTHON + " "), p["runner"])  # run without a shell: an absolute interpreter, as in bin/viz
        self.assertIn("--set cut={value} --out {out}", p["runner"])

    def test_the_shipped_ledgers_are_the_ones_3_5_lists(self):
        from vizkit import blockers, questions, steps

        project = self.project()
        by = {r["id"]: r for r in steps.load_steps(project)}
        self.assertEqual({k: v["status"] for k, v in by.items()},
                         {"s0": "closed", "s1": "closed", "s2": "closed", "s3": "sent_back", "s4": "blocked", "s5": "open", "s6": "planned"})
        self.assertEqual((by["s1"]["passes"], by["s1"]["compute_s"]), (2, {"approved": 600, "used": 300}))
        self.assertEqual(by["s2"]["compute_s"], {"approved": 600, "used": 900})  # an overrun
        self.assertEqual(by["s4"]["notes"], ["kind=approval_compute owner=user"])
        for sid in ("s0", "s1", "s2"):  # dates are fixed against VIZ_NOW = 2026-11-11T09:00:00
            self.assertLess(by[sid]["closed"], "2026-11-11")
        qs = {q["id"]: q for q in questions.load_questions(project)}
        self.assertEqual({k: v["state"] for k, v in qs.items()}, {"Q1": "answered", "Q2": "under_test", "Q3": "open"})
        self.assertEqual(qs["Q1"]["evidence"]["iterations"], ["it2"])
        self.assertEqual(qs["Q2"]["question"], "does the new spectrum model describe bin 7?")
        self.assertEqual((qs["Q2"]["evidence"]["iterations"], qs["Q2"]["evidence"]["params"]), (["it4"], ["spectrum"]))
        bl = {b["id"]: b for b in blockers.load_blockers(project)}
        self.assertEqual(sorted(bl), ["B1", "B2"])
        now = datetime.date(2026, 11, 11)
        self.assertEqual((bl["B1"]["what"], bl["B1"]["kind"], bl["B1"]["owner"], blockers.age_days(bl["B1"], now)),
                         ("a download returns HTTP 403", "external_access", "external", 10))
        self.assertEqual((bl["B2"]["what"], bl["B2"]["kind"], bl["B2"]["owner"], blockers.age_days(bl["B2"], now), bl["B2"]["blocks"]["steps"]),
                         ("approve the compute for step s5", "user_decision", "user", 3, ["s5"]))
        self.assertFalse(any(b["auto"] or b["resolved"] for b in bl.values()))

    def test_the_plan_document_is_open_points_with_u2_u4_and_u5_open(self):
        from vizkit import blockers

        project = self.project()
        doc = blockers.plan_doc_path(project)
        self.assertEqual(project.rel(doc), "docs/open-points.md")
        self.assertNotIn("plan", doc.name.lower())  # the repository's plan-file guard denies plan-named files
        points = {p["id"]: p for p in blockers.open_points(doc)}
        self.assertEqual(sorted(points), ["U2", "U4", "U5"])  # U1 is closed and U3 retired
        self.assertEqual(points["U2"]["text"], "approve the compute for step s5: on the user's yes.")
        self.assertEqual((points["U4"]["date"], points["U5"]["date"], points["U2"]["date"]), ("2026-11-04", None, None))  # U4 is dated (C13): its blocker is 7 days old
        self.assertEqual(points["U4"]["text"], "choose the binning of the spectrum (2026-11-04): the user's choice.")
        text = doc.read_text(encoding="utf-8")
        self.assertRegex(text, r"\*\*U1\*\*.*\*Closed:\*")
        self.assertRegex(text, r"\*\*U3\*\*.*\*Retired\*")

    def test_the_shipped_steps_carry_the_date_of_their_last_change_of_status_and_b2_tracks_the_plan_point_u2(self):
        from vizkit import blockers, steps

        project = self.project()
        since = {r["id"]: r["status_since"] for r in steps.load_steps(project)}
        self.assertEqual(since, {"s0": "2026-10-22", "s1": "2026-10-30", "s2": "2026-11-04", "s3": "2026-11-07", "s4": "2026-11-06", "s5": "2026-11-09", "s6": None})
        for r in steps.load_steps(project):  # the closed steps: their closed date; s5: its opened date (sub-plan 4-0)
            if r["status"] == "closed":
                self.assertEqual(r["status_since"], r["closed"][:10], r["id"])
        self.assertEqual(since["s5"], [r for r in steps.load_steps(project) if r["id"] == "s5"][0]["opened"][:10])
        bl = {b["id"]: b for b in blockers.load_blockers(project)}
        self.assertEqual((bl["B2"]["plan_point"], bl["B1"]["plan_point"]), ("U2", None))

    def test_the_readme_describes_what_step_3_added(self):
        text = (SYNTHETIC / "README.md").read_text(encoding="utf-8")
        for needle in ("114-cell", "nan_noise: true", "--set", "cut_scan", "VIZ_NOW", "it6", "open-points.md", "the executor's choice and it is inside", "blocker board"):
            self.assertIn(needle, text, needle)


class StepFourReadmeTests(unittest.TestCase):
    def test_the_readme_describes_what_step_4_added(self):
        text = (SYNTHETIC / "README.md").read_text(encoding="utf-8")
        for needle in ("What step 4 reads out of the bed", "status.html", "viz pdf", "snapshot.pdf", "synth_driver.py", "line by line", "53 pages"):
            self.assertIn(needle, text, needle)


class StepFiveReadmeTests(unittest.TestCase):
    def test_the_readme_describes_what_step_5_added(self):
        text = (SYNTHETIC / "README.md").read_text(encoding="utf-8")
        for needle in ("What step 5 reads out of the bed", "Step labels (C30)", "behind the ledger", "no longer seen since", "1 planned"):
            self.assertIn(needle, text, needle)


class MarginTests(unittest.TestCase):
    """A planted significant change exceeds its threshold by at least 2x; a non-significant one stays below 0.5x; a
    value within its expectation has d <= 0.9, one outside has d >= 1.2 (the correlation matrix cannot, see below)."""

    @classmethod
    def setUpClass(cls):
        cls.synth = shared_run()
        watch = yaml.safe_load((SYNTHETIC / "viz" / "watch.yaml").read_text())
        cls.rules = {w["id"]: w.get("significance") for w in watch}

    def threshold(self, row, rule):
        ch = row["change"]
        kind = ch["stat_kind"]
        if kind == "z":
            return float(rule["nsigma"])
        if kind in ("abs", "rel"):
            return float(rule[kind])
        if kind == "chi2":
            from scipy.stats import chi2

            ndf = int(re.search(r"for ndf (\d+)", row["detail"]).group(1))
            return float(chi2.isf(math.erfc(float(rule["nsigma"]) / math.sqrt(2)), ndf))
        return None

    def test_significant_changes_exceed_the_threshold_by_2x_and_the_others_stay_below_half(self):
        checked = 0
        for it in IDS6[1:]:
            for row in self.synth.cards[it]["parameters"]:
                ch = row["change"]
                if ch is None:
                    continue
                thr = self.threshold(row, self.rules[row["id"]])
                if thr is None:
                    continue
                stat = math.inf if ch["statistic"] == "inf" else float(ch["statistic"])
                checked += 1
                if ch["significant"]:
                    self.assertGreaterEqual(stat, 2 * thr, f"{row['id']} {it}: {stat} vs threshold {thr}")
                else:
                    self.assertLessEqual(stat, 0.5 * thr, f"{row['id']} {it}: {stat} vs threshold {thr}")
        self.assertGreater(checked, 40)

    def test_distances_within_are_at_most_0_9_and_outside_at_least_1_2(self):
        exceptions = {("fit_corr", "it4"), ("fit_corr", "it5"), ("fit_corr", "it6")}
        seen_outside = set()
        for it in IDS6:
            for row in self.synth.cards[it]["parameters"]:
                if row["within"] is None or row["d"] is None:
                    continue
                d = math.inf if row["d"] == "inf" else float(row["d"])
                if row["within"]:
                    self.assertLessEqual(d, 0.9, f"{row['id']} {it}")
                elif (row["id"], it) in exceptions:
                    seen_outside.add((row["id"], it))
                    # Amended 1-7: a bounded quantity is exempt from d >= 1.2 where its range makes that impossible. |rho| <= 1
                    # against the bound 0.9 gives d <= 1 + 0.1/0.9 = 1.11; rho12 = 0.95 gives d = 1 + 0.05/0.9 ...
                    self.assertAlmostEqual(d, 1.0 + 0.05 / 0.9, places=9)
                    self.assertLessEqual(d, 1.0 + 0.1 / 0.9)
                    self.assertLess(d, 1.2)
                    # ... and its violation must instead exceed the bound by at least 5 sigma (rho12 = 0.95 +- 0.01 against 0.9)
                    fit = io.read_json(self.synth.dest / "work" / "fit.json")  # the products of it5, generated from the config of it4
                    rho, sigma = fit["corr"][0][1], fit["corr_unc"][0][1]
                    self.assertEqual((rho, sigma), (0.95, 0.01))
                    self.assertGreaterEqual((abs(rho) - 0.9) / sigma, 5.0 - 1e-9, "the violation of the bound must be at least 5 sigma")
                else:
                    self.assertGreaterEqual(d, 1.2, f"{row['id']} {it}")
        self.assertEqual(seen_outside, exceptions)

    def test_the_model_curves_keep_their_margins(self):
        """Step 2: the pattern curve has a runs-test p <= 1e-3, the noise curve p >= 0.2, both chi2/ndf <= 1.6 (d <= 0.8); the
        promoted statistic res.model_pattern.runs_p is outside by d >= 1.2."""
        for it in IDS6:
            res = {r["param"]: r for r in self.synth.cards[it]["residuals"]}
            rows = {r["id"]: r for r in self.synth.cards[it]["parameters"]}
            self.assertEqual(sorted(res), ["model_noise", "model_pattern"], it)
            self.assertLessEqual(res["model_pattern"]["runs"]["p"], 1e-3, it)
            self.assertEqual(res["model_pattern"]["runs"]["runs"], 2, it)
            self.assertGreaterEqual(res["model_noise"]["runs"]["p"], 0.2, it)
            for pid in ("model_pattern", "model_noise"):
                self.assertLessEqual(res[pid]["chi2ndf"], 1.6, (pid, it))
                self.assertLessEqual(rows[pid]["d"], 0.8, (pid, it))
            self.assertGreaterEqual(rows["res.model_pattern.runs_p"]["d"], 1.2, it)
            self.assertAlmostEqual(float(rows["res.model_pattern.runs_p"]["now"]), res["model_pattern"]["runs"]["p"], delta=5e-9)  # the display keeps four digits

    def test_the_pt_sample_shape_test_gives_p_at_least_0_05(self):
        for it in IDS6:
            row = {r["id"]: r for r in self.synth.cards[it]["parameters"]}["pt_sample"]
            self.assertLessEqual(row["d"], math.log(0.05) / math.log(0.01))

    def test_planted_values(self):
        def series(pid):
            return [{r["id"]: r for r in self.synth.cards[it]["parameters"]}[pid] for it in IDS]

        d = [r["d"] for r in series("calib_offset")]
        self.assertAlmostEqual(d[0], 0.88)
        self.assertTrue(all(abs(x - 0.1) < 0.03 for x in d[1:]), d)
        self.assertAlmostEqual(series("sel_eff")[2]["d"], 0.6, places=9)
        self.assertTrue(all(r["within"] for r in series("sel_eff")))
        self.assertEqual([r["now"] for r in series("raw_events")], ["5000"] * 5)
        self.assertEqual([r["now"] for r in series("flagged_runs")], ["{104}"] * 3 + ["{104, 107}"] * 2)
        self.assertEqual([r["now"] for r in series("repro_probe")], ["3 ± 0.01"] * 4 + ["3.2 ± 0.01"])

    def test_every_planted_case_is_present_in_the_ground_truth(self):
        truth, _ = load_truth()
        used = {reason for cells in truth.values() for _, reason in cells.values()}
        # the ground truth exercises 16 of the 22 reason codes; 1b, 1c, 6a, 7d and 7h are covered by the tests of the engine
        # and by the rebinning sequence (compare_failed); `sealed` (step 5-6, C37) is covered by tests/test_step5_pass2.py: the 114 cells
        # of the bed stay as they were
        self.assertEqual(set(CODES) - used, {"better_direction_not_significant", "worse_direction", "outside_moved",
                                              "compare_failed", "expectation_failed", "sealed"})


class LocalExtensionTests(TempCase):
    def setUp(self):
        super().setUp()
        shutil.copytree(SYNTHETIC, self.tmp / "synthetic", ignore=shutil.ignore_patterns("__pycache__"))
        self.project = Project(self.tmp / "synthetic").load()

    def test_form_kind_and_reader_are_registered_in_the_project_scope_only(self):
        from vizkit import registry

        self.assertEqual(self.project.form("idset").name, "idset")
        self.assertEqual(self.project.kind("subset_of").forms, ("idset",))
        self.assertEqual(self.project.extractor("idset_json").name, "idset_json")
        for what, name in (("form", "idset"), ("kind", "subset_of"), ("extractor", "idset_json")):
            self.assertNotIn(name, registry.names(what))  # not global

    def test_the_form(self):
        f = self.project.form("idset")
        self.assertEqual(f.display({"ids": [107, 104, 104]}), "{104, 107}")
        self.assertEqual(f.display({"ids": []}), "{}")
        self.assertIsNone(f.summary({"ids": [1]}))
        a, b = {"ids": [104]}, {"ids": [104, 107]}
        self.assertTrue(f.change(a, b, {"any_change": True}).significant)
        self.assertFalse(f.change(a, {"ids": [104]}, {"any_change": True}).significant)
        self.assertEqual(f.from_json(f.to_json(b, None, "p"), None), b)
        for rule in ({"nsigma": 3}, {"abs": 1}):
            with self.assertRaises(Exception):
                f.check_rule(rule)
        for bad in ({"ids": [1.5]}, {"ids": "104"}, {"ids": [True]}, {"x": 1}, [104]):
            with self.assertRaises(Exception, msg=repr(bad)):
                f.validate(bad)

    def test_the_kind(self):
        from vizkit.expect import ExpectCtx

        k, f = self.project.kind("subset_of"), self.project.form("idset")
        spec = {"kind": "subset_of", "allowed": [101, 104, 107, 110]}
        ok = k.func(f, {"ids": [104, 107]}, spec, ExpectCtx())
        self.assertEqual((ok.within, ok.d), (True, 0.0))
        one = k.func(f, {"ids": [104, 999]}, spec, ExpectCtx())
        self.assertEqual((one.within, one.d), (False, 2.0))
        two = k.func(f, {"ids": [998, 999]}, spec, ExpectCtx())
        self.assertEqual(two.d, 3.0)
        self.assertEqual(ok.ref_display, "subset of [101, 104, 107, 110]")

    def test_the_whole_bed_loads(self):
        proc = run_viz("--project", str(self.tmp / "synthetic"), "watch", "list")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        rows = proc.stdout.splitlines()[1:]
        self.assertEqual([r.split()[0] for r in rows], PARAMS)
        proc = run_viz("--project", str(self.tmp / "synthetic"), "products", "list")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(proc.stdout.splitlines()), 13)  # the header and the twelve products


if __name__ == "__main__":
    unittest.main()
