import json
import unittest

import numpy as np

from common import TempCase, make_project, write_file

from vizkit import io
from vizkit.errors import ExprError, FormError, ReaderError, SpecError, VizError
from vizkit.expr import Namespace
from vizkit.products import ProductSet, load_products
from vizkit.project import Project
from vizkit.readers import ReadCtx

PRODUCTS = """
- {id: raw, stage: acquisition, role: input, path: raw.csv, format: csv}
- {id: cutflow, stage: selection, role: product, path: cutflow.json, format: json}
"""

SCALARS = {
    "calib": {"value": 0.9, "unc": 0.05},
    "series": [{"v": 1.5}, {"v": 2.5}],
    "fit": {"params": [1.0, 2.0, 3.0], "errors": [0.1, 0.2, 0.3], "cov": [[1.0, 0.5, 0.0], [0.5, 1.0, 0.0], [0.0, 0.0, 1.0]],
            "corr": [[1.0, 0.5], [0.5, 1.0]], "corr_unc": [[0.0, 0.02], [0.02, 0.0]]},
    "label": "text",
}

SPECTRUM = "x_lo,x_hi,y,unc,x\n0,1,10,1,0.5\n1,2,12,1.1,1.5\n# comment\n2,3,9,0.9,2.5\n"


def npz_bytes(**arrays):
    import io as _io

    buf = _io.BytesIO()
    np.savez(buf, **arrays)
    return buf.getvalue()


class ReaderCase(TempCase):
    def setUp(self):
        super().setUp()
        self.root = make_project(
            self.tmp,
            products=PRODUCTS,
            files={
                "work/scalars.json": json.dumps(SCALARS),
                "work/spectrum.csv": SPECTRUM,
                "work/arrays.npz": npz_bytes(vec=np.array([1.0, 2.0, 3.0]), err=np.array([0.1, 0.2, 0.3]), mat=np.eye(2), sample=np.arange(5.0)),
                "work/raw.csv": "run,event,pt\n1,1,1.5\n1,2,2.5\n",
                "work/cutflow.json": '{"events": 1200, "n": {"deep": [7, 8, 9]}}',
                "refs/ref.json": '{"value": 0.8}',
            },
            project_yaml="products_root: work\n",
        )
        self.project = Project(self.root).load()
        self.ps = ProductSet(load_products(self.project), self.project.products_root())

    def ctx(self, V=None, U=None):
        P = Namespace("P", {pid: self.ps.view(pid) for pid in self.ps.by_id})
        return ReadCtx(self.project, self.ps, P, Namespace("V", V or {}), Namespace("U", U or {}))

    def read(self, form_name, how, ctx=None):
        form = self.project.form(form_name)
        info = self.project.extractor(how["reader"])
        if info.validate is not None:
            info.validate(how, form)
        return form.normalize(info.func(how, form, ctx or self.ctx()))

    def bad_spec(self, form_name, how):
        info = self.project.extractor(how["reader"])
        with self.assertRaises(SpecError, msg=repr(how)):
            info.validate(how, self.project.form(form_name))


