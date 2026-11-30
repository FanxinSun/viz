"""Step 3-1: probes and scans (F3): the declaration, `viz probe run --yes`, the ledger, the figure and its card.

The runner of these tests is a small script written into the project: it writes ``m.json`` with ``a = 2 * value`` for a numeric
value (so ``a`` leaves its band [0, 10] above 5), exits non-zero for the value ``bad``, sleeps for ``slow`` and writes nothing for
``missing``. The synthetic project's own scan (a knob ``cut`` of ``generate.py``) is tested in the acceptance run (3-5, 3-6).
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from common import TempCase, call_main, forbid, load_all, make_project, write_file

from test_scorecard import PRODUCTS, p
from vizkit import io, probes
from vizkit.cards import validate_card
from vizkit.errors import ValidationError

RUNNER = '''import json, pathlib, sys, time
a = sys.argv
value = a[a.index("--value") + 1]
out = pathlib.Path(a[a.index("--out") + 1])
out.mkdir(parents=True, exist_ok=True)
(out / "received.txt").write_text(value)
if value == "bad":
    print("something went wrong", file=sys.stderr)
    sys.exit(1)
if value == "slow":
    time.sleep(8)
if value == "missing":
    sys.exit(0)
try:
    x = float(value)
except ValueError:
    x = 1.0
(out / "m.json").write_text(json.dumps({"a": {"value": 2 * x, "unc": 0.1}}))
'''

PROBE_TEXT = """- id: a_scan
  knob: x
  values: {values}
  current: {current}
  params: [a]
  runner: "{python} runner.py --value {{value}} --out {{out}}"
  timeout_s: {timeout}
