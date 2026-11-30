"""Step 2-2: residuals, pulls, the chi-square with and without a covariance, the runs test, region shares, the label, the stored
form, and the promotion of statistics to `res.<param>.<stat>` parameters."""

import json
import math
import os
import unittest
from unittest import mock

import numpy as np
from common import TempCase, load_all, make_project, write_file

from vizkit import build, io, iterations, residuals
from vizkit.errors import ReaderError, ValidationError
from vizkit.forms.base import chi2_ndf
from vizkit.registry import get_form

CURVE = get_form("curve")


def curve(y, unc=None, cov=None, lo=0.0, width=1.0):
    n = len(y)
    out = {"x_lo": [lo + i * width for i in range(n)], "x_hi": [lo + (i + 1) * width for i in range(n)], "value": list(map(float, y))}
    if unc is not None:
        out["unc"] = list(map(float, unc))
    if cov is not None:
        out["cov"] = np.asarray(cov, dtype=float).tolist()
    return CURVE.normalize(out)


def phi(z):
    return 0.5 * math.erfc(-z / math.sqrt(2.0))


class AsymmetricUncertaintyTests(unittest.TestCase):
    """Step 2-5: a curve may keep unc_lo and unc_hi (the downward and upward uncertainty) for drawing; comparisons use unc."""

    def test_the_curve_form_accepts_and_stores_them(self):
        v = CURVE.normalize({"x_lo": [0, 1], "x_hi": [1, 2], "value": [1.0, 2.0], "unc": [0.15, 0.3], "unc_lo": [0.1, 0.2], "unc_hi": [0.2, 0.4]})
        self.assertEqual((v["unc_lo"], v["unc_hi"]), ([0.1, 0.2], [0.2, 0.4]))
        self.assertEqual(CURVE.normalize(CURVE.from_json(CURVE.to_json(v, None, "c"), None)), v)  # a round trip through the snapshot
        self.assertNotIn("unc_lo", CURVE.normalize({"x": [1.0], "value": [1.0], "unc": [0.1]}))  # not added when absent
        el = CURVE.elements(v)
        np.testing.assert_allclose(el.unc, [0.15, 0.3])  # the comparators see the symmetric unc

    def test_they_come_as_a_pair_and_must_be_valid(self):
        from vizkit.errors import FormError

        base = {"x": [1.0, 2.0], "value": [1.0, 2.0], "unc": [0.1, 0.1]}
        for extra in ({"unc_lo": [0.1, 0.1]}, {"unc_hi": [0.1, 0.1]}, {"unc_lo": [0.1], "unc_hi": [0.1]}, {"unc_lo": [-0.1, 0.1], "unc_hi": [0.1, 0.1]}):
            with self.assertRaises(FormError, msg=str(extra)):
                CURVE.normalize(dict(base, **extra))

    def test_the_overlay_draws_them_as_an_asymmetric_error_bar(self):
        from vizkit.figures.f1_overlay import _yerr

        el = CURVE.elements(CURVE.normalize({"x": [1.0, 2.0], "value": [1.0, 2.0], "unc": [0.15, 0.3], "unc_lo": [0.1, 0.2], "unc_hi": [0.2, 0.4]}))
        value = {"unc_lo": [0.1, 0.2], "unc_hi": [0.2, 0.4]}
        np.testing.assert_allclose(_yerr(value, el), [[0.1, 0.2], [0.2, 0.4]])
        np.testing.assert_allclose(_yerr({}, el), [0.15, 0.3])  # no asymmetric fields: the symmetric one
        self.assertIsNone(_yerr(None, None))


