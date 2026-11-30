"""Step 2-5: the HEPData readers, round-tripped through independent writers (json, csv) and checked on a real published table."""

import csv
import io as _io
import json
import math
import shutil
import unittest

import numpy as np

from readers_common import FIXTURES, HEPDATA_CSV, HEPDATA_JSON, ReaderCase
from vizkit.errors import ReaderError, SpecError
from vizkit.readers import hepdata

ERR = {"use": ["stat", "sys"], "combine": "quad"}


def hepdata_table(rows, headers=("X", "Y"), qualifiers=None):
    """A HEPData table as the json module writes it: rows are (low, high, [(y, [errors])...]) or (None, None, x, ...)."""
    values = []
    for row in rows:
        low, high, ys = row[:3]
        x = {"low": str(low), "high": str(high), "value": str((low + high) / 2)} if low is not None else {"value": str(row[3])}
        values.append({"x": [x], "y": [{"value": str(v), "errors": errs, "group": g} for g, (v, errs) in enumerate(ys)] if False else
                       [{"value": str(v), "errors": errs, "group": 0 if len(ys) == 1 else j} for j, (v, errs) in enumerate(ys)]})
    return {"name": "Table 1", "headers": [{"colspan": 1, "name": headers[0]}] + [{"colspan": 1, "name": h} for h in headers[1:]],
            "qualifiers": qualifiers or {}, "values": values, "x_count": 1}


def sym(label, v):
    return {"label": label, "symerror": str(v)}


def asym(label, plus, minus):
    return {"label": label, "asymerror": {"plus": str(plus), "minus": str(minus)}}


