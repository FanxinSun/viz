import math
import unittest

import numpy as np

import common  # noqa: F401

from vizkit import expect, registry
from vizkit.errors import ExprError, FormError, SpecError
from vizkit.expect import Expect, ExpectCtx, product_references, references, validate_expectation
from vizkit.expr import Namespace

INF = math.inf
PROV = {"source": "test", "set_on": "2026-11-10"}


def ev(kind, form_name, value, spec, V=None, U=None, P=None, reader=None, symbol=None):
    f = registry.get_form(form_name)
    info = registry.get_kind(kind)
    ctx = ExpectCtx(pid="x", V=Namespace("V", V or {}), U=Namespace("U", U or {}), P=Namespace("P", P or {}), reader=reader, symbol=symbol)
    return info.func(f, f.normalize(value), dict(spec, kind=kind), ctx)


def valid(kind, form_name, spec):
    validate_expectation(dict(PROV, kind=kind, **spec), registry.get_kind(kind), registry.get_form(form_name))


def sc(x, u=0.0):
    return {"value": x, "unc": u}


class Helpers(unittest.TestCase):
    def assertWithin(self, e, d=None, places=9):
        self.assertIsInstance(e, Expect)
        self.assertTrue(e.within, e.detail)
        if d is not None:
            self.assertAlmostEqual(e.d, d, places=places)

    def assertOutside(self, e, d=None, places=9):
        self.assertFalse(e.within, e.detail)
        self.assertGreater(e.d, 1.0)
        if d is not None:
            if math.isinf(d):
                self.assertEqual(e.d, INF)
            else:
                self.assertAlmostEqual(e.d, d, places=places)

    def assertIncreasing(self, distances):
        for a, b in zip(distances, distances[1:]):
            self.assertLess(a, b, distances)

    def assertRejectsForm(self, kind, form_name, spec=None):
        with self.assertRaisesRegex(SpecError, "does not support form"):
            valid(kind, form_name, spec or {})


class RegistryOfKinds(unittest.TestCase):
    def test_all_twelve_kinds_are_registered_with_their_forms(self):
        expected = {
            "reference": {"scalar", "vector", "curve", "matrix", "sample"},
            "band": {"scalar", "vector", "curve", "matrix"},
            "direction": {"scalar"},
            "watch": {"scalar", "vector", "curve", "matrix", "sample"},
            "relation": {"scalar"},
            "equality": {"scalar", "vector", "curve"},
            "shape": {"curve", "sample"},
            "null": {"scalar", "vector", "curve"},
            "bound": {"scalar", "vector", "curve", "matrix"},
            "ordering": {"scalar"},
            "closure": {"scalar", "vector", "curve", "matrix"},
            "stage_consistency": {"scalar"},
        }
        self.assertEqual(set(expected), set(registry.names("kind")))
        for name, forms in expected.items():
            self.assertEqual(set(registry.get_kind(name).forms), forms, name)


