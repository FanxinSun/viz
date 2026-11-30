import json
import unittest

from common import TempCase, call_main, load_all, make_project, write_file

from vizkit.errors import ValidationError
from vizkit.extract import extract_all
from vizkit.products import ProductSet

PRODUCTS = """
- {id: raw, stage: acquisition, role: input, path: raw.csv, format: csv, expected: {rows: 3}}
- {id: cutflow, stage: selection, role: product, path: cutflow.json, format: json}
- {id: skim, stage: skim, role: product, path: skim.csv, format: csv}
- {id: other, stage: x, role: product, path: other.json, format: json}
"""

EXP = "source: test, set_on: '2026-11-10'"


def param(pid, form="scalar", how=None, exp=None, extra=""):
    how = how or "{reader: json, source: scalars.json, value: %s.value, unc: %s.unc}" % (pid, pid)
    exp = exp or "{kind: band, lo: 0, hi: 2, %s}" % EXP
    return f"- id: {pid}\n  name: parameter {pid}\n  form: {form}\n  how: {how}\n  expectation: {exp}\n{extra}"


FILES = {
    "raw.csv": "run,event,pt\n1,1,1\n1,2,2\n1,3,3\n",
    "cutflow.json": json.dumps({"events": 1200, "removed": 300}),
    "skim.csv": "run,event\n1,1\n1,2\n",
    "other.json": "{}",
    "scalars.json": json.dumps({"a": {"value": 1.0, "unc": 0.1}, "b": {"value": 2.0, "unc": 0.2}, "c": {"value": 0.5, "unc": 0.0}}),
}


def project(tmp, watch, products=PRODUCTS, files=None, name="proj", **kw):
    return make_project(tmp, name, watch=watch, products=products, files=dict(FILES, **(files or {})), **kw)