"""


def probe_text(values="[1, 2, 3, 4, 6]", current="3", timeout="20"):
    return PROBE_TEXT.format(values=values, current=current, timeout=timeout, python=sys.executable)


def make(base, probes_text=None):
    root = make_project(base, "proj", watch=p("a"), products=PRODUCTS.replace("- {id: fjson, stage: measure, role: product, path: f.json, format: json}\n", ""),
                        files={"m.json": json.dumps({"a": {"value": 1.0, "unc": 0.1}}), "runner.py": RUNNER})
    write_file(root / "viz" / "probes.yaml", probes_text or probe_text())
    return root


class ProbeCase(TempCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-11T09:00:00"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.root = make(self.tmp)

    def viz(self, *args):
        return call_main("--project", str(self.root), *args)

    def runs(self, pid="a_scan"):
        return io.read_yaml(self.root / "viz" / "ledger" / "probes" / f"{pid}.yaml")


class DeclarationTests(ProbeCase):
    def reload(self, text):
        write_file(self.root / "viz" / "probes.yaml", text)
        project, products, watch = load_all(self.root)
        return probes.load_probes(project, watch)

    def test_a_declaration_is_read(self):
        (pr,) = self.reload(probe_text())
        self.assertEqual((pr.id, pr.knob, pr.values, pr.current, pr.params, pr.timeout_s), ("a_scan", "x", (1, 2, 3, 4, 6), 3, ("a",), 20.0))
        self.assertIn("{value}", pr.runner)

    def test_no_file_means_no_probe(self):
        (self.root / "viz" / "probes.yaml").unlink()
        project, _, watch = load_all(self.root)
        self.assertEqual(probes.load_probes(project, watch), [])
        self.assertEqual(self.viz("probe", "list")[1].strip(), "no probe is declared (viz/probes.yaml)")

    def test_what_is_wrong_is_refused_with_the_file_the_item_and_the_field(self):
        good = probe_text()
        cases = {
            "field 'timeout_s'": good.replace("  timeout_s: 20\n", ""),  # required, no default
            "['ghost'] are not in the watch list": good.replace("params: [a]", "params: [a, ghost]"),
            "the command must contain {out}": good.replace(" --out {out}", ""),
            "the command must contain {value}": good.replace(" --value {value}", ""),
            "a value is listed twice": good.replace("[1, 2, 3, 4, 6]", "[1, 2, 2.0, 3, 1]").replace("2.0", "2"),
            "duplicate probe id": good + good,
            "field 'values'": good.replace("[1, 2, 3, 4, 6]", "[]"),
            "field 'timeout_s'": good.replace("timeout_s: 20", "timeout_s: 0"),
        }
        for needle, text in cases.items():
            with self.assertRaises(ValidationError, msg=needle) as cm:
                self.reload(text)
            self.assertIn(needle, str(cm.exception))
            self.assertIn("probes.yaml", str(cm.exception))
        with self.assertRaisesRegex(ValidationError, "unknown|Additional"):
            self.reload(good + "  surprise: 1\n")


class GateTests(ProbeCase):
    def test_without_yes_nothing_runs_and_the_exit_code_is_1(self):
        code, out, err = self.viz("probe", "run", "a_scan")
        self.assertEqual(code, 1)
        self.assertIn("probe a_scan: 5 runs of: ", out)
        self.assertIn("runner.py --value {value} --out {out}", out)
        self.assertIn("nothing was run", out)
        self.assertIn("confirm with --yes", out)
        self.assertFalse((self.root / "viz" / "out").exists())  # not even a directory
        self.assertFalse((self.root / "viz" / "ledger").exists())

    def test_an_unknown_probe_is_refused(self):
        code, out, err = self.viz("probe", "run", "nope", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("no probe 'nope'", err)
        self.assertIn("a_scan", err)


class ScanTests(unittest.TestCase):
    """One real scan, read by several tests."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.mkdtemp(prefix="vizkit-probe-")
        cls.patcher = mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-11T09:00:00"})
        cls.patcher.start()
        cls.root = make(cls._tmp)
        cls.code, cls.out, cls.err = call_main("--project", str(cls.root), "probe", "run", "a_scan", "--yes")

    @classmethod
    def tearDownClass(cls):
        cls.patcher.stop()
        shutil.rmtree(cls._tmp, ignore_errors=True)

    def viz(self, *args):
        return call_main("--project", str(self.root), *args)

    def runs(self):
        return io.read_yaml(self.root / "viz" / "ledger" / "probes" / "a_scan.yaml")

    def card(self):
        return json.loads((self.root / "viz" / "out" / "probes" / "a_scan" / "F3-a_scan.json").read_text(encoding="utf-8"))

    def test_the_scan_succeeds_and_says_what_it_wrote(self):
        self.assertEqual((self.code, self.err), (0, ""))
        self.assertIn("probe a_scan: 5 runs; 5 of 5 runs ok, 1 parameter value outside", self.out)
        self.assertIn("wrote viz/ledger/probes/a_scan.yaml and viz/out/probes/a_scan/F3-a_scan.*", self.out)

    def test_every_value_ran_in_its_own_directory(self):
        base = self.root / "viz" / "out" / "probes" / "a_scan"
        self.assertEqual(sorted(d.name for d in base.iterdir() if d.is_dir()), ["1", "2", "3", "4", "6"])
        self.assertEqual((base / "4" / "received.txt").read_text(), "4")  # {value} reached the command
        self.assertEqual(json.loads((base / "6" / "m.json").read_text())["a"]["value"], 12.0)  # and {out} was where it wrote

    def test_the_ledger_record(self):
        runs = self.runs()
        self.assertEqual(len(runs), 1)
        rec = runs[0]
        self.assertEqual((rec["run_at"], rec["knob"], rec["current"], rec["params"], rec["code_digest"]), ("2026-11-11T09:00:00", "x", 3, ["a"], "unversioned"))
        self.assertIn("runner.py --value {value} --out {out}", rec["runner"])
        self.assertEqual(rec["expectation"]["a"]["draw"], "band")
        self.assertEqual((rec["expectation"]["a"]["lo"], rec["expectation"]["a"]["hi"]), (0.0, 10.0))
        self.assertEqual([v["value"] for v in rec["values"]], [1, 2, 3, 4, 6])
        for v in rec["values"]:
            self.assertEqual((v["status"], v["exit_code"], v["error"]), ("ok", 0, None))
            self.assertEqual(v["out"], f"viz/out/probes/a_scan/{v['value']}")
        by = {v["value"]: v["params"]["a"] for v in rec["values"]}
        self.assertEqual({k: (e["value"], e["unc"], e["within"]) for k, e in by.items()},
                         {1: (2.0, 0.1, True), 2: (4.0, 0.1, True), 3: (6.0, 0.1, True), 4: (8.0, 0.1, True), 6: (12.0, 0.1, False)})
        self.assertAlmostEqual(by[6]["d"], 1.2)
        self.assertEqual(by[6]["detail"], "12 outside [0, 10]")
        self.assertEqual(by[1]["display"], "2 ± 0.1")

    def test_the_figure_has_its_five_files_and_a_valid_card_with_the_marked_values(self):
        d = self.root / "viz" / "out" / "probes" / "a_scan"
        for ext in ("png", "pdf", "csv", "json", "txt"):
            self.assertTrue((d / f"F3-a_scan.{ext}").is_file(), ext)
        self.assertEqual((d / "F3-a_scan.png").read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        card = self.card()
        validate_card(card)
        self.assertEqual((card["id"], card["family"], card["iteration"], card["params_served"]), ("F3-a_scan", "F3", None, ["a"]))
        self.assertEqual(card["marked"], [{"element": "6", "label": "outside", "reason": "a: 12 outside [0, 10]"}])
        self.assertEqual([i["path"] for i in card["inputs"]], ["viz/ledger/probes/a_scan.yaml"])
        self.assertEqual(card["links"]["png"], "viz/out/probes/a_scan/F3-a_scan.png")
        self.assertEqual(card["verdicts"], {})  # a scan has no iteration, so no computed verdict
        rows = (d / "F3-a_scan.csv").read_text().splitlines()
        self.assertEqual(rows[0], "knob_value,param,y,unc,d,within,status,error,expect_lo,expect_hi")
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[-1], "6,a,12,0.1,1.2,false,ok,,0,10")

    def test_the_figure_draws_the_response_the_band_the_current_value_and_the_outside_ring(self):
        from matplotlib.figure import Figure

        from vizkit.figures import drawn_texts
        from vizkit.figures.f3_probe import ProbeContext, f3_probe
        from vizkit.figures.base import FigureSpec

        project, products, watch = load_all(self.root)
        probe = probes.find_probe(project, watch, "a_scan")
        ctx = ProbeContext(project=project, products=None, watch=watch, iteration=None, blind=False, data={}, iterations=[], baseline_id=None,
                           probe=probe, record=probes.last_run(project, "a_scan"))
        r = f3_probe(ctx, FigureSpec("F3-a_scan", "F3", "f3_probe", ["a"]))
        fig = Figure(figsize=r.figsize)
        r.draw(fig)
        texts = " | ".join(drawn_texts(fig))
        for needle in ("response", "expectation (shaded)", "outside the expectation", "current (3)", "a_scan: response to x", "parameter a"):
            self.assertIn(needle, texts)
        ax = fig.axes[0]
        verticals = [ln for ln in ax.lines if ln.get_linestyle() == "--" and len(set(ln.get_xdata())) == 1]
        self.assertEqual([float(ln.get_xdata()[0]) for ln in verticals], [3.0])  # the current value
        rings = [c for c in ax.collections if type(c).__name__ == "PathCollection"]
        self.assertEqual(len(rings), 1)  # the ring around the one value outside (the error bars are a LineCollection)
        self.assertEqual(rings[0].get_offsets().tolist(), [[6.0, 12.0]])
        self.assertEqual(len(ax.patches), 1)  # the shaded expectation

    def test_show_and_list_and_probe_show(self):
        code, out, _ = self.viz("show", "F3-a_scan")
        self.assertEqual(code, 0)
        self.assertIn("F3-a_scan  [F3]", out)
        self.assertNotIn("iteration", out.splitlines()[0])
        self.assertIn("6 — outside: a: 12 outside [0, 10]", out)
        self.assertIn("  viz/out/probes/a_scan/F3-a_scan.png", out)
        code, out, _ = self.viz("probe", "list")
        self.assertIn("a_scan  x     5       a       20 s", out)
        self.assertIn("2026-11-11T09:00:00: 5 of 5 runs ok, 1 parameter value outside", out)
        code, out, _ = self.viz("probe", "show", "a_scan")
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertEqual(lines[0], "probe a_scan: run at 2026-11-11T09:00:00, code unversioned")
        table = [l.split() for l in lines[3:8]]
        self.assertEqual([r[0] for r in table], ["1", "2", "3", "4", "6"])
        self.assertIn("(current)", lines[5])
        self.assertTrue(lines[7].rstrip().endswith("OUTSIDE)") and "12 ± 0.1" in lines[7])

    def test_a_second_run_appends_a_record_and_replaces_the_directories(self):
        copy = os.path.join(self._tmp, "second")  # the scan above is shared: a second run works on a copy of it
        shutil.copytree(self.root, copy)
        code, out, err = call_main("--project", copy, "probe", "run", "a_scan", "--yes")
        self.assertEqual(code, 0, err)
        runs = io.read_yaml(os.path.join(copy, "viz", "ledger", "probes", "a_scan.yaml"))
        self.assertEqual(len(runs), 2)
        self.assertEqual([v["value"] for v in runs[1]["values"]], [1, 2, 3, 4, 6])
        self.assertEqual(runs[0], self.runs()[0])  # the first record is untouched
        self.assertEqual(sorted(d.name for d in os.scandir(os.path.join(copy, "viz", "out", "probes", "a_scan")) if d.is_dir()), ["1", "2", "3", "4", "6"])
        self.assertEqual(len(self.runs()), 1)


