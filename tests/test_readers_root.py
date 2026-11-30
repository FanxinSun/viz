"""Step 2-5: the ROOT reader, round-tripped through PyROOT (an independent writer) in the environment that has it."""

import json
import math
import sys
import textwrap
import unittest
from unittest import mock

import numpy as np

from readers_common import PREAMBLE, ROOT_ENV, ReaderCase, run_env, skip_unless_env
from vizkit.errors import ReaderError, SpecError
from vizkit.readers import rootio

WRITE_AND_READ = PREAMBLE + textwrap.dedent('''
    import ROOT
    from vizkit.errors import ReaderError
    ROOT.gROOT.SetBatch(True)
    import os
    root_dir = sys.argv[1]
    os.makedirs(root_dir, exist_ok=True)
    f = ROOT.TFile(root_dir + "/t.root", "RECREATE")
    h1 = ROOT.TH1D("h1", "h1", 5, 0.0, 10.0)
    h1.Sumw2()
    for x, w in [(1.0, 2.0), (1.5, 1.0), (3.0, 4.0), (9.0, 0.5), (9.5, 0.5), (-5.0, 7.0), (50.0, 9.0)]:  # the last two are flow
        h1.Fill(x, w)
    h2 = ROOT.TH2D("h2", "h2", 2, 0.0, 2.0, 3, 0.0, 3.0)
    for x, y, w in [(0.5, 0.5, 1.0), (0.5, 2.5, 2.0), (1.5, 1.5, 3.0), (1.5, 2.5, 4.0)]:
        h2.Fill(x, y, w)
    g = ROOT.TGraph(3)
    g.SetName("g")
    for i, (x, y) in enumerate([(1.0, 2.0), (2.0, 3.0), (3.0, 5.0)]):
        g.SetPoint(i, x, y)
    ge = ROOT.TGraphErrors(3)
    ge.SetName("ge")
    for i, (x, y, ey) in enumerate([(1.0, 2.0, 0.1), (2.0, 3.0, 0.2), (3.0, 5.0, 0.3)]):
        ge.SetPoint(i, x, y)
        ge.SetPointError(i, 0.0, ey)
    gae = ROOT.TGraphAsymmErrors(3)
    gae.SetName("gae")
    for i, (x, y, lo, hi) in enumerate([(1.0, 2.0, 0.1, 0.2), (2.0, 3.0, 0.2, 0.2), (3.0, 5.0, 0.3, 0.4)]):
        gae.SetPoint(i, x, y)
        gae.SetPointError(i, 0.0, 0.0, lo, hi)
    tree = ROOT.TTree("events", "events")
    import array
    x = array.array("d", [0.0]); n = array.array("i", [0])
    vec = ROOT.std.vector("double")()
    tree.Branch("x", x, "x/D"); tree.Branch("n", n, "n/I"); tree.Branch("v", vec)
    for i in range(100):
        x[0] = 0.5 * i; n[0] = i; vec.clear(); vec.push_back(1.0); vec.push_back(2.0)
        tree.Fill()
    for obj in (h1, h2, g, ge, gae, tree):
        obj.Write()
    f.Close()
    results = {}
    def get(key, spec, form):
        try:
            results[key] = read("root", dict(spec, source="t.root"), form, root_dir)
        except ReaderError as exc:
            results[key] = {"error": str(exc)}
    get("h1", {"object": "h1", "density": False}, "curve")
    get("h1_density", {"object": "h1", "density": True}, "curve")
    get("h1_no_density", {"object": "h1"}, "curve")
    get("h2", {"object": "h2"}, "matrix")
    get("g", {"object": "g"}, "curve")
    get("ge", {"object": "ge"}, "curve")
    get("gae", {"object": "gae"}, "curve")
    get("tree_x", {"tree": "events", "branch": "x"}, "sample")
    get("tree_n", {"tree": "events", "branch": "n"}, "sample")
    get("tree_v", {"tree": "events", "branch": "v"}, "sample")
    get("tree_missing_branch", {"tree": "events", "branch": "zzz"}, "sample")
    get("no_tree", {"tree": "nothing", "branch": "x"}, "sample")
    get("missing_object", {"object": "nope", "density": True}, "curve")
    get("th1_as_matrix", {"object": "h1", "density": True}, "matrix")
    get("th2_as_curve", {"object": "h2", "density": True}, "curve")
    get("graph_as_matrix", {"object": "g"}, "matrix")
    results["not_root"] = None
    open(root_dir + "/bad.root", "w").write("this is not a ROOT file")
    try:
        read("root", {"source": "bad.root", "object": "h1", "density": True}, "curve", root_dir)
    except ReaderError as exc:
        results["not_root"] = {"error": str(exc)}
    print("RESULT" + json.dumps(results))
''')