class ValidationTests(TempCase):
    def error_of(self, watch, **kw):
        root = project(self.tmp, watch, **kw)
        with self.assertRaises(ValidationError) as cm:
            load_all(root)
        return str(cm.exception)

    def assertNames(self, msg, pid, fld):
        self.assertIn("watch.yaml", msg)
        self.assertIn(f"item '{pid}'", msg)
        self.assertIn(f"field '{fld}'", msg)

    def test_a_good_file_loads(self):
        watch = param("a", extra="  significance: {nsigma: 3}\n  action_hints: [look]\n  figures: [F1]\n") + param("b")
        _, products, w = load_all(project(self.tmp, watch))
        self.assertEqual([p.id for p in w], ["a", "b"])
        a = w.by_id["a"]
        self.assertEqual((a.form_name, a.expectation["kind"], a.significance, a.action_hints, a.figures), ("scalar", "band", {"nsigma": 3}, ["look"], ["F1"]))
        self.assertIsNone(w.by_id["b"].significance)
        self.assertEqual(len(products), 4)

    def test_an_empty_watch_list(self):
        _, _, w = load_all(project(self.tmp, ""))
        self.assertEqual(len(w), 0)

    def test_duplicate_id(self):
        msg = self.error_of(param("a") + param("a"))
        self.assertNames(msg, "a", "id")
        self.assertIn("duplicate", msg)

    def test_unknown_form(self):
        msg = self.error_of(param("a", form="histogram"))
        self.assertNames(msg, "a", "form")
        self.assertIn("unknown form 'histogram'", msg)
        self.assertIn("scalar", msg)  # the registered ones are listed

    def test_unknown_reader_and_reader_spec_errors(self):
        msg = self.error_of(param("a", how="{reader: hepdata, source: x}"))
        self.assertNames(msg, "a", "how.reader")
        msg = self.error_of(param("a", how="{reader: json, source: x.json}"))
        self.assertNames(msg, "a", "how")
        self.assertIn("needs ['value']", msg)
        msg = self.error_of(param("a", how="{reader: expr, expr: 'os.getcwd()'}"))
        self.assertNames(msg, "a", "how")

    def test_unknown_expectation_kind(self):
        msg = self.error_of(param("a", exp="{kind: roughly, %s}" % EXP))
        self.assertNames(msg, "a", "expectation.kind")

    def test_kind_form_mismatch(self):
        msg = self.error_of(param("a", form="vector", how="{reader: json, source: scalars.json, value: a.value}",
                                  exp="{kind: direction, better: lower, %s}" % EXP))
        self.assertNames(msg, "a", "expectation")
        self.assertIn("does not support form 'vector'", msg)

    def test_expectation_provenance_and_spec_errors(self):
        msg = self.error_of(param("a", exp="{kind: band, lo: 0, hi: 2}"))
        self.assertNames(msg, "a", "expectation")
        self.assertIn("needs 'source'", msg)
        msg = self.error_of(param("a", exp="{kind: band, lo: 3, hi: 2, %s}" % EXP))
        self.assertIn("lo (3) is above hi (2)", msg)

    def test_significance_checked_against_the_form(self):
        msg = self.error_of(param("a", extra="  significance: {test: ks, nsigma: 3}\n"))
        self.assertNames(msg, "a", "significance")
        msg = self.error_of(param("a", extra="  significance: {nsigma: 3, abs: 1}\n"))
        self.assertNames(msg, "a", "significance")

    def test_unknown_parameter_references(self):
        msg = self.error_of(param("a", how="{reader: expr, expr: \"V['ghost'] * 2\"}"))
        self.assertNames(msg, "a", "how")
        self.assertIn("'ghost'", msg)
        msg = self.error_of(param("a", exp="{kind: equality, other: ghost, tolerance: {abs: 1}, %s}" % EXP))
        self.assertNames(msg, "a", "expectation")
        self.assertIn("'ghost'", msg)
        msg = self.error_of(param("a", exp="{kind: relation, expr: \"U['ghost']\", tolerance: {abs: 1}, %s}" % EXP))
        self.assertIn("'ghost'", msg)

    def test_unknown_product_references(self):
        msg = self.error_of(param("a", how="{reader: product, product: ghost, field: rows}"))
        self.assertNames(msg, "a", "how")
        self.assertIn("product 'ghost'", msg)
        msg = self.error_of(param("a", how="{reader: expr, expr: \"P['ghost']['rows']\"}"))
        self.assertIn("product 'ghost'", msg)
        msg = self.error_of(param("a", how="{reader: json, source: scalars.json, value: a.value, uses: [ghost]}"))
        self.assertIn("product 'ghost'", msg)
        msg = self.error_of(param("a", exp="{kind: relation, expr: \"P['ghost']['rows']\", tolerance: {abs: 1}, %s}" % EXP))
        self.assertNames(msg, "a", "expectation")
        self.assertIn("product 'ghost'", msg)

    def test_dependency_cycles(self):
        two = param("a", how="{reader: expr, expr: \"V['b'] + 1\"}") + param("b", how="{reader: expr, expr: \"V['a'] + 1\"}")
        msg = self.error_of(two)
        self.assertIn("dependency cycle", msg)
        self.assertIn("a -> b -> a", msg)
        msg = self.error_of(param("a", how="{reader: expr, expr: \"V['a'] + 1\"}"))
        self.assertIn("a -> a", msg)
        # a cycle through an expectation reference is a cycle too
        mixed = param("a", exp="{kind: equality, other: b, tolerance: {abs: 1}, %s}" % EXP) + param("b", how="{reader: expr, expr: \"V['a']\"}")
        self.assertIn("dependency cycle", self.error_of(mixed))

    def test_schema_errors_are_reported_first(self):
        msg = self.error_of("- id: a\n  name: x\n")
        self.assertIn("item 'a'", msg)
        self.assertIn("is a required property", msg)


