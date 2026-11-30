"""Step 2-5: the pure-python YODA reader: hand-written YODA 2 files with known values, a cross-check against the yoda module on
files the module writes, and a smoke test on a real file."""

import gzip
import json
import math
import textwrap
import time
import unittest

import numpy as np

from readers_common import PREAMBLE, YODA_FILE, RIVET_ENV, ReaderCase, make_ctx, read, run_env, skip_unless_env
from vizkit.errors import ReaderError, SpecError
from vizkit.readers import yoda as yoda_reader


def fmt(x):
    return "nan" if x is None else f"{x:.6e}"


def histo(name, edges, sumw, sumw2):
    """A YODA 2.1 HISTO1D_V3 object as the yoda module writes it: underflow first, overflow last."""
    rows = [[0.0] * 5] + [[w, w2, 0.0, 0.0, 1.0] for w, w2 in zip(sumw, sumw2)] + [[0.0] * 5]
    return "\n".join([f"BEGIN YODA_HISTO1D_V3 {name}", f"Path: {name}", "Title: ", "Type: Histo1D", "---", "# Mean: 5.0e+00",
                      "Edges(A1): [" + ", ".join(fmt(e) for e in edges) + "]", "# sumW       \tsumW2        \tsumW(A1)     \tsumW2(A1)    \tnumEntries"]
                     + ["\t".join(fmt(v) + " " for v in r) for r in rows] + ["END YODA_HISTO1D_V3", "", ""])


def estimate(name, edges, vals, errs, labels=("stat", "sys")):
    """ESTIMATE1D_V3: ``errs[k]`` is a list over bins of (dn, up) for the error source labels[k]."""
    head = ["# value      "] + [f"\terrDn({k + 1})     \terrUp({k + 1})     " for k in range(len(labels))]
    rows = [["nan"] + ["---"] * (2 * len(labels))]
    for i, v in enumerate(vals):
        rows.append([fmt(v)] + [fmt(x) for k in range(len(labels)) for x in errs[k][i]])
    rows.append(["nan"] + ["---"] * (2 * len(labels)))
    return "\n".join([f"BEGIN YODA_ESTIMATE1D_V3 {name}", f"Path: {name}", "Title: ", "Type: Estimate1D", "---",
                      "Edges(A1): [" + ", ".join(fmt(e) for e in edges) + "]", "ErrorLabels: [" + ", ".join(f'"{l}"' for l in labels) + "]", "".join(head)]
                     + ["\t".join(r) + "\t" for r in rows] + ["END YODA_ESTIMATE1D_V3", "", ""])


def scatter(name, points):
    """SCATTER2D_V3: points are (x, xerr, y, (ydn, yup))."""
    rows = [f"{fmt(x)} \t{fmt(xe)} \t{fmt(xe)} \t{fmt(y)} \t{fmt(dn)} \t{fmt(up)} \t" for x, xe, y, (dn, up) in points]
    return "\n".join([f"BEGIN YODA_SCATTER2D_V3 {name}", f"Path: {name}", "Title: ", "Type: Scatter2D", "---",
                      "# val1       \terr1-        \terr1+        \tval2         \terr2-        \terr2+        \t"] + rows + ["END YODA_SCATTER2D_V3", "", ""])


def counter(name):
    return "\n".join([f"BEGIN YODA_COUNTER_V3 {name}", f"Path: {name}", "Title: ", "Type: Counter", "---", "# sumW       \tsumW2        \tnumEntries",
                      "5.000000e+00 \t1.300000e+01 \t2.000000e+00 ", "END YODA_COUNTER_V3", "", ""])


EDGES = [0.0, 2.0, 4.0, 8.0]
SUMW, SUMW2 = [12.0, 30.0, 20.0], [16.0, 36.0, 25.0]


class YodaFileCase(ReaderCase):
    def write(self, *objects, name="t.yoda"):
        self.put(name, "".join(objects))

    def read_t(self, obj, form="curve", **spec):
        return self.read("yoda", dict({"source": "t.yoda", "object": obj}, **spec), form)