class ReferenceTests(Helpers):
    def test_scalar_abs(self):
        spec = {"ref": 0.8, "tolerance": {"abs": 0.05}}
        self.assertWithin(ev("reference", "scalar", sc(0.8), spec), 0.0)
        self.assertWithin(ev("reference", "scalar", sc(0.81), spec), 0.2)
        self.assertWithin(ev("reference", "scalar", sc(0.85), spec), 1.0)  # the edge is inside
        self.assertOutside(ev("reference", "scalar", sc(0.9), spec), 2.0)
        self.assertIncreasing([ev("reference", "scalar", sc(x), spec).d for x in (0.8, 0.82, 0.84, 0.9, 1.0)])
        e = ev("reference", "scalar", sc(0.9), spec)
        self.assertEqual(e.ref_display, "ref 0.8 ±0.05 abs")

    def test_scalar_rel_and_nsigma(self):
        self.assertWithin(ev("reference", "scalar", sc(2.1), {"ref": 2.0, "tolerance": {"rel": 0.1}}), 0.5)
        self.assertOutside(ev("reference", "scalar", sc(2.6), {"ref": 2.0, "tolerance": {"rel": 0.1}}), 3.0)
        spec = {"ref": {"value": 1.0, "unc": 0.3}, "tolerance": {"nsigma": 3}}
        self.assertWithin(ev("reference", "scalar", sc(1.5, 0.4), spec), 0.5 / 1.5)
        self.assertOutside(ev("reference", "scalar", sc(3.0, 0.4), spec), 2.0 / 1.5)

    def test_zero_denominators(self):
        spec = {"ref": 1.0, "tolerance": {"abs": 0}}
        self.assertWithin(ev("reference", "scalar", sc(1.0), spec), 0.0)
        self.assertOutside(ev("reference", "scalar", sc(1.1), spec), INF)
        nsig = {"ref": 1.0, "tolerance": {"nsigma": 3}}
        self.assertWithin(ev("reference", "scalar", sc(1.0), nsig), 0.0)
        self.assertOutside(ev("reference", "scalar", sc(1.0001), nsig), INF)
        rel0 = {"ref": 0.0, "tolerance": {"rel": 0.1}}
        self.assertWithin(ev("reference", "scalar", sc(0.0), rel0), 0.0)
        self.assertOutside(ev("reference", "scalar", sc(0.1), rel0), INF)

    def test_vector_chi2ndf_max(self):
        ref = {"value": [1.0, 2.0, 3.0], "unc": [0.1, 0.1, 0.1]}
        same = {"value": [1.0, 2.0, 3.0], "unc": [0.1, 0.1, 0.1]}
        shifted = {"value": [1.2, 2.2, 3.2], "unc": [0.1, 0.1, 0.1]}  # chi2 = 3 * 0.04/0.02 = 6, ndf 3
        self.assertWithin(ev("reference", "vector", same, {"ref": ref, "tolerance": {"chi2ndf_max": 2}}), 0.0)
        self.assertWithin(ev("reference", "vector", shifted, {"ref": ref, "tolerance": {"chi2ndf_max": 4}}), 0.5)
        self.assertOutside(ev("reference", "vector", shifted, {"ref": ref, "tolerance": {"chi2ndf_max": 1}}), 2.0)
        e = ev("reference", "vector", shifted, {"ref": ref, "tolerance": {"chi2ndf_max": 4}})
        self.assertEqual(e.ref_display, "ref vector[3] chi2/ndf<4")

    def test_vector_elementwise_tolerances_take_the_worst_element(self):
        ref = [1.0, 2.0, 3.0]
        spec = {"ref": ref, "tolerance": {"abs": 0.5}}
        e = ev("reference", "vector", {"value": [1.1, 2.0, 3.6]}, spec)
        self.assertOutside(e, 0.6 / 0.5)
        self.assertIn("element 2", e.detail)
        self.assertWithin(ev("reference", "vector", {"value": [1.1, 2.0, 3.4]}, spec), 0.8)

    def test_vector_zero_variance_in_chi2(self):
        ref = {"value": [1.0, 2.0]}
        e = ev("reference", "vector", {"value": [1.0, 2.5]}, {"ref": ref, "tolerance": {"chi2ndf_max": 2}})
        self.assertOutside(e, INF)
        e = ev("reference", "vector", {"value": [1.0, 2.0]}, {"ref": ref, "tolerance": {"chi2ndf_max": 2}})
        self.assertWithin(e, 0.0)

    def test_curve_binning_must_match_the_reference(self):
        curve = {"x_lo": [0, 1], "x_hi": [1, 2], "value": [1.0, 2.0]}
        other = {"x_lo": [0, 1.5], "x_hi": [1, 2.5], "value": [1.0, 2.0]}
        with self.assertRaisesRegex(FormError, "binning differs"):
            ev("reference", "curve", curve, {"ref": other, "tolerance": {"abs": 1}})
        self.assertWithin(ev("reference", "curve", curve, {"ref": curve, "tolerance": {"abs": 1}}), 0.0)

    def test_matrix_and_size_mismatch(self):
        m = {"value": [[1.0, 2.0], [3.0, 4.0]]}
        self.assertWithin(ev("reference", "matrix", m, {"ref": m, "tolerance": {"abs": 0.1}}), 0.0)
        with self.assertRaisesRegex(FormError, "shapes differ"):
            ev("reference", "matrix", m, {"ref": {"value": [[1.0, 2.0]]}, "tolerance": {"abs": 0.1}})

    def test_sample_reduced_by_stat(self):
        rng = np.random.default_rng(3)
        vals = rng.normal(0.0, 1.0, 400)
        spec = {"ref": {"value": 0.0, "unc": 0.0}, "tolerance": {"nsigma": 3}, "stat": "mean"}
        e = ev("reference", "sample", {"values": vals}, spec)
        expected = abs(vals.mean()) / (3 * vals.std(ddof=1) / math.sqrt(400))
        self.assertWithin(e, expected)
        shifted = ev("reference", "sample", {"values": vals + 1.0}, spec)
        self.assertOutside(shifted)
        median = ev("reference", "sample", {"values": vals}, dict(spec, stat="median"))
        self.assertIsNotNone(median.d)
        self.assertEqual(e.ref_display, "ref mean 0 ±3 nsigma")

    def test_reference_read_by_a_reader(self):
        seen = []

        def reader(spec, form):
            seen.append((dict(spec), form.name))
            return {"value": 0.8, "unc": 0.0}

        spec = {"ref": {"reader": "json", "source": "x.json", "value": "ref"}, "tolerance": {"abs": 0.05}}
        self.assertWithin(ev("reference", "scalar", sc(0.81), spec, reader=reader), 0.2)
        self.assertEqual(seen, [({"reader": "json", "source": "x.json", "value": "ref"}, "scalar")])
        with self.assertRaisesRegex(SpecError, "reader"):
            ev("reference", "scalar", sc(0.81), spec)  # no reader available

    def test_validation(self):
        valid("reference", "scalar", {"ref": 1, "tolerance": {"abs": 0.1}})
        valid("reference", "vector", {"ref": [1, 2], "tolerance": {"chi2ndf_max": 2}})
        valid("reference", "sample", {"ref": 0, "tolerance": {"nsigma": 3}, "stat": "mean"})
        bad = [
            ("scalar", {"tolerance": {"abs": 1}}),  # no ref
            ("scalar", {"ref": 1}),  # no tolerance
            ("scalar", {"ref": 1, "tolerance": {"abs": 1, "rel": 1}}),
            ("scalar", {"ref": 1, "tolerance": {"chi2ndf_max": 2}}),  # arrays only
            ("scalar", {"ref": 1, "tolerance": {"abs": -1}}),
            ("scalar", {"ref": 1, "tolerance": {"nsigma": 0}}),
            ("scalar", {"ref": 1, "tolerance": {"abs": "x"}}),
            ("scalar", {"ref": 1, "tolerance": {"sigma": 1}}),
            ("scalar", {"ref": 1, "tolerance": {"abs": 1}, "stat": "mean"}),
            ("sample", {"ref": 1, "tolerance": {"abs": 1}}),  # no stat
            ("sample", {"ref": 1, "tolerance": {"abs": 1}, "stat": "mode"}),
            ("scalar", {"ref": 1, "tolerance": {"abs": 1}, "tol": 1}),  # unknown field
        ]
        for form_name, spec in bad:
            with self.assertRaises(SpecError, msg=f"{form_name} {spec}"):
                valid("reference", form_name, spec)