class OrderTests(TempCase):
    def order(self, watch):
        _, _, w = load_all(project(self.tmp, watch))
        return [p.id for p in w.order()]

    def test_non_expr_parameters_first_in_file_order_then_expr_in_dependency_order(self):
        watch = (
            param("beta", how="{reader: expr, expr: \"V['alpha'] + V['a']\"}")
            + param("a")
            + param("alpha", how="{reader: expr, expr: \"V['b'] * 2\"}")
            + param("b")
            + param("gamma", how="{reader: expr, expr: \"V['beta'] + 1\"}")
        )
        self.assertEqual(self.order(watch), ["a", "b", "alpha", "beta", "gamma"])

    def test_independent_expr_parameters_keep_file_order(self):
        watch = param("x", how="{reader: expr, expr: '3'}") + param("a") + param("y", how="{reader: expr, expr: '4'}")
        self.assertEqual(self.order(watch), ["a", "x", "y"])

    def test_an_expr_parameter_can_use_products_only(self):
        self.assertEqual(self.order(param("n", how="{reader: expr, expr: \"P['raw']['rows']\"}")), ["n"])


class UsedProductsTests(TempCase):
    def test_products_are_found_by_source_product_expression_and_uses(self):
        watch = (
            param("by_source", how="{reader: json, source: cutflow.json, value: events}")
            + param("by_glob", how="{reader: csv, source: skim.csv, column: run}", form="vector")
            + param("by_product", how="{reader: product, product: raw, field: rows}")
            + param("by_expr", how="{reader: expr, expr: \"P['raw']['rows'] - P['skim']['rows']\"}")
            + param("by_uses", how="{reader: json, source: scalars.json, value: a.value, uses: [other]}")
            + param("by_expectation", exp="{kind: relation, expr: \"P['cutflow']['data']['events']\", tolerance: {abs: 1}, %s}" % EXP)
            + param("none_registered", how="{reader: json, source: not-a-product.json, value: x}")
            + param("project_based", how="{reader: json, source: cutflow.json, value: events, base: project}")
        )
        _, _, w = load_all(project(self.tmp, watch, files={"not-a-product.json": '{"x": 1}'}))
        used = {p.id: p.uses_products for p in w}
        self.assertEqual(used["by_source"], {"cutflow"})
        self.assertEqual(used["by_glob"], {"skim"})
        self.assertEqual(used["by_product"], {"raw"})
        self.assertEqual(used["by_expr"], {"raw", "skim"})
        self.assertEqual(used["by_uses"], {"other"})
        self.assertEqual(used["by_expectation"], {"cutflow"})
        self.assertEqual(used["none_registered"], set())
        self.assertEqual(used["project_based"], set())


class ExtractionTests(TempCase):
    def run_extraction(self, watch, **kw):
        root = project(self.tmp, watch, **kw)
        proj, products, w = load_all(root)
        ps = ProductSet(products, proj.products_root())
        return extract_all(proj, w, ps)

    def test_values_are_extracted_in_the_evaluation_order(self):
        watch = (
            param("lost", how="{reader: expr, expr: \"P['raw']['rows'] - P['cutflow']['data']['removed'] - P['skim']['rows']\"}")
            + param("a")
            + param("twice", how="{reader: expr, expr: \"V['a'] * 2\", unc: \"U['a'] * 2\"}")
        )
        ex = self.run_extraction(watch)
        self.assertEqual(ex.order, ["a", "lost", "twice"])
        self.assertEqual(ex.errors, {})
        self.assertEqual(ex.values["a"], {"value": 1.0, "unc": 0.1})
        self.assertEqual(ex.values["lost"], {"value": 3 - 300 - 2.0, "unc": 0.0})
        self.assertEqual(ex.values["twice"], {"value": 2.0, "unc": 0.2})

    def test_a_missing_product_makes_its_parameters_unknown_and_nothing_else(self):
        watch = param("a") + param("c") + param("uses_other", how="{reader: json, source: other.json, value: x}")
        root = project(self.tmp, watch)
        (root / "other.json").unlink()
        proj, products, w = load_all(root)
        ex = extract_all(proj, w, ProductSet(products, proj.products_root()))
        self.assertEqual(set(ex.values), {"a", "c"})
        self.assertIn("uses_other", ex.errors)
        self.assertIn("product 'other'", ex.errors["uses_other"])
        self.assertIn("expected to exist but is missing", ex.errors["uses_other"])

    def test_a_failed_read_a_failed_expression_and_a_bad_value_never_raise(self):
        watch = (
            param("bad_key", how="{reader: json, source: scalars.json, value: a.missing}")
            + param("bad_div", how="{reader: expr, expr: \"1 / 0\"}")
            + param("bad_csv", form="vector", how="{reader: csv, source: skim.csv, column: nothing}")
            + param("bad_value", how="{reader: json, source: cutflow.json, value: events, unc: -5}")
            + param("fine", how="{reader: json, source: scalars.json, value: a.value, unc: a.unc}")
        )
        ex = self.run_extraction(watch)
        self.assertEqual(set(ex.values), {"fine"})
        self.assertIn("no key 'missing'", ex.errors["bad_key"])
        self.assertIn("ZeroDivisionError", ex.errors["bad_div"])
        self.assertIn("no column 'nothing'", ex.errors["bad_csv"])
        self.assertIn("unc must be >= 0", ex.errors["bad_value"])

    def test_unknown_propagates_to_the_expression_that_reads_it(self):
        watch = param("a", how="{reader: json, source: scalars.json, value: a.nope}") + param("e", how="{reader: expr, expr: \"V['a'] + 1\"}")
        ex = self.run_extraction(watch)
        self.assertEqual(set(ex.errors), {"a", "e"})
        self.assertIn("V['a'] is unknown", ex.errors["e"])

    def test_a_product_that_breaks_its_expected_properties_poisons_its_users(self):
        watch = param("rows", how="{reader: product, product: raw, field: rows}") + param("fine", how="{reader: json, source: scalars.json, value: a.value}")
        ex = self.run_extraction(watch, files={"raw.csv": "run,event,pt\n1,1,1\n"})
        self.assertEqual(set(ex.values), {"fine"})
        self.assertIn("expected rows 3, found 1", ex.errors["rows"])

    def test_the_namespaces_hold_the_values_that_were_read(self):
        ex = self.run_extraction(param("a"))
        self.assertEqual(ex.ctx.V["a"], 1.0)
        self.assertEqual(ex.ctx.U["a"], 0.1)


