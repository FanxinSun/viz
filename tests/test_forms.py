import io as _io
import math
import unittest
import zipfile

import numpy as np

from common import TempCase

from vizkit import registry
from vizkit.errors import FormError, SpecError
from vizkit.forms import Change
from vizkit.forms.base import chi2_ndf, p_from_nsigma
from vizkit.forms.sample import two_sample_p

INF = math.inf


def form(name):
    import vizkit.forms  # noqa: F401  (registers the built-ins)

    return registry.get_form(name)


def sc(value, unc=0.0):
    return {"value": value, "unc": unc}


class RegistrationTests(unittest.TestCase):
    def test_the_five_builtin_forms_are_registered(self):
        for name in ("scalar", "vector", "curve", "matrix", "sample"):
            self.assertEqual(form(name).name, name)

    def test_p_from_nsigma(self):
        self.assertAlmostEqual(p_from_nsigma(1), 0.31731050786291404, places=12)
        self.assertAlmostEqual(p_from_nsigma(3), 0.0026997960632601866, places=12)


class ScalarTests(unittest.TestCase):
    def setUp(self):
        self.f = form("scalar")

    # ---- nsigma
    def test_nsigma_significant_and_not(self):
        c = self.f.change(sc(1.0, 0.1), sc(2.0, 0.1), {"nsigma": 3})
        self.assertIsInstance(c, Change)
        self.assertTrue(c.significant)
        self.assertEqual(c.stat_kind, "z")
        self.assertAlmostEqual(c.statistic, 1.0 / math.sqrt(0.02), places=9)
        self.assertEqual(c.direction, 1)
        c = self.f.change(sc(1.0, 0.1), sc(1.1, 0.1), {"nsigma": 3})
        self.assertFalse(c.significant)
        self.assertEqual(c.direction, 1)

    def test_nsigma_threshold_is_inclusive(self):
        # variance 9, delta 9 -> z is exactly 3
        self.assertTrue(self.f.change(sc(0.0, 3.0), sc(9.0, 0.0), {"nsigma": 3}).significant)
        self.assertFalse(self.f.change(sc(0.0, 3.0), sc(8.9, 0.0), {"nsigma": 3}).significant)

    def test_nsigma_negative_direction(self):
        c = self.f.change(sc(2.0, 0.1), sc(1.0, 0.1), {"nsigma": 3})
        self.assertTrue(c.significant)
        self.assertEqual(c.direction, -1)

    def test_nsigma_zero_variance_edges(self):
        same = self.f.change(sc(1.0), sc(1.0), {"nsigma": 3})
        self.assertFalse(same.significant)
        self.assertEqual((same.statistic, same.direction), (0.0, 0))
        moved = self.f.change(sc(1.0), sc(1.0001), {"nsigma": 3})
        self.assertTrue(moved.significant)
        self.assertEqual(moved.statistic, INF)
        # variance on one side only is a normal case
        self.assertAlmostEqual(self.f.change(sc(1.0, 0.5), sc(2.0, 0.0), {"nsigma": 3}).statistic, 2.0, places=12)
        # a change beyond 1e-12 relative is a change, below it is not
        self.assertFalse(self.f.change(sc(1.0), sc(1.0 + 1e-14), {"nsigma": 3}).significant)

    # ---- abs
    def test_abs(self):
        self.assertTrue(self.f.change(sc(1.0), sc(1.5), {"abs": 0.5}).significant)  # inclusive
        self.assertTrue(self.f.change(sc(1.0), sc(0.2), {"abs": 0.5}).significant)
        c = self.f.change(sc(1.0), sc(1.49), {"abs": 0.5})
        self.assertFalse(c.significant)
        self.assertEqual(c.stat_kind, "abs")
        self.assertFalse(self.f.change(sc(1.0), sc(1.0), {"abs": 0.5}).significant)

    # ---- rel
    def test_rel(self):
        c = self.f.change(sc(2.0), sc(2.2), {"rel": 0.05})
        self.assertTrue(c.significant)
        self.assertEqual(c.stat_kind, "rel")
        self.assertAlmostEqual(c.statistic, 0.1)
        self.assertFalse(self.f.change(sc(2.0), sc(2.02), {"rel": 0.05}).significant)
        self.assertTrue(self.f.change(sc(2.0), sc(1.0), {"rel": 0.05}).significant)

    def test_rel_zero_previous(self):
        self.assertFalse(self.f.change(sc(0.0), sc(0.0), {"rel": 0.05}).significant)
        c = self.f.change(sc(0.0), sc(1.0), {"rel": 0.05})
        self.assertTrue(c.significant)
        self.assertEqual(c.statistic, INF)

    # ---- any_change
    def test_any_change(self):
        self.assertFalse(self.f.change(sc(1.0), sc(1.0), {"any_change": True}).significant)
        self.assertTrue(self.f.change(sc(1.0), sc(1.0 + 1e-9), {"any_change": True}).significant)
        self.assertFalse(self.f.change(sc(1.0), sc(1.0 + 1e-13), {"any_change": True}).significant)
        self.assertTrue(self.f.change(sc(0.0), sc(1e-30), {"any_change": True}).significant)

    # ---- rules
    def test_rule_validation(self):
        for good in ({"nsigma": 3}, {"abs": 0.1}, {"rel": 0.05}, {"any_change": True}):
            self.f.check_rule(good)
        for bad in ({}, None, {"nsigma": 3, "abs": 1}, {"test": "ks", "nsigma": 3}, {"nsigma": 0}, {"nsigma": -1},
                    {"abs": "x"}, {"any_change": False}, {"sigma": 3}):
            with self.assertRaises(SpecError, msg=repr(bad)):
                self.f.check_rule(bad)
        with self.assertRaises(SpecError):
            self.f.change(sc(1.0), sc(2.0), {"test": "ks", "nsigma": 3})

    # ---- values
    def test_validate(self):
        self.f.validate({"value": 1.0})
        self.f.validate({"value": 1, "unc": 0})
        for bad in (1.0, {}, {"value": True}, {"value": "1"}, {"value": float("nan")}, {"value": float("inf")},
                    {"value": 1.0, "unc": -0.1}, {"value": 1.0, "unc": float("nan")}, {"value": 1.0, "extra": 1}, {"unc": 1.0}):
            with self.assertRaises(FormError, msg=repr(bad)):
                self.f.validate(bad)

    def test_normalize_defaults_and_coerce(self):
        self.assertEqual(self.f.normalize({"value": 2}), {"value": 2.0, "unc": 0.0})
        self.assertEqual(self.f.normalize({"value": 2, "unc": None}), {"value": 2.0, "unc": 0.0})
        self.assertEqual(self.f.coerce(0.8), {"value": 0.8, "unc": 0.0})
        self.assertEqual(self.f.coerce({"value": 0.8, "unc": 0.05}), {"value": 0.8, "unc": 0.05})
        with self.assertRaises(FormError):
            self.f.coerce(True)

    def test_display_summary_views(self):
        self.assertEqual(self.f.display(sc(1.02, 0.05)), "1.02 ± 0.05")
        self.assertEqual(self.f.display(sc(1.5)), "1.5")
        self.assertEqual(self.f.display(sc(1234567.0, 0.5)), "1.235e+06 ± 0.5")
        self.assertEqual(self.f.summary(sc(1.02, 0.05)), 1.02)
        self.assertEqual(self.f.numeric(sc(1.02, 0.05)), 1.02)
        self.assertIsInstance(self.f.numeric(sc(1.02, 0.05)), float)
        self.assertEqual(self.f.uncertainty(sc(1.02, 0.05)), 0.05)

    def test_json_round_trip(self):
        v = sc(1.25, 0.5)
        self.assertEqual(self.f.from_json(self.f.to_json(v, None, "p"), None), v)