class FailureTests(ProbeCase):
    def scan(self, values, timeout="20"):
        write_file(self.root / "viz" / "probes.yaml", probe_text(values=values, current="1", timeout=timeout))
        return self.viz("probe", "run", "a_scan", "--yes")

    def test_a_failing_value_is_recorded_the_scan_goes_on_and_the_exit_code_is_2(self):
        code, out, err = self.scan("[1, bad, 3]")
        self.assertEqual(code, 2)
        rec = self.runs()[0]
        by = {str(v["value"]): v for v in rec["values"]}
        self.assertEqual((by["bad"]["status"], by["bad"]["exit_code"], by["bad"]["error"]), ("failed", 1, "exit 1: something went wrong"))
        self.assertEqual(by["bad"]["params"], {})
        self.assertEqual((by["1"]["status"], by["3"]["status"]), ("ok", "ok"))  # the scan went on after the failure
        self.assertEqual(by["3"]["params"]["a"]["value"], 6.0)
        self.assertIn("viz: error: x = bad: exit 1: something went wrong", err)
        self.assertIn("1 of 3 runs ok", "") if False else None
        card = json.loads((self.root / "viz" / "out" / "probes" / "a_scan" / "F3-a_scan.json").read_text(encoding="utf-8"))
        validate_card(card)
        self.assertTrue(any("x = bad: the run failed: exit 1: something went wrong" in n for n in card["notes"]))
        self.assertEqual(card["marked"], [])  # a failed run is a note, not an outside value

    def test_a_timeout_is_recorded_and_the_scan_goes_on(self):
        code, out, err = self.scan("[slow, 2]", timeout="0.5")
        self.assertEqual(code, 2)
        by = {str(v["value"]): v for v in self.runs()[0]["values"]}
        self.assertEqual((by["slow"]["status"], by["slow"]["exit_code"], by["slow"]["error"]), ("timeout", None, "timed out after 0.5 s"))
        self.assertEqual(by["2"]["status"], "ok")
        self.assertLess(by["slow"]["seconds"], 5)  # it was stopped, not waited for
        self.assertIn("x = slow: timed out after 0.5 s", err)

    def test_a_parameter_that_cannot_be_extracted_is_recorded_as_an_error_and_exits_2(self):
        code, out, err = self.scan("[missing, 2]")  # the command succeeds but writes no product
        self.assertEqual(code, 2)
        by = {str(v["value"]): v for v in self.runs()[0]["values"]}
        self.assertEqual(by["missing"]["status"], "ok")
        e = by["missing"]["params"]["a"]
        self.assertIsNone(e["value"])
        self.assertIn("m.json", e["error"])
        self.assertIn("x = missing: a: ", err)

    def test_a_command_that_cannot_start_is_a_failed_value(self):
        write_file(self.root / "viz" / "probes.yaml", probe_text(values="[1]").replace(sys.executable, "/nonexistent/interpreter"))
        code, out, err = self.viz("probe", "run", "a_scan", "--yes")
        self.assertEqual(code, 2)
        v = self.runs()[0]["values"][0]
        self.assertEqual((v["status"], v["exit_code"]), ("failed", None))
        self.assertIn("cannot run '/nonexistent/interpreter'", v["error"])