class JsonReaderTests(ReaderCase):
    def test_scalar_with_value_and_unc_key_paths(self):
        v = self.read("scalar", {"reader": "json", "source": "scalars.json", "value": "calib.value", "unc": "calib.unc"})
        self.assertEqual(v, {"value": 0.9, "unc": 0.05})

    def test_scalar_with_a_numeric_or_missing_unc(self):
        self.assertEqual(self.read("scalar", {"reader": "json", "source": "scalars.json", "value": "calib.value", "unc": 0.2})["unc"], 0.2)
        self.assertEqual(self.read("scalar", {"reader": "json", "source": "scalars.json", "value": "calib.value"})["unc"], 0.0)

    def test_list_indices_in_key_paths(self):
        v = self.read("scalar", {"reader": "json", "source": "scalars.json", "value": "series.1.v"})
        self.assertEqual(v["value"], 2.5)

    def test_vector_with_unc_and_cov(self):
        v = self.read("vector", {"reader": "json", "source": "scalars.json", "value": "fit.params", "unc": "fit.errors", "cov": "fit.cov"})
        self.assertEqual(v["value"], [1.0, 2.0, 3.0])
        self.assertEqual(v["unc"], [0.1, 0.2, 0.3])
        self.assertEqual(v["cov"][0][1], 0.5)
        v = self.read("vector", {"reader": "json", "source": "scalars.json", "value": "fit.params", "unc": 0.25})
        self.assertEqual(v["unc"], [0.25, 0.25, 0.25])
        self.assertIsNone(self.read("vector", {"reader": "json", "source": "scalars.json", "value": "fit.params"})["unc"])

    def test_matrix(self):
        v = self.read("matrix", {"reader": "json", "source": "scalars.json", "value": "fit.corr", "unc": "fit.corr_unc"})
        self.assertEqual(v["value"], [[1.0, 0.5], [0.5, 1.0]])
        self.assertEqual(v["unc"][0][1], 0.02)
        v = self.read("matrix", {"reader": "json", "source": "scalars.json", "value": "fit.corr", "unc": 0.01})
        self.assertEqual(v["unc"], [[0.01, 0.01], [0.01, 0.01]])

    def test_errors_say_what_is_wrong(self):
        with self.assertRaisesRegex(ReaderError, "key path 'calib.missing': there is no key 'missing' \\(keys: value, unc\\)"):
            self.read("scalar", {"reader": "json", "source": "scalars.json", "value": "calib.missing"})
        with self.assertRaisesRegex(ReaderError, "not an index into a list of 2"):
            self.read("scalar", {"reader": "json", "source": "scalars.json", "value": "series.5.v"})
        with self.assertRaisesRegex(ReaderError, "cannot go into a str"):
            self.read("scalar", {"reader": "json", "source": "scalars.json", "value": "label.x"})
        with self.assertRaisesRegex(ReaderError, "no such file"):
            self.read("scalar", {"reader": "json", "source": "nothing.json", "value": "a"})
        with self.assertRaises(FormError):
            self.read("scalar", {"reader": "json", "source": "scalars.json", "value": "label"})  # a string is not a number
        write_file(self.root / "work" / "broken.json", "{oops")
        with self.assertRaisesRegex(ReaderError, "not valid JSON"):
            self.read("scalar", {"reader": "json", "source": "broken.json", "value": "a"})

    def test_base_project_reads_next_to_the_viz_folder(self):
        v = self.read("scalar", {"reader": "json", "source": "refs/ref.json", "value": "value", "base": "project"})
        self.assertEqual(v["value"], 0.8)
        with self.assertRaisesRegex(ReaderError, "no such file"):
            self.read("scalar", {"reader": "json", "source": "refs/ref.json", "value": "value"})  # default base: products root

    def test_validation(self):
        self.bad_spec("scalar", {"reader": "json", "value": "a"})  # no source
        self.bad_spec("scalar", {"reader": "json", "source": "s.json"})  # no value
        self.bad_spec("scalar", {"reader": "json", "source": "s.json", "value": "a", "colour": 1})
        self.bad_spec("curve", {"reader": "json", "source": "s.json", "value": "a"})
        self.bad_spec("scalar", {"reader": "json", "source": "s.json", "value": "a", "cov": "c"})
        self.bad_spec("scalar", {"reader": "json", "source": "s.json", "value": "a", "unc": [1]})
        self.bad_spec("scalar", {"reader": "json", "source": "s.json", "value": "a", "base": "elsewhere"})
        self.bad_spec("scalar", {"reader": "json", "source": 3, "value": "a"})


