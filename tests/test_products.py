import unittest
from pathlib import Path

import numpy as np

from common import TempCase, make_project, write_file

from vizkit import io
from vizkit.errors import ExprError, ProductError, ValidationError, VizError
from vizkit.products import PROPERTIES, ProductSet, load_products, parse_csv
from vizkit.project import Project

PRODUCTS = """
- {id: raw, stage: acquisition, role: input, path: raw.csv, format: csv, expected: {exists: true, rows: 3, columns: [run, event, pt]}}
- {id: cutflow, stage: selection, produced_by: "2", role: product, path: cutflow.json, format: json}
- {id: arrays, stage: fit, role: product, path: arrays.npz, format: npz}
- {id: shards, stage: skim, role: product, path: "shards/part-*.csv", format: csv, many: true}
- {id: one_of_many, stage: skim, role: product, path: "shards/part-*.csv", format: csv}
- {id: absent, stage: later, role: product, path: nothing.json, format: json}
- {id: absent_input, stage: acquisition, role: input, path: nothing.csv, format: csv}
"""

RAW = "run,event,pt\n101,1,0.5\n101,2,1.5\n# a comment\n\n102,3,2.5\n"


def fixture(tmp, extra_files=None):
    arrays = io_bytes_npz(a=np.arange(4.0), b=np.eye(2))
    files = {
        "raw.csv": RAW,
        "cutflow.json": '{"events": 1200, "removed": 300, "cuts": {"pt": 120}}',
        "arrays.npz": arrays,
        "shards/part-1.csv": "x,y\n1,2\n3,4\n",
        "shards/part-2.csv": "x,y\n5,6\n",
    }
    files.update(extra_files or {})
    root = make_project(tmp, products=PRODUCTS, files=files)
    project = Project(root)
    return project, ProductSet(load_products(project), root)


def io_bytes_npz(**arrays):
    import io as _io

    buf = _io.BytesIO()
    np.savez(buf, **arrays)
    return buf.getvalue()


class LoadTests(TempCase):
    def test_load(self):
        project, ps = fixture(self.tmp)
        self.assertEqual([p.id for p in ps.products], ["raw", "cutflow", "arrays", "shards", "one_of_many", "absent", "absent_input"])
        raw = ps.get("raw")
        self.assertEqual((raw.role, raw.format, raw.expected), ("input", "csv", {"exists": True, "rows": 3, "columns": ["run", "event", "pt"]}))
        self.assertEqual(ps.get("cutflow").produced_by, "2")
        self.assertTrue(ps.get("shards").many)
        self.assertFalse(ps.get("raw").many)

    def test_a_project_without_a_products_file_has_none(self):
        root = make_project(self.tmp)
        self.assertEqual(load_products(Project(root)), [])

    def test_schema_errors_name_file_item_and_field(self):
        root = make_project(self.tmp, products="- {id: a, stage: s, role: output, path: x}\n")
        with self.assertRaises(ValidationError) as cm:
            load_products(Project(root))
        msg = str(cm.exception)
        self.assertIn("products.yaml", msg)
        self.assertIn("item 'a'", msg)
        self.assertIn("field 'role'", msg)

    def test_duplicate_ids(self):
        root = make_project(self.tmp, products="- {id: a, stage: s, role: input, path: x}\n- {id: a, stage: s, role: input, path: y}\n")
        with self.assertRaisesRegex(ValidationError, "item 'a': field 'id': duplicate"):
            load_products(Project(root))

    def test_parse_csv(self):
        header, rows = parse_csv(RAW, "raw")
        self.assertEqual(header, ["run", "event", "pt"])
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[2], ["102", "3", "2.5"])
        with self.assertRaisesRegex(ProductError, "line 2 has 1 fields"):
            parse_csv("a,b\n1\n", "x")
        with self.assertRaisesRegex(ProductError, "no header"):
            parse_csv("# only a comment\n\n", "x")