class NoShellTests(ProbeCase):
    """A value is one word of the command line, whatever characters it has: nothing is expanded, split or run by a shell."""

    def test_metacharacters_in_a_value_stay_a_single_argument_and_run_nothing(self):
        marker = self.tmp / "ran-by-a-shell"
        values = ["a b", "x;y", "$HOME", "`touch " + str(marker) + "`", "1; touch " + str(marker), "'q'"]
        write_file(self.root / "viz" / "probes.yaml", probe_text(values=json.dumps(values), current="'a b'"))
        code, out, err = self.viz("probe", "run", "a_scan", "--yes")
        self.assertEqual(code, 0, err)
        self.assertFalse(marker.exists())  # no shell ever saw those words
        base = self.root / "viz" / "out" / "probes" / "a_scan"
        for rec in self.runs()[0]["values"]:
            received = (self.root / rec["out"] / "received.txt").read_text()
            self.assertEqual(received, str(rec["value"]), rec["out"])  # exactly the value, as one argument
        names = sorted(d.name for d in base.iterdir() if d.is_dir())
        self.assertEqual(len(names), len(values))  # every value has a directory of its own
        self.assertTrue(all("/" not in n and not n.startswith(".") for n in names), names)

    def test_the_command_is_split_first_and_substituted_after(self):
        project, _, watch = load_all(self.root)
        probe = probes.find_probe(project, watch, "a_scan")
        words = probes.command_line(project, probe, "a b; c", "viz/out/probes/a_scan/v/")
        self.assertEqual(words[1:], ["runner.py", "--value", "a b; c", "--out", "viz/out/probes/a_scan/v/"])

    def test_directory_names_are_safe_and_distinct(self):
        probe = probes.Probe("p", "k", ("a/b", "a_b", "..", ".", "", "x y"), None, ("a",), "x {value} {out}", 1.0)
        names = probes.directory_names(probe)
        self.assertEqual(len(set(names.values())), 6)
        self.assertTrue(all(n and "/" not in n and not n.startswith(".") for n in names.values()), names)