class HistogramTests(YodaFileCase):
    def setUp(self):
        super().setUp()
        self.write(histo("/T/h", EDGES, SUMW, SUMW2))

    def test_sum_of_weights_per_bin_with_the_statistical_error(self):
        out = self.read_t("/T/h", density=False)
        self.assertEqual((out["x_lo"], out["x_hi"]), ([0.0, 2.0, 4.0], [2.0, 4.0, 8.0]))
        self.assertEqual(out["value"], SUMW)
        np.testing.assert_allclose(out["unc"], [4.0, 6.0, 5.0])  # sqrt(sumW2)

    def test_density_divides_by_the_bin_width(self):
        out = self.read_t("/T/h", density=True)
        np.testing.assert_allclose(out["value"], [6.0, 15.0, 5.0])  # widths 2, 2, 4
        np.testing.assert_allclose(out["unc"], [2.0, 3.0, 1.25])

    def test_density_is_required_for_a_histogram(self):
        with self.assertRaisesRegex(ReaderError, "needs density: true or false"):
            self.read_t("/T/h")

    def test_errors_may_only_name_stat(self):
        self.assertEqual(self.read_t("/T/h", density=False, errors=["stat"])["value"], SUMW)
        with self.assertRaisesRegex(ReaderError, "one error source, 'stat'"):
            self.read_t("/T/h", density=False, errors=["sys"])

    def test_no_flow_rows_is_fine_and_a_wrong_row_count_is_not(self):
        text = histo("/T/h", EDGES, SUMW, SUMW2).split("\n")
        data = [i for i, l in enumerate(text) if l and l[0] in "0123456789" and "Edges" not in l]  # the data rows (not the --- separator)
        without_flow = [l for i, l in enumerate(text) if i not in (data[0], data[-1])]
        self.put("t.yoda", "\n".join(without_flow))
        self.assertEqual(self.read_t("/T/h", density=False)["value"], SUMW)
        self.put("t.yoda", "\n".join(l for i, l in enumerate(text) if i != data[1]))
        with self.assertRaisesRegex(ReaderError, "data rows for 3 bins"):
            self.read_t("/T/h", density=False)

    def test_a_gzipped_file(self):
        self.root.joinpath("t.yoda.gz").write_bytes(gzip.compress(histo("/T/h", EDGES, SUMW, SUMW2).encode("utf-8")))
        out = self.read("yoda", {"source": "t.yoda.gz", "object": "/T/h", "density": False}, "curve")
        self.assertEqual(out["value"], SUMW)
        self.root.joinpath("bad.yoda.gz").write_bytes(b"not gzip")
        with self.assertRaisesRegex(ReaderError, "not a valid gzip file"):
            self.read("yoda", {"source": "bad.yoda.gz", "object": "/T/h", "density": False}, "curve")


class EstimateTests(YodaFileCase):
    ERRS = [[(-0.5, 0.7), (-0.6, 0.8), (-0.7, 0.9)], [(-0.2, 0.2), (-0.2, 0.2), (-0.3, 0.1)]]

    def setUp(self):
        super().setUp()
        self.write(estimate("/T/e", EDGES, [10.0, 11.0, 12.0], self.ERRS))

    def test_all_error_sources_are_combined_in_quadrature_by_default(self):
        out = self.read_t("/T/e")
        self.assertEqual((out["x_lo"], out["x_hi"], out["value"]), ([0.0, 2.0, 4.0], [2.0, 4.0, 8.0], [10.0, 11.0, 12.0]))
        hi = [math.hypot(0.7, 0.2), math.hypot(0.8, 0.2), math.hypot(0.9, 0.1)]
        lo = [math.hypot(0.5, 0.2), math.hypot(0.6, 0.2), math.hypot(0.7, 0.3)]
        np.testing.assert_allclose(out["unc_hi"], hi, rtol=1e-6)
        np.testing.assert_allclose(out["unc_lo"], lo, rtol=1e-6)
        np.testing.assert_allclose(out["unc"], [(h + l) / 2 for h, l in zip(hi, lo)], rtol=1e-6)

    def test_named_sources_and_the_magnitude_of_a_signed_down_error(self):
        out = self.read_t("/T/e", errors=["stat"])  # errDn is written negative by some producers and positive by others: only magnitudes count
        np.testing.assert_allclose(out["unc_hi"], [0.7, 0.8, 0.9], rtol=1e-6)
        np.testing.assert_allclose(out["unc_lo"], [0.5, 0.6, 0.7], rtol=1e-6)
        sym = self.read_t("/T/e", errors=["sys"])
        np.testing.assert_allclose(sym["unc_hi"][:2], [0.2, 0.2], rtol=1e-6)
        with self.assertRaisesRegex(ReaderError, r"no error source \['lumi'\] \(sources: stat, sys\)"):
            self.read_t("/T/e", errors=["lumi"])

    def test_a_symmetric_estimate_keeps_no_asymmetric_fields(self):
        self.write(estimate("/T/e", EDGES, [1.0, 2.0, 3.0], [[(-0.1, 0.1)] * 3], labels=("stat",)))
        out = self.read_t("/T/e")
        self.assertEqual(out["unc"], [0.1, 0.1, 0.1])
        self.assertNotIn("unc_lo", out)

    def test_an_unfilled_bin_is_named(self):
        self.write(estimate("/T/e", EDGES, [1.0, None, 3.0], [[(-0.1, 0.1)] * 3], labels=("stat",)))
        with self.assertRaisesRegex(ReaderError, "bin 1 has no value \\(nan\\)"):
            self.read_t("/T/e")

    def test_without_error_columns(self):
        text = "\n".join(["BEGIN YODA_ESTIMATE1D_V3 /T/n", "Path: /T/n", "Type: Estimate1D", "---", "Edges(A1): [0.0, 1.0, 2.0]", "# value      ",
                          "nan          ", "1.0          ", "2.0          ", "nan          ", "END YODA_ESTIMATE1D_V3", ""])
        self.put("t.yoda", text)
        out = self.read_t("/T/n")
        self.assertEqual((out["value"], out["unc"]), ([1.0, 2.0], [0.0, 0.0]))