class BandTests(Helpers):
    SPEC = {"lo": 9.0, "hi": 11.0}

    def test_scalar(self):
        self.assertWithin(ev("band", "scalar", sc(10.0), self.SPEC), 0.0)
        self.assertWithin(ev("band", "scalar", sc(10.5), self.SPEC), 0.5)
        self.assertWithin(ev("band", "scalar", sc(11.0), self.SPEC), 1.0)
        self.assertWithin(ev("band", "scalar", sc(9.0), self.SPEC), 1.0)
        self.assertOutside(ev("band", "scalar", sc(11.5), self.SPEC), 1.25)
        self.assertOutside(ev("band", "scalar", sc(8.0), self.SPEC), 1.5)
        self.assertIncreasing([ev("band", "scalar", sc(x), self.SPEC).d for x in (10.0, 10.5, 11.0, 11.5, 13.0)])
        self.assertIncreasing([ev("band", "scalar", sc(x), self.SPEC).d for x in (10.0, 9.5, 9.0, 8.5, 7.0)])
        self.assertEqual(ev("band", "scalar", sc(10.0), self.SPEC).ref_display, "band [9, 11]")

    def test_zero_width(self):
        spec = {"lo": 5.0, "hi": 5.0}
        self.assertWithin(ev("band", "scalar", sc(5.0), spec), 0.0)
        self.assertOutside(ev("band", "scalar", sc(5.1), spec), INF)

    def test_per_element_band_on_a_curve(self):
        lo = [0.9 * y for y in range(10, 20)]
        hi = [1.1 * y for y in range(10, 20)]
        ys = [float(y) for y in range(10, 20)]
        curve = lambda vals: {"x_lo": list(range(10)), "x_hi": list(range(1, 11)), "value": vals}  # noqa: E731
        self.assertWithin(ev("band", "curve", curve(ys), {"lo": lo, "hi": hi}), 0.0)
        bumped = list(ys)
        bumped[7] = ys[7] * 1.16  # 16 % high in a +-10 % band
        e = ev("band", "curve", curve(bumped), {"lo": lo, "hi": hi})
        self.assertOutside(e, 1.0 + (0.06 * ys[7]) / (0.2 * ys[7]))
        self.assertEqual(e.detail, "bin 7 [7, 8): 19.72 outside [15.3, 18.7]")
        self.assertEqual(e.ref_display, "band per element (10)")

    def test_matrix_element_selection(self):
        m = {"value": [[1.0, 0.5], [0.5, 1.0]]}
        self.assertOutside(ev("band", "matrix", m, {"lo": -0.9, "hi": 0.9}))  # the diagonal is outside
        self.assertWithin(ev("band", "matrix", m, {"lo": -0.9, "hi": 0.9, "elements": "offdiag"}), 0.5 / 0.9)
        self.assertOutside(ev("band", "matrix", m, {"lo": 0.0, "hi": 0.9, "elements": "diag"}))

    def test_edges_from_a_reader(self):
        def reader(spec, form):
            self.assertEqual(form.name, "vector")
            return {"value": [0.0, 0.0, 0.0] if spec["column"] == "lo" else [2.0, 2.0, 2.0]}

        spec = {"lo": {"reader": "csv", "column": "lo"}, "hi": {"reader": "csv", "column": "hi"}}
        self.assertWithin(ev("band", "vector", {"value": [1.0, 1.0, 1.0]}, spec, reader=reader), 0.0)
        self.assertOutside(ev("band", "vector", {"value": [1.0, 1.0, 3.0]}, spec, reader=reader), 1.5)

    def test_bad_edges(self):
        with self.assertRaisesRegex(FormError, "has 2 element"):
            ev("band", "vector", {"value": [1.0, 2.0, 3.0]}, {"lo": [0.0, 0.0], "hi": [5.0, 5.0]})
        with self.assertRaisesRegex(FormError, "lo above hi"):
            ev("band", "vector", {"value": [1.0, 2.0]}, {"lo": [0.0, 3.0], "hi": [5.0, 1.0]})

    def test_validation(self):
        valid("band", "scalar", self.SPEC)
        valid("band", "matrix", dict(self.SPEC, elements="offdiag"))
        for form_name, spec in [("scalar", {"lo": 1}), ("scalar", {"lo": 3, "hi": 1}), ("scalar", {"lo": 1, "hi": 2, "elements": "diag"}),
                                ("matrix", {"lo": 1, "hi": 2, "elements": "corners"}), ("scalar", {"lo": 1, "hi": 2, "x": 1})]:
            with self.assertRaises(SpecError, msg=repr(spec)):
                valid("band", form_name, spec)
        self.assertRejectsForm("band", "sample", self.SPEC)


class DirectionAndWatchTests(Helpers):
    def test_direction_gives_no_distance(self):
        e = ev("direction", "scalar", sc(1.5), {"better": "lower"})
        self.assertEqual((e.within, e.d), (None, None))
        self.assertEqual(e.ref_display, "lower is better")
        valid("direction", "scalar", {"better": "higher"})
        for spec in ({}, {"better": "bigger"}, {"better": "lower", "x": 1}):
            with self.assertRaises(SpecError):
                valid("direction", "scalar", spec)
        self.assertRejectsForm("direction", "vector", {"better": "lower"})

    def test_watch_accepts_every_form_and_gives_no_distance(self):
        for form_name, value in (("scalar", sc(1)), ("vector", {"value": [1.0]}), ("curve", {"x": [0], "value": [1.0]}),
                                 ("matrix", {"value": [[1.0]]}), ("sample", {"values": [1.0, 2.0]})):
            e = ev("watch", form_name, value, {})
            self.assertEqual((e.within, e.d, e.ref_display), (None, None, "watch"))
            valid("watch", form_name, {})
        with self.assertRaises(SpecError):
            valid("watch", "scalar", {"tolerance": {"abs": 1}})

    def test_watch_needs_no_source_or_date(self):
        validate_expectation({"kind": "watch"}, registry.get_kind("watch"), registry.get_form("scalar"))
        with self.assertRaisesRegex(SpecError, "needs 'source'"):
            validate_expectation({"kind": "band", "lo": 0, "hi": 1}, registry.get_kind("band"), registry.get_form("scalar"))
        with self.assertRaisesRegex(SpecError, "needs 'set_on'"):
            validate_expectation({"kind": "band", "lo": 0, "hi": 1, "source": "s"}, registry.get_kind("band"), registry.get_form("scalar"))