class HepdataJsonTests(ReaderCase):
    def table(self, **kw):
        rows = [(0.5, 1.5, [(10.0, [sym("stat", 0.3), asym("sys", 0.4, -0.2)])]), (1.5, 2.5, [(8.0, [sym("stat", 0.2), asym("sys", 0.1, -0.5)])]),
                (2.5, 3.5, [(6.0, [sym("stat", 0.1), asym("sys", 0.2, -0.2)])])]
        self.put("t.json", json.dumps(hepdata_table(rows, **kw)))

    def read_t(self, **spec):
        return self.read("hepdata_json", dict({"source": "t.json", "errors": ERR}, **spec), "curve")

    def test_round_trip_bins_values_and_asymmetric_errors_in_quadrature(self):
        self.table()
        out = self.read_t()
        self.assertEqual(out["x_lo"], [0.5, 1.5, 2.5])
        self.assertEqual(out["x_hi"], [1.5, 2.5, 3.5])
        self.assertEqual(out["value"], [10.0, 8.0, 6.0])
        hi = [math.hypot(0.3, 0.4), math.hypot(0.2, 0.1), math.hypot(0.1, 0.2)]
        lo = [math.hypot(0.3, 0.2), math.hypot(0.2, 0.5), math.hypot(0.1, 0.2)]
        np.testing.assert_allclose(out["unc_hi"], hi, rtol=1e-12)
        np.testing.assert_allclose(out["unc_lo"], lo, rtol=1e-12)
        np.testing.assert_allclose(out["unc"], [(h + l) / 2 for h, l in zip(hi, lo)], rtol=1e-12)  # (plus + |minus|) / 2

    def test_only_the_named_sources_are_combined(self):
        self.table()
        stat = self.read_t(errors={"use": ["stat"]})
        self.assertEqual(stat["unc"], [0.3, 0.2, 0.1])
        self.assertNotIn("unc_lo", stat)  # symmetric: nothing to keep for drawing
        sys_only = self.read_t(errors={"use": ["sys"], "combine": "quad"})
        self.assertEqual(sys_only["unc_hi"], [0.4, 0.1, 0.2])
        self.assertEqual(sys_only["unc_lo"], [0.2, 0.5, 0.2])
        self.assertEqual(sys_only["unc"], [0.30000000000000004, 0.3, 0.2])

    def test_a_percentage_is_a_fraction_of_y(self):
        rows = [(0.0, 1.0, [(200.0, [{"label": "sys", "symerror": "5%"}])])]
        self.put("t.json", json.dumps(hepdata_table(rows)))
        self.assertEqual(self.read_t(errors={"use": ["sys"]})["unc"], [10.0])

    def test_points_have_x_and_not_bins(self):
        rows = [(None, None, [(1.0, [sym("stat", 0.1)])], 5.0), (None, None, [(2.0, [sym("stat", 0.1)])], 6.0)]
        self.put("t.json", json.dumps(hepdata_table(rows)))
        out = self.read_t(errors={"use": ["stat"]})
        self.assertEqual((out["x"], out["value"]), ([5.0, 6.0], [1.0, 2.0]))
        self.assertNotIn("x_lo", out)

    def test_bins_and_points_mixed_is_an_error(self):
        doc = hepdata_table([(0.0, 1.0, [(1.0, [sym("stat", 0.1)])]), (None, None, [(2.0, [sym("stat", 0.1)])], 5.0)])
        self.put("t.json", json.dumps(doc))
        with self.assertRaisesRegex(ReaderError, "point 1.*mix bins"):
            self.read_t(errors={"use": ["stat"]})

    def columns_table(self):
        rows = [(0.0, 1.0, [(1.0, [sym("stat", 0.1)]), (10.0, [sym("stat", 1.0)])]), (1.0, 2.0, [(2.0, [sym("stat", 0.2)]), (20.0, [sym("stat", 2.0)])])]
        q = {"SQRT(S)": [{"group": 0, "type": "SQRT(S)", "value": "5 TEV"}, {"group": 1, "type": "SQRT(S)", "value": "13 TEV"}]}
        self.put("t.json", json.dumps(hepdata_table(rows, headers=("X", "A", "B"), qualifiers=q)))

    def test_a_column_is_chosen_by_header_by_index_or_by_qualifier(self):
        self.columns_table()
        e = {"use": ["stat"]}
        self.assertEqual(self.read_t(errors=e, y_header="A")["value"], [1.0, 2.0])
        self.assertEqual(self.read_t(errors=e, y_header="B")["value"], [10.0, 20.0])
        self.assertEqual(self.read_t(errors=e, y_index=1)["value"], [10.0, 20.0])
        self.assertEqual(self.read_t(errors=e, qualifiers={"SQRT(S)": "13 TEV"})["value"], [10.0, 20.0])
        self.assertEqual(self.read_t(errors=e, qualifiers={"SQRT(S)": "5 TEV"}, y_header="A")["value"], [1.0, 2.0])  # they must agree
        with self.assertRaisesRegex(ReaderError, "leaves 2 dependent variables.*index 0: 'A'.*index 1: 'B'"):
            self.read_t(errors=e)  # a choice is needed when the table has two
        with self.assertRaisesRegex(ReaderError, "no dependent variable matches.*index 0: 'A' \\(group 0\\)"):
            self.read_t(errors=e, y_header="A", qualifiers={"SQRT(S)": "13 TEV"})
        with self.assertRaisesRegex(ReaderError, "no dependent variable matches"):
            self.read_t(errors=e, y_index=5)

    def test_an_error_label_that_is_not_in_the_table_is_named(self):
        self.table()
        with self.assertRaisesRegex(ReaderError, r"no error source labelled \['lumi'\].*labels in the table: \['stat', 'sys'\]"):
            self.read_t(errors={"use": ["stat", "lumi"]})

    def test_a_value_that_is_not_a_number_names_its_place(self):
        doc = hepdata_table([(0.0, 1.0, [(1.0, [sym("stat", 0.1)])])])
        doc["values"][0]["y"][0]["value"] = "n/a"
        self.put("t.json", json.dumps(doc))
        with self.assertRaisesRegex(ReaderError, "t.json: point 0 y.value: 'n/a' is not a number"):
            self.read_t(errors={"use": ["stat"]})

    def test_not_a_hepdata_table_and_unsupported_tables(self):
        self.put("t.json", json.dumps({"hello": 1}))
        with self.assertRaisesRegex(ReaderError, "not a HEPData table"):
            self.read_t()
        doc = hepdata_table([(0.0, 1.0, [(1.0, [sym("stat", 0.1)])])])
        doc["x_count"] = 2
        self.put("t.json", json.dumps(doc))
        with self.assertRaisesRegex(ReaderError, "2 independent variables"):
            self.read_t(errors={"use": ["stat"]})
        doc["x_count"], doc["values"] = 1, []
        self.put("t.json", json.dumps(doc))
        with self.assertRaisesRegex(ReaderError, "no values"):
            self.read_t(errors={"use": ["stat"]})

    def test_validation_of_the_spec(self):
        for spec, needle in (({"source": "t.json"}, "needs \\['errors'\\]"),
                             ({"source": "t.json", "errors": {"use": ["stat"], "combine": "lin"}}, "must be quad"),
                             ({"source": "t.json", "errors": {"use": []}}, "non-empty list"),
                             ({"source": "t.json", "errors": {"use": ["stat"], "x": 1}}, "unknown field"),
                             ({"source": "t.json", "errors": ["stat"]}, "errors is"),
                             ({"source": "t.json", "errors": ERR, "y_index": -1}, "non-negative"),
                             ({"source": "t.json", "errors": ERR, "y_header": 3}, "name of a dependent variable"),
                             ({"source": "t.json", "errors": ERR, "qualifiers": ["a"]}, "mapping"),
                             ({"source": "t.json", "errors": ERR, "surprise": 1}, "unknown field")):
            with self.assertRaisesRegex(SpecError, needle, msg=str(spec)):
                self.read("hepdata_json", spec, "curve")
        with self.assertRaisesRegex(SpecError, "gives curve"):
            self.read("hepdata_json", {"source": "t.json", "errors": ERR}, "vector")