class ScatterTests(YodaFileCase):
    def test_points_with_the_uncertainty_of_the_second_coordinate(self):
        self.write(scatter("/T/s", [(1.0, 0.5, 5.0, (-0.1, 0.2)), (2.0, 0.5, 6.0, (-0.2, 0.4)), (3.0, 0.5, 7.0, (-0.3, 0.3))]))
        out = self.read_t("/T/s")
        self.assertEqual((out["x"], out["value"]), ([1.0, 2.0, 3.0], [5.0, 6.0, 7.0]))
        np.testing.assert_allclose(out["unc_lo"], [0.1, 0.2, 0.3], rtol=1e-6)
        np.testing.assert_allclose(out["unc_hi"], [0.2, 0.4, 0.3], rtol=1e-6)
        np.testing.assert_allclose(out["unc"], [0.15, 0.3, 0.3], rtol=1e-6)

    def test_errors_do_not_apply(self):
        self.write(scatter("/T/s", [(1.0, 0.5, 5.0, (0.1, 0.1))]))
        with self.assertRaisesRegex(ReaderError, "no named error sources"):
            self.read_t("/T/s", errors=["stat"])

    def test_an_empty_scatter(self):
        self.write(scatter("/T/s", []))
        with self.assertRaisesRegex(ReaderError, "no points"):
            self.read_t("/T/s")


class OtherTypesTests(YodaFileCase):
    def setUp(self):
        super().setUp()
        binned = "\n".join(["BEGIN YODA_BINNEDESTIMATE<S>_V3 /T/b", "Path: /T/b", "Type: BinnedEstimate<s>", "---", 'Edges(A1): ["x", "y"]', "# value", "nan", "1.0", "END YODA_BINNEDESTIMATE<S>_V3", ""])
        v2 = "\n".join(["BEGIN YODA_HISTO1D_V2 /T/old", "Path: /T/old", "---", "END YODA_HISTO1D_V2", ""])
        self.write(counter("/T/c"), binned, v2, histo("/T/h", EDGES, SUMW, SUMW2), name="t.yoda")

    def test_other_types_are_reported_by_name_without_crashing(self):
        with self.assertRaisesRegex(ReaderError, "object '/T/c' is of type COUNTER \\(YODA v3\\), which the yoda reader does not read"):
            self.read_t("/T/c")
        with self.assertRaisesRegex(ReaderError, "of type BINNEDESTIMATE<S> \\(YODA v3\\)"):
            self.read_t("/T/b")
        with self.assertRaisesRegex(ReaderError, "of type HISTO1D \\(YODA v2\\)"):
            self.read_t("/T/old")  # an older version of a known type is not read either
        self.assertEqual(self.read_t("/T/h", density=False)["value"], SUMW)  # and the file's other objects are still readable

    def test_the_error_says_what_it_does_read(self):
        with self.assertRaisesRegex(ReaderError, "it reads Histo1D \\(HISTO1D_V3\\), Estimate1D \\(ESTIMATE1D_V3\\), Scatter2D \\(SCATTER2D_V3\\)"):
            self.read_t("/T/c")

    def test_an_unknown_object_lists_what_is_there(self):
        with self.assertRaisesRegex(ReaderError, "no object '/T/zzz' \\(4 objects, for example /T/b, /T/c, /T/h\\)"):
            self.read_t("/T/zzz")

    def test_object_types_of_a_file(self):
        types = yoda_reader.object_types(make_ctx(self.root), self.root / "t.yoda")
        self.assertEqual(types, {"/T/c": "COUNTER", "/T/b": "BINNEDESTIMATE<S>", "/T/old": "HISTO1D", "/T/h": "HISTO1D"})

    def test_validation(self):
        for spec, needle in (({"source": "t.yoda"}, "needs \\['object'\\]"), ({"object": "/x"}, "needs \\['source'\\]"),
                             ({"source": "t.yoda", "object": "/x", "density": "yes"}, "true or false"),
                             ({"source": "t.yoda", "object": "/x", "errors": []}, "non-empty list"),
                             ({"source": "t.yoda", "object": "/x", "errors": [1]}, "non-empty list")):
            with self.assertRaisesRegex(SpecError, needle, msg=str(spec)):
                self.read("yoda", spec, "curve")
        with self.assertRaisesRegex(SpecError, "gives curve"):
            self.read("yoda", {"source": "t.yoda", "object": "/x"}, "vector")