class PropertyTests(TempCase):
    def setUp(self):
        super().setUp()
        self.project, self.ps = fixture(self.tmp)

    def test_exists_size_sha256_files(self):
        self.assertTrue(self.ps.prop("raw", "exists"))
        self.assertFalse(self.ps.prop("absent", "exists"))
        self.assertEqual(self.ps.prop("raw", "size"), len(RAW.encode()))
        self.assertEqual(self.ps.prop("raw", "sha256"), io.sha256_bytes(RAW.encode()))
        self.assertEqual(self.ps.prop("raw", "files"), ["raw.csv"])

    def test_rows_and_columns_skip_comments_and_blank_lines(self):
        self.assertEqual(self.ps.prop("raw", "rows"), 3)
        self.assertEqual(self.ps.prop("raw", "columns"), ["run", "event", "pt"])

    def test_json_data_and_npz_keys(self):
        self.assertEqual(self.ps.prop("cutflow", "data")["cuts"]["pt"], 120)
        self.assertEqual(self.ps.prop("arrays", "keys"), ["a", "b"])

    def test_properties_follow_the_format(self):
        with self.assertRaisesRegex(ProductError, "rows and columns are defined for csv"):
            self.ps.prop("cutflow", "rows")
        with self.assertRaisesRegex(ProductError, "data is defined for json"):
            self.ps.prop("raw", "data")
        with self.assertRaisesRegex(ProductError, "keys is defined for npz"):
            self.ps.prop("raw", "keys")
        with self.assertRaisesRegex(ProductError, "no property 'weight'"):
            self.ps.prop("raw", "weight")

    def test_a_missing_product_has_no_properties_except_exists(self):
        for name in ("sha256", "size", "rows", "data", "files"):
            with self.assertRaisesRegex(ProductError, "does not exist"):
                self.ps.prop("absent", name)

    def test_unknown_product(self):
        with self.assertRaisesRegex(ProductError, "no product 'zzz'"):
            self.ps.prop("zzz", "exists")

    def test_invalid_contents(self):
        project, ps = fixture(self.tmp / "bad", {"cutflow.json": "{not json", "arrays.npz": b"not a zip"})
        with self.assertRaisesRegex(ProductError, "not valid JSON"):
            ps.prop("cutflow", "data")
        with self.assertRaisesRegex(ProductError, "not a valid npz"):
            ps.prop("arrays", "keys")

    def test_glob_must_match_one_file_unless_many(self):
        with self.assertRaisesRegex(ProductError, "matches 2 files; set many: true"):
            self.ps.files("one_of_many")
        self.assertEqual([p.name for p in self.ps.files("shards")], ["part-1.csv", "part-2.csv"])
        self.assertEqual(self.ps.prop("shards", "rows"), 3)
        self.assertEqual(self.ps.prop("shards", "columns"), ["x", "y"])
        self.assertEqual(self.ps.prop("shards", "files"), ["shards/part-1.csv", "shards/part-2.csv"])
        sha = self.ps.prop("shards", "sha256")
        self.assertEqual(len(sha), 64)

    def test_many_digest_follows_the_contents_of_every_file(self):
        before = self.ps.prop("shards", "sha256")
        project, ps2 = fixture(self.tmp / "other", {"shards/part-2.csv": "x,y\n5,7\n"})
        self.assertNotEqual(ps2.prop("shards", "sha256"), before)

    def test_a_glob_with_no_match_is_missing_not_an_error(self):
        root = make_project(self.tmp / "g", products="- {id: g, stage: s, role: product, path: 'nope/*.csv', format: csv, many: true}\n")
        ps = ProductSet(load_products(Project(root)), root)
        self.assertFalse(ps.exists("g"))

    def test_a_products_root_with_glob_characters_is_literal(self):
        root = make_project(self.tmp / "we[ir]d", products="- {id: r, stage: s, role: input, path: 'd*.csv', format: csv}\n",
                            files={"d1.csv": "a\n1\n"})
        ps = ProductSet(load_products(Project(root)), root)
        self.assertTrue(ps.exists("r"))

    def test_absolute_product_paths(self):
        write_file(self.tmp / "elsewhere" / "x.csv", "a\n1\n")
        root = make_project(self.tmp, "abs", products=f"- {{id: x, stage: s, role: input, path: {self.tmp / 'elsewhere' / 'x.csv'}, format: csv}}\n")
        ps = ProductSet(load_products(Project(root)), root)
        self.assertEqual(ps.prop("x", "rows"), 1)