@skip_unless_env(ROOT_ENV, "ROOT", "VIZ_TEST_ROOT_ENV")
class RootRoundTripTests(unittest.TestCase):
    """PyROOT writes a file with a TH1, a TH2, three graphs and a tree, and the reader reads it back (one subprocess, all the results)."""

    results = None

    @classmethod
    def setUpClass(cls):
        import shutil
        import tempfile

        tmp = tempfile.mkdtemp(prefix="vizkit-root-")
        try:
            proc = run_env(ROOT_ENV, WRITE_AND_READ, tmp + "/proj", timeout=300)
            if proc.returncode != 0:
                raise AssertionError(f"the ROOT writer/reader script failed: {proc.stderr[-1500:]}")
            cls.results = json.loads(proc.stdout.split("RESULT", 1)[1])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_a_th1_is_a_curve_of_bins_without_the_flow(self):
        r = self.results["h1"]
        self.assertEqual(r["x_lo"], [0.0, 2.0, 4.0, 6.0, 8.0])
        self.assertEqual(r["x_hi"], [2.0, 4.0, 6.0, 8.0, 10.0])
        self.assertEqual(r["value"], [3.0, 4.0, 0.0, 0.0, 1.0])  # the underflow (7.0) and overflow (9.0) are not read
        np.testing.assert_allclose(r["unc"], [math.sqrt(5.0), 4.0, 0.0, 0.0, math.sqrt(0.5)])  # sqrt(sum w^2) with Sumw2

    def test_density_divides_contents_and_errors_by_the_bin_width(self):
        r = self.results["h1_density"]
        np.testing.assert_allclose(r["value"], [1.5, 2.0, 0.0, 0.0, 0.5])
        np.testing.assert_allclose(r["unc"], [math.sqrt(5.0) / 2, 2.0, 0.0, 0.0, math.sqrt(0.5) / 2])

    def test_density_is_required_for_a_th1(self):
        self.assertIn("needs density: true or false", self.results["h1_no_density"]["error"])

    def test_a_th2_is_a_matrix_with_rows_along_x(self):
        r = self.results["h2"]
        self.assertEqual(r["value"], [[1.0, 0.0, 2.0], [0.0, 3.0, 4.0]])  # value[i][j]: x bin i+1, y bin j+1
        self.assertEqual(np.shape(r["unc"]), (2, 3))
        self.assertAlmostEqual(r["unc"][1][2], 4.0)

    def test_graphs_are_curves_of_points(self):
        g, ge, gae = self.results["g"], self.results["ge"], self.results["gae"]
        self.assertEqual((g["x"], g["value"], g["unc"]), ([1.0, 2.0, 3.0], [2.0, 3.0, 5.0], None))  # a plain TGraph has no uncertainty
        self.assertEqual((ge["x"], ge["value"], ge["unc"]), ([1.0, 2.0, 3.0], [2.0, 3.0, 5.0], [0.1, 0.2, 0.3]))
        self.assertEqual((gae["unc_lo"], gae["unc_hi"]), ([0.1, 0.2, 0.3], [0.2, 0.2, 0.4]))
        np.testing.assert_allclose(gae["unc"], [0.15, 0.2, 0.35])  # their mean

    def test_a_tree_branch_is_a_sample(self):
        x, n = self.results["tree_x"]["values"], self.results["tree_n"]["values"]
        self.assertEqual(len(x), 100)
        np.testing.assert_allclose(x, [0.5 * i for i in range(100)])
        np.testing.assert_allclose(n, list(range(100)))  # an integer branch is read as numbers

    def test_the_failures_are_named(self):
        r = self.results
        self.assertIn("is not a scalar numeric branch", r["tree_v"]["error"])
        self.assertIn("tree 'events' has no branch 'zzz' (branches: x, n, v)", r["tree_missing_branch"]["error"])
        self.assertIn("no TTree 'nothing'", r["no_tree"]["error"])
        self.assertIn("no object 'nope' (keys: h1, h2, g, ge, gae, events)", r["missing_object"]["error"])
        self.assertIn("is a TH1, which gives a curve; the parameter's form is 'matrix'", r["th1_as_matrix"]["error"])
        self.assertIn("is a TH2, which gives a matrix; the parameter's form is 'curve'", r["th2_as_curve"]["error"])
        self.assertIn("is a graph, which gives a curve of points", r["graph_as_matrix"]["error"])
        self.assertIn("cannot open as a ROOT file", r["not_root"]["error"])