@skip_unless_env(RIVET_ENV, "yoda", "VIZ_TEST_RIVET_ENV")
class YodaModuleCrossCheck(ReaderCase):
    """The pure reader against the yoda module (YODA 2.1.3 of the rivet environment): the module writes the files and reads them back."""

    SCRIPT = PREAMBLE + textwrap.dedent('''
        import sys, yoda
        import numpy as np
        out = sys.argv[1]
        rng = np.random.default_rng(3)
        h = yoda.Histo1D(5, 0.0, 10.0, "/X/h")
        for x, w in zip(rng.uniform(-1, 11, 400), rng.uniform(0.5, 1.5, 400)):
            h.fill(x, w)
        e = yoda.Estimate1D([0.0, 1.0, 3.0, 6.0], "/X/e")
        for i, b in enumerate(e.bins()):
            b.setVal(10.0 + i)
            b.setErr((0.5 + 0.1 * i, 0.7 + 0.1 * i), "stat")
            b.setErr((0.2, 0.3 + 0.05 * i), "sys")
        yoda.write([h, e], out + "/x.yoda")
        yoda.write([h, e], out + "/x.yoda.gz")
        back = yoda.read(out + "/x.yoda")
        hh, ee = back["/X/h"], back["/X/e"]
        res = {"histo": [(b.xMin(), b.xMax(), b.sumW(), b.sumW2()) for b in hh.bins()],
               "estimate": [(b.xMin(), b.xMax(), b.val(), {s: list(b.err(s)) for s in ee.sources()}) for b in ee.bins()
                            if b.val() == b.val()]}
        print("RESULT" + json.dumps(res))
    ''')

    def test_histogram_and_estimate_agree_with_the_module(self):
        proc = run_env(RIVET_ENV, self.SCRIPT, str(self.root))
        self.assertEqual(proc.returncode, 0, proc.stderr[-800:])
        theirs = json.loads(proc.stdout.split("RESULT", 1)[1])
        self.assertEqual(len(theirs["histo"]), 5)
        for density in (False, True):
            ours = self.read("yoda", {"source": "x.yoda", "object": "/X/h", "density": density}, "curve")
            for i, (lo, hi, sumw, sumw2) in enumerate(theirs["histo"]):
                scale = 1 / (hi - lo) if density else 1.0
                self.assertEqual((ours["x_lo"][i], ours["x_hi"][i]), (lo, hi))
                self.assertAlmostEqual(ours["value"][i], sumw * scale, places=4)  # the file keeps six digits
                self.assertAlmostEqual(ours["unc"][i], math.sqrt(sumw2) * scale, places=4)
        ours = self.read("yoda", {"source": "x.yoda.gz", "object": "/X/e"}, "curve")
        self.assertEqual(len(ours["value"]), len(theirs["estimate"]))
        for i, (lo, hi, val, errs) in enumerate(theirs["estimate"]):
            self.assertEqual((ours["x_lo"][i], ours["x_hi"][i], ours["value"][i]), (lo, hi, val))
            up = math.hypot(*(abs(v[1]) for v in errs.values()))
            dn = math.hypot(*(abs(v[0]) for v in errs.values()))
            self.assertAlmostEqual(ours["unc_hi"][i], up, places=5)
            self.assertAlmostEqual(ours["unc_lo"][i], dn, places=5)
        stat = self.read("yoda", {"source": "x.yoda", "object": "/X/e", "errors": ["stat"]}, "curve")
        self.assertAlmostEqual(stat["unc_hi"][0], theirs["estimate"][0][3]["stat"][1], places=5)

    def test_a_scatter_written_by_hand_is_read_the_same_by_the_module(self):
        self.put("s.yoda", scatter("/X/s", [(1.0, 0.5, 5.0, (0.1, 0.2)), (2.0, 0.5, 6.0, (0.2, 0.4))]))
        script = PREAMBLE + textwrap.dedent('''
            import sys, yoda
            s = yoda.read(sys.argv[1])["/X/s"]
            print("RESULT" + json.dumps([(p.x(), p.y(), list(p.yErrs())) for p in s.points()]))
        ''')
        proc = run_env(RIVET_ENV, script, str(self.root / "s.yoda"))
        self.assertEqual(proc.returncode, 0, proc.stderr[-800:])
        theirs = json.loads(proc.stdout.split("RESULT", 1)[1])
        ours = self.read("yoda", {"source": "s.yoda", "object": "/X/s"}, "curve")
        self.assertEqual(ours["x"], [p[0] for p in theirs])
        self.assertEqual(ours["value"], [p[1] for p in theirs])
        np.testing.assert_allclose(ours["unc_lo"], [p[2][0] for p in theirs])
        np.testing.assert_allclose(ours["unc_hi"], [p[2][1] for p in theirs])