class VectorTests(unittest.TestCase):
    def setUp(self):
        self.f = form("vector")

    def vec(self, value, unc=None, cov=None):
        return {"value": value, "unc": unc, "cov": cov}

    def test_nsigma_with_diagonal_uncertainties(self):
        prev = self.vec([1, 2, 3], [0.1, 0.1, 0.1])
        c = self.f.change(prev, self.vec([1, 2, 4], [0.1, 0.1, 0.1]), {"nsigma": 3})
        self.assertTrue(c.significant)
        self.assertEqual(c.stat_kind, "chi2")
        self.assertAlmostEqual(c.statistic, 1.0 / 0.02, places=9)
        self.assertIsNone(c.direction)
        c = self.f.change(prev, self.vec([1.1, 2.1, 3.1], [0.1, 0.1, 0.1]), {"nsigma": 3})
        self.assertFalse(c.significant)
        self.assertAlmostEqual(c.statistic, 1.5, places=9)

    def test_nsigma_uses_the_full_covariance_when_given(self):
        cov = [[1.0, 0.9], [0.9, 1.0]]
        prev = self.vec([0.0, 0.0], cov=cov)
        now = lambda a, b: self.vec([a, b], cov=cov)  # noqa: E731
        along = self.f.change(prev, now(1.0, 1.0), {"nsigma": 3})
        across = self.f.change(prev, now(1.5, -1.5), {"nsigma": 3})
        self.assertAlmostEqual(along.statistic, 0.4 / 0.76, places=9)
        self.assertFalse(along.significant)
        self.assertAlmostEqual(across.statistic, 22.5, places=6)
        self.assertTrue(across.significant)

    def test_covariance_is_summed_and_mixed_with_diagonal_uncertainty(self):
        a = self.vec([0.0, 0.0], cov=[[1.0, 0.0], [0.0, 1.0]])
        b = self.vec([2.0, 0.0], unc=[1.0, 1.0])
        c = self.f.change(a, b, {"nsigma": 3})
        self.assertAlmostEqual(c.statistic, 4.0 / 2.0, places=9)

    def test_singular_covariance(self):
        cov = [[0.01, 0.01], [0.01, 0.01]]
        prev = self.vec([0.0, 0.0], cov=cov)
        along = self.f.change(prev, self.vec([1.0, 1.0], cov=cov), {"nsigma": 3})
        self.assertAlmostEqual(along.statistic, 2.0 / 0.04, places=6)  # only the (1,1) direction carries variance
        self.assertTrue(along.significant)
        across = self.f.change(prev, self.vec([1.0, -1.0], cov=cov), {"nsigma": 3})
        self.assertEqual(across.statistic, INF)  # a change in a direction with no variance
        self.assertTrue(across.significant)
        unchanged = self.f.change(prev, self.vec([0.0, 0.0], cov=cov), {"nsigma": 3})
        self.assertFalse(unchanged.significant)

    def test_zero_variance_components(self):
        prev = self.vec([1.0, 2.0], [0.0, 0.1])
        small = self.f.change(prev, self.vec([1.0, 2.05], [0.0, 0.1]), {"nsigma": 3})
        self.assertFalse(small.significant)
        self.assertAlmostEqual(small.statistic, 0.0025 / 0.02, places=9)  # the exact component adds nothing
        moved = self.f.change(prev, self.vec([1.5, 2.0], [0.0, 0.1]), {"nsigma": 3})
        self.assertTrue(moved.significant)
        self.assertEqual(moved.statistic, INF)

    def test_all_zero_variance(self):
        a = self.vec([1.0, 2.0])
        self.assertFalse(self.f.change(a, self.vec([1.0, 2.0]), {"nsigma": 3}).significant)
        c = self.f.change(a, self.vec([1.0, 2.5]), {"nsigma": 3})
        self.assertTrue(c.significant)
        self.assertEqual(c.statistic, INF)

    def test_chi2_ndf_degrees_of_freedom_skip_exact_components(self):
        chi2, ndf = chi2_ndf([0.0, 1.0, 0.0], var=[0.0, 1.0, 1.0])
        self.assertEqual((chi2, ndf), (1.0, 2))

    def test_abs_rel_any_change(self):
        prev = self.vec([1.0, 2.0, 4.0])
        c = self.f.change(prev, self.vec([1.0, 2.5, 4.0]), {"abs": 0.5})
        self.assertTrue(c.significant)
        self.assertEqual((c.stat_kind, c.statistic), ("abs", 0.5))
        self.assertFalse(self.f.change(prev, self.vec([1.0, 2.4, 4.0]), {"abs": 0.5}).significant)
        c = self.f.change(prev, self.vec([1.0, 2.0, 4.4]), {"rel": 0.1})
        self.assertTrue(c.significant)
        self.assertAlmostEqual(c.statistic, 0.1)
        self.assertFalse(self.f.change(prev, self.vec([1.0, 2.0, 4.2]), {"rel": 0.1}).significant)
        zero = self.vec([0.0, 1.0])
        self.assertEqual(self.f.change(zero, self.vec([0.5, 1.0]), {"rel": 0.1}).statistic, INF)
        self.assertEqual(self.f.change(zero, self.vec([0.0, 1.0]), {"rel": 0.1}).statistic, 0.0)
        c = self.f.change(prev, self.vec([1.0, 2.0, 4.0]), {"any_change": True})
        self.assertFalse(c.significant)
        c = self.f.change(prev, self.vec([1.0, 2.0, 4.1]), {"any_change": True})
        self.assertTrue(c.significant)
        self.assertEqual(c.statistic, 1.0)

    def test_different_lengths_are_incomparable(self):
        with self.assertRaisesRegex(FormError, "shapes differ"):
            self.f.change(self.vec([1, 2]), self.vec([1, 2, 3]), {"abs": 1})

    def test_validate(self):
        self.f.validate({"value": [1, 2]})
        bad_values = [
            {"value": []}, {"value": [[1, 2]]}, {"value": [1, "a"]}, {"value": [1, float("nan")]}, {"value": 1.0},
            {"value": [1, 2], "unc": [0.1]}, {"value": [1, 2], "unc": [0.1, -0.1]},
            {"value": [1, 2], "cov": [[1, 0]]}, {"value": [1, 2], "cov": [[1, 0.5], [0.2, 1]]},
            {"value": [1, 2], "cov": [[1, 2], [2, 1]]}, {"value": [1, 2], "extra": 0}, {}, [1, 2],
        ]
        for bad in bad_values:
            with self.assertRaises(FormError, msg=repr(bad)):
                self.f.validate(bad)

    def test_views_display_and_json(self):
        v = self.vec([1, 2, 3], [0.1, 0.2, 0.3])
        self.assertEqual(self.f.display(v), "vector[3]")
        self.assertIsNone(self.f.summary(v))
        np.testing.assert_allclose(self.f.numeric(v), [1, 2, 3])
        np.testing.assert_allclose(self.f.uncertainty(v), [0.1, 0.2, 0.3])
        np.testing.assert_allclose(self.f.uncertainty(self.vec([1, 2])), [0, 0])
        cov_only = self.vec([1, 2], cov=[[4.0, 0.0], [0.0, 9.0]])
        np.testing.assert_allclose(self.f.uncertainty(cov_only), [2, 3])
        j = self.f.to_json(v, None, "p")
        self.assertEqual(self.f.from_json(j, None), self.f.normalize(v))
        self.assertEqual(self.f.coerce([1, 2]), {"value": [1.0, 2.0], "unc": None, "cov": None})