class AsymmetricParsingTests(unittest.TestCase):
    def test_a_dict_of_numeric_strings_is_parsed(self):
        self.assertEqual(hepdata.parse_asymmetric("{'minus': '-0.0014', 'plus': '0.0013'}", "x"), (0.0013, 0.0014))
        self.assertEqual(hepdata.parse_asymmetric('{"plus": "1e3", "minus": "-2"}', "x"), (1000.0, 2.0))
        self.assertEqual(hepdata.parse_asymmetric("{'plus': 1.5, 'minus': -0.5}", "x"), (1.5, 0.5))
        self.assertEqual(hepdata.parse_asymmetric("{'plus': '0.25'}", "x"), (0.25, 0.0))

    def test_anything_else_is_refused_before_it_is_evaluated(self):
        for hostile in ("__import__('os').system('true')", "{'plus': __import__('os')}", "{'plus': '1'} ; import os", "{'plus': '1' * 10**9}",
                        "{**{}}", "{'other': '1'}", "{'plus': 'abc'}", "[1, 2]", "{'plus': '1', 'minus': '2', 'extra': '3'}", "{'plus': (1, 2)}",
                        "{'plus': '1'", "", "{}"):
            with self.assertRaises(ReaderError, msg=hostile):
                hepdata.parse_asymmetric(hostile, "x")

    def test_combine(self):
        self.assertEqual(hepdata.combine([(3.0, 4.0)]), (3.5, 4.0, 3.0, True))
        unc, lo, hi, asym_ = hepdata.combine([(3.0, 3.0), (4.0, 4.0)])
        self.assertEqual((unc, lo, hi, asym_), (5.0, 5.0, 5.0, False))
        self.assertEqual(hepdata.combine([]), (0.0, 0.0, 0.0, False))