class RelationAndEqualityTests(Helpers):
    def test_relation(self):
        spec = {"expr": "V['a'] * 2", "tolerance": {"abs": 0.1}}
        self.assertWithin(ev("relation", "scalar", sc(2.05), spec, V={"a": 1.0}), 0.5)
        self.assertOutside(ev("relation", "scalar", sc(2.5), spec, V={"a": 1.0}), 5.0)
        self.assertIncreasing([ev("relation", "scalar", sc(x), spec, V={"a": 1.0}).d for x in (2.0, 2.05, 2.1, 2.5)])
        self.assertEqual(ev("relation", "scalar", sc(2.0), spec, V={"a": 1.0}).ref_display, "relation V['a'] * 2 ±0.1 abs")

    def test_relation_with_uncertainty_expression_and_products(self):
        spec = {"expr": "P['skim']['data']['events'] / 2", "unc_expr": "U['a']", "tolerance": {"nsigma": 2}}
        e = ev("relation", "scalar", sc(610.0, 8.0), spec, V={"a": 1.0}, U={"a": 6.0}, P={"skim": {"data": {"events": 1200}}})
        self.assertWithin(e, 10.0 / (2 * 10.0))  # sqrt(8^2 + 6^2) = 10
        with self.assertRaises(ExprError):
            ev("relation", "scalar", sc(1.0), spec, V={})

    def test_relation_validation(self):
        valid("relation", "scalar", {"expr": "V['a']", "tolerance": {"rel": 0.1}})
        for spec in ({"expr": "V['a']"}, {"tolerance": {"abs": 1}}, {"expr": "V['a'] +", "tolerance": {"abs": 1}},
                     {"expr": "os.getcwd()", "tolerance": {"abs": 1}}, {"expr": "V['a']", "unc_expr": "x", "tolerance": {"abs": 1}}):
            with self.assertRaises((SpecError, ExprError), msg=repr(spec)):
                valid("relation", "scalar", spec)
        self.assertRejectsForm("relation", "curve", {"expr": "V['a']", "tolerance": {"abs": 1}})

    def test_equality_scalar(self):
        spec = {"other": "b", "tolerance": {"nsigma": 2}}
        e = ev("equality", "scalar", sc(1.2, 0.1), spec, V={"b": 1.0}, U={"b": 0.1})
        self.assertWithin(e, 0.2 / (2 * math.sqrt(0.02)))
        self.assertOutside(ev("equality", "scalar", sc(1.5, 0.1), spec, V={"b": 1.0}, U={"b": 0.1}))
        self.assertEqual(e.ref_display, "equal to b ±2 nsigma")

    def test_equality_vector_with_chi2(self):
        spec = {"other": "b", "tolerance": {"chi2ndf_max": 2}}
        b = np.array([1.0, 2.0, 3.0])
        ub = np.array([0.1, 0.1, 0.1])
        same = ev("equality", "vector", {"value": [1.0, 2.0, 3.0], "unc": [0.1, 0.1, 0.1]}, spec, V={"b": b}, U={"b": ub})
        self.assertWithin(same, 0.0)
        far = ev("equality", "vector", {"value": [1.5, 2.5, 3.5], "unc": [0.1, 0.1, 0.1]}, spec, V={"b": b}, U={"b": ub})
        self.assertOutside(far, (3 * 0.25 / 0.02 / 3) / 2)

    def test_equality_errors_and_validation(self):
        spec = {"other": "b", "tolerance": {"abs": 0.1}}
        with self.assertRaisesRegex(ExprError, "no such entry"):
            ev("equality", "scalar", sc(1.0), spec)
        with self.assertRaisesRegex(FormError, "element"):
            ev("equality", "vector", {"value": [1.0, 2.0]}, spec, V={"b": np.array([1.0])}, U={"b": np.array([0.0])})
        valid("equality", "curve", spec)
        with self.assertRaises(SpecError):
            valid("equality", "scalar", {"tolerance": {"abs": 1}})
        with self.assertRaises(SpecError):
            valid("equality", "scalar", {"other": 3, "tolerance": {"abs": 1}})
        self.assertRejectsForm("equality", "matrix", spec)


class ShapeTests(Helpers):
    def curve(self, vals, unc=None):
        return {"x_lo": list(range(len(vals))), "x_hi": list(range(1, len(vals) + 1)), "value": vals, "unc": unc}

    def test_curve_chi2_p_value_and_distance(self):
        from scipy.stats import chi2

        ref = self.curve([10.0] * 4, [1.0] * 4)
        now = self.curve([10.0, 10.0, 10.0, 12.0], [1.0] * 4)
        e = ev("shape", "curve", now, {"ref": ref, "p_min": 0.01})
        p = float(chi2.sf(2.0, 4))  # delta 2, variance 2 -> chi2 = 2 for 4 bins
        self.assertWithin(e, math.log(p) / math.log(0.01))
        same = ev("shape", "curve", ref, {"ref": ref, "p_min": 0.01})
        self.assertWithin(same, 0.0)
        far = ev("shape", "curve", self.curve([10.0, 10.0, 10.0, 30.0], [1.0] * 4), {"ref": ref, "p_min": 0.01})
        self.assertOutside(far)
        self.assertIncreasing([ev("shape", "curve", self.curve([10.0, 10.0, 10.0, y], [1.0] * 4), {"ref": ref, "p_min": 0.01}).d
                               for y in (10.0, 11.0, 12.0, 14.0, 20.0)])

    def test_normalise_frees_the_normalisation(self):
        ref = self.curve([10.0, 20.0, 30.0, 40.0], [1.0] * 4)
        doubled = self.curve([20.0, 40.0, 60.0, 80.0], [2.0] * 4)
        self.assertOutside(ev("shape", "curve", doubled, {"ref": ref, "p_min": 0.01}))
        e = ev("shape", "curve", doubled, {"ref": ref, "p_min": 0.01, "normalise": True})
        self.assertWithin(e, 0.0)
        self.assertIn("unit-area", e.detail)

    def test_sample_tests(self):
        rng = np.random.default_rng(11)
        a, b = rng.normal(size=1500), rng.normal(size=1500)
        shifted = rng.normal(0.4, 1.0, 1500)
        for test in ("ks", "ad"):
            spec = {"ref": {"values": b}, "p_min": 0.01, "test": test}
            self.assertWithin(ev("shape", "sample", {"values": a}, spec))
            self.assertOutside(ev("shape", "sample", {"values": shifted}, spec))
        e = ev("shape", "sample", {"values": a}, {"ref": {"values": a.copy()}, "p_min": 0.01})
        self.assertEqual(e.d, 0.0)  # identical samples: p = 1
        self.assertEqual(e.ref_display, "shape ks p>0.01")

    def test_validation(self):
        valid("shape", "curve", {"ref": {}, "p_min": 0.01, "normalise": True})
        valid("shape", "sample", {"ref": [1, 2], "p_min": 0.05, "test": "ad"})
        bad = [("curve", {"p_min": 0.01}), ("curve", {"ref": {}}), ("curve", {"ref": {}, "p_min": 1.5}), ("curve", {"ref": {}, "p_min": 0}),
               ("curve", {"ref": {}, "p_min": 0.01, "test": "ks"}), ("curve", {"ref": {}, "p_min": 0.01, "normalise": "yes"}),
               ("sample", {"ref": [1], "p_min": 0.01, "test": "chi2"}), ("sample", {"ref": [1], "p_min": 0.01, "normalise": True})]
        for form_name, spec in bad:
            with self.assertRaises(SpecError, msg=f"{form_name} {spec}"):
                valid("shape", form_name, spec)
        self.assertRejectsForm("shape", "scalar", {"ref": 1, "p_min": 0.01})