class CurveTests(unittest.TestCase):
    def setUp(self):
        self.f = form("curve")
        self.edges = list(range(11))

    def curve(self, values, unc=None, lo=None, hi=None):
        lo = self.edges[:-1] if lo is None else lo
        hi = self.edges[1:] if hi is None else hi
        return {"x_lo": lo, "x_hi": hi, "value": values, "unc": unc}

    def test_nsigma_one_bin_moves(self):
        base = [10.0] * 10
        unc = [0.5] * 10
        moved = list(base)
        moved[6] = 14.0
        c = self.f.change(self.curve(base, unc), self.curve(moved, unc), {"nsigma": 3})
        self.assertTrue(c.significant)
        self.assertAlmostEqual(c.statistic, 16.0 / 0.5, places=9)
        wiggle = [v + 0.1 for v in base]
        self.assertFalse(self.f.change(self.curve(base, unc), self.curve(wiggle, unc), {"nsigma": 3}).significant)

    def test_the_other_rules(self):
        base = self.curve([10.0] * 10)
        moved = self.curve([10.0] * 9 + [12.0])
        self.assertTrue(self.f.change(base, moved, {"abs": 1.5}).significant)
        self.assertFalse(self.f.change(base, moved, {"abs": 2.5}).significant)
        self.assertTrue(self.f.change(base, moved, {"rel": 0.1}).significant)
        self.assertFalse(self.f.change(base, base, {"any_change": True}).significant)
        self.assertTrue(self.f.change(base, moved, {"any_change": True}).significant)

    def test_mismatched_binning_raises(self):
        base = self.curve([1.0] * 10)
        shifted = self.curve([1.0] * 10, lo=[x + 0.5 for x in self.edges[:-1]], hi=[x + 0.5 for x in self.edges[1:]])
        with self.assertRaisesRegex(FormError, "binning differs"):
            self.f.change(base, shifted, {"abs": 1})
        fewer = {"x_lo": self.edges[:-2], "x_hi": self.edges[1:-1], "value": [1.0] * 9, "unc": None}
        with self.assertRaisesRegex(FormError, "binning differs"):
            self.f.change(base, fewer, {"abs": 1})
        points = {"x": list(range(10)), "value": [1.0] * 10}
        with self.assertRaisesRegex(FormError, "binning differs"):
            self.f.change(base, points, {"abs": 1})
        # a wider last bin only
        wider = self.curve([1.0] * 10, hi=self.edges[1:-1] + [11])
        with self.assertRaisesRegex(FormError, "binning differs"):
            self.f.change(base, wider, {"abs": 1})

    def test_points_curves_compare_when_the_points_agree(self):
        a = {"x": [0.0, 1.0, 2.0], "value": [1.0, 2.0, 3.0], "unc": [0.1, 0.1, 0.1]}
        b = {"x": [0.0, 1.0, 2.0], "value": [1.0, 2.0, 5.0], "unc": [0.1, 0.1, 0.1]}
        self.assertTrue(self.f.change(a, b, {"nsigma": 3}).significant)
        c = {"x": [0.0, 1.0, 2.5], "value": [1.0, 2.0, 3.0]}
        with self.assertRaisesRegex(FormError, "binning differs"):
            self.f.change(a, c, {"abs": 1})

    def test_validate(self):
        self.f.validate(self.curve([1.0] * 10))
        self.f.validate({"x": [0, 1], "value": [1, 2]})
        bad = [
            {"value": [1, 2]},  # no axis
            {"x_lo": [0, 1], "value": [1, 2]},  # half of the edges
            {"x_lo": [0, 1], "x_hi": [1, 2], "x": [0, 1], "value": [1, 2]},  # both kinds of axis
            {"x_lo": [0, 1], "x_hi": [0, 2], "value": [1, 2]},  # x_hi must exceed x_lo
            {"x_lo": [0, 1], "x_hi": [1, 2, 3], "value": [1, 2]},  # length
            {"x": [0, 1], "value": [1, 2, 3]},
            {"x": [0, 1], "value": [1, 2], "unc": [1]},
            {"x": [0, 1], "x_lo": None, "value": [1, 2], "foo": 1},
            {"x_lo": [0, 1], "x_hi": [1, 2]},  # no values
        ]
        for b in bad:
            with self.assertRaises(FormError, msg=repr(b)):
                self.f.validate(b)

    def test_display_summary_json(self):
        c = self.curve([1.0] * 10, [0.1] * 10)
        self.assertEqual(self.f.display(c), "curve[10 bins]")
        self.assertEqual(self.f.display({"x": [0, 1, 2], "value": [1, 2, 3]}), "curve[3 points]")
        self.assertIsNone(self.f.summary(c))
        self.assertEqual(self.f.from_json(self.f.to_json(c, None, "p"), None), self.f.normalize(c))


