"""Step 2-5: tsv (and csv with a delimiter), hdf5, pyhf_workspace, manifest and regex, each round-tripped through an independent writer
(csv, numpy, json, plain text)."""

import csv
import io as _io
import json
import math
import sys
import unittest
from unittest import mock

import numpy as np

from common import load_all, write_file
from readers_common import ReaderCase
from vizkit import build, iterations
from vizkit.errors import ReaderError, SpecError
from vizkit.readers import hdf5, logs


def table_text(rows, header, delimiter):
    buf = _io.StringIO()
    w = csv.writer(buf, delimiter=delimiter, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue()


class TsvAndDelimiterTests(ReaderCase):
    ROWS = [(0.0, 1.0, 10.0, 0.5), (1.0, 2.0, 8.0, 0.4), (2.0, 3.0, 6.0, 0.3)]
    HEADER = ("lo", "hi", "y", "u")

    def test_a_tsv_curve_a_vector_and_a_sample(self):
        self.put("t.tsv", table_text(self.ROWS, self.HEADER, "\t"))
        out = self.read("tsv", {"source": "t.tsv", "x_lo": "lo", "x_hi": "hi", "y": "y", "unc": "u"}, "curve")
        self.assertEqual((out["x_lo"], out["x_hi"], out["value"], out["unc"]), ([0.0, 1.0, 2.0], [1.0, 2.0, 3.0], [10.0, 8.0, 6.0], [0.5, 0.4, 0.3]))
        vec = self.read("tsv", {"source": "t.tsv", "column": "y", "unc": 0.1}, "vector")
        self.assertEqual((vec["value"], vec["unc"]), ([10.0, 8.0, 6.0], [0.1, 0.1, 0.1]))
        samp = self.read("tsv", {"source": "t.tsv", "column": "u"}, "sample")
        self.assertEqual(samp["values"], [0.5, 0.4, 0.3])

    def test_csv_with_another_delimiter(self):
        self.put("t.csv", table_text(self.ROWS, self.HEADER, ";"))
        out = self.read("csv", {"source": "t.csv", "delimiter": ";", "x_lo": "lo", "x_hi": "hi", "y": "y"}, "curve")
        self.assertEqual(out["value"], [10.0, 8.0, 6.0])
        # a tab through the csv reader is the tsv reader
        self.put("t.tsv", table_text(self.ROWS, self.HEADER, "\t"))
        self.assertEqual(self.read("csv", {"source": "t.tsv", "delimiter": "\t", "column": "y"}, "vector")["value"], [10.0, 8.0, 6.0])

    def test_the_default_delimiter_of_csv_is_still_a_comma_and_a_wrong_one_names_the_columns(self):
        self.put("t.tsv", table_text(self.ROWS, self.HEADER, "\t"))
        with self.assertRaisesRegex(ReaderError, "no column 'y' \\(columns: lo\\thi\\ty\\tu\\)"):
            self.read("csv", {"source": "t.tsv", "column": "y"}, "vector")

    def test_validation(self):
        with self.assertRaisesRegex(SpecError, "the delimiter is a tab"):
            self.read("tsv", {"source": "t.tsv", "column": "y", "delimiter": ";"}, "vector")
        with self.assertRaisesRegex(SpecError, "delimiter must be one character"):
            self.read("csv", {"source": "t.csv", "column": "y", "delimiter": ";;"}, "vector")
        with self.assertRaisesRegex(SpecError, "reader 'tsv'.*gives curve, vector or sample"):
            self.read("tsv", {"source": "t.tsv", "column": "y"}, "scalar")
        with self.assertRaisesRegex(SpecError, "reader 'tsv': unknown field"):
            self.read("tsv", {"source": "t.tsv", "column": "y", "x_lo": "lo"}, "vector")


class Hdf5Tests(ReaderCase):
    def test_without_h5py_the_parameter_says_what_to_do(self):
        with mock.patch.dict(sys.modules, {"h5py": None}):
            with self.assertRaises(ReaderError) as cm:
                self.read("hdf5", {"source": "t.h5", "dataset": "x"}, "vector")
        self.assertEqual(str(cm.exception), hdf5.NEEDS_H5PY)
        self.assertIn("h5py", hdf5.NEEDS_H5PY)

    def test_validation(self):
        for spec, form, needle in (({"source": "t.h5"}, "vector", "needs \\['dataset'\\]"), ({"source": "t.h5", "dataset": "x"}, "curve", "gives vector, matrix, sample")):
            with self.assertRaises(SpecError, msg=str(spec)) as cm:
                self.read("hdf5", spec, form)
            self.assertRegex(str(cm.exception), needle)

    @unittest.skipUnless(__import__("importlib").util.find_spec("h5py") is not None,
                         "h5py is not installed in this python (the HDF5 round trip needs it to write the file)")
    def test_round_trip(self):
        import h5py

        with h5py.File(self.root / "t.h5", "w") as f:
            f["vec"] = np.array([1.0, 2.0, 3.0])
            f["mat"] = np.arange(6.0).reshape(2, 3)
            f["grp/sample"] = np.arange(8.0).reshape(2, 4)
        self.assertEqual(self.read("hdf5", {"source": "t.h5", "dataset": "vec"}, "vector")["value"], [1.0, 2.0, 3.0])
        self.assertEqual(self.read("hdf5", {"source": "t.h5", "dataset": "mat"}, "matrix")["value"], [[0.0, 1.0, 2.0], [3.0, 4.0, 5.0]])
        self.assertEqual(self.read("hdf5", {"source": "t.h5", "dataset": "grp/sample"}, "sample")["values"], list(map(float, range(8))))  # flattened
        with self.assertRaisesRegex(ReaderError, "no dataset 'zzz'"):
            self.read("hdf5", {"source": "t.h5", "dataset": "zzz"}, "vector")
        with self.assertRaisesRegex(ReaderError, "is 2-dimensional; a vector needs a 1-d dataset"):
            self.read("hdf5", {"source": "t.h5", "dataset": "mat"}, "vector")
        with self.assertRaisesRegex(ReaderError, "is 1-dimensional; a matrix needs a 2-d dataset"):
            self.read("hdf5", {"source": "t.h5", "dataset": "vec"}, "matrix")


class PyhfTests(ReaderCase):
    WORKSPACE = {"channels": [{"name": "SR", "samples": [{"name": "signal", "data": [1.0, 2.0, 3.0], "modifiers": []},
                                                          {"name": "bkg", "data": [10.0, 20.0, 30.0], "modifiers": []}]},
                              {"name": "CR", "samples": [{"name": "bkg", "data": [100.0, 200.0], "modifiers": []}]}],
                 "observations": [{"name": "SR", "data": [12.0, 25.0, 36.0]}, {"name": "CR", "data": [99.0, 205.0]}],
                 "measurements": [{"name": "m", "config": {"poi": "mu", "parameters": []}}], "version": "1.0.0"}

    def setUp(self):
        super().setUp()
        self.put("ws.json", json.dumps(self.WORKSPACE))

    def read_ws(self, **spec):
        return self.read("pyhf_workspace", dict({"source": "ws.json", "channel": "SR"}, **spec), "vector")

    def test_observed_data_with_a_poisson_uncertainty(self):
        out = self.read_ws(what="observed")
        self.assertEqual(out["value"], [12.0, 25.0, 36.0])
        np.testing.assert_allclose(out["unc"], [math.sqrt(12), 5.0, 6.0])

    def test_the_nominal_data_of_a_sample_and_the_total(self):
        self.assertEqual(self.read_ws(what="sample", sample="signal"), {"value": [1.0, 2.0, 3.0], "unc": None, "cov": None})
        self.assertEqual(self.read_ws(what="sample", sample="bkg")["value"], [10.0, 20.0, 30.0])
        self.assertEqual(self.read_ws(what="total")["value"], [11.0, 22.0, 33.0])  # signal + bkg
        self.assertEqual(self.read_ws(what="total", channel="CR")["value"], [100.0, 200.0])

    def test_names_that_are_not_there(self):
        with self.assertRaisesRegex(ReaderError, "no channel 'XX' \\(found: SR, CR\\)"):
            self.read_ws(what="observed", channel="XX")
        with self.assertRaisesRegex(ReaderError, "channel 'SR': no sample 'zzz' \\(found: signal, bkg\\)"):
            self.read_ws(what="sample", sample="zzz")

    def test_not_a_workspace(self):
        self.put("ws.json", json.dumps({"hello": 1}))
        with self.assertRaisesRegex(ReaderError, "not a pyhf workspace"):
            self.read_ws(what="total")
        bad = json.loads(json.dumps(self.WORKSPACE))
        bad["channels"][0]["samples"][1]["data"] = [1.0, 2.0]
        self.put("ws.json", json.dumps(bad))
        with self.assertRaisesRegex(ReaderError, "different numbers of bins"):
            self.read_ws(what="total")

    def test_validation(self):
        for spec, needle in (({"source": "ws.json", "channel": "SR"}, "needs \\['what'\\]"),
                             ({"source": "ws.json", "channel": "SR", "what": "expected"}, "what is one of observed, sample, total"),
                             ({"source": "ws.json", "channel": "SR", "what": "sample"}, "needs the name of the sample"),
                             ({"source": "ws.json", "channel": "SR", "what": "total", "sample": "x"}, "only used with what: sample")):
            with self.assertRaisesRegex(SpecError, needle, msg=str(spec)):
                self.read("pyhf_workspace", spec, "vector")
        with self.assertRaisesRegex(SpecError, "gives vector"):
            self.read("pyhf_workspace", {"source": "ws.json", "channel": "SR", "what": "total"}, "curve")


class ManifestTests(ReaderCase):
    HEADER = ("job", "sample", "events", "cpu_s", "status")
    ROWS = [(1, "a", 100, 10.0, "ok"), (2, "a", 120, 12.0, "ok"), (3, "b", 80, 8.0, "failed"), (4, "b", 90, 9.0, "ok")]

    def setUp(self):
        super().setUp()
        self.put("m.csv", table_text(self.ROWS, self.HEADER, ","))
        self.put("m.tsv", table_text(self.ROWS, self.HEADER, "\t"))

    def scalar(self, **spec):
        return self.read("manifest", dict({"source": "m.csv"}, **spec), "scalar")

    def test_aggregates(self):
        self.assertEqual(self.scalar(aggregate="count"), {"value": 4.0, "unc": 0.0})
        self.assertEqual(self.scalar(aggregate="sum", column="events"), {"value": 390.0, "unc": 0.0})
        self.assertEqual(self.scalar(aggregate="max", column="cpu_s")["value"], 12.0)
        self.assertEqual(self.scalar(aggregate="min", column="cpu_s")["value"], 8.0)
        mean = self.scalar(aggregate="mean", column="cpu_s")
        self.assertEqual(mean["value"], 9.75)
        self.assertAlmostEqual(mean["unc"], float(np.std([10, 12, 8, 9], ddof=1) / 2.0))  # its standard error
        values = self.read("manifest", {"source": "m.csv", "aggregate": "values", "column": "events"}, "sample")
        self.assertEqual(values["values"], [100.0, 120.0, 80.0, 90.0])

    def test_filters_keep_the_rows_whose_cells_equal_the_values(self):
        self.assertEqual(self.scalar(aggregate="count", filter={"status": "ok"})["value"], 3.0)
        self.assertEqual(self.scalar(aggregate="sum", column="events", filter={"sample": "b", "status": "ok"})["value"], 90.0)  # both must hold
        self.assertEqual(self.scalar(aggregate="count", filter={"job": 2})["value"], 1.0)  # a number matches its text
        self.assertEqual(self.scalar(aggregate="count", filter={"status": "missing"})["value"], 0.0)  # an empty count is zero

    def test_a_tsv_manifest_is_detected_by_its_suffix(self):
        self.assertEqual(self.read("manifest", {"source": "m.tsv", "aggregate": "sum", "column": "events"}, "scalar")["value"], 390.0)

    def test_errors(self):
        with self.assertRaisesRegex(ReaderError, "no column 'nope' \\(columns: job, sample"):
            self.scalar(aggregate="sum", column="nope")
        with self.assertRaisesRegex(ReaderError, "no column 'nope' to filter on"):
            self.scalar(aggregate="count", filter={"nope": "x"})
        with self.assertRaisesRegex(ReaderError, "no row is left after the filter, so there is nothing to take the mean of"):
            self.scalar(aggregate="mean", column="events", filter={"status": "missing"})
        with self.assertRaisesRegex(ReaderError, "column 'sample' is not numeric"):
            self.scalar(aggregate="sum", column="sample")

    def test_validation(self):
        for spec, form, needle in (({"source": "m.csv"}, "scalar", "needs \\['aggregate'\\]"),
                                   ({"source": "m.csv", "aggregate": "median", "column": "events"}, "scalar", "aggregate is one of"),
                                   ({"source": "m.csv", "aggregate": "sum"}, "scalar", "needs a column"),
                                   ({"source": "m.csv", "aggregate": "values", "column": "events"}, "scalar", "gives a sample; the parameter's form is 'scalar'"),
                                   ({"source": "m.csv", "aggregate": "sum", "column": "events"}, "sample", "gives a scalar; the parameter's form is 'sample'"),
                                   ({"source": "m.csv", "aggregate": "count", "filter": {}}, "scalar", "filter is a mapping"),
                                   ({"source": "m.csv", "aggregate": "count", "delimiter": ";;"}, "scalar", "delimiter is one character")):
            with self.assertRaisesRegex(SpecError, needle, msg=str(spec)):
                self.read("manifest", spec, form)


class RegexTests(ReaderCase):
    LOG1 = "start\nrun 1: chi2 = 12.5 ndf = 10\nrun 2: chi2 = 8.0 ndf = 10\nnoise\n"
    LOG2 = "run 3: chi2 = 20.5 ndf = 11\nrun 4: chi2 = bad\n"
    PATTERN = r"chi2 = (?P<value>[0-9.]+)"

    def setUp(self):
        super().setUp()
        self.put("logs/a.log", self.LOG1)
        self.put("logs/b.log", self.LOG2)

    def scalar(self, reduce, **spec):
        return self.read("regex", dict({"source": "logs/*.log", "pattern": self.PATTERN, "reduce": reduce}, **spec), "scalar")

    def test_reducers(self):
        self.assertEqual(self.scalar("sum"), {"value": 41.0, "unc": 0.0})
        self.assertEqual(self.scalar("last")["value"], 20.5)  # the last match of the last file that has one
        self.assertEqual(self.scalar("max")["value"], 20.5)
        self.assertEqual(self.scalar("count")["value"], 3.0)
        mean = self.scalar("mean")
        self.assertAlmostEqual(mean["value"], 41.0 / 3)
        self.assertAlmostEqual(mean["unc"], float(np.std([12.5, 8.0, 20.5], ddof=1) / math.sqrt(3)))
        allv = self.read("regex", {"source": "logs/*.log", "pattern": self.PATTERN, "reduce": "all"}, "sample")
        self.assertEqual(allv["values"], [12.5, 8.0, 20.5])  # files in sorted order, matches in order

    def test_count_needs_no_value_group_and_counts_every_match(self):
        self.assertEqual(self.scalar("count", pattern=r"^run \d+")["value"], 4.0)
        self.assertEqual(self.scalar("count", pattern=r"nothing here")["value"], 0.0)

    def test_a_single_file_and_a_pattern_over_lines(self):
        out = self.read("regex", {"source": "logs/a.log", "pattern": r"ndf = (?P<value>\d+)$", "reduce": "sum"}, "scalar")
        self.assertEqual(out["value"], 20.0)  # MULTILINE: $ is the end of each line

    def test_nothing_matching_is_an_error_naming_the_files(self):
        with self.assertRaisesRegex(ReaderError, "the pattern matches nothing in 2 files \\(logs/a.log, logs/b.log\\)"):
            self.scalar("sum", pattern=r"zzz(?P<value>\d+)")
        with self.assertRaisesRegex(ReaderError, "no file matches 'nothing/\\*.log' under the project"):
            self.scalar("sum", source="nothing/*.log")

    def test_a_capture_that_is_not_a_number_is_an_error(self):
        with self.assertRaisesRegex(ReaderError, "logs/b.log: the value group captured 'bad', which is not a number"):
            self.scalar("sum", pattern=r"chi2 = (?P<value>\S+)")
        with self.assertRaisesRegex(ReaderError, "captured 'nan', which is not finite"):
            self.put("logs/c.log", "chi2 = nan\n")
            self.scalar("sum", pattern=r"chi2 = (?P<value>[a-z0-9.]+)", source="logs/c.log")

    def test_validation(self):
        for spec, form, needle in (({"source": "x", "pattern": "(?P<value>\\d)"}, "scalar", "needs \\['reduce'\\]"),
                                   ({"source": "x", "pattern": "(?P<value>\\d)", "reduce": "median"}, "scalar", "reduce is one of"),
                                   ({"source": "x", "pattern": "(\\d)", "reduce": "sum"}, "scalar", "named group \\(\\?P<value>"),
                                   ({"source": "x", "pattern": "(?P<value>\\d", "reduce": "sum"}, "scalar", "not a valid regular expression"),
                                   ({"source": "x", "pattern": 3, "reduce": "sum"}, "scalar", "a string"),
                                   ({"source": "x", "pattern": "(?P<value>\\d)", "reduce": "all"}, "scalar", "gives a sample"),
                                   ({"source": "x", "pattern": "(?P<value>\\d)", "reduce": "sum"}, "sample", "gives a scalar"),
                                   ({"source": "x", "pattern": "(?P<value>\\d)", "reduce": "sum", "max_bytes": 0}, "scalar", "positive integer")):
            with self.assertRaisesRegex(SpecError, needle, msg=str(spec)):
                self.read("regex", spec, form)
        from vizkit.registry import get_extractor, get_form

        get_extractor("regex").validate({"source": "x", "pattern": "\\d", "reduce": "count"}, get_form("scalar"))  # count needs no value group

    def test_the_default_limit_is_fifty_megabytes(self):
        self.assertEqual(logs.MAX_BYTES, 50 * 1024 * 1024)

    def test_a_long_file_is_cut_at_a_line_end_and_the_reader_says_so(self):
        big = "".join(f"chi2 = {i}\n" for i in range(1, 400))
        self.put("big/x.log", big)
        ctx = __import__("readers_common").make_ctx(self.root)
        ctx.tracker.begin("p")
        from readers_common import read

        out = read("regex", {"source": "big/x.log", "pattern": self.PATTERN, "reduce": "count", "max_bytes": 100}, "scalar", self.root, ctx=ctx)
        n = int(out["value"])
        self.assertTrue(0 < n < 399)
        self.assertEqual(ctx.notes["p"], ["big/x.log is longer than 100 bytes: only its first part was read"])
        # the cut falls at the end of a line, so no match is split in two
        text = big.encode()[:100].rsplit(b"\n", 1)[0] + b"\n"
        self.assertEqual(n, text.decode().count("chi2"))
        # without the limit: all of it, and no note
        ctx2 = __import__("readers_common").make_ctx(self.root)
        ctx2.tracker.begin("p")
        self.assertEqual(read("regex", {"source": "big/x.log", "pattern": self.PATTERN, "reduce": "count"}, "scalar", self.root, ctx=ctx2)["value"], 399.0)
        self.assertEqual(ctx2.notes, {})

    def test_the_truncation_note_reaches_the_scorecard_detail(self):
        self.put("big/x.log", "".join(f"chi2 = {i}\n" for i in range(1, 400)))
        watch = ("- id: n\n  name: matches\n  form: scalar\n  how: {reader: regex, source: big/x.log, pattern: 'chi2 = (?P<value>[0-9.]+)', reduce: count, max_bytes: 100}\n"
                 "  expectation: {kind: watch}\n")
        (self.root / "viz" / "watch.yaml").write_text(watch, encoding="utf-8")
        write_file(self.root / "cfg" / "c.yaml", "c: 1\n")
        project, products, w = load_all(self.root)
        iterations.open_iteration(project, "h", iid="it1", watch=w, config_files=["cfg/c.yaml"])
        res = build.run_build(project, products, w)
        entry = res.snapshot["parameters"]["n"]
        self.assertEqual(entry["verdict"], "watch")
        self.assertIn("reader: big/x.log is longer than 100 bytes: only its first part was read", entry["detail"])

    def test_the_glob_is_guarded_against_a_forbidden_tree(self):
        from vizkit import io
        from vizkit.errors import VizError

        forbidden = self.tmp / "forbidden"
        forbidden.mkdir()
        io.EXTRA_FORBIDDEN_ROOTS.append(str(forbidden))
        self.addCleanup(io.EXTRA_FORBIDDEN_ROOTS.clear)
        with self.assertRaises(VizError):
            self.read("regex", {"source": str(forbidden) + "/*.log", "pattern": self.PATTERN, "reduce": "sum"}, "scalar")


if __name__ == "__main__":
    unittest.main()