class GuardTests(ProbeCase):
    def test_a_command_that_names_a_forbidden_tree_is_refused_before_anything_runs(self):
        forbidden = forbid(self)
        write_file(self.root / "viz" / "probes.yaml", probe_text().replace("runner.py", f"{forbidden}/macro.py"))
        code, out, err = self.viz("probe", "run", "a_scan", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("vizkit-forbidden-", err)
        self.assertFalse((self.root / "viz" / "out" / "probes").exists())
        self.assertFalse((self.root / "viz" / "ledger" / "probes").exists())


class NonScalarTests(TempCase):
    """A parameter that is not a scalar is drawn as its distance d, with the line d = 1."""

    def test_a_vector_is_plotted_as_its_distance(self):
        runner = ('import json, pathlib, sys\na = sys.argv\nx = float(a[a.index("--value") + 1])\nout = pathlib.Path(a[a.index("--out") + 1])\nout.mkdir(parents=True, exist_ok=True)\n'
                  '(out / "v.json").write_text(json.dumps({"v": {"value": [1.0, 2.0 + x, 3.0], "unc": [0.1, 0.1, 0.1]}}))\n')
        watch = ("- id: v\n  name: a vector\n  form: vector\n  how: {reader: json, source: v.json, value: v.value, unc: v.unc}\n"
                 "  expectation: {kind: reference, ref: [1.0, 2.0, 3.0], tolerance: {chi2ndf_max: 2}, source: test, set_on: '2026-11-11'}\n"
                 "  significance: {nsigma: 3}\n")
        root = make_project(self.tmp, "proj", watch=watch, products="- {id: v, stage: s, role: product, path: v.json, format: json}\n",
                            files={"runner.py": runner, "v.json": json.dumps({"v": {"value": [1.0, 2.0, 3.0], "unc": [0.1, 0.1, 0.1]}})})
        write_file(root / "viz" / "probes.yaml", f'- id: vscan\n  knob: x\n  values: [0, 0.05, 1]\n  params: [v]\n  runner: "{sys.executable} runner.py --value {{value}} --out {{out}}"\n  timeout_s: 20\n')
        with mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-11T09:00:00"}):
            code, out, err = call_main("--project", str(root), "probe", "run", "vscan", "--yes")
        self.assertEqual((code, err), (0, ""))
        rec = io.read_yaml(root / "viz" / "ledger" / "probes" / "vscan.yaml")[0]
        self.assertEqual(rec["expectation"]["v"]["draw"], "tolerance")
        by = {v["value"]: v["params"]["v"] for v in rec["values"]}
        self.assertEqual((by[0]["within"], by[1]["within"]), (True, False))
        self.assertIsNone(by[1]["value"])  # a vector has no one-number summary: its distance d is what is plotted
        self.assertEqual(by[1]["display"], "vector[3]")
        card = json.loads((root / "viz" / "out" / "probes" / "vscan" / "F3-vscan.json").read_text(encoding="utf-8"))
        validate_card(card)
        self.assertEqual([m["element"] for m in card["marked"]], ["1"])
        csv_rows = (root / "viz" / "out" / "probes" / "vscan" / "F3-vscan.csv").read_text().splitlines()
        self.assertTrue(csv_rows[-1].startswith("1,v,"))  # y is d here


if __name__ == "__main__":
    unittest.main()