class NullTests(Helpers):
    def test_scalar(self):
        spec = {"nsigma": 3}
        self.assertWithin(ev("null", "scalar", sc(0.0, 1.0), spec), 0.0)
        self.assertWithin(ev("null", "scalar", sc(1.0, 1.0), spec), 1.0 / 3.0)
        self.assertOutside(ev("null", "scalar", sc(9.0, 1.0), spec), 3.0)
        self.assertWithin(ev("null", "scalar", sc(0.0), spec), 0.0)
        self.assertOutside(ev("null", "scalar", sc(0.1), spec), INF)
        self.assertIncreasing([ev("null", "scalar", sc(x, 1.0), spec).d for x in (0.0, 1.0, 3.0, 5.0)])

    def test_vector_against_zero(self):
        spec = {"p_min": 0.01}
        near = {"value": [0.1, -0.2, 0.05], "unc": [0.5, 0.5, 0.5]}
        far = {"value": [3.0, 3.0, 3.0], "unc": [0.5, 0.5, 0.5]}
        self.assertWithin(ev("null", "vector", near, spec))
        self.assertOutside(ev("null", "vector", far, spec))
        self.assertIncreasing([ev("null", "vector", {"value": [s, s, s], "unc": [0.5] * 3}, spec).d for s in (0.0, 0.5, 1.0, 2.0)])

    def test_curve_against_its_own_mean(self):
        spec = {"p_min": 0.01, "flat": True}
        mk = lambda ys: {"x_lo": list(range(len(ys))), "x_hi": list(range(1, len(ys) + 1)), "value": ys, "unc": [1.0] * len(ys)}  # noqa: E731
        flat_curve = mk([10.1, 9.8, 10.0, 10.2, 9.9, 10.0])
        step = mk([10.0, 10.0, 10.0, 16.0, 16.0, 16.0])
        self.assertWithin(ev("null", "curve", flat_curve, spec))
        e = ev("null", "curve", step, spec)
        self.assertOutside(e)
        self.assertIn("ndf 5", e.detail)  # n - 1
        # against zero, the same flat curve is far from null
        self.assertOutside(ev("null", "curve", flat_curve, {"p_min": 0.01}))

    def test_flat_needs_uncertainties(self):
        with self.assertRaisesRegex(FormError, "positive uncertainty"):
            ev("null", "curve", {"x": [0, 1, 2], "value": [1.0, 1.0, 1.0]}, {"p_min": 0.01, "flat": True})

    def test_validation(self):
        valid("null", "scalar", {"nsigma": 3})
        valid("null", "vector", {"p_min": 0.01})
        valid("null", "curve", {"p_min": 0.01, "flat": True})
        for form_name, spec in [("scalar", {}), ("scalar", {"nsigma": 0}), ("scalar", {"p_min": 0.01}), ("vector", {"nsigma": 3}),
                                ("vector", {"p_min": 2}), ("vector", {"p_min": 0.01, "flat": True}), ("curve", {"p_min": 0.01, "flat": 1})]:
            with self.assertRaises(SpecError, msg=f"{form_name} {spec}"):
                valid("null", form_name, spec)
        self.assertRejectsForm("null", "matrix", {"p_min": 0.01})


class BoundTests(Helpers):
    def test_scalar_hi_lo_and_both(self):
        self.assertWithin(ev("bound", "scalar", sc(0.5), {"hi": 1.0}), 0.0)
        self.assertWithin(ev("bound", "scalar", sc(1.0), {"hi": 1.0}), 0.0)  # inclusive
        self.assertOutside(ev("bound", "scalar", sc(1.5), {"hi": 1.0}), 1.5)
        e = ev("bound", "scalar", sc(-0.5), {"lo": 0.0})  # |bound| is floored at 1e-12, so the distance is huge but finite
        self.assertOutside(e)
        self.assertAlmostEqual(e.d / (1.0 + 0.5 / 1e-12), 1.0, places=9)
        self.assertOutside(ev("bound", "scalar", sc(-3.0), {"lo": -2.0, "hi": 5.0}), 1.5)
        self.assertOutside(ev("bound", "scalar", sc(6.0), {"lo": -2.0, "hi": 5.0}), 1.2)
        self.assertWithin(ev("bound", "scalar", sc(3.0), {"lo": -2.0, "hi": 5.0}), 0.0)
        self.assertIncreasing([ev("bound", "scalar", sc(x), {"hi": 1.0}).d for x in (1.0, 1.2, 1.5, 3.0)])

    def test_abs(self):
        self.assertWithin(ev("bound", "scalar", sc(-0.8), {"hi": 0.9, "abs": True}), 0.0)
        self.assertOutside(ev("bound", "scalar", sc(-1.5), {"hi": 1.0, "abs": True}), 1.5)
        self.assertWithin(ev("bound", "scalar", sc(-1.5), {"hi": 1.0}), 0.0)  # without abs, -1.5 <= 1.0

    def test_correlation_matrix_offdiagonal(self):
        # the synthetic project's case: |rho| <= 0.9 off the diagonal, rho12 = 0.95 gives d = 1 + 0.05/0.9
        spec = {"hi": 0.9, "abs": True, "elements": "offdiag"}
        ok = {"value": [[1.0, 0.5, 0.2], [0.5, 1.0, -0.3], [0.2, -0.3, 1.0]]}
        bad = {"value": [[1.0, 0.95, 0.2], [0.95, 1.0, -0.3], [0.2, -0.3, 1.0]]}
        self.assertWithin(ev("bound", "matrix", ok, spec), 0.0)
        e = ev("bound", "matrix", bad, spec)
        self.assertOutside(e, 1.0 + 0.05 / 0.9)
        self.assertEqual(e.ref_display, "bound |x| <= 0.9 (offdiag)")
        # the unit diagonal would violate the bound if it were included
        self.assertOutside(ev("bound", "matrix", ok, {"hi": 0.9, "abs": True}), 1.0 + 0.1 / 0.9)

    def test_vector_worst_element(self):
        e = ev("bound", "vector", {"value": [0.1, 2.0, 5.0]}, {"hi": 1.0})
        self.assertOutside(e, 1.0 + 4.0)
        self.assertIn("element 2", e.detail)

    def test_validation(self):
        valid("bound", "scalar", {"hi": 1})
        valid("bound", "matrix", {"lo": -1, "hi": 1, "abs": False, "elements": "diag"})
        for form_name, spec in [("scalar", {}), ("scalar", {"lo": 2, "hi": 1}), ("scalar", {"hi": "x"}), ("scalar", {"hi": 1, "abs": 1}),
                                ("vector", {"hi": 1, "elements": "diag"}), ("scalar", {"hi": 1, "elements": "other"}), ("scalar", {"hi": [1, 2]})]:
            with self.assertRaises(SpecError, msg=f"{form_name} {spec}"):
                valid("bound", form_name, spec)
        self.assertRejectsForm("bound", "sample", {"hi": 1})