class RunsTestTests(unittest.TestCase):
    def test_the_hand_computed_case_of_the_plan(self):
        # n = 20, n+ = n- = 10, R = 2: E = 11, Var = 2*100*180/(400*19), z = (2 - 11 + 0.5)/sqrt(Var), p = Phi(z)
        r = [1.0] * 10 + [-1.0] * 10
        res = residuals.runs_test(r)
        self.assertEqual((res["n_plus"], res["n_minus"], res["runs"]), (10, 10, 2))
        var = 2 * 100 * (2 * 100 - 20) / (20 * 20 * 19)
        self.assertAlmostEqual(var, 4.7368, places=3)
        z = (2 - 11 + 0.5) / math.sqrt(var)
        self.assertAlmostEqual(z, -3.9055, places=3)
        self.assertAlmostEqual(res["p"], phi(z), delta=1e-12)
        self.assertAlmostEqual(res["p"], 4.7e-5, delta=0.3e-5)  # "p ~ 5e-5"
        self.assertTrue(4e-5 < res["p"] < 6e-5)

    def test_a_random_sign_case(self):
        rng = np.random.default_rng(12345)
        r = rng.normal(size=40)
        res = residuals.runs_test(r)
        s = np.sign(r)
        n_plus, n_minus = int((s > 0).sum()), int((s < 0).sum())
        runs = 1 + int((s[1:] != s[:-1]).sum())
        self.assertEqual((res["n_plus"], res["n_minus"], res["runs"]), (n_plus, n_minus, runs))
        n = n_plus + n_minus
        mean = 2 * n_plus * n_minus / n + 1
        var = 2 * n_plus * n_minus * (2 * n_plus * n_minus - n) / (n * n * (n - 1))
        self.assertAlmostEqual(res["p"], phi((runs - mean + 0.5) / math.sqrt(var)), delta=1e-12)
        self.assertGreater(res["p"], 0.05)  # random signs: noise

    def test_alternating_signs_are_not_a_pattern_in_this_one_sided_test(self):
        res = residuals.runs_test([1, -1] * 10)
        self.assertEqual(res["runs"], 20)
        self.assertGreater(res["p"], 0.99)  # too many runs is the other tail: p is near 1

    def test_zeros_are_dropped(self):
        res = residuals.runs_test([1, 0, 1, 0, -1, -1, 0])
        self.assertEqual((res["n_plus"], res["n_minus"], res["runs"]), (2, 2, 2))

    def test_one_sign_only(self):
        res = residuals.runs_test([0.5] * 8)
        self.assertEqual((res["n_plus"], res["n_minus"], res["runs"]), (8, 0, 1))
        self.assertAlmostEqual(res["p"], 2.0 ** (1 - 8))  # n fair signs all agree
        self.assertAlmostEqual(residuals.runs_test([-1] * 5)["p"], 2.0 ** -4)

    def test_too_few_residuals_have_no_p(self):
        self.assertIsNone(residuals.runs_test([1.0])["p"])
        self.assertIsNone(residuals.runs_test([])["p"])
        self.assertIsNone(residuals.runs_test([0, 0, 0])["p"])
        self.assertEqual(residuals.runs_test([1.0, -1.0])["p"], 1.0)  # n+ = n- = 1: one possible split, no variance

    def test_p_falls_as_the_pattern_becomes_coherent(self):
        n = 30
        p_values = []
        for k in (15, 8, 4, 2):  # runs of length n/k
            r = np.concatenate([np.full(n // k, 1.0 if i % 2 == 0 else -1.0) for i in range(k)])[:n]
            p_values.append(residuals.runs_test(r)["p"])
        self.assertEqual(p_values, sorted(p_values, reverse=True))


class ResidualsAndPullsTests(unittest.TestCase):
    def test_without_a_covariance_the_pull_is_the_residual_over_the_combined_sigma(self):
        now = curve([10, 12, 9, 11.5], unc=[1, 1, 2, 0.5])
        ref = curve([10, 10, 10, 10], unc=[0, 1, 1.5, 0.5])
        res = residuals.compute(now, ref, CURVE)
        np.testing.assert_allclose(res.r, [0, 2, -1, 1.5])
        np.testing.assert_allclose(res.pulls, [0, 2 / math.sqrt(2), -1 / 2.5, 1.5 / math.sqrt(0.5)])
        np.testing.assert_allclose(res.pulls ** 2, [0, 2.0, 0.16, 4.5])
        self.assertAlmostEqual(res.chi2, 6.66)
        self.assertEqual(res.ndf, 4)
        self.assertAlmostEqual(res.chi2ndf, 1.665)
        self.assertEqual((res.max_pull_element, round(res.max_pull, 6), round(res.max_pull_signed, 6)), (3, round(1.5 / math.sqrt(0.5), 6), round(1.5 / math.sqrt(0.5), 6)))
        self.assertEqual(res.n_pull_gt3, 0)

    def test_the_largest_pull_keeps_its_sign_and_n_pull_gt3_counts_beyond_three(self):
        now = curve([10, 4, 10, 18], unc=[1, 1, 1, 1])
        ref = curve([10, 10, 10, 10], unc=[0, 0, 0, 0])
        res = residuals.compute(now, ref, CURVE)
        np.testing.assert_allclose(res.pulls, [0, -6, 0, 8])
        self.assertEqual((res.max_pull_element, res.max_pull, res.max_pull_signed, res.n_pull_gt3), (3, 8.0, 8.0, 2))
        flipped = residuals.compute(curve([10, 2, 10, 14], unc=[1] * 4), ref, CURVE)
        self.assertEqual((flipped.max_pull_element, flipped.max_pull, flipped.max_pull_signed), (1, 8.0, -8.0))

    def test_with_a_covariance_the_chi_square_is_r_cinv_r_and_the_pulls_are_decorrelated(self):
        rng = np.random.default_rng(7)
        a = rng.normal(size=(6, 6))
        cov = a @ a.T + 6 * np.eye(6)  # symmetric, positive definite
        ref = curve([5, 4, 6, 5, 7, 3], cov=cov / 2)
        now = curve([6, 3.5, 7, 4, 8, 2], cov=cov / 2)
        res = residuals.compute(now, ref, CURVE)
        r = np.array(now["value"]) - np.array(ref["value"])
        total = cov / 2 + cov / 2
        direct = float(r @ np.linalg.solve(total, r))  # a direct solve
        self.assertAlmostEqual(res.chi2, direct, places=9)
        self.assertAlmostEqual(float(np.sum(res.pulls ** 2)), direct, places=9)  # the decorrelated pulls carry the whole chi-square
        chol = np.linalg.cholesky(total)
        np.testing.assert_allclose(res.pulls, np.linalg.solve(chol, r), atol=1e-12)  # L^-1 r with C = L L^T
        self.assertEqual(res.ndf, 6)
        self.assertTrue(res.decorrelated)

    def test_a_diagonal_covariance_is_the_same_as_uncertainties(self):
        unc = [1.0, 2.0, 0.5]
        a = residuals.compute(curve([3, 4, 5], unc=unc), curve([2, 6, 5], unc=[0, 0, 0]), CURVE)
        b = residuals.compute(curve([3, 4, 5], cov=np.diag(np.square(unc))), curve([2, 6, 5], cov=np.zeros((3, 3))), CURVE)
        self.assertAlmostEqual(a.chi2, b.chi2)
        np.testing.assert_allclose(a.pulls, b.pulls, atol=1e-12)

    def test_a_singular_covariance_keeps_the_chi_square_and_shows_diagonal_pulls(self):
        cov = np.array([[1.0, 1.0], [1.0, 1.0]])  # rank one
        res = residuals.compute(curve([2.0, 2.0], cov=cov), curve([1.0, 1.0], cov=np.zeros((2, 2))), CURVE)
        chi2, ndf = chi2_ndf(np.array([1.0, 1.0]), cov=cov)
        self.assertAlmostEqual(res.chi2, chi2)
        self.assertEqual(res.ndf, ndf)
        self.assertFalse(res.decorrelated)
        np.testing.assert_allclose(res.pulls, [1.0, 1.0])  # r / sqrt(diag)

    def test_a_zero_variance_element_that_moved_makes_the_pull_and_chi_square_infinite(self):
        res = residuals.compute(curve([5.0, 3.0], unc=[0.0, 1.0]), curve([4.0, 3.0], unc=[0.0, 0.0]), CURVE)
        self.assertTrue(math.isinf(res.chi2))
        self.assertTrue(math.isinf(res.pulls[0]) and res.pulls[1] == 0)
        self.assertEqual((res.max_pull_element, res.n_pull_gt3), (0, 1))
        self.assertEqual(res.ndf, 1)  # the element without variance is not a degree of freedom
        stored = io.dumps_json(res.stored())  # an infinity is stored as the string "inf"
        self.assertEqual(json.loads(stored)["chi2"], "inf")
        self.assertEqual(json.loads(stored)["chi2ndf"], "inf")

    def test_a_different_binning_is_an_error(self):
        from vizkit.errors import FormError

        with self.assertRaises(FormError):
            residuals.compute(curve([1, 2, 3], unc=[1, 1, 1]), curve([1, 2], unc=[1, 1]), CURVE)

    def test_points_work_like_bins(self):
        now = CURVE.normalize({"x": [1.0, 2.0, 3.0], "value": [3.0, 4.0, 5.0], "unc": [1, 1, 1]})
        ref = CURVE.normalize({"x": [1.0, 2.0, 3.0], "value": [3.0, 3.0, 3.0], "unc": [0, 0, 0]})
        res = residuals.compute(now, ref, CURVE, regions={"early": [0, 2.5]})
        np.testing.assert_allclose(res.pulls, [0, 1, 2])
        np.testing.assert_allclose(res.positions, [1, 2, 3])
        self.assertAlmostEqual(res.shares["early"], 1 / 5)  # points at 1 and 2: 0 + 1 of 5


class SharesAndLabelTests(unittest.TestCase):
    def setUp(self):
        self.now = curve([12, 8, 11, 9, 14, 6, 10, 10], unc=[1] * 8)
        self.ref = curve([10] * 8, unc=[0] * 8)

    def test_shares_of_regions_that_tile_the_range_sum_to_one(self):
        res = residuals.compute(self.now, self.ref, CURVE, regions={"low": [0, 4], "high": [4, 8]})
        self.assertAlmostEqual(res.shares["low"] + res.shares["high"], 1.0)
        self.assertAlmostEqual(res.shares["low"], (4 + 4 + 1 + 1) / res.chi2)
        self.assertEqual(residuals.compute(self.now, self.ref, CURVE, regions={"a": [0, 3], "b": [3, 5], "c": [5, 8]}).shares.keys(), {"a", "b", "c"})

    def test_a_region_contains_the_elements_whose_centre_is_in_lo_hi_half_open(self):
        # bin centres are 0.5, 1.5, ...: [1.5, 3.5) holds the centres 1.5 and 2.5
        res = residuals.compute(self.now, self.ref, CURVE, regions={"mid": [1.5, 3.5]})
        self.assertAlmostEqual(res.shares["mid"], (4 + 1) / res.chi2)

    def test_regions_that_do_not_tile_leave_the_rest_unshared(self):
        res = residuals.compute(self.now, self.ref, CURVE, regions={"low": [0, 2], "gap": [3, 4]})
        self.assertLess(res.shares["low"] + res.shares["gap"], 1.0)

    def test_with_a_covariance_the_shares_use_the_decorrelated_pulls_and_still_sum_to_one(self):
        rng = np.random.default_rng(3)
        a = rng.normal(size=(8, 8))
        cov = a @ a.T + 8 * np.eye(8)
        now = curve([12, 8, 11, 9, 14, 6, 10, 10], cov=cov)
        ref = curve([10] * 8, cov=np.zeros((8, 8)))
        res = residuals.compute(now, ref, CURVE, regions={"low": [0, 4], "high": [4, 8]})
        self.assertAlmostEqual(res.shares["low"] + res.shares["high"], 1.0)

    def test_no_chi_square_means_no_share(self):
        res = residuals.compute(self.ref, self.ref, CURVE, regions={"all": [0, 8]})
        self.assertEqual(res.chi2, 0.0)
        self.assertIsNone(res.shares["all"])
        with self.assertRaisesRegex(ReaderError, "not defined"):
            res.stat("share.all")

    def test_mean_pulls_per_region(self):
        res = residuals.compute(self.now, self.ref, CURVE, regions={"low": [0, 4], "high": [4, 8]})
        self.assertAlmostEqual(res.mean_pulls["low"], (2 - 2 + 1 - 1) / 4)
        self.assertAlmostEqual(res.mean_pulls["high"], (4 - 4 + 0 + 0) / 4)

    def test_the_label_is_pattern_noise_or_not_classified(self):
        coherent = curve([13, 12, 12, 11, 9, 8, 8, 7], unc=[1] * 8)  # + + + + - - - -  (2 runs)
        res = residuals.compute(coherent, self.ref, CURVE, pattern_p=0.05)
        self.assertEqual((res.runs["runs"], res.label), (2, "pattern"))
        noisy = curve([12, 8, 11, 9, 14, 6, 10.5, 9.5], unc=[1] * 8)
        self.assertEqual(residuals.compute(noisy, self.ref, CURVE, pattern_p=0.05).label, "noise")
        self.assertEqual(residuals.compute(coherent, self.ref, CURVE).label, "not classified")  # no pattern_p: no label
        flat = residuals.compute(self.ref, self.ref, CURVE, pattern_p=0.05)
        self.assertEqual(flat.label, "not classified")  # no non-zero residual: no test

    def test_p_equal_to_pattern_p_is_noise(self):
        res = residuals.compute(curve([13, 12, 12, 11, 9, 8, 8, 7], unc=[1] * 8), self.ref, CURVE, pattern_p=0.05)
        again = residuals.compute(curve([13, 12, 12, 11, 9, 8, 8, 7], unc=[1] * 8), self.ref, CURVE, pattern_p=res.runs["p"])
        self.assertEqual(again.label, "noise")  # the label needs p < pattern_p

    def test_n_outside_counts_a_per_element_expectation(self):
        out = np.array([False, True, True, False, False, False, False, True])
        self.assertEqual(residuals.compute(self.now, self.ref, CURVE, outside=out).n_outside, 3)
        self.assertIsNone(residuals.compute(self.now, self.ref, CURVE).n_outside)


class StoredFormTests(unittest.TestCase):
    def test_the_stored_dict(self):
        res = residuals.compute(curve([12, 8, 11, 9], unc=[1] * 4), curve([10] * 4, unc=[0] * 4), CURVE, pattern_p=0.01,
                                regions={"low": [0, 2], "high": [2, 4]}, outside=np.array([True, False, False, False]))
        stored = res.stored()
        self.assertEqual(set(stored), {"chi2", "ndf", "chi2ndf", "max_pull", "max_pull_signed", "max_pull_element", "n_pull_gt3", "n_outside",
                                       "runs", "label", "pattern_p", "shares"})
        self.assertEqual(set(stored["runs"]), {"n_plus", "n_minus", "runs", "p"})
        self.assertEqual((stored["ndf"], stored["max_pull_element"], stored["n_outside"], stored["pattern_p"]), (4, 0, 1, 0.01))
        self.assertEqual(set(stored["shares"]), {"low", "high"})
        self.assertEqual(json.loads(io.dumps_json(stored)), stored)  # plain JSON

    def test_stats(self):
        res = residuals.compute(curve([12, 8, 11, 9], unc=[1] * 4), curve([10] * 4, unc=[0] * 4), CURVE, pattern_p=0.01,
                                regions={"low": [0, 2]})
        self.assertAlmostEqual(res.stat("chi2ndf"), res.chi2 / 4)
        self.assertAlmostEqual(res.stat("max_pull"), 2.0)
        self.assertEqual(res.stat("n_pull_gt3"), 0.0)
        self.assertAlmostEqual(res.stat("runs_p"), res.runs["p"])
        self.assertAlmostEqual(res.stat("share.low"), 8 / res.chi2)
        with self.assertRaisesRegex(ReaderError, "n_outside needs"):
            res.stat("n_outside")
        with self.assertRaisesRegex(ReaderError, "no region 'nope'"):
            res.stat("share.nope")
        with self.assertRaisesRegex(ReaderError, "unknown residual statistic"):
            res.stat("bogus")

    def test_split_id(self):
        self.assertEqual(residuals.split_id("res.model.chi2ndf"), ("model", "chi2ndf"))
        self.assertEqual(residuals.split_id("res.a.b.runs_p"), ("a.b", "runs_p"))
        self.assertEqual(residuals.split_id("res.model.share.low"), ("model", "share.low"))
        self.assertEqual(residuals.split_id("res.a.b.share.high.edge"), ("a.b", "share.high.edge"))
        for bad in ("model.chi2ndf", "res.chi2ndf", "res.model.nonsense"):
            with self.assertRaises(ReaderError, msg=bad):
                residuals.split_id(bad)


# ----------------------------------------------------------------------------------------------------------------------
# promotion, in a project

PROV = "source: test, set_on: '2026-11-10'"
REF_SPEC = "{reader: csv, source: ref.csv, x_lo: x_lo, x_hi: x_hi, y: y, unc: unc}"


def csv_text(ys, uncs=None):
    uncs = uncs or [1.0] * len(ys)
    return "x_lo,x_hi,y,unc\n" + "\n".join(f"{i},{i + 1},{y},{u}" for i, (y, u) in enumerate(zip(ys, uncs))) + "\n"


class ProjectCase(TempCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-10T09:00:00"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def make(self, watch, files):
        self.count = getattr(self, "count", 0) + 1
        self.root = make_project(self.tmp, f"proj{self.count}", watch=watch, files=files)
        self.project, self.products, self.watch = load_all(self.root)

    def build(self, iid="it1", close=False):
        write_file(self.root / "cfg" / f"{iid}.yaml", f"c: {iid}\n")
        iterations.open_iteration(self.project, f"hypothesis {iid}", iid=iid, watch=self.watch, config_files=[f"cfg/{iid}.yaml"])
        res = build.run_build(self.project, self.products, self.watch)
        if close:
            iterations.close_iteration(self.project, "done")
        return res

    @staticmethod
    def curve_entry(pid="c", kind="band", extra="", sig="{nsigma: 3}"):
        exp = {"band": f"{{kind: band, lo: 5, hi: 15, {PROV}}}",
               "reference": f"{{kind: reference, ref: {REF_SPEC}, tolerance: {{chi2ndf_max: 2}}, {PROV}}}",
               "reference_abs": f"{{kind: reference, ref: {REF_SPEC}, tolerance: {{abs: 1.5}}, {PROV}}}"}[kind]
        return (f"- id: {pid}\n  name: curve {pid}\n  form: curve\n  how: {{reader: csv, source: curve.csv, x_lo: x_lo, x_hi: x_hi, y: y, unc: unc}}\n"
                f"  expectation: {exp}\n  significance: {sig}\n" + extra)

    @staticmethod
    def promoted(pid, stat, kind="band", sig="{abs: 0.5}"):
        return (f"- id: res.{pid}.{stat}\n  name: {stat} of {pid}\n  form: scalar\n  how: {{reader: residual}}\n"
                f"  expectation: {{kind: watch}}\n" + (f"  significance: {sig}\n" if sig else ""))


class PromotionTests(ProjectCase):
    RES = "  residuals: {pattern_p: 0.05, regions: {low: [0, 4], high: [4, 8]}}\n"  # eight bins: R = 2 gives p = 0.028

    def files(self):
        return {"curve.csv": csv_text([13, 12, 12, 11, 9, 8, 8, 7]), "ref.csv": csv_text([10] * 8, [0.0] * 8)}

    def test_a_curve_with_residuals_stores_its_statistics_in_the_snapshot(self):
        self.make(self.curve_entry("c", "reference", self.RES), self.files())
        res = self.build()
        stored = res.snapshot["parameters"]["c"]["residuals"]
        self.assertEqual((stored["ndf"], stored["label"], stored["runs"]["runs"]), (8, "pattern", 2))
        self.assertAlmostEqual(stored["chi2"], 9 + 4 + 4 + 1 + 1 + 4 + 4 + 9)
        self.assertEqual(set(stored["shares"]), {"low", "high"})
        # the same dict is in the snapshot on disk, and read back through the Snapshot accessor
        iterations.close_iteration(self.project, "done")
        snap = iterations.load_snapshot(self.project, iterations.find_record(iterations.load_iterations(self.project), "it1"))
        self.assertEqual(snap.residuals("c"), stored)
        self.assertIsNone(snap.residuals("nothing"))

    def test_a_curve_without_a_residuals_block_has_none_stored(self):
        self.make(self.curve_entry("c", "band"), self.files())
        res = self.build()
        self.assertNotIn("residuals", res.snapshot["parameters"]["c"])

    def test_the_residuals_default_to_the_expectations_reference_curve(self):
        self.make(self.curve_entry("c", "reference", self.RES), self.files())
        item = self.build().gathered.items[0]
        np.testing.assert_allclose(item.residual.ref["value"], [10] * 8)
        self.assertIsNone(item.residual_error)

    def test_against_overrides_the_reference_and_a_band_curve_can_have_residuals(self):
        extra = f"  residuals: {{pattern_p: 0.05, against: {REF_SPEC}}}\n"
        self.make(self.curve_entry("c", "band", extra), self.files())
        item = self.build().gathered.items[0]
        self.assertEqual(item.residual.label, "pattern")
        # n_outside comes from the band [5, 15]: every value is inside
        self.assertEqual(item.residual.n_outside, 0)

    def test_n_outside_follows_a_per_element_expectation(self):
        extra = f"  residuals: {{pattern_p: 0.05, against: {REF_SPEC}}}\n"
        self.make(self.curve_entry("c", "band", extra).replace("hi: 15", "hi: 11.5"), self.files())
        item = self.build().gathered.items[0]
        self.assertEqual(item.residual.n_outside, 3)  # 13, 12, 12 are above 11.5

    def test_a_reference_with_chi2ndf_tolerance_is_not_per_element(self):
        self.make(self.curve_entry("c", "reference", self.RES), self.files())
        self.assertIsNone(self.build().gathered.items[0].residual.n_outside)
        self.make(self.curve_entry("c", "reference_abs", self.RES), self.files())
        self.assertEqual(self.build().gathered.items[0].residual.n_outside, 6)  # 13, 12, 12, 8, 8, 7 are farther than 1.5 from 10

    def test_every_promotable_statistic_becomes_a_scalar_parameter(self):
        stats = ["chi2ndf", "max_pull", "n_pull_gt3", "runs_p", "share.low", "share.high"]
        watch = self.curve_entry("c", "reference", self.RES) + "".join(self.promoted("c", s) for s in stats)
        self.make(watch, self.files())
        res = self.build()
        stored = res.snapshot["parameters"]["c"]["residuals"]
        got = {s: res.snapshot["parameters"][f"res.c.{s}"]["value"]["value"] for s in stats}
        self.assertAlmostEqual(got["chi2ndf"], stored["chi2"] / stored["ndf"])
        self.assertAlmostEqual(got["max_pull"], stored["max_pull"])
        self.assertEqual(got["n_pull_gt3"], stored["n_pull_gt3"])
        self.assertAlmostEqual(got["runs_p"], stored["runs"]["p"])
        self.assertAlmostEqual(got["share.low"], stored["shares"]["low"])
        self.assertAlmostEqual(got["share.high"], stored["shares"]["high"])
        for s in stats:  # a full parameter: its own verdict (no expectation yet: watch)
            self.assertEqual(res.snapshot["parameters"][f"res.c.{s}"]["form"], "scalar")
            self.assertEqual(res.snapshot["parameters"][f"res.c.{s}"]["verdict"], "watch")

    def test_n_outside_is_promoted_when_the_expectation_is_per_element(self):
        watch = self.curve_entry("c", "reference_abs", self.RES) + self.promoted("c", "n_outside")
        self.make(watch, self.files())
        self.assertEqual(self.build().snapshot["parameters"]["res.c.n_outside"]["value"]["value"], 6)

    def test_a_promoted_parameter_is_evaluated_after_its_parent_wherever_it_is_listed(self):
        watch = self.promoted("c", "chi2ndf") + self.curve_entry("c", "reference", self.RES)
        self.make(watch, self.files())
        self.assertEqual([p.id for p in self.watch.order()], ["c", "res.c.chi2ndf"])
        self.assertEqual(self.build().snapshot["parameters"]["res.c.chi2ndf"]["verdict"], "watch")

    def test_a_promoted_parameter_has_its_own_expectation_and_verdict(self):
        watch = self.curve_entry("c", "reference", self.RES.replace("[4, 8]", "[4, 20]").replace("pattern_p: 0.05", "pattern_p: 0.01")) + (
            "- id: res.c.runs_p\n  name: runs-test p\n  form: scalar\n  how: {reader: residual}\n"
            f"  expectation: {{kind: bound, lo: 0.01, {PROV}}}\n  significance: {{abs: 0.05}}\n")
        self.make(watch, {"curve.csv": csv_text([11] * 10 + [9] * 10), "ref.csv": csv_text([10] * 20, [0.0] * 20)})
        res = self.build()
        entry = res.snapshot["parameters"]["res.c.runs_p"]
        self.assertAlmostEqual(entry["value"]["value"], 4.7e-5, delta=0.4e-5)  # n = 20, n+ = n- = 10, R = 2
        self.assertEqual((entry["verdict"], entry["reason"]), ("unexpected", "outside_at_first"))  # p < the bound 0.01
        self.assertGreaterEqual(entry["d"], 1.2)
        self.assertEqual(res.snapshot["parameters"]["c"]["residuals"]["label"], "pattern")

    def test_an_expr_can_read_a_promoted_statistic(self):
        watch = self.curve_entry("c", "reference", self.RES) + self.promoted("c", "chi2ndf") + (
            "- id: twice\n  name: twice\n  form: scalar\n  how: {reader: expr, expr: \"2 * V['res.c.chi2ndf']\"}\n  expectation: {kind: watch}\n")
        self.make(watch, self.files())
        values = self.build().snapshot["parameters"]
        self.assertAlmostEqual(values["twice"]["value"]["value"], 2 * values["res.c.chi2ndf"]["value"]["value"])

    def test_a_curve_without_a_value_gives_unknown_statistics_that_say_why(self):
        watch = self.curve_entry("c", "reference", self.RES) + self.promoted("c", "chi2ndf")
        self.make(watch, {"ref.csv": csv_text([10] * 8, [0.0] * 8)})  # no curve.csv
        res = self.build()
        entry = res.snapshot["parameters"]["res.c.chi2ndf"]
        self.assertEqual((entry["verdict"], entry["reason"]), ("unknown", "extract_failed"))
        self.assertIn("has no value", entry["detail"])

    def test_residuals_that_cannot_be_computed_are_reported_and_the_build_goes_on(self):
        watch = self.curve_entry("c", "reference", self.RES) + self.promoted("c", "chi2ndf")
        files = {"curve.csv": csv_text([13, 12, 12, 11, 9, 8, 8, 7]), "ref.csv": csv_text([10] * 6, [0.0] * 6)}  # another binning
        self.make(watch, files)
        res = self.build()
        item = res.gathered.items[0]
        self.assertIsNone(item.residual)
        self.assertIn("reference", item.residual_error)
        entry = res.snapshot["parameters"]["res.c.chi2ndf"]
        self.assertEqual(entry["verdict"], "unknown")
        self.assertIn("residuals of 'c' are not available", entry["detail"])
        self.assertEqual(res.snapshot["parameters"]["c"]["verdict"], "unknown")  # its expectation fails on the binning too

    def test_stat_that_is_not_defined_is_unknown(self):
        watch = self.curve_entry("c", "reference", self.RES) + self.promoted("c", "n_outside")  # chi2ndf_max: not per element
        self.make(watch, self.files())
        entry = self.build().snapshot["parameters"]["res.c.n_outside"]
        self.assertEqual(entry["verdict"], "unknown")
        self.assertIn("n_outside needs", entry["detail"])

    def test_validation_names_file_item_and_field(self):
        base = self.curve_entry("c", "reference", self.RES)
        for watch, needle in (
            (self.curve_entry("c", "reference") + self.promoted("c", "chi2ndf"), "no residuals block"),  # the curve has none
            (base + self.promoted("c", "share.nowhere"), "declares no region 'nowhere'"),
            (base + self.promoted("zzz", "chi2ndf"), "'zzz', which is not in the watch list"),
            (base + self.promoted("c", "bogus"), "unknown residual statistic"),
            (self.curve_entry("c", "band", "  residuals: {pattern_p: 0.01}\n"), "needs a reference"),
            (self.curve_entry("c", "reference", "  residuals: {regions: {bad: [5, 1]}}\n"), "lo < hi"),
            (self.curve_entry("c", "reference", "  residuals: {pattern_p: 1.5}\n"), "pattern_p"),
            (self.curve_entry("c", "reference", "  residuals: {surprise: 1}\n"), "surprise"),
        ):
            self.root = make_project(self.tmp, "v", watch=watch, files=self.files())
            with self.assertRaises(ValidationError, msg=needle) as cm:
                load_all(self.root)
            self.assertIn("watch.yaml", str(cm.exception))
            self.assertIn(needle, str(cm.exception))
            import shutil

            shutil.rmtree(self.root)

    def test_a_promoted_statistic_on_a_non_scalar_form_is_rejected(self):
        watch = self.curve_entry("c", "reference", self.RES) + (
            "- id: res.c.chi2ndf\n  name: x\n  form: vector\n  how: {reader: residual}\n  expectation: {kind: watch}\n")
        self.root = make_project(self.tmp, "v", watch=watch, files=self.files())
        with self.assertRaisesRegex(ValidationError, "gives scalar"):
            load_all(self.root)

    def test_of_and_stat_can_be_given_explicitly(self):
        watch = self.curve_entry("c", "reference", self.RES) + (
            "- id: how_bad\n  name: how bad\n  form: scalar\n  how: {reader: residual, of: c, stat: max_pull}\n  expectation: {kind: watch}\n")
        self.make(watch, self.files())
        values = self.build().snapshot["parameters"]
        self.assertAlmostEqual(values["how_bad"]["value"]["value"], values["c"]["residuals"]["max_pull"])

    def test_the_snapshot_of_a_later_iteration_compares_residuals_only_through_their_values(self):
        watch = self.curve_entry("c", "reference", self.RES) + (
            "- id: res.c.chi2ndf\n  name: chi2/ndf\n  form: scalar\n  how: {reader: residual}\n"
            f"  expectation: {{kind: bound, lo: 0, hi: 100, {PROV}}}\n  significance: {{abs: 0.5}}\n")
        self.make(watch, self.files())
        self.build("it1", close=True)
        write_file(self.root / "curve.csv", csv_text([13, 12, 12, 11, 9, 8, 8, 7]))
        res = self.build("it2")
        entry = res.snapshot["parameters"]["res.c.chi2ndf"]
        self.assertEqual((entry["verdict"], entry["reason"], entry["prev_iteration"]), ("as_expected", "within_no_change", "it1"))
        self.assertIn("residuals", res.snapshot["parameters"]["c"])  # stored again at it2


class GeometryTests(ProjectCase):
    def test_band_geometry(self):
        self.make(self.curve_entry("c", "band"), {"curve.csv": csv_text([4, 10, 16, 12, 5])})
        geom = self.build().gathered.items[0].expect.geometry
        self.assertEqual(geom["kind"], "band")
        np.testing.assert_allclose(geom["lo"], [5] * 5)
        np.testing.assert_allclose(geom["hi"], [15] * 5)
        self.assertEqual(geom["outside"].tolist(), [True, False, True, False, False])
        self.assertIsNone(geom["ref"])
        self.assertTrue(geom["selected"].all())

    def test_reference_geometry_with_an_abs_tolerance(self):
        self.make(self.curve_entry("c", "reference_abs"), {"curve.csv": csv_text([10, 12, 8, 10.5]), "ref.csv": csv_text([10, 10, 10, 10], [0.5] * 4)})
        geom = self.build().gathered.items[0].expect.geometry
        self.assertEqual(geom["kind"], "reference")
        np.testing.assert_allclose(geom["ref"]["value"], [10] * 4)
        np.testing.assert_allclose(geom["halfwidth"], [1.5] * 4)
        np.testing.assert_allclose(geom["lo"], [8.5] * 4)
        np.testing.assert_allclose(geom["hi"], [11.5] * 4)
        self.assertEqual(geom["outside"].tolist(), [False, True, True, False])  # |12-10| and |8-10| exceed 1.5
        self.assertEqual(np.round(geom["d_elements"], 6).tolist(), [0.0, round(2 / 1.5, 6), round(2 / 1.5, 6), round(0.5 / 1.5, 6)])

    def test_reference_geometry_with_a_chi_square_tolerance_has_no_band_and_nothing_outside_per_element(self):
        self.make(self.curve_entry("c", "reference"), {"curve.csv": csv_text([10, 12, 8, 10.5]), "ref.csv": csv_text([10, 10, 10, 10], [0.5] * 4)})
        geom = self.build().gathered.items[0].expect.geometry
        self.assertIsNone(geom["lo"])
        self.assertIsNone(geom["outside"])
        self.assertIsNotNone(geom["ref"])

    def test_nsigma_and_rel_tolerances_give_their_own_half_widths(self):
        ref = {"curve.csv": csv_text([10, 12], [1, 1]), "ref.csv": csv_text([10, 10], [1, 1])}
        for tol, expected in (("{nsigma: 2}", [2 * math.sqrt(2)] * 2), ("{rel: 0.1}", [1.0, 1.0])):
            self.make(self.curve_entry("c", "reference_abs").replace("{abs: 1.5}", tol), ref)
            geom = self.build().gathered.items[0].expect.geometry
            np.testing.assert_allclose(geom["halfwidth"], expected)

    def test_bound_geometry(self):
        watch = ("- id: m\n  name: m\n  form: vector\n  how: {reader: csv, source: v.csv, column: y, unc: unc}\n"
                 f"  expectation: {{kind: bound, hi: 0.9, abs: true, {PROV}}}\n  significance: {{nsigma: 3}}\n")
        self.make(watch, {"v.csv": "y,unc\n0.5,0.01\n-0.95,0.01\n0.2,0.01\n"})
        geom = self.build().gathered.items[0].expect.geometry
        self.assertEqual((geom["kind"], geom["hi"], geom["lo"], geom["abs"]), ("bound", 0.9, None, True))
        self.assertEqual(geom["outside"].tolist(), [False, True, False])

    def test_shape_geometry_carries_the_reference(self):
        watch = (f"- id: s\n  name: s\n  form: curve\n  how: {{reader: csv, source: curve.csv, x_lo: x_lo, x_hi: x_hi, y: y, unc: unc}}\n"
                 f"  expectation: {{kind: shape, ref: {REF_SPEC}, p_min: 0.01, {PROV}}}\n  significance: {{nsigma: 3}}\n")
        self.make(watch, {"curve.csv": csv_text([10, 11, 9]), "ref.csv": csv_text([10, 10, 10])})
        geom = self.build().gathered.items[0].expect.geometry
        self.assertEqual(geom["kind"], "shape")
        np.testing.assert_allclose(geom["ref"]["value"], [10, 10, 10])
        self.assertIsNone(geom["outside"])

    def test_kinds_without_a_geometry_leave_it_out(self):
        watch = (f"- id: x\n  name: x\n  form: scalar\n  how: {{reader: json, source: m.json, value: x.value, unc: x.unc}}\n"
                 f"  expectation: {{kind: direction, better: lower, {PROV}}}\n  significance: {{abs: 0.1}}\n")
        self.make(watch, {"m.json": json.dumps({"x": {"value": 1.0, "unc": 0.1}})})
        self.assertIsNone(self.build().gathered.items[0].expect.geometry)


if __name__ == "__main__":
    unittest.main()
