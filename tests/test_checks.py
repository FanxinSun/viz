"""Step 2-6: the checks inside the build (D9): each check positive and negative, the exit-code precedence, `viz check` writing
nothing, and `viz build --prune` touching only orphans."""

import json
import os
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from common import TempCase, call_main, load_all, make_project, write_file
from vizkit import checks, io, iterations
from vizkit.errors import ValidationError

PROV = "source: test, set_on: '2026-11-10'"


def scalar(pid, source="m.json", kind="band", sig="{nsigma: 3}", extra=""):
    exp = {"band": f"{{kind: band, lo: 0, hi: 10, {PROV}}}", "watch": "{kind: watch}"}[kind]
    return (f"- id: {pid}\n  name: {pid}\n  form: scalar\n  how: {{reader: json, source: {source}, value: {pid}.value, unc: {pid}.unc}}\n"
            f"  expectation: {exp}\n" + (f"  significance: {sig}\n" if sig else "") + extra)


def mj(**vals):
    return json.dumps({k: {"value": v, "unc": 0.1} for k, v in vals.items()})


def tree(root: Path):
    """Every file under a directory with its size, mtime and hash: a snapshot to compare before and after."""
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            st = p.stat()
            out[str(p.relative_to(root))] = (st.st_size, st.st_mtime_ns, io.sha256_file(p))
    return out