class ChangeNamesWhereItMovedTests(unittest.TestCase):
    """The detail of a chi-square change names the element with the largest pull, so a changed curve or matrix says where."""

    def test_curve(self):
        f = form("curve")
        edges = {"x_lo": list(range(10)), "x_hi": list(range(1, 11))}
        base = dict(edges, value=[10.0] * 10, unc=[0.5] * 10)
        moved = dict(edges, value=[10.0] * 6 + [14.0] + [10.0] * 3, unc=[0.5] * 10)
        c = f.change(base, moved, {"nsigma": 3})
        self.assertIn("largest |pull| at bin 6 [6, 7): +5.66", c.detail)  # 4 / sqrt(0.5) = 5.66

    def test_vector_and_matrix(self):
        v = form("vector")
        c = v.change({"value": [1.0, 2.0, 3.0], "unc": [0.1] * 3}, {"value": [1.0, 2.0, 2.0], "unc": [0.1] * 3}, {"nsigma": 3})
        self.assertIn("largest |pull| at element 2: -7.07", c.detail)
        m = form("matrix")
        a = {"value": [[1.0, 0.5], [0.5, 1.0]], "unc": [[0.0, 0.02], [0.02, 0.0]]}
        b = {"value": [[1.0, 0.95], [0.5, 1.0]], "unc": [[0.0, 0.02], [0.02, 0.0]]}
        self.assertIn("largest |pull| at element [0,1]: +15.9", m.change(a, b, {"nsigma": 3}).detail)

    def test_nothing_is_named_when_nothing_changed_or_there_is_one_element(self):
        f = form("curve")
        same = {"x": [0, 1, 2], "value": [1.0, 2.0, 3.0], "unc": [0.1] * 3}
        self.assertNotIn("pull", f.change(same, same, {"nsigma": 3}).detail)
        one = form("vector")
        c = one.change({"value": [1.0], "unc": [0.1]}, {"value": [2.0], "unc": [0.1]}, {"nsigma": 3})
        self.assertIn("largest |pull|: +7.07", c.detail)  # a single element needs no name
        self.assertNotIn(" at ", c.detail.split("largest")[1])

    def test_a_zero_variance_component_that_moved_is_the_largest_pull(self):
        v = form("vector")
        c = v.change({"value": [1.0, 2.0]}, {"value": [1.0, 2.5]}, {"nsigma": 3})
        self.assertIn("largest |pull| at element 1: +inf", c.detail)