class CsvReaderTests(ReaderCase):
    def test_curve_with_bin_edges_and_unc_column(self):
        v = self.read("curve", {"reader": "csv", "source": "spectrum.csv", "x_lo": "x_lo", "x_hi": "x_hi", "y": "y", "unc": "unc"})
        self.assertEqual(v["x_lo"], [0.0, 1.0, 2.0])
        self.assertEqual(v["x_hi"], [1.0, 2.0, 3.0])
        self.assertEqual(v["value"], [10.0, 12.0, 9.0])
        self.assertEqual(v["unc"], [1.0, 1.1, 0.9])

    def test_curve_with_points_and_numeric_unc(self):
        v = self.read("curve", {"reader": "csv", "source": "spectrum.csv", "x": "x", "y": "y", "unc": 0.5})
        self.assertEqual(v["x"], [0.5, 1.5, 2.5])
        self.assertEqual(v["unc"], [0.5, 0.5, 0.5])
        self.assertIsNone(self.read("curve", {"reader": "csv", "source": "spectrum.csv", "x": "x", "y": "y"})["unc"])

    def test_vector_and_sample(self):
        v = self.read("vector", {"reader": "csv", "source": "spectrum.csv", "column": "y", "unc": "unc"})
        self.assertEqual(v["value"], [10.0, 12.0, 9.0])
        s = self.read("sample", {"reader": "csv", "source": "spectrum.csv", "column": "y"})
        np.testing.assert_array_equal(s["values"], [10.0, 12.0, 9.0])

    def test_errors(self):
        with self.assertRaisesRegex(ReaderError, "no column 'z' \\(columns: x_lo, x_hi, y, unc, x\\)"):
            self.read("vector", {"reader": "csv", "source": "spectrum.csv", "column": "z"})
        write_file(self.root / "work" / "bad.csv", "a\n1\nx\n")
        with self.assertRaisesRegex(ReaderError, "column 'a', data row 2: not a number: 'x'"):
            self.read("vector", {"reader": "csv", "source": "bad.csv", "column": "a"})
        with self.assertRaisesRegex(ReaderError, "no such file"):
            self.read("vector", {"reader": "csv", "source": "nope.csv", "column": "a"})

    def test_validation(self):
        self.bad_spec("curve", {"reader": "csv", "source": "s.csv", "y": "y"})  # no x
        self.bad_spec("curve", {"reader": "csv", "source": "s.csv", "y": "y", "x_lo": "a"})  # half the edges
        self.bad_spec("curve", {"reader": "csv", "source": "s.csv", "y": "y", "x": "a", "x_lo": "b", "x_hi": "c"})
        self.bad_spec("curve", {"reader": "csv", "source": "s.csv", "x": "a"})  # no y
        self.bad_spec("vector", {"reader": "csv", "source": "s.csv"})  # no column
        self.bad_spec("sample", {"reader": "csv", "source": "s.csv", "column": "a", "unc": "u"})
        self.bad_spec("scalar", {"reader": "csv", "source": "s.csv", "column": "a"})
        self.bad_spec("matrix", {"reader": "csv", "source": "s.csv", "column": "a"})


class NpzReaderTests(ReaderCase):
    def test_vector_matrix_sample(self):
        v = self.read("vector", {"reader": "npz", "source": "arrays.npz", "value": "vec", "unc": "err"})
        self.assertEqual((v["value"], v["unc"]), ([1.0, 2.0, 3.0], [0.1, 0.2, 0.3]))
        v = self.read("vector", {"reader": "npz", "source": "arrays.npz", "value": "vec", "unc": 0.5})
        self.assertEqual(v["unc"], [0.5, 0.5, 0.5])
        m = self.read("matrix", {"reader": "npz", "source": "arrays.npz", "value": "mat"})
        self.assertEqual(m["value"], [[1.0, 0.0], [0.0, 1.0]])
        s = self.read("sample", {"reader": "npz", "source": "arrays.npz", "value": "sample"})
        np.testing.assert_array_equal(s["values"], np.arange(5.0))

    def test_errors_and_validation(self):
        with self.assertRaisesRegex(ReaderError, "no array 'nope' for value \\(arrays: err, mat, sample, vec\\)"):
            self.read("vector", {"reader": "npz", "source": "arrays.npz", "value": "nope"})
        write_file(self.root / "work" / "bad.npz", b"not a zip")
        with self.assertRaisesRegex(ReaderError, "not a valid npz"):
            self.read("vector", {"reader": "npz", "source": "bad.npz", "value": "a"})
        self.bad_spec("sample", {"reader": "npz", "source": "a.npz", "value": "x", "unc": "e"})
        self.bad_spec("scalar", {"reader": "npz", "source": "a.npz", "value": "x"})
        self.bad_spec("vector", {"reader": "npz", "source": "a.npz"})