class CheckCase(TempCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-10T09:00:00"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def make(self, watch, files=None, products=None, project_yaml=None, name="proj"):
        self.root = make_project(self.tmp, name, watch=watch, files=files or {}, products=products, project_yaml=project_yaml)
        self.project, self.products, self.watch = load_all(self.root)

    def viz(self, *args):
        return call_main("--project", str(self.root), *args)

    def open(self, iid="it1", config=None):
        write_file(self.root / "cfg" / f"{iid}.yaml", f"c: {config or iid}\n")
        code, out, err = self.viz("iter", "open", f"hypothesis {iid}", "--id", iid, "--config", f"cfg/{iid}.yaml")
        self.assertEqual(code, 0, err)

    def build(self, *flags, iid=None, close=False):
        if iid:
            self.open(iid)
        result = self.viz("build", *flags)
        if close:
            self.assertEqual(self.viz("iter", "close", "--reason", "done")[0], 0)
        return result

    def card(self):
        return json.loads((self.root / "viz" / "out" / "scorecard.json").read_text(encoding="utf-8"))

    def md(self):
        return (self.root / "viz" / "out" / "SCORECARD.md").read_text(encoding="utf-8")

    def kinds(self, card=None):
        return [(c["check"], c["severity"]) for c in (card or self.card())["checks"]]


class NonFiniteScanTests(unittest.TestCase):
    def test_nan_and_inf_are_found_in_every_numeric_field_and_named(self):
        self.assertIsNone(checks.find_non_finite({"value": [1.0, 2.0], "unc": [0.1, 0.1]}))
        self.assertIsNone(checks.find_non_finite({"value": 1.0, "unc": None}))
        self.assertIsNone(checks.find_non_finite("not a dict"))
        self.assertEqual(checks.find_non_finite({"value": float("nan"), "unc": 0.1}), "'value' has 1 NaN or infinite entry")
        self.assertEqual(checks.find_non_finite({"value": [1.0, float("inf"), 3.0, float("-inf")]}),
                         "'value' has 2 NaN or infinite entries (elements 1, 3 of 4)")
        self.assertEqual(checks.find_non_finite({"value": [1.0], "unc": [float("nan")]}), "'unc' has 1 NaN or infinite entry (elements 0 of 1)")
        self.assertEqual(checks.find_non_finite({"values": np.array([1.0, np.nan])}), "'values' has 1 NaN or infinite entry (elements 1 of 2)")
        self.assertEqual(checks.find_non_finite({"value": [[1.0, np.nan], [np.inf, 4.0]]}), "'value' has 2 NaN or infinite entries (elements [0,1], [1,0] of 4)")
        both = checks.find_non_finite({"x_lo": [np.nan, 1.0], "value": [np.nan, 1.0]})
        self.assertEqual(both, "'value' has 1 NaN or infinite entry (elements 0 of 2); 'x_lo' has 1 NaN or infinite entry (elements 0 of 2)")

    def test_a_long_list_is_cut_and_non_numeric_content_is_left_to_the_form(self):
        msg = checks.find_non_finite({"value": [np.nan] * 20})
        self.assertEqual(msg, "'value' has 20 NaN or infinite entries (elements 0, 1, 2, 3, 4, 5, ... (20 in all) of 20)")
        self.assertIsNone(checks.find_non_finite({"value": ["a", "b"]}))  # not numbers: the form reports that


class NonFiniteCheckTests(CheckCase):
    def test_nan_in_a_value_fails_the_check_and_makes_the_parameter_unknown(self):
        self.make(scalar("a") + scalar("b"), {"m.json": json.dumps({"a": {"value": float("nan"), "unc": 0.1}, "b": {"value": 5.0, "unc": 0.1}})})
        code, out, err = self.build(iid="it1")
        self.assertEqual(code, 3)  # a failing check: 3, even though a value is also unknown (which alone would be 2)
        card = self.card()
        rows = {r["id"]: r for r in card["parameters"]}
        self.assertEqual((rows["a"]["verdict"], rows["a"]["reason"]), ("unknown", "extract_failed"))
        self.assertEqual(rows["b"]["verdict"], "as_expected")
        self.assertEqual(card["checks"], [{"check": "non_finite", "severity": "fail", "what": "NaN or infinite value: 'value' has 1 NaN or infinite entry",
                                            "where": "parameter a", "params": ["a"]}])
        self.assertIn("- **fail** `non_finite` — parameter a: NaN or infinite value: 'value' has 1 NaN or infinite entry", self.md())
        self.assertEqual(card["header"]["check_counts"], {"fail": 1, "warn": 0})
        self.assertIn("- **checks:** 1 failed, 0 warned (see Checks)", self.md())
        self.assertIn("a check failed (exit 3)", out)
        self.assertIn("fail  non_finite  parameter a:", out)
        self.assertIn("NaN or infinite value", rows["a"]["detail"])

    def test_the_card_of_a_figure_that_serves_the_parameter_lists_the_check(self):
        self.make(scalar("a"), {"m.json": json.dumps({"a": {"value": float("inf"), "unc": 0.1}})})
        self.build(iid="it1")
        card = json.loads((self.root / "viz" / "out" / "figures" / "F2-a.json").read_text(encoding="utf-8"))
        self.assertEqual([(c["check"], c["severity"], c["where"]) for c in card["checks"]], [("non_finite", "fail", "parameter a")])

    def test_finite_values_raise_nothing(self):
        self.make(scalar("a"), {"m.json": mj(a=5.0)})
        code, out, err = self.build(iid="it1")
        self.assertEqual(code, 0)
        self.assertEqual(self.card()["checks"], [])
        self.assertIn("No check failed or warned.", self.md())
        self.assertIn("- **checks:** none failed or warned", self.md())

    def test_a_curve_column_with_nan_and_a_sample_with_inf(self):
        watch = ("- id: c\n  name: c\n  form: curve\n  how: {reader: csv, source: c.csv, x_lo: lo, x_hi: hi, y: y}\n  expectation: {kind: watch}\n"
                 "- id: s\n  name: s\n  form: sample\n  how: {reader: csv, source: c.csv, column: y}\n  expectation: {kind: watch}\n")
        self.make(watch, {"c.csv": "lo,hi,y\n0,1,1.0\n1,2,nan\n2,3,3.0\n"})
        code, out, err = self.build(iid="it1")
        self.assertEqual(code, 3)
        found = {c["where"]: c["what"] for c in self.card()["checks"]}
        self.assertEqual(found["parameter c"], "NaN or infinite value: 'value' has 1 NaN or infinite entry (elements 1 of 3)")
        self.assertEqual(found["parameter s"], "NaN or infinite value: 'values' has 1 NaN or infinite entry (elements 1 of 3)")

    def test_an_expression_that_divides_by_zero_is_not_a_check_but_an_unknown(self):
        self.make(scalar("a") + "- id: r\n  name: r\n  form: scalar\n  how: {reader: expr, expr: \"V['a'] / 0\"}\n  expectation: {kind: watch}\n", {"m.json": mj(a=5.0)})
        code, out, err = self.build(iid="it1")
        self.assertEqual(code, 2)  # the expression fails by itself: unknown, no failing check
        self.assertEqual(self.card()["checks"], [])


PRODUCTS = ("- {id: raw, stage: acquisition, role: input, path: raw.csv, format: csv, expected: {columns: [run, event, pt]}}\n"
            "- {id: skim, stage: selection, role: product, path: skim.csv, format: csv, expected: {columns: [run, event, pt]}}\n"
            "- {id: other, stage: x, role: product, path: other.json, format: json}\n")
RAW = "run,event,pt\n1,1,0.5\n1,2,0.7\n"


class SchemaDriftTests(CheckCase):
    def watch(self):
        return ("- id: n\n  name: n\n  form: scalar\n  how: {reader: product, product: raw, field: rows}\n  expectation: {kind: watch}\n"
                "- id: k\n  name: k\n  form: scalar\n  how: {reader: product, product: skim, field: rows}\n  expectation: {kind: watch}\n")

    def test_columns_that_differ_from_the_declared_fail_the_check_and_their_parameters_are_unknown(self):
        self.make(self.watch(), {"raw.csv": "run,event,energy\n1,1,0.5\n", "skim.csv": RAW}, products=PRODUCTS)
        code, out, err = self.build(iid="it1")
        self.assertEqual(code, 3)
        rows = {r["id"]: r for r in self.card()["parameters"]}
        self.assertEqual((rows["n"]["verdict"], rows["n"]["reason"]), ("unknown", "extract_failed"))  # as before the check existed
        self.assertEqual(rows["k"]["verdict"], "watch")  # the other product is fine
        (c,) = self.card()["checks"]
        self.assertEqual((c["check"], c["severity"], c["where"], c["params"]), ("schema_drift", "fail", "product raw", ["n"]))
        self.assertEqual(c["what"], "columns differ from the declared: expected [run, event, pt], found [run, event, energy]; missing: pt; unexpected: energy")

    def test_matching_columns_and_products_without_a_declaration_raise_nothing(self):
        self.make(self.watch(), {"raw.csv": RAW, "skim.csv": RAW, "other.json": "{}"}, products=PRODUCTS)
        self.assertEqual(self.build(iid="it1")[0], 0)
        self.assertEqual(self.card()["checks"], [])

    def test_a_missing_product_is_not_drift(self):
        self.make(self.watch(), {"skim.csv": RAW}, products=PRODUCTS)
        code, out, err = self.build(iid="it1")
        self.assertEqual(code, 2)
        self.assertEqual(self.card()["checks"], [])

    def test_the_figure_of_the_product_lists_the_check(self):
        self.make(self.watch(), {"raw.csv": "run,event,energy\n1,1,0.5\n", "skim.csv": RAW}, products=PRODUCTS)
        self.build(iid="it1")
        card = json.loads((self.root / "viz" / "out" / "figures" / "F0-raw.json").read_text(encoding="utf-8"))
        self.assertEqual([c["check"] for c in card["checks"]], ["schema_drift"])
        self.assertIn("columns differ from the declared", card["title"])


class DeadExtractorTests(CheckCase):
    def watch_text(self, uses="raw"):
        return (f"- id: n\n  name: n\n  form: scalar\n  how: {{reader: json, source: m.json, value: n.value, unc: n.unc, uses: [{uses}]}}\n"
                "  expectation: {kind: watch}\n")

    def products_text(self):
        return ("- {id: raw, stage: a, role: input, path: raw.csv, format: csv}\n- {id: mid, stage: b, role: product, path: mid.csv, format: csv}\n")

    def run_two(self, value2, raw2="x\n2\n", mid2=None, uses="raw", **kw):
        files = {"m.json": mj(n=1.0), "raw.csv": "x\n1\n", "mid.csv": "x\n1\n"}
        self.runs = getattr(self, "runs", 0) + 1
        self.make(self.watch_text(uses), files, products=self.products_text(), name=f"dead{self.runs}")
        self.build(iid="it1", close=True)
        write_file(self.root / "m.json", mj(n=value2))
        write_file(self.root / "raw.csv", raw2)
        if mid2 is not None:
            write_file(self.root / "mid.csv", mid2)
        self.build(iid="it2")
        return self.card()

    def test_changed_input_and_a_bit_identical_value_is_a_warning(self):
        card = self.run_two(1.0)
        (c,) = card["checks"]
        self.assertEqual((c["check"], c["severity"], c["where"], c["params"]), ("dead_extractor", "warn", "parameter n", ["n"]))
        self.assertEqual(c["what"], "the input raw changed since it1, but the value is bit-identical: does the extractor read it?")

    def test_a_value_that_moved_is_alive(self):
        self.assertEqual(self.run_two(1.5)["checks"], [])
        self.assertEqual(self.run_two(1.0 + 1e-15)["checks"], [])  # not bit-identical: alive

    def test_an_unchanged_input_is_not_suspicious(self):
        self.assertEqual(self.run_two(1.0, raw2="x\n1\n")["checks"], [])

    def test_only_input_products_count_not_intermediate_ones(self):
        self.assertEqual(self.run_two(1.0, raw2="x\n1\n", mid2="x\n999\n", uses="mid")["checks"], [])  # mid changed, but it is not an input

    def test_a_parameter_that_does_not_read_the_input_is_not_asked(self):
        self.assertEqual(self.run_two(1.0, uses="mid")["checks"], [])

    def test_the_first_iteration_has_no_previous(self):
        self.make(self.watch_text(), {"m.json": mj(n=1.0), "raw.csv": "x\n1\n", "mid.csv": "x\n1\n"}, products=self.products_text())
        self.build(iid="it1")
        self.assertEqual(self.card()["checks"], [])

    def test_a_warning_does_not_change_the_exit_code(self):
        self.make(self.watch_text(), {"m.json": mj(n=1.0), "raw.csv": "x\n1\n", "mid.csv": "x\n1\n"}, products=self.products_text())
        self.build(iid="it1", close=True)
        write_file(self.root / "raw.csv", "x\n2\n")
        code, out, err = self.build(iid="it2")
        self.assertEqual(code, 0)
        self.assertIn("checks: 0 failed, 1 warned", out)
        self.assertIn("warn  dead_extractor  parameter n:", out)


class MissingUncertaintyTests(CheckCase):
    def test_nsigma_without_an_uncertainty_warns(self):
        watch = scalar("a") + scalar("b", sig="{abs: 1}") + scalar("c", sig="{nsigma: 3}")
        self.make(watch, {"m.json": json.dumps({"a": {"value": 5.0, "unc": 0.0}, "b": {"value": 5.0, "unc": 0.0}, "c": {"value": 5.0, "unc": 0.2}})})
        code, out, err = self.build(iid="it1")
        self.assertEqual(code, 0)
        self.assertEqual([(c["check"], c["where"]) for c in self.card()["checks"]], [("missing_uncertainty", "parameter a")])  # b's rule is abs, c has one
        self.assertIn("any change counts as infinitely significant", self.card()["checks"][0]["what"])

    def test_arrays_without_uncertainties_and_samples_are_handled(self):
        watch = ("- id: v\n  name: v\n  form: vector\n  how: {reader: csv, source: v.csv, column: y}\n  expectation: {kind: watch}\n  significance: {nsigma: 3}\n"
                 "- id: w\n  name: w\n  form: vector\n  how: {reader: csv, source: v.csv, column: y, unc: u}\n  expectation: {kind: watch}\n  significance: {nsigma: 3}\n"
                 "- id: s\n  name: s\n  form: sample\n  how: {reader: csv, source: v.csv, column: y}\n  expectation: {kind: watch}\n  significance: {test: ks, nsigma: 3}\n")
        self.make(watch, {"v.csv": "y,u\n1,0.1\n2,0.1\n"})
        self.build(iid="it1")
        self.assertEqual([c["where"] for c in self.card()["checks"]], ["parameter v"])  # w has uncertainties; a sample has none to miss


class LogAxisTests(CheckCase):
    def test_a_requested_log_axis_with_a_non_positive_value_warns(self):
        watch = (scalar("a", extra="  view: {logy: true}\n") + "- id: v\n  name: v\n  form: vector\n  how: {reader: csv, source: v.csv, column: y}\n"
                 "  expectation: {kind: watch}\n  view: {logy: true}\n" + scalar("b", extra="  view: {logy: false}\n"))
        self.make(watch, {"m.json": mj(a=0.0, b=0.0), "v.csv": "y\n1\n0\n"})
        self.build(iid="it1")
        self.assertEqual([(c["check"], c["where"]) for c in self.card()["checks"]], [("log_axis", "parameter a"), ("log_axis", "parameter v")])
        self.assertIn("log axis requested but some values are not positive: drawn on a linear axis", self.card()["checks"][0]["what"])

    def test_positive_values_and_the_automatic_rule_raise_nothing(self):
        self.make(scalar("a", extra="  view: {logy: true}\n") + scalar("b"), {"m.json": mj(a=2.0, b=0.0)})
        self.build(iid="it1")
        self.assertEqual(self.card()["checks"], [])  # b has a zero, but auto never asks for a log axis


class EmptyBinsTests(CheckCase):
    WATCH = ("- id: c\n  name: c\n  form: curve\n  how: {reader: csv, source: c.csv, x_lo: lo, x_hi: hi, y: y}\n  expectation: {kind: watch}\n  checks: {no_empty_bins: true}\n"
             "- id: d\n  name: d\n  form: curve\n  how: {reader: csv, source: c.csv, x_lo: lo, x_hi: hi, y: y}\n  expectation: {kind: watch}\n")

    def test_opt_in_per_parameter(self):
        self.make(self.WATCH, {"c.csv": "lo,hi,y\n0,1,5\n1,2,0\n2,3,7\n3,4,0\n"})
        self.build(iid="it1")
        (c,) = self.card()["checks"]
        self.assertEqual((c["check"], c["severity"], c["where"]), ("empty_bins", "warn", "parameter c"))  # d did not opt in
        self.assertEqual(c["what"], "2 of 4 bins are empty: bin 1 [1, 2), bin 3 [3, 4)")

    def test_no_empty_bin_no_warning(self):
        self.make(self.WATCH, {"c.csv": "lo,hi,y\n0,1,5\n1,2,6\n"})
        self.build(iid="it1")
        self.assertEqual(self.card()["checks"], [])

    def test_the_option_is_for_arrays_only(self):
        with self.assertRaisesRegex(ValidationError, "no_empty_bins applies to curves, vectors and matrices; the form is 'scalar'"):
            self.make(scalar("a", extra="  checks: {no_empty_bins: true}\n"))
        with self.assertRaises(ValidationError):
            self.make(scalar("a", extra="  checks: {unknown_check: true}\n"), name="p2")


class OrphanFigureTests(CheckCase):
    def setUp(self):
        super().setUp()
        self.make(scalar("a"), {"m.json": mj(a=5.0)})
        self.figs = self.root / "viz" / "out" / "figures"

    def planted(self):
        write_file(self.figs / "old-figure.png", "x")
        write_file(self.figs / "F2-gone.json", "{}")
        write_file(self.figs / "notes.txt", "mine")

    def test_files_no_planned_figure_produces_are_listed_and_nothing_is_deleted(self):
        self.open("it1")
        self.planted()
        code, out, err = self.build()
        self.assertEqual(code, 0)
        (c,) = self.card()["checks"]
        self.assertEqual((c["check"], c["severity"], c["where"]), ("orphan_figures", "warn", "viz/out/figures/"))
        self.assertEqual(c["what"], "3 files in viz/out/figures/ that this build does not produce: F2-gone.json, notes.txt, old-figure.png; viz build --prune deletes them")
        self.assertTrue((self.figs / "old-figure.png").exists())
        self.assertTrue((self.figs / "F2-a.png").exists())  # the planned ones are written and are not orphans

    def test_no_figures_still_checks_against_the_plan(self):
        self.open("it1")
        self.planted()
        self.build("--no-figures")
        self.assertEqual([c["check"] for c in self.card()["checks"]], ["orphan_figures"])

    def test_prune_deletes_only_the_orphans(self):
        self.open("it1")
        self.planted()
        (self.figs / "sub").mkdir()
        write_file(self.figs / "sub" / "inner.png", "x")
        write_file(self.root / "viz" / "out" / "elsewhere.png", "x")  # outside the figures directory
        write_file(self.root / "precious.png", "x")
        code, out, err = self.build("--prune")
        self.assertEqual(code, 0)
        self.assertIn("pruned 3 orphan figure files: F2-gone.json, notes.txt, old-figure.png", out)
        self.assertEqual(sorted(p.name for p in self.figs.iterdir() if p.is_file()), sorted(["F2-a.png", "F2-a.pdf", "F2-a.csv", "F2-a.json", "F2-a.txt", "F2-a.html",
                                                                                         "F2-panel.png", "F2-panel.pdf", "F2-panel.csv", "F2-panel.json", "F2-panel.txt", "F2-panel.html"]))
        self.assertTrue((self.figs / "sub" / "inner.png").exists())  # a directory is not touched
        self.assertTrue((self.root / "viz" / "out" / "elsewhere.png").exists())
        self.assertTrue((self.root / "precious.png").exists())
        self.assertEqual(self.card()["checks"], [])  # nothing left to warn about

    def test_a_disabled_figure_becomes_an_orphan(self):
        self.open("it1")
        self.assertEqual(self.build()[0], 0)
        self.assertTrue((self.figs / "F2-panel.png").exists())
        write_file(self.root / "viz" / "figures.yaml", "disable: [F2-panel]\n")
        write_file(self.root / "cfg" / "it1.yaml", "c: it1\n")
        self.build()
        self.assertEqual([c["check"] for c in self.card()["checks"]], ["orphan_figures"])
        self.assertIn("F2-panel.csv", self.card()["checks"][0]["what"])
        self.build("--prune")
        self.assertFalse((self.figs / "F2-panel.png").exists())

    def test_prune_function_ignores_names_outside_the_directory(self):
        from vizkit.project import Project

        project = Project(self.root).load()
        write_file(self.root / "viz" / "keep.txt", "x")
        write_file(self.figs / "a.txt", "x")
        self.assertEqual(checks.prune(project, ["../keep.txt", "a.txt", "missing.txt"]), ["a.txt"])
        self.assertTrue((self.root / "viz" / "keep.txt").exists())

    def test_nothing_to_report_when_there_is_no_orphan(self):
        self.open("it1")
        self.build()
        self.assertEqual(self.card()["checks"], [])
        self.assertIsNone(checks.orphan_check(__import__("vizkit.project", fromlist=["Project"]).Project(self.root), []))


class ExitCodePrecedenceTests(unittest.TestCase):
    def test_precedence(self):
        fail, warn = checks.record("x", checks.FAIL, "w", "p"), checks.record("y", checks.WARN, "w", "p")
        self.assertEqual(checks.exit_code([fail, warn], True), 3)  # a failing check beats an unknown value
        self.assertEqual(checks.exit_code([fail], False), 3)
        self.assertEqual(checks.exit_code([warn], True), 2)  # a warning does not
        self.assertEqual(checks.exit_code([], True), 2)
        self.assertEqual(checks.exit_code([warn], False), 0)
        self.assertEqual(checks.exit_code([], False), 0)
        self.assertEqual(checks.counts([fail, warn, warn]), {"fail": 1, "warn": 2})

    def test_codes_zero_and_one_keep_their_meaning(self):
        from common import call_main as cm

        code, out, err = cm("--project", "/nonexistent-project", "build")
        self.assertEqual(code, 1)  # usage or validation error
        self.assertEqual(cm("--version")[0], 0)


class ExitCodesThroughTheCliTests(CheckCase):
    def test_zero_two_and_three(self):
        self.make(scalar("a") + scalar("f", source="f.json"), {"m.json": mj(a=5.0)})
        self.assertEqual(self.build(iid="it1", close=True)[0], 2)  # f.json is missing: an unknown value
        write_file(self.root / "f.json", mj(f=5.0))
        self.assertEqual(self.build(iid="it2", close=True)[0], 0)
        write_file(self.root / "f.json", json.dumps({"f": {"value": float("nan"), "unc": 0.1}}))
        self.assertEqual(self.build(iid="it3")[0], 3)

    def test_a_figure_that_cannot_be_drawn_is_a_failing_check_in_the_block(self):
        local = ('from vizkit.figures import register_view\n\n@register_view("boom", family="X")\ndef boom(ctx, spec):\n    raise RuntimeError("no way")\n')
        self.root = make_project(self.tmp, "figfail", watch=scalar("a"), files={"m.json": mj(a=5.0)}, local={"boom.py": local})
        write_file(self.root / "viz" / "figures.yaml", "extra:\n  - {id: X-boom, view: boom, params: [a]}\n")
        self.project, self.products, self.watch = load_all(self.root)
        code, out, err = self.build(iid="it1")
        self.assertEqual(code, 3)
        self.assertIn("figure X-boom could not be drawn: RuntimeError: no way", err)
        (c,) = [c for c in self.card()["checks"] if c["check"] == "figure_failed"]
        self.assertEqual((c["severity"], c["where"], c["what"]), ("fail", "figure X-boom", "RuntimeError: no way"))


class ScorecardBlockTests(CheckCase):
    def test_the_checks_block_comes_after_attention_and_before_the_parameters(self):
        self.make(scalar("a"), {"m.json": json.dumps({"a": {"value": 5.0, "unc": 0.0}})})
        self.build(iid="it1")
        md = self.md()
        self.assertLess(md.index("## Attention"), md.index("## Checks"))
        self.assertLess(md.index("## Checks"), md.index("## Parameters"))
        block = md.split("## Checks")[1].split("\n## ")[0].strip().splitlines()
        self.assertEqual(len(block), 1)
        self.assertRegex(block[0], r"^- \*\*warn\*\* `missing_uncertainty` — parameter a: the significance rule is nsigma")
        self.assertEqual(checks.line(self.card()["checks"][0]).split("  ")[0], "warn")

    def test_the_legend_explains_the_block(self):
        self.make(scalar("a"), {"m.json": mj(a=5.0)})
        self.build(iid="it1")
        self.assertIn("**Checks** (after Attention): `fail` = the build cannot be trusted", self.md())
        self.assertIn("`viz build` exits 3", self.md())


class VizCheckTests(CheckCase):
    def setUp(self):
        super().setUp()
        watch = (scalar("a") + scalar("f", source="f.json") + scalar("n", source="n.json"))
        self.make(watch, {"m.json": mj(a=5.0), "n.json": json.dumps({"n": {"value": float("nan"), "unc": 0.1}})})

    def test_it_needs_an_open_iteration(self):
        code, out, err = self.viz("check")
        self.assertEqual(code, 1)
        self.assertIn("no iteration is open; viz check checks the open iteration", err)

    def test_it_prints_the_checks_and_the_unknown_values_and_writes_nothing(self):
        self.open("it1")
        write_file(self.figs() / "stale.png", "x")
        before = tree(self.root)
        code, out, err = self.viz("check")
        self.assertEqual(code, 3)  # the NaN is a failing check
        self.assertEqual(tree(self.root), before)  # not a file was written, touched or removed
        self.assertFalse((self.root / "viz" / "out" / "SCORECARD.md").exists())
        self.assertFalse((self.root / "viz" / "out" / "snapshots").exists())
        self.assertIn("checks of iteration it1 (extraction only; nothing is written):", out)
        self.assertIn("unknown  f: ", out)
        self.assertIn("unknown  n: NaN or infinite value", out)
        self.assertIn("fail  non_finite  parameter n:", out)
        self.assertIn("warn  orphan_figures  viz/out/figures/: 1 file in viz/out/figures/ that this build does not produce: stale.png", out)
        self.assertIn("1 failed, 1 warned; 2 values unknown", out)

    def figs(self):
        return self.root / "viz" / "out" / "figures"

    def test_exit_codes_two_and_zero(self):
        write_file(self.root / "n.json", mj(n=5.0))
        self.open("it1")
        code, out, err = self.viz("check")
        self.assertEqual(code, 2)  # f.json is missing: a value is unknown, nothing failed
        self.assertIn("no check failed or warned; 1 value unknown", out)
        write_file(self.root / "f.json", mj(f=5.0))
        code, out, err = self.viz("check")
        self.assertEqual(code, 0)
        self.assertIn("no check failed or warned; 0 values unknown", out)

    def test_it_sees_the_previous_iterations_for_the_dead_extractor_check(self):
        products = "- {id: raw, stage: a, role: input, path: raw.csv, format: csv}\n"
        watch = "- id: n\n  name: n\n  form: scalar\n  how: {reader: json, source: m.json, value: n.value, unc: n.unc, uses: [raw]}\n  expectation: {kind: watch}\n"
        self.make(watch, {"m.json": mj(n=1.0), "raw.csv": "x\n1\n"}, products=products, name="dead")
        self.build(iid="it1", close=True)
        write_file(self.root / "raw.csv", "x\n2\n")
        self.open("it2")
        before = tree(self.root)
        code, out, err = self.viz("check")
        self.assertEqual(code, 0)
        self.assertIn("warn  dead_extractor  parameter n:", out)
        self.assertEqual(tree(self.root), before)

    def test_it_is_deterministic_and_idempotent(self):
        self.open("it1")
        first = self.viz("check")
        second = self.viz("check")
        self.assertEqual(first, second)


class PruneIsOnlyOnBuildTests(CheckCase):
    def test_check_has_no_prune_option_and_never_deletes(self):
        self.make(scalar("a"), {"m.json": mj(a=5.0)})
        self.open("it1")
        write_file(self.root / "viz" / "out" / "figures" / "old.png", "x")
        code, out, err = self.viz("check", "--prune")
        self.assertEqual(code, 1)  # not an option of viz check
        self.assertTrue((self.root / "viz" / "out" / "figures" / "old.png").exists())
        self.viz("check")
        self.assertTrue((self.root / "viz" / "out" / "figures" / "old.png").exists())


if __name__ == "__main__":
    unittest.main()