class RootWithoutPyROOTTests(ReaderCase):
    def test_without_pyroot_the_parameter_says_how_to_get_it(self):
        with mock.patch.dict(sys.modules, {"ROOT": None}):  # `import ROOT` raises ImportError
            with self.assertRaises(ReaderError) as cm:
                self.read("root", {"source": "t.root", "object": "h", "density": True}, "curve")
        self.assertEqual(str(cm.exception), "the ROOT reader needs PyROOT: name ROOT's Python folder in sys_path of the machine's config.yaml, and run viz from a shell with ROOT's environment (viz doctor shows both)")
        self.assertEqual(cm.exception.__class__, ReaderError)  # an unknown value in a build, not a crash

    def test_the_build_turns_it_into_unknown_extract_failed(self):
        from common import load_all
        from vizkit import build, iterations

        (self.root / "viz" / "watch.yaml").write_text(
            "- id: h\n  name: h\n  form: curve\n  how: {reader: root, source: t.root, object: h, density: true}\n  expectation: {kind: watch}\n", encoding="utf-8")
        (self.root / "t.root").write_bytes(b"x")
        (self.root / "cfg").mkdir()
        (self.root / "cfg" / "c.yaml").write_text("c: 1\n", encoding="utf-8")
        project, products, watch = load_all(self.root)
        iterations.open_iteration(project, "h", iid="it1", watch=watch, config_files=["cfg/c.yaml"])
        with mock.patch.dict(sys.modules, {"ROOT": None}):
            res = build.run_build(project, products, watch)
        entry = res.snapshot["parameters"]["h"]
        self.assertEqual((entry["verdict"], entry["reason"]), ("unknown", "extract_failed"))
        self.assertEqual(entry["detail"], "the ROOT reader needs PyROOT: name ROOT's Python folder in sys_path of the machine's config.yaml, and run viz from a shell with ROOT's environment (viz doctor shows both)")
        self.assertEqual(res.exit_code, 2)


class RootSpecTests(ReaderCase):
    def test_validation(self):
        for spec, form, needle in (
                ({"source": "t.root"}, "curve", "needs either object .* or tree and branch"),
                ({"source": "t.root", "object": "h", "tree": "t", "branch": "b"}, "curve", "not both"),
                ({"source": "t.root", "tree": "t"}, "sample", "needs both tree and branch"),
                ({"source": "t.root", "tree": "t", "branch": "b"}, "curve", "reads a tree branch as a sample"),
                ({"source": "t.root", "object": "h"}, "sample", "as a curve or a matrix"),
                ({"source": "t.root", "object": "h", "density": 1}, "curve", "true or false"),
                ({"source": "t.root", "object": "h", "surprise": 1}, "curve", "unknown field")):
            with self.assertRaisesRegex(SpecError, needle, msg=str(spec)):
                self.read("root", spec, form)

    def test_the_message_names_the_environment(self):
        self.assertEqual(rootio.NEEDS_ROOT, "the ROOT reader needs PyROOT: name ROOT's Python folder in sys_path of the machine's config.yaml, and run viz from a shell with ROOT's environment (viz doctor shows both)")


if __name__ == "__main__":
    unittest.main()