class OrderingTests(Helpers):
    def test_lower_is_better(self):
        spec = {"other": "o", "better": "lower", "margin_nsigma": 1.0}
        V, U = {"o": 2.0}, {"o": 0.1}
        self.assertWithin(ev("ordering", "scalar", sc(1.0, 0.1), spec, V=V, U=U), 0.0)
        self.assertWithin(ev("ordering", "scalar", sc(2.0, 0.1), spec, V=V, U=U), 0.0)  # equal
        slightly = ev("ordering", "scalar", sc(2.1, 0.1), spec, V=V, U=U)  # worse by 0.1/0.1414 sigma
        self.assertWithin(slightly, 0.1 / math.sqrt(0.02))
        self.assertOutside(ev("ordering", "scalar", sc(2.5, 0.1), spec, V=V, U=U), 0.5 / math.sqrt(0.02))
        self.assertIncreasing([ev("ordering", "scalar", sc(x, 0.1), spec, V=V, U=U).d for x in (1.0, 2.0, 2.1, 2.3, 3.0)][1:])

    def test_higher_is_better_flips_the_sign(self):
        spec = {"other": "o", "better": "higher", "margin_nsigma": 1.0}
        V, U = {"o": 2.0}, {"o": 0.1}
        self.assertWithin(ev("ordering", "scalar", sc(3.0, 0.1), spec, V=V, U=U), 0.0)
        self.assertOutside(ev("ordering", "scalar", sc(1.0, 0.1), spec, V=V, U=U), 1.0 / math.sqrt(0.02))

    def test_margin_and_zero_uncertainty(self):
        V, U = {"o": 2.0}, {"o": 0.0}
        zero_margin = {"other": "o", "better": "lower", "margin_nsigma": 0}
        self.assertWithin(ev("ordering", "scalar", sc(1.0), zero_margin, V=V, U=U), 0.0)
        self.assertOutside(ev("ordering", "scalar", sc(2.1), zero_margin, V=V, U=U), INF)
        self.assertWithin(ev("ordering", "scalar", sc(2.0), zero_margin, V=V, U=U), 0.0)  # z = 0 when equal
        wide = {"other": "o", "better": "lower", "margin_nsigma": 3}
        self.assertOutside(ev("ordering", "scalar", sc(2.1), wide, V=V, U=U), INF)  # no uncertainty at all: z = -inf

    def test_other_must_be_a_scalar(self):
        with self.assertRaisesRegex(FormError, "scalars"):
            ev("ordering", "scalar", sc(1.0), {"other": "o", "better": "lower", "margin_nsigma": 1}, V={"o": np.array([1.0, 2.0])}, U={"o": np.zeros(2)})

    def test_validation(self):
        valid("ordering", "scalar", {"other": "o", "better": "lower", "margin_nsigma": 0})
        for spec in ({"other": "o", "better": "lower"}, {"other": "o", "margin_nsigma": 1}, {"other": "o", "better": "best", "margin_nsigma": 1},
                     {"better": "lower", "margin_nsigma": 1}, {"other": "o", "better": "lower", "margin_nsigma": -1}):
            with self.assertRaises(SpecError, msg=repr(spec)):
                valid("ordering", "scalar", spec)
        self.assertRejectsForm("ordering", "vector", {"other": "o", "better": "lower", "margin_nsigma": 1})


class ClosureTests(Helpers):
    def test_scalar_atol(self):
        spec = {"other": "y", "atol": 1e-6}
        V = {"y": 1.0}
        self.assertWithin(ev("closure", "scalar", sc(1.0), spec, V=V, U={"y": 0.0}), 0.0)
        self.assertWithin(ev("closure", "scalar", sc(1.0 + 0.5e-6), spec, V=V, U={"y": 0.0}), 0.5, places=6)
        self.assertOutside(ev("closure", "scalar", sc(1.0 + 2e-6), spec, V=V, U={"y": 0.0}), 2.0, places=6)
        self.assertIncreasing([ev("closure", "scalar", sc(1.0 + k * 1e-6), spec, V=V, U={"y": 0.0}).d for k in (0, 0.5, 1, 3)])

    def test_rtol(self):
        spec = {"other": "y", "rtol": 1e-3}
        self.assertWithin(ev("closure", "scalar", sc(100.05), spec, V={"y": 100.0}, U={"y": 0}), 0.5)
        self.assertOutside(ev("closure", "scalar", sc(100.5), spec, V={"y": 100.0}, U={"y": 0}), 5.0)

    def test_zero_over_zero_is_zero(self):
        spec = {"other": "y"}
        self.assertWithin(ev("closure", "scalar", sc(2.0), spec, V={"y": 2.0}, U={"y": 0}), 0.0)
        self.assertOutside(ev("closure", "scalar", sc(2.1), spec, V={"y": 2.0}, U={"y": 0}), INF)

    def test_vector_takes_the_worst_element(self):
        e = ev("closure", "vector", {"value": [1.0, 2.0, 3.3]}, {"other": "y", "atol": 0.1}, V={"y": np.array([1.0, 2.0, 3.0])}, U={"y": np.zeros(3)})
        self.assertOutside(e, 3.0)
        with self.assertRaisesRegex(FormError, "element"):
            ev("closure", "vector", {"value": [1.0]}, {"other": "y", "atol": 0.1}, V={"y": np.array([1.0, 2.0])}, U={"y": np.zeros(2)})

    def test_validation(self):
        valid("closure", "matrix", {"other": "y", "atol": 1e-9, "rtol": 1e-9})
        for spec in ({}, {"other": "y", "atol": -1}, {"other": "y", "rtol": "x"}, {"other": 3}, {"other": "y", "tol": 1}):
            with self.assertRaises(SpecError, msg=repr(spec)):
                valid("closure", "scalar", spec)
        self.assertRejectsForm("closure", "sample", {"other": "y"})