class ExpectedPropertiesTests(TempCase):
    def test_a_product_as_expected_has_no_problems(self):
        project, ps = fixture(self.tmp)
        self.assertEqual(ps.problems("raw"), [])
        self.assertEqual(ps.problems("cutflow"), [])
        self.assertEqual(ps.problems("shards"), [])

    def test_a_missing_input_is_a_problem_and_a_product_not_produced_yet_is_not_C31(self):
        project, ps = fixture(self.tmp)
        (msg,) = ps.problems("absent_input")  # an input has to be there
        self.assertIn("expected to exist but is missing", msg)
        self.assertEqual(ps.problems("absent"), [])  # a product of no step has not been produced yet: nothing was promised about it (step 5-6)

    def test_a_declared_existence_is_still_a_problem_when_it_is_missing(self):
        root = make_project(self.tmp, products="- {id: later, stage: s, role: product, path: later.json, format: json, expected: {exists: true}}\n")
        ps = ProductSet(load_products(Project(root)), root)
        self.assertIn("expected to exist but is missing", ps.problems("later")[0])  # the project declared it: as before

    def test_expected_absent(self):
        root = make_project(self.tmp, products="- {id: lock, stage: s, role: product, path: lock.txt, format: text, expected: {exists: false}}\n")
        ps = ProductSet(load_products(Project(root)), root)
        self.assertEqual(ps.problems("lock"), [])
        write_file(root / "lock.txt", "x")
        ps = ProductSet(load_products(Project(root)), root)
        self.assertIn("be absent", ps.problems("lock")[0])

    def test_row_count_and_schema_drift(self):
        project, ps = fixture(self.tmp, {"raw.csv": "run,event,pt\n1,1,1\n"})
        (msg,) = ps.problems("raw")
        self.assertIn("expected rows 3, found 1", msg)
        project, ps = fixture(self.tmp / "drift", {"raw.csv": "run,event,energy\n1,1,1\n1,2,2\n1,3,3\n"})
        (msg,) = ps.problems("raw")
        self.assertIn("expected columns ['run', 'event', 'pt'], found ['run', 'event', 'energy']", msg)

    def test_both_problems_are_reported(self):
        project, ps = fixture(self.tmp, {"raw.csv": "a,b\n1,2\n"})
        self.assertEqual(len(ps.problems("raw")), 2)

    def test_an_ambiguous_glob_is_a_problem(self):
        project, ps = fixture(self.tmp)
        (msg,) = ps.problems("one_of_many")
        self.assertIn("matches 2 files", msg)

    def test_input_hashes_cover_inputs_only(self):
        project, ps = fixture(self.tmp)
        hashes = ps.input_hashes()
        self.assertEqual(set(hashes), {"raw", "absent_input"})
        self.assertEqual(hashes["raw"], io.sha256_bytes(RAW.encode()))
        self.assertIsNone(hashes["absent_input"])


class ViewAndGuardTests(TempCase):
    def test_product_view_is_a_read_only_mapping(self):
        project, ps = fixture(self.tmp)
        view = ps.view("raw")
        self.assertEqual(set(view), set(PROPERTIES))
        self.assertEqual(len(view), len(PROPERTIES))
        self.assertEqual(view["rows"], 3)
        self.assertIn("rows", view)
        with self.assertRaises(KeyError):
            view["weight"]
        with self.assertRaises(ExprError):
            ps.view("absent")["sha256"]  # an unreadable property surfaces as an expression error
        self.assertFalse(ps.view("absent")["exists"])

    def test_nothing_under_a_forbidden_root_is_touched(self):
        forbidden = self.tmp / "forbidden"
        write_file(forbidden / "x.csv", "a\n1\n")
        io.EXTRA_FORBIDDEN_ROOTS.append(str(forbidden))
        self.addCleanup(io.EXTRA_FORBIDDEN_ROOTS.clear)
        root = make_project(self.tmp, products=f"- {{id: x, stage: s, role: input, path: {forbidden / 'x.csv'}, format: csv}}\n"
                                              f"- {{id: g, stage: s, role: input, path: '{forbidden}/*.csv', format: csv}}\n")
        ps = ProductSet(load_products(Project(root)), root)
        for pid in ("x", "g"):
            with self.assertRaisesRegex(VizError, "refused"):
                ps.exists(pid)


if __name__ == "__main__":
    unittest.main()