class HepdataCsvTests(ReaderCase):
    def write_csv(self, rows, header=("x_low", "x_high", "x_mid", "series", "y", "err_stat", "err_sys"), comments=True):
        buf = _io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        if comments:
            w.writerow(["# table:", "Table 1", "| x:", "N"])
            w.writerow(["# doi:", "10.1/x", "| location:", "Fig 2"])
        w.writerow(header)
        w.writerows(rows)
        self.put("t.csv", buf.getvalue())

    def read_t(self, **spec):
        return self.read("hepdata_csv", dict({"source": "t.csv", "errors": ERR}, **spec), "curve")

    def test_round_trip(self):
        self.write_csv([(0.5, 1.5, 1.0, "A", 10.0, 0.3, "{'minus': '-0.2', 'plus': '0.4'}"), (1.5, 2.5, 2.0, "A", 8.0, 0.2, "{'minus': '-0.5', 'plus': '0.1'}"),
                        (0.5, 1.5, 1.0, "B", 99.0, 1.0, "")], )
        out = self.read_t(series="A")
        self.assertEqual((out["x_lo"], out["x_hi"], out["value"]), ([0.5, 1.5], [1.5, 2.5], [10.0, 8.0]))
        np.testing.assert_allclose(out["unc_hi"], [math.hypot(0.3, 0.4), math.hypot(0.2, 0.1)], rtol=1e-12)
        np.testing.assert_allclose(out["unc_lo"], [math.hypot(0.3, 0.2), math.hypot(0.2, 0.5)], rtol=1e-12)
        b = self.read_t(series="B")
        self.assertEqual((b["value"], b["unc"]), ([99.0], [1.0]))  # a blank error cell is zero

    def test_the_series_must_be_named_when_there_are_several(self):
        self.write_csv([(0, 1, 0.5, "A", 1.0, 0.1, "0"), (0, 1, 0.5, "B", 2.0, 0.1, "0")])
        with self.assertRaisesRegex(ReaderError, "2 series \\('A', 'B'\\); name one"):
            self.read_t()
        with self.assertRaisesRegex(ReaderError, "no rows with series 'C'.*'A', 'B'"):
            self.read_t(series="C")
        self.write_csv([(0, 1, 0.5, "A", 1.0, 0.1, "0")])
        self.assertEqual(self.read_t()["value"], [1.0])  # a single series needs no name

    def test_points_from_x_mid(self):
        self.write_csv([("", "", 5.0, "A", 1.0, 0.1, "0"), ("", "", 6.0, "A", 2.0, 0.1, "0")])
        out = self.read_t(series="A")
        self.assertEqual((out["x"], out["value"]), ([5.0, 6.0], [1.0, 2.0]))

    def test_errors_in_the_cells(self):
        self.write_csv([(0, 1, 0.5, "A", 100.0, "5%", "0")])
        self.assertEqual(self.read_t()["unc"], [5.0])
        self.write_csv([(0, 1, 0.5, "A", 1.0, "abc", "0")])
        with self.assertRaisesRegex(ReaderError, "data row 1 err_stat: 'abc' is not a number"):
            self.read_t()
        self.write_csv([(0, 1, 0.5, "A", 1.0, "{'plus': __import__('os')}", "0")])
        with self.assertRaisesRegex(ReaderError, "neither a number nor a dict of numeric strings"):
            self.read_t()

    def test_missing_columns_are_named(self):
        self.write_csv([(0, 1, 0.5, "A", 1.0, 0.1, "0")])
        with self.assertRaisesRegex(ReaderError, r"no column \['err_lumi'\] \(error columns in the file: err_stat, err_sys\)"):
            self.read_t(errors={"use": ["stat", "lumi"]})
        self.write_csv([(0, 1, 0.5, "A", 1.0, 0.1, "0")], header=("x_low", "x_high", "x_mid", "series", "z", "err_stat", "err_sys"))
        with self.assertRaisesRegex(ReaderError, "no column 'y'"):
            self.read_t()
        self.write_csv([(0, 1, 0.5, "A", 1.0, 0.1, "0")], header=("lo", "hi", "mid", "series", "y", "err_stat", "err_sys"))
        with self.assertRaisesRegex(ReaderError, "needs x_low and x_high"):
            self.read_t()

    def test_validation(self):
        with self.assertRaisesRegex(SpecError, "needs \\['errors'\\]"):
            self.read("hepdata_csv", {"source": "t.csv"}, "curve")
        with self.assertRaisesRegex(SpecError, "series is the exact string"):
            self.read("hepdata_csv", {"source": "t.csv", "errors": ERR, "series": 3}, "curve")