class MatrixTests(unittest.TestCase):
    def setUp(self):
        self.f = form("matrix")

    def mat(self, rows, unc=None):
        return {"value": rows, "unc": unc}

    def test_flattened_significance(self):
        eye = [[1, 0.5, 0.2], [0.5, 1, -0.3], [0.2, -0.3, 1]]
        unc = [[0, 0.02, 0.02], [0.02, 0, 0.02], [0.02, 0.02, 0]]
        moved = [[1, 0.95, 0.2], [0.95, 1, -0.3], [0.2, -0.3, 1]]
        c = self.f.change(self.mat(eye, unc), self.mat(moved, unc), {"nsigma": 3})
        self.assertTrue(c.significant)
        # two elements moved by 0.45 with variance 0.0008 each; the exact diagonal adds no degrees of freedom
        self.assertAlmostEqual(c.statistic, 2 * 0.45**2 / 0.0008, places=6)
        self.assertIn("ndf 6", c.detail)
        self.assertFalse(self.f.change(self.mat(eye, unc), self.mat(eye, unc), {"nsigma": 3}).significant)

    def test_abs_rel_any(self):
        a = self.mat([[1.0, 2.0], [3.0, 4.0]])
        b = self.mat([[1.0, 2.0], [3.0, 4.8]])
        self.assertTrue(self.f.change(a, b, {"abs": 0.5}).significant)
        self.assertFalse(self.f.change(a, b, {"abs": 1.0}).significant)
        self.assertTrue(self.f.change(a, b, {"rel": 0.1}).significant)
        self.assertFalse(self.f.change(a, b, {"rel": 0.3}).significant)
        self.assertTrue(self.f.change(a, b, {"any_change": True}).significant)
        self.assertFalse(self.f.change(a, a, {"any_change": True}).significant)

    def test_shape_mismatch(self):
        with self.assertRaisesRegex(FormError, "shapes differ"):
            self.f.change(self.mat([[1.0, 2.0], [3.0, 4.0]]), self.mat([[1.0, 2.0, 3.0]]), {"abs": 1})

    def test_validate_and_views(self):
        bad = [{"value": [1, 2, 3]}, {"value": [[1, 2], [3]]}, {"value": [[1, 2]], "unc": [[1]]},
               {"value": [[1, 2]], "unc": [[1, -1]]}, {"value": [[1, 2]], "cov": [[1]]}, {"value": [[float("nan")]]}]
        for b in bad:
            with self.assertRaises(FormError, msg=repr(b)):
                self.f.validate(b)
        m = self.mat([[1, 2, 3], [4, 5, 6]])
        self.assertEqual(self.f.display(m), "matrix 2×3")
        self.assertIsNone(self.f.summary(m))
        np.testing.assert_allclose(self.f.numeric(m), [[1, 2, 3], [4, 5, 6]])
        self.assertEqual(self.f.elements(m).shape, (2, 3))
        self.assertEqual(self.f.coerce([[1, 2], [3, 4]])["value"], [[1.0, 2.0], [3.0, 4.0]])
        self.assertEqual(self.f.from_json(self.f.to_json(m, None, "p"), None), self.f.normalize(m))