class CommandTests(TempCase):
    def setUp(self):
        super().setUp()
        watch = param("a", extra="  significance: {nsigma: 3}\n  figures: [F1, F2]\n") + param("b", exp="{kind: watch}")
        self.root = project(self.tmp, watch)

    def test_watch_list(self):
        code, out, err = call_main("--project", str(self.root), "watch", "list")
        self.assertEqual(code, 0, err)
        lines = out.splitlines()
        self.assertEqual(lines[0].split(), ["id", "form", "kind", "significance", "figures"])
        self.assertEqual(lines[1].split(), ["a", "scalar", "band", "nsigma", "3", "F1,", "F2"])
        self.assertEqual(lines[2].split(), ["b", "scalar", "watch", "—", "—"])

    def test_products_list(self):
        code, out, err = call_main("--project", str(self.root), "products", "list")
        self.assertEqual(code, 0, err)
        rows = {l.split()[0]: l.split() for l in out.splitlines()[1:]}
        self.assertEqual(out.splitlines()[0].split(), ["id", "stage", "role", "path", "exists", "rows"])
        self.assertEqual(rows["raw"], ["raw", "acquisition", "input", "raw.csv", "yes", "3"])
        self.assertEqual(rows["cutflow"][-2:], ["yes", "—"])
        self.assertEqual(rows["skim"][-2:], ["yes", "2"])

    def test_the_command_runs_from_inside_the_project(self):
        import os

        old = os.getcwd()
        os.chdir(self.root)
        try:
            code, out, _ = call_main("watch", "list")
        finally:
            os.chdir(old)
        self.assertEqual(code, 0)
        self.assertIn("scalar", out)

    def test_errors_exit_1_with_a_message(self):
        write_file(self.root / "viz" / "watch.yaml", "- id: a\n")
        code, out, err = call_main("--project", str(self.root), "watch", "list")
        self.assertEqual(code, 1)
        self.assertIn("viz: error:", err)
        self.assertIn("item 'a'", err)
        code, _, err = call_main("--project", str(self.tmp / "nowhere"), "watch", "list")
        self.assertEqual(code, 1)
        self.assertIn("no viz/watch.yaml", err)

    def test_an_action_is_required(self):
        code, _, err = call_main("watch")
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