class ProductReaderTests(ReaderCase):
    def test_properties_and_nested_data(self):
        self.assertEqual(self.read("scalar", {"reader": "product", "product": "raw", "field": "rows"}), {"value": 2.0, "unc": 0.0})
        self.assertEqual(self.read("scalar", {"reader": "product", "product": "cutflow", "field": "data.events"})["value"], 1200.0)
        self.assertEqual(self.read("scalar", {"reader": "product", "product": "cutflow", "field": "data.n.deep.2"})["value"], 9.0)
        self.assertEqual(self.read("scalar", {"reader": "product", "product": "raw", "field": "rows", "unc": 1})["unc"], 1.0)

    def test_errors_and_validation(self):
        with self.assertRaisesRegex(ExprError, "no such entry"):
            self.read("scalar", {"reader": "product", "product": "zzz", "field": "rows"})
        with self.assertRaisesRegex(ReaderError, "no key 'missing'"):
            self.read("scalar", {"reader": "product", "product": "cutflow", "field": "data.missing"})
        with self.assertRaisesRegex(ExprError, "rows and columns are defined for csv"):
            self.read("scalar", {"reader": "product", "product": "cutflow", "field": "rows"})
        self.bad_spec("vector", {"reader": "product", "product": "raw", "field": "rows"})
        self.bad_spec("scalar", {"reader": "product", "product": "raw"})
        self.bad_spec("scalar", {"reader": "product", "product": "raw", "field": "rows", "unc": "x"})


class ExprReaderTests(ReaderCase):
    def test_expression_with_namespaces(self):
        ctx = self.ctx(V={"a": 4.0}, U={"a": 0.5})
        v = self.read("scalar", {"reader": "expr", "expr": "V['a'] * 2 + P['raw']['rows']"}, ctx)
        self.assertEqual(v, {"value": 10.0, "unc": 0.0})
        v = self.read("scalar", {"reader": "expr", "expr": "V['a']", "unc": "U['a'] * 2"}, ctx)
        self.assertEqual(v, {"value": 4.0, "unc": 1.0})

    def test_failures(self):
        ctx = self.ctx(V={"a": 4.0})
        with self.assertRaisesRegex(ExprError, "no such entry"):
            self.read("scalar", {"reader": "expr", "expr": "V['b']"}, ctx)
        with self.assertRaisesRegex(FormError, "negative"):
            self.read("scalar", {"reader": "expr", "expr": "V['a']", "unc": "0 - 1"}, ctx)
        with self.assertRaisesRegex(ExprError, "ZeroDivisionError"):
            self.read("scalar", {"reader": "expr", "expr": "V['a'] / 0"}, ctx)

    def test_validation_rejects_forbidden_expressions_at_load(self):
        for expr in ("__import__('os')", "V.a", "x + 1", "1 +"):
            with self.assertRaises(ExprError, msg=expr):
                self.project.extractor("expr").validate({"reader": "expr", "expr": expr}, self.project.form("scalar"))
        self.bad_spec("vector", {"reader": "expr", "expr": "1"})
        self.bad_spec("scalar", {"reader": "expr"})
        self.bad_spec("scalar", {"reader": "expr", "expr": "1", "unc": 2})


class GuardTests(ReaderCase):
    def test_a_reader_refuses_a_forbidden_path(self):
        forbidden = self.tmp / "forbidden"
        write_file(forbidden / "x.json", '{"a": 1}')
        io.EXTRA_FORBIDDEN_ROOTS.append(str(forbidden))
        self.addCleanup(io.EXTRA_FORBIDDEN_ROOTS.clear)
        with self.assertRaisesRegex(VizError, "refused"):
            self.read("scalar", {"reader": "json", "source": str(forbidden / "x.json"), "value": "a"})


class LocalExtractorTests(TempCase):
    def test_a_project_can_register_its_own_extractor(self):
        root = make_project(
            self.tmp,
            files={"data.txt": "7 8 9\n"},
            local={"mine.py": (
                "from vizkit.registry import register_extractor\n"
                "@register_extractor('first_int')\n"
                "def first_int(spec, form, ctx):\n"
                "    text = ctx.path_for(spec).read_text().split()\n"
                "    return {'value': float(text[0])}\n"
            )},
        )
        project = Project(root).load()
        form = project.form("scalar")
        ps = ProductSet([], root)
        ctx = ReadCtx(project, ps, Namespace("P"), Namespace("V"), Namespace("U"))
        value = form.normalize(project.extractor("first_int").func({"reader": "first_int", "source": "data.txt"}, form, ctx))
        self.assertEqual(value["value"], 7.0)


if __name__ == "__main__":
    unittest.main()