class SampleTests(TempCase):
    def setUp(self):
        super().setUp()
        self.f = form("sample")
        rng = np.random.default_rng(5)
        self.a = rng.normal(0.0, 1.0, 2000)
        self.b = rng.normal(0.0, 1.0, 2000)
        self.shifted = rng.normal(0.3, 1.0, 2000)

    def s(self, arr):
        return {"values": np.asarray(arr)}

    def test_ks_significant_and_not(self):
        same = self.f.change(self.s(self.a), self.s(self.b), {"test": "ks", "nsigma": 3})
        self.assertFalse(same.significant)
        self.assertEqual(same.stat_kind, "p_ks")
        self.assertGreater(same.statistic, 0.01)
        diff = self.f.change(self.s(self.a), self.s(self.shifted), {"test": "ks", "nsigma": 3})
        self.assertTrue(diff.significant)
        self.assertLess(diff.statistic, 1e-6)
        ident = self.f.change(self.s(self.a), self.s(self.a), {"test": "ks", "nsigma": 3})
        self.assertFalse(ident.significant)
        self.assertEqual(ident.statistic, 1.0)

    def test_ad_significant_and_not(self):
        diff = self.f.change(self.s(self.a), self.s(self.shifted), {"test": "ad", "nsigma": 3})
        self.assertTrue(diff.significant)
        self.assertEqual(diff.stat_kind, "p_ad")
        same = self.f.change(self.s(self.a), self.s(self.b), {"test": "ad", "nsigma": 3})
        self.assertFalse(same.significant)
        self.assertTrue(0.0 < same.statistic <= 0.25 + 1e-12)  # scipy's asymptotic p is capped at 0.25

    def test_order_does_not_matter(self):
        shuffled = np.random.default_rng(1).permutation(self.a)
        for rule in ({"test": "ks", "nsigma": 3}, {"any_change": True}):
            self.assertFalse(self.f.change(self.s(self.a), self.s(shuffled), rule).significant)

    def test_any_change(self):
        self.assertFalse(self.f.change(self.s(self.a), self.s(self.a.copy()), {"any_change": True}).significant)
        tweaked = self.a.copy()
        tweaked[10] += 1e-6
        c = self.f.change(self.s(self.a), self.s(tweaked), {"any_change": True})
        self.assertTrue(c.significant)
        self.assertEqual(c.statistic, 1.0)
        c = self.f.change(self.s(self.a), self.s(self.a[:-1]), {"any_change": True})
        self.assertTrue(c.significant)
        self.assertIn("sizes differ", c.detail)

    def test_rules(self):
        self.f.check_rule({"any_change": True})
        self.f.check_rule({"test": "ks", "nsigma": 3})
        self.f.check_rule({"test": "ad", "nsigma": 2.5})
        with self.assertRaisesRegex(SpecError, "requires a test"):
            self.f.check_rule({"nsigma": 3})
        for bad in ({"abs": 1}, {"rel": 0.1}, {"test": "ks"}, {"test": "t", "nsigma": 3}, {}, None):
            with self.assertRaises(SpecError, msg=repr(bad)):
                self.f.check_rule(bad)
        with self.assertRaises(SpecError):
            two_sample_p("t", self.a, self.b)

    def test_validate_display_views(self):
        for bad in (self.a, {"values": []}, {"values": [[1, 2]]}, {"values": [1, float("nan")]}, {"values": [1], "x": 1}):
            with self.assertRaises(FormError, msg=repr(bad)):
                self.f.validate(bad)
        self.assertEqual(self.f.display(self.s([1.0, 1.005, 1.004])), "sample n=3, mean 1.003")
        self.assertIsNone(self.f.summary(self.s(self.a)))
        self.assertEqual(self.f.numeric(self.s([1, 2, 3])).tolist(), [1, 2, 3])
        self.assertEqual(self.f.coerce([1, 2])["values"].tolist(), [1.0, 2.0])

    def test_serialisation_round_trip_with_sha256(self):
        j = self.f.to_json(self.s(self.a), self.tmp / "snap", "pt")
        self.assertEqual(set(j), {"n", "mean", "sidecar", "sha256"})
        self.assertEqual(j["n"], 2000)
        self.assertEqual(j["sidecar"], "pt.npz")
        path = self.tmp / "snap" / "pt.npz"
        from vizkit import io

        self.assertEqual(io.sha256_file(path), j["sha256"])
        back = self.f.from_json(j, self.tmp / "snap")
        np.testing.assert_array_equal(back["values"], self.a)
        # byte-identical when written again
        j2 = self.f.to_json(self.s(self.a), self.tmp / "snap2", "pt")
        self.assertEqual(j2["sha256"], j["sha256"])
        with zipfile.ZipFile(path) as z:
            self.assertEqual({i.date_time for i in z.infolist()}, {(1980, 1, 1, 0, 0, 0)})

    def test_altered_or_missing_sidecar_is_detected(self):
        j = self.f.to_json(self.s(self.a), self.tmp / "snap", "pt")
        other = self.f.to_json(self.s(self.b), self.tmp / "snap2", "pt")
        (self.tmp / "snap" / "pt.npz").write_bytes((self.tmp / "snap2" / "pt.npz").read_bytes())
        with self.assertRaisesRegex(FormError, "altered"):
            self.f.from_json(j, self.tmp / "snap")
        del other
        with self.assertRaisesRegex(FormError, "missing"):
            self.f.from_json(j, self.tmp / "nowhere")
        with self.assertRaises(FormError):
            self.f.from_json(j, None)
        with self.assertRaises(FormError):
            self.f.to_json(self.s(self.a), None, "pt")
        with self.assertRaises(FormError):
            self.f.from_json({"n": 1}, self.tmp)


if __name__ == "__main__":
    unittest.main()