class StageConsistencyTests(Helpers):
    def test_atol_zero(self):
        spec = {"expect": 0, "atol": 0, "stages": ["raw", "selection"]}
        self.assertWithin(ev("stage_consistency", "scalar", sc(0.0), spec), 0.0)
        e = ev("stage_consistency", "scalar", sc(120.0), spec)
        self.assertOutside(e, INF)
        self.assertEqual(e.ref_display, "consistent across raw -> selection: = 0")

    def test_atol_positive_and_nonzero_expectation(self):
        spec = {"expect": 0, "atol": 0.5}
        self.assertWithin(ev("stage_consistency", "scalar", sc(0.25), spec), 0.5)
        self.assertOutside(ev("stage_consistency", "scalar", sc(2.0), spec), 4.0)
        self.assertIncreasing([ev("stage_consistency", "scalar", sc(x), spec).d for x in (0.0, 0.25, 0.5, 1.0, 3.0)])
        self.assertWithin(ev("stage_consistency", "scalar", sc(100.0), {"expect": 100, "atol": 0}), 0.0)

    def test_validation(self):
        valid("stage_consistency", "scalar", {"expect": 0, "atol": 0})
        for spec in ({"atol": 0}, {"expect": 0}, {"expect": "x", "atol": 0}, {"expect": 0, "atol": -1}, {"expect": 0, "atol": 0, "stages": "raw"}):
            with self.assertRaises((SpecError, FormError), msg=repr(spec)):
                valid("stage_consistency", "scalar", spec)
        self.assertRejectsForm("stage_consistency", "curve", {"expect": 0, "atol": 0})