class YodaSkipReason(unittest.TestCase):
    def test_the_cross_check_is_skipped_with_a_reason_when_the_module_is_not_there(self):
        from readers_common import environment_has

        ok, why = environment_has(RIVET_ENV, "yoda", "VIZ_TEST_RIVET_ENV")
        if not ok:
            self.assertTrue("yoda" in why or "VIZ_TEST_RIVET_ENV" in why)  # the skip message names the module, or the variable that is not set
        self.assertIsInstance(ok, bool)


@unittest.skipUnless(YODA_FILE is not None and YODA_FILE.is_file(), "VIZ_TEST_YODA_FILE is not set to a YODA file")
class RealFileSmokeTests(ReaderCase):
    """Read-only: a large self-test file (about 5200 objects, YODA 2.1)."""

    def test_the_estimate1d_objects_parse_and_the_other_types_are_reported(self):
        t0 = time.time()
        ctx = make_ctx(self.root)
        types = yoda_reader.object_types(ctx, YODA_FILE)
        counts = {}
        for t in types.values():
            counts[t] = counts.get(t, 0) + 1
        self.assertGreater(counts["ESTIMATE1D"], 1000)
        self.assertIn("COUNTER", counts)
        self.assertIn("BINNEDESTIMATE<S>", counts)
        # every ESTIMATE1D object parses (through the reader's own parser: resolving a path on a mounted drive is slow, so the public
        # entry point is used on a sample below)
        lines, entries = yoda_reader._index(ctx, YODA_FILE)
        parsed = unfilled = 0
        for path, t in types.items():
            if t != "ESTIMATE1D":
                continue
            _, _, first, last = entries[path]
            obj = yoda_reader._parse_object(lines, first, last)
            try:
                out = yoda_reader._estimate(obj, None, path)
            except ReaderError as exc:
                self.assertIn("has no value (nan)", str(exc), path)  # an estimate that was never filled
                unfilled += 1
            else:
                self.assertEqual(len(out["value"]), len(out["x_lo"]))
                self.assertEqual(len(out["unc"]), len(out["value"]))
                parsed += 1
        self.assertEqual(parsed + unfilled, counts["ESTIMATE1D"])
        self.assertGreater(parsed, 0)
        sample = [p for p, t in types.items() if t == "ESTIMATE1D"][::250]
        via_reader = 0
        for path in sample:
            try:
                out = read("yoda", {"source": str(YODA_FILE), "object": path}, "curve", self.root, ctx=ctx)
            except ReaderError as exc:
                self.assertIn("has no value (nan)", str(exc))
            else:
                via_reader += 1
                self.assertEqual(len(out["value"]), len(out["x_lo"]))
        self.assertGreater(via_reader, 0)
        # the other types are named, not crashed on
        for t in ("COUNTER", "BINNEDESTIMATE<S>"):
            path = next(p for p, tt in types.items() if tt == t)
            with self.assertRaisesRegex(ReaderError, f"of type {t.replace('<', '<').replace('>', '>')}"):
                read("yoda", {"source": str(YODA_FILE), "object": path}, "curve", self.root, ctx=ctx)
        self.assertLess(time.time() - t0, 60)

    def test_a_histogram_of_the_file_with_a_density(self):
        ctx = make_ctx(self.root)
        types = yoda_reader.object_types(ctx, YODA_FILE)
        histos = [p for p, t in types.items() if t == "HISTO1D"]
        self.assertTrue(histos)
        out = read("yoda", {"source": str(YODA_FILE), "object": histos[0], "density": True}, "curve", self.root, ctx=ctx)
        self.assertEqual(len(out["value"]), 20)  # twenty bins; the flow rows are dropped


if __name__ == "__main__":
    unittest.main()