class RealTableTests(ReaderCase):
    """The two public HEPData files of a published table (copied into tests/fixtures; also read in place when VIZ_TEST_HEPDATA_JSON and VIZ_TEST_HEPDATA_CSV name them)."""

    def both(self, json_path, csv_path):
        a = self.read("hepdata_json", {"source": str(json_path), "errors": ERR}, "curve")
        b = self.read("hepdata_csv", {"source": str(csv_path), "series": "Table 1", "errors": ERR}, "curve")
        return a, b

    def test_the_two_readers_give_the_same_curve_on_the_fixtures(self):
        a, b = self.both(FIXTURES / "169575_1935596_Table_1.json", FIXTURES / "1935596_Table_1.csv")
        self.assertEqual(a, b)  # x, y, unc, unc_lo, unc_hi: identical
        self.assertEqual(len(a["value"]), 82)
        self.assertEqual((a["x_lo"][0], a["x_hi"][0], a["x_lo"][-1], a["x_hi"][-1]), (0.5, 1.5, 150.5, 200.5))
        self.assertEqual((a["value"][0], a["value"][-1]), (0.04654, 1.275e-05))
        # the first bin by hand: stat 1.179e-05, sys -0.001375 / +0.001308
        self.assertAlmostEqual(a["unc_hi"][0], math.hypot(1.179e-05, 0.001308), places=15)
        self.assertAlmostEqual(a["unc_lo"][0], math.hypot(1.179e-05, 0.001375), places=15)
        self.assertAlmostEqual(a["unc"][0], (math.hypot(1.179e-05, 0.001308) + math.hypot(1.179e-05, 0.001375)) / 2, places=15)
        self.assertTrue(all(h >= 0 and l >= 0 for h, l in zip(a["unc_hi"], a["unc_lo"])))

    def test_the_table_has_one_dependent_variable_so_no_selection_is_needed(self):
        d = json.loads((FIXTURES / "169575_1935596_Table_1.json").read_text(encoding="utf-8"))
        self.assertEqual((len(d["headers"]), d["x_count"]), (2, 1))
        out = self.read("hepdata_json", {"source": str(FIXTURES / "169575_1935596_Table_1.json"), "errors": {"use": ["stat"]}, "y_index": 0}, "curve")
        self.assertEqual(len(out["value"]), 82)
        out = self.read("hepdata_json", {"source": str(FIXTURES / "169575_1935596_Table_1.json"), "errors": ERR, "y_header": "(1/NEV)*DNEV/DN(P=3)"}, "curve")
        self.assertEqual(len(out["value"]), 82)
        out = self.read("hepdata_json", {"source": str(FIXTURES / "169575_1935596_Table_1.json"), "errors": ERR,
                                         "qualifiers": {"SQRT(S)": "9620 GEV", "PT(P=3)": "> 500 MEV"}}, "curve")
        self.assertEqual(len(out["value"]), 82)
        with self.assertRaisesRegex(ReaderError, "no dependent variable matches"):
            self.read("hepdata_json", {"source": str(FIXTURES / "169575_1935596_Table_1.json"), "errors": ERR, "qualifiers": {"SQRT(S)": "13000 GEV"}}, "curve")

    @unittest.skipUnless(HEPDATA_JSON is not None and HEPDATA_CSV is not None and HEPDATA_JSON.is_file() and HEPDATA_CSV.is_file(),
                         "VIZ_TEST_HEPDATA_JSON and VIZ_TEST_HEPDATA_CSV are not set to the two files")
    def test_smoke_the_files_in_place_are_the_same_as_the_fixtures(self):
        a, b = self.both(HEPDATA_JSON, HEPDATA_CSV)
        self.assertEqual(a, b)
        fa, _ = self.both(FIXTURES / "169575_1935596_Table_1.json", FIXTURES / "1935596_Table_1.csv")
        self.assertEqual(a, fa)
        # read-only: the originals are untouched by reading them (their content is the fixtures')
        self.assertEqual(HEPDATA_JSON.read_bytes(), (FIXTURES / "169575_1935596_Table_1.json").read_bytes())
        self.assertEqual(HEPDATA_CSV.read_bytes(), (FIXTURES / "1935596_Table_1.csv").read_bytes())

    def test_through_the_build_as_a_parameter_with_a_reference_expectation(self):
        # the table read as data and as its own reference: a curve parameter whose distance is exactly zero
        from common import load_all, make_project
        from vizkit import build, iterations

        src = "tests/fixtures/hepdata/169575_1935596_Table_1.json"
        shutil.copy(FIXTURES / "169575_1935596_Table_1.json", self.root / "t.json")
        watch = ("- id: dndn\n  name: dN/dn\n  form: curve\n  how: {reader: hepdata_json, source: t.json, errors: {use: [stat, sys], combine: quad}}\n"
                 "  expectation: {kind: reference, ref: {reader: hepdata_json, source: t.json, errors: {use: [stat, sys], combine: quad}}, tolerance: {nsigma: 3}, source: test, set_on: '2026-11-10'}\n"
                 "  significance: {nsigma: 3}\n")
        (self.root / "viz" / "watch.yaml").write_text(watch, encoding="utf-8")
        project, products, w = load_all(self.root)
        (self.root / "cfg").mkdir()
        (self.root / "cfg" / "c.yaml").write_text("c: 1\n", encoding="utf-8")
        iterations.open_iteration(project, "h", iid="it1", watch=w, config_files=["cfg/c.yaml"])
        res = build.run_build(project, products, w)
        entry = res.snapshot["parameters"]["dndn"]
        self.assertEqual((entry["verdict"], entry["reason"], entry["d"]), ("as_expected", "within_first", 0.0))
        self.assertIn("unc_lo", entry["value"])  # the asymmetric uncertainties are stored with the value


if __name__ == "__main__":
    unittest.main()