class WorstElementTests(Helpers):
    """Step 1-11: for vector, curve and matrix expectations the detail names the worst element and its value against its limit."""

    def curve(self, ys, unc=None):
        return {"x_lo": list(range(len(ys))), "x_hi": list(range(1, len(ys) + 1)), "value": ys, "unc": unc}

    def test_band_on_a_curve_names_the_bin_with_its_edges_value_and_band(self):
        lo, hi = [80.0] * 10, [120.0] * 10
        ys = [100.0] * 10
        ys[7] = 151.9
        e = ev("band", "curve", self.curve(ys), {"lo": lo, "hi": hi})
        self.assertEqual(e.detail, "bin 7 [7, 8): 151.9 outside [80, 120]")
        self.assertOutside(e)

    def test_band_all_inside_names_the_element_closest_to_an_edge(self):
        e = ev("band", "curve", self.curve([100.0, 118.0, 100.0]), {"lo": [80.0] * 3, "hi": [120.0] * 3})
        self.assertEqual(e.detail, "closest to an edge, bin 1 [1, 2): 118 inside [80, 120]")
        self.assertWithin(e)

    def test_a_scalar_has_nothing_to_point_at(self):
        self.assertEqual(ev("band", "scalar", sc(10.6), {"lo": 9.0, "hi": 11.0}).detail, "10.6 inside [9, 11]")
        self.assertEqual(ev("band", "scalar", sc(12.0), {"lo": 9.0, "hi": 11.0}).detail, "12 outside [9, 11]")
        self.assertEqual(ev("bound", "scalar", sc(1.5), {"hi": 1.0}).detail, "x = 1.5 > 1 (bound)")
        self.assertEqual(ev("bound", "scalar", sc(-3.0), {"lo": -2.0, "hi": 5.0}).detail, "x = -3 < -2 (bound)")

    def test_band_on_a_vector_and_a_matrix_use_the_symbol_when_there_is_one(self):
        e = ev("band", "vector", {"value": [1.0, 9.0, 2.0]}, {"lo": 0.0, "hi": 5.0}, symbol="θ")
        self.assertEqual(e.detail, "θ[1]: 9 outside [0, 5]")
        e = ev("band", "vector", {"value": [1.0, 9.0, 2.0]}, {"lo": 0.0, "hi": 5.0})
        self.assertEqual(e.detail, "element 1: 9 outside [0, 5]")
        m = {"value": [[1.0, 0.5], [3.0, 1.0]]}
        e = ev("band", "matrix", m, {"lo": -1.0, "hi": 1.0, "elements": "offdiag"}, symbol="ρ")
        self.assertEqual(e.detail, "ρ[1,0]: 3 outside [-1, 1]")

    def test_bound_on_a_correlation_matrix_gives_the_example_of_the_step_file(self):
        corr = {"value": [[1.0, 0.95, 0.2], [0.95, 1.0, -0.3], [0.2, -0.3, 1.0]]}
        spec = {"hi": 0.9, "abs": True, "elements": "offdiag"}
        e = ev("bound", "matrix", corr, spec, symbol="ρ")
        self.assertEqual(e.detail, "ρ[0,1] = 0.95 > 0.9 (off-diagonal bound)")  # the first of the two equal violations
        self.assertEqual(ev("bound", "matrix", corr, spec).detail, "element [0,1] = 0.95 > 0.9 (off-diagonal bound)")
        neg = {"value": [[1.0, 0.1, -0.95], [0.1, 1.0, 0.0], [-0.95, 0.0, 1.0]]}
        self.assertEqual(ev("bound", "matrix", neg, spec, symbol="ρ").detail, "ρ[0,2] = -0.95 (|x| = 0.95) > 0.9 (off-diagonal bound)")
        # the diagonal bound and an all-elements bound say what they are
        diag = ev("bound", "matrix", {"value": [[1.5, 0.0], [0.0, 1.0]]}, {"hi": 1.0, "elements": "diag"}, symbol="σ")
        self.assertEqual(diag.detail, "σ[0,0] = 1.5 > 1 (diagonal bound)")
        self.assertEqual(ev("bound", "matrix", {"value": [[1.5, 0.0], [0.0, 1.0]]}, {"hi": 1.0}).detail, "element [0,0] = 1.5 > 1 (bound)")

    def test_bound_with_nothing_violated(self):
        ok = {"value": [[1.0, 0.5], [0.5, 1.0]]}
        e = ev("bound", "matrix", ok, {"hi": 0.9, "abs": True, "elements": "offdiag"})
        self.assertEqual(e.detail, "every selected element satisfies |x| <= 0.9 (offdiag)")

    def test_chi_square_references_name_the_bin_with_the_largest_pull(self):
        ref = self.curve([10.0, 10.0, 10.0, 10.0], [1.0] * 4)
        now = self.curve([10.0, 11.0, 13.0, 10.0], [1.0] * 4)  # deltas 0, 1, 3, 0 over sqrt(2): pulls 0, 0.71, 2.12, 0
        e = ev("reference", "curve", now, {"ref": ref, "tolerance": {"chi2ndf_max": 2}})
        self.assertIn("largest |pull| at bin 2 [2, 3): +2.12", e.detail)
        below = self.curve([10.0, 4.0, 10.0, 10.0], [1.0] * 4)
        self.assertIn("largest |pull| at bin 1 [1, 2): -4.24", ev("reference", "curve", below, {"ref": ref, "tolerance": {"chi2ndf_max": 2}}).detail)
        v = ev("reference", "vector", {"value": [1.0, 2.0, 9.0], "unc": [0.1] * 3}, {"ref": {"value": [1.0, 2.0, 3.0], "unc": [0.1] * 3}, "tolerance": {"chi2ndf_max": 2}}, symbol="θ")
        self.assertIn("largest |pull| at θ[2]: +42.43", v.detail)

    def test_chi_square_pull_with_a_zero_variance_component_that_moved(self):
        e = ev("reference", "vector", {"value": [1.0, 5.0]}, {"ref": {"value": [1.0, 2.0]}, "tolerance": {"chi2ndf_max": 2}})
        self.assertIn("largest |pull| at element 1: +inf", e.detail)

    def test_shape_and_null_on_a_curve_name_the_largest_pull(self):
        ref = self.curve([10.0] * 4, [1.0] * 4)
        e = ev("shape", "curve", self.curve([10.0, 10.0, 10.0, 30.0], [1.0] * 4), {"ref": ref, "p_min": 0.01})
        self.assertIn("largest |pull| at bin 3 [3, 4): +14.14", e.detail)
        e = ev("null", "curve", self.curve([0.1, 0.2, 5.0, 0.1], [1.0] * 4), {"p_min": 0.01})
        self.assertIn("largest |pull| at bin 2 [2, 3): +5.00", e.detail)
        e = ev("null", "vector", {"value": [0.1, -6.0], "unc": [1.0, 1.0]}, {"p_min": 0.01})
        self.assertIn("largest |pull| at element 1: -6.00", e.detail)

    def test_the_other_array_kinds_name_their_worst_element_too(self):
        e = ev("equality", "vector", {"value": [1.0, 2.0, 9.0]}, {"other": "b", "tolerance": {"abs": 0.5}}, V={"b": np.array([1.0, 2.0, 3.0])}, U={"b": np.zeros(3)})
        self.assertTrue(e.detail.startswith("element 2: x = 9, ref = 3;"), e.detail)
        e = ev("closure", "vector", {"value": [1.0, 2.0, 3.3]}, {"other": "y", "atol": 0.1}, V={"y": np.array([1.0, 2.0, 3.0])}, U={"y": np.zeros(3)})
        self.assertTrue(e.detail.startswith("element 2: max |x - y|"), e.detail)
        e = ev("reference", "curve", self.curve([10.0, 10.0, 25.0]), {"ref": self.curve([10.0, 10.0, 10.0]), "tolerance": {"abs": 5.0}})
        self.assertTrue(e.detail.startswith("bin 2 [2, 3): x = 25, ref = 10;"), e.detail)

    def test_the_context_symbol_defaults_to_none(self):
        self.assertIsNone(ExpectCtx().symbol)


class ReferencesTests(unittest.TestCase):
    def test_parameter_and_product_references(self):
        spec = {"kind": "relation", "expr": "V['a'] * U['b'] + P['skim']['rows']", "unc_expr": "U['c']"}
        self.assertEqual(references(spec), {"a", "b", "c"})
        self.assertEqual(product_references(spec), {"skim"})
        self.assertEqual(references({"kind": "equality", "other": "z"}), {"z"})
        self.assertEqual(references({"kind": "band", "lo": 0, "hi": 1}), set())


class OpenRegistryTests(Helpers):
    def test_a_project_local_kind_works_through_the_same_contract(self):
        with registry.scope("test-open-kinds"):

            @registry.register_kind("subset_of_test", forms=["scalar"])
            def subset_of_test(form, value, spec, ctx):
                return Expect(within=True, d=0.0, detail="ok", ref_display="subset")

        try:
            info = registry.get_kind("subset_of_test", "test-open-kinds")
            self.assertEqual(info.func(registry.get_form("scalar"), sc(1), {}, ExpectCtx()).ref_display, "subset")
            validate_expectation(dict(PROV, kind="subset_of_test"), info, registry.get_form("scalar"))
            with self.assertRaises(SpecError):
                validate_expectation(dict(PROV, kind="subset_of_test"), info, registry.get_form("vector"))
        finally:
            registry.clear_scope("test-open-kinds")


if __name__ == "__main__":
    unittest.main()
