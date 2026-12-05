"""Step 2-2: the F1 overlays of the four forms, the three F1R views, and the scorecard's Residuals section."""

import json
import re
import unittest

import numpy as np
from matplotlib.figure import Figure

from common import write_file
from test_residuals import PROV, REF_SPEC, ProjectCase, csv_text
from vizkit import build, iterations, scorecard, style
from vizkit.errors import VizError
from vizkit.figures import FigureSpec, drawn_texts
from vizkit.figures.context import build_context
from vizkit.figures.inventory import plan_inventory
from vizkit.figures.render import render_figures

def matplotlib_rgb(hex_colour):
    from matplotlib.colors import to_rgb

    return to_rgb(hex_colour)


VERDICT_WORDS = ("as expected", "still outside", "unexpected", "improved", "worse", "unchanged", "pattern", "noise", "as_expected")


class ViewCase(ProjectCase):
    def context(self, res, blind=False):
        return build_context(res.gathered, res.record, blind=blind, results=None if blind else res.results, code_digest=res.code_digest)

    def view(self, res, view, pid, blind=False, **options):
        ctx = self.context(res, blind)
        spec = FigureSpec(f"T-{pid}", "F1", view, [pid] if pid else [], options)
        return ctx, self.project.view(view).func(ctx, spec)

    @staticmethod
    def texts(rendered, size=None):
        fig = Figure(figsize=size or rendered.figsize)
        rendered.draw(fig)
        return " | ".join(drawn_texts(fig)), fig

    @staticmethod
    def layer(rendered, name):
        return [r for r in rendered.rows if r["layer"] == name]


SPECTRUM = ("- id: spec\n  name: the spectrum\n  unit: GeV\n  form: curve\n  how: {reader: csv, source: spec.csv, x_lo: lo, x_hi: hi, y: y, unc: u}\n"
            "  expectation: {kind: band, lo: {reader: csv, source: band.csv, column: lo}, hi: {reader: csv, source: band.csv, column: hi}, " + PROV + "}\n"
            "  significance: {nsigma: 3}\n")


def spec_csv(ys, unc=1.0):
    return "lo,hi,y,u\n" + "\n".join(f"{i},{i + 1},{y},{unc}" for i, y in enumerate(ys)) + "\n"


def band_csv(lo, hi, n=10):
    return "lo,hi\n" + "\n".join(f"{lo[i] if isinstance(lo, list) else lo},{hi[i] if isinstance(hi, list) else hi}" for i in range(n)) + "\n"


class CurveOverlayTests(ViewCase):
    def setUp(self):
        super().setUp()
        self.make(SPECTRUM, {"spec.csv": spec_csv([100] * 10), "band.csv": band_csv(80, 120)})
        self.build("it1", close=True)
        iterations.lock_baseline(self.project, "it1")
        ys = [101, 99, 100, 102, 98, 100, 101, 151.9, 99, 100]
        write_file(self.root / "spec.csv", spec_csv(ys))
        self.res = self.build("it2")

    def test_the_layers_of_the_csv(self):
        ctx, r = self.view(self.res, "f1_overlay", "spec")
        self.assertEqual(r.columns, ["layer", "element", "x_lo", "x_hi", "y", "unc", "lo", "hi", "pull", "outside"])
        for name in ("now", "band", "previous", "baseline"):
            self.assertEqual(len(self.layer(r, name)), 10, name)
        self.assertEqual(self.layer(r, "reference"), [])  # a band expectation has no reference curve
        row = self.layer(r, "now")[7]
        self.assertEqual((row["element"], row["x_lo"], row["x_hi"], row["y"], row["outside"]), ("7", 7.0, 8.0, 151.9, True))
        self.assertEqual([x["outside"] for x in self.layer(r, "now")].count(True), 1)
        self.assertEqual((self.layer(r, "band")[0]["lo"], self.layer(r, "band")[0]["hi"]), (80.0, 120.0))
        self.assertEqual(self.layer(r, "previous")[7]["y"], 100.0)
        self.assertEqual(self.layer(r, "baseline")[7]["y"], 100.0)

    def test_the_outside_element_is_marked_by_its_index(self):
        _, r = self.view(self.res, "f1_overlay", "spec")
        self.assertEqual(r.marked, [{"element": "7", "label": "outside", "reason": "bin 7 [7, 8): 151.9 outside [80, 120]"}])

    def test_the_lower_panel_is_the_ratio_to_the_band_centre_when_there_is_no_reference(self):
        _, r = self.view(self.res, "f1_overlay", "spec")
        text, fig = self.texts(r)
        self.assertIn("ratio to band centre", text)
        self.assertNotIn("pull", text)
        self.assertEqual(len(fig.axes), 2)
        for needle in ("the spectrum (GeV)", "now (it2)", "previous (it1)", "baseline (it1)", "band", "outside the expectation", "x"):
            self.assertIn(needle, text)
        self.assertRegex(text, r"unexpected · d = 1\.\d+")  # the verdict note, in an ordinary figure

    def test_a_blind_figure_has_the_same_data_and_none_of_the_marks(self):
        _, ordinary = self.view(self.res, "f1_overlay", "spec")
        ctx, blind = self.view(self.res, "f1_overlay", "spec", blind=True)
        self.assertEqual(blind.marked, [])
        self.assertNotIn("outside", blind.columns)
        for name in ("now", "band", "previous", "baseline"):
            self.assertEqual([(r["y"], r["lo"], r["hi"], r["pull"]) for r in self.layer(blind, name)],
                             [(r["y"], r["lo"], r["hi"], r["pull"]) for r in self.layer(ordinary, name)], name)
        text, _ = self.texts(blind)
        for word in VERDICT_WORDS + ("outside the expectation", "d = "):
            self.assertNotIn(word, text, word)
        self.assertIn("band", text)  # the band stays: it is the expectation, not a verdict
        self.assertNotIn("red", blind.what_to_look_for)

    def test_a_curve_of_another_binning_is_not_overlaid_and_says_so(self):
        write_file(self.root / "spec.csv", "lo,hi,y,u\n" + "\n".join(f"{i * 2},{i * 2 + 2},100,1" for i in range(5)) + "\n")
        write_file(self.root / "band.csv", band_csv(80, 120, 5))
        self.res.snapshot  # it2 is open: rebuild with the new binning
        res = build.run_build(self.project, self.products, self.watch)
        _, r = self.view(res, "f1_overlay", "spec")
        self.assertEqual(self.layer(r, "previous"), [])
        self.assertTrue(any("different binning" in n for n in r.notes))

    def test_a_curve_without_a_value_gives_a_figure_that_says_why(self):
        (self.root / "spec.csv").unlink()
        res = build.run_build(self.project, self.products, self.watch)
        _, r = self.view(res, "f1_overlay", "spec")
        self.assertIsNone(r.draw)
        self.assertEqual(r.params_served, ["spec"])
        self.assertIn("no such file", r.notes[0])
        self.assertIn("no value", r.title)

    def test_log_scale_is_asked_for_and_falls_back_with_a_note(self):
        watch = SPECTRUM.replace("  significance: {nsigma: 3}\n", "  significance: {nsigma: 3}\n  view: {logy: true}\n")
        self.make(watch, {"spec.csv": spec_csv([100, 0, 5] + [50] * 7), "band.csv": band_csv(0, 120)})
        res = self.build()
        _, r = self.view(res, "f1_overlay", "spec")
        self.assertTrue(any("log axis requested" in n for n in r.notes))
        _, fig = self.texts(r)
        self.assertEqual(fig.axes[0].get_yscale(), "linear")
        self.make(watch, {"spec.csv": spec_csv([100, 1, 5] + [50] * 7), "band.csv": band_csv(0.5, 120)})
        _, r = self.view(self.build(), "f1_overlay", "spec")
        self.assertEqual(r.notes, [])
        self.assertEqual(self.texts(r)[1].axes[0].get_yscale(), "log")

    def test_view_xlabel_overrides_the_generic_x_label(self):
        watch = SPECTRUM.replace("  significance: {nsigma: 3}\n", '  significance: {nsigma: 3}\n  view: {xlabel: "dipion mass m(GeV)"}\n')
        self.make(watch, {"spec.csv": spec_csv([100] * 10), "band.csv": band_csv(80, 120)})
        _, r = self.view(self.build(), "f1_overlay", "spec")
        text, _ = self.texts(r)
        self.assertIn("dipion mass m(GeV)", text)


class CurveWithReferenceTests(ViewCase):
    WATCH = ("- id: c\n  name: model\n  form: curve\n  how: {reader: csv, source: curve.csv, x_lo: x_lo, x_hi: x_hi, y: y, unc: unc}\n"
             f"  expectation: {{kind: reference, ref: {REF_SPEC}, tolerance: {{abs: 2.0}}, {PROV}}}\n  significance: {{nsigma: 3}}\n")

    def test_the_lower_panel_is_the_pulls_and_the_reference_is_a_layer(self):
        self.make(self.WATCH, {"curve.csv": csv_text([10, 13, 10, 7], [1] * 4), "ref.csv": csv_text([10, 10, 10, 10], [0.0] * 4)})
        res = self.build()
        _, r = self.view(res, "f1_overlay", "c")
        self.assertEqual(len(self.layer(r, "reference")), 4)
        self.assertEqual([row["pull"] for row in self.layer(r, "now")], [0.0, 3.0, 0.0, -3.0])
        text, fig = self.texts(r)
        self.assertIn("pull (σ)", text)
        self.assertIn("reference", text)
        # the tolerance band (abs 2.0) is a layer in the numbers: ref -+ 2
        self.assertEqual([(b["lo"], b["hi"]) for b in self.layer(r, "band")], [(8.0, 12.0)] * 4)
        self.assertEqual([m["element"] for m in r.marked], ["1", "3"])  # |3| and |-3| exceed the tolerance 2
        self.assertEqual(len(fig.axes), 2)
        ylim = fig.axes[1].get_ylim()
        self.assertGreaterEqual(ylim[1], 3.2)  # at least +-3 sigma on the pull axis

    def test_with_a_chi_square_tolerance_there_is_no_band_and_no_mark(self):
        self.make(self.WATCH.replace("{abs: 2.0}", "{chi2ndf_max: 2}"), {"curve.csv": csv_text([10, 13, 10, 7], [1] * 4),
                                                                          "ref.csv": csv_text([10, 10, 10, 10], [0.0] * 4)})
        _, r = self.view(self.build(), "f1_overlay", "c")
        self.assertEqual(self.layer(r, "band"), [])
        self.assertEqual(r.marked, [])
        self.assertEqual(len(self.layer(r, "reference")), 4)


class VectorOverlayTests(ViewCase):
    def test_a_vector_with_a_reference(self):
        watch = ("- id: v\n  name: fitted parameters\n  form: vector\n  how: {reader: csv, source: v.csv, column: y, unc: u}\n"
                 "  expectation: {kind: reference, ref: {reader: csv, source: r.csv, column: y, unc: u}, tolerance: {chi2ndf_max: 2}, " + PROV + "}\n"
                 "  significance: {nsigma: 3}\n")
        self.make(watch, {"v.csv": "y,u\n1.0,0.05\n2.0,0.1\n0.5,0.02\n", "r.csv": "y,u\n1.02,0.01\n1.95,0.02\n0.51,0.005\n"})
        r = self.view(self.build(), "f1_overlay", "v")[1]
        self.assertEqual(r.columns, ["layer", "element", "x", "y", "unc", "lo", "hi", "pull", "outside"])
        self.assertEqual([row["x"] for row in self.layer(r, "now")], [0.0, 1.0, 2.0])
        self.assertEqual(len(self.layer(r, "reference")), 3)
        text, fig = self.texts(r)
        self.assertIn("element index", text)
        self.assertIn("pull (σ)", text)
        self.assertEqual(list(fig.axes[0].get_xticks()), [0.0, 1.0, 2.0])  # the elements are not a continuous axis

    def test_a_vector_with_a_bound_draws_its_limits_and_marks_the_violators(self):
        watch = ("- id: v\n  name: vals\n  form: vector\n  how: {reader: csv, source: v.csv, column: y, unc: u}\n"
                 f"  expectation: {{kind: bound, hi: 0.9, abs: true, {PROV}}}\n  significance: {{nsigma: 3}}\n")
        self.make(watch, {"v.csv": "y,u\n0.5,0.01\n-0.95,0.01\n0.2,0.01\n"})
        r = self.view(self.build(), "f1_overlay", "v")[1]
        self.assertEqual(r.marked, [{"element": "1", "label": "outside", "reason": "element 1: -0.95 (|x| = 0.95) > 0.9"}])
        text, fig = self.texts(r)
        self.assertEqual(len(fig.axes), 1)  # no band, no reference: one panel
        self.assertIn("bound", text)


class MatrixOverlayTests(ViewCase):
    WATCH = ("- id: m\n  name: correlations\n  form: matrix\n  symbol: ρ\n  how: {reader: json, source: m.json, value: corr, unc: unc}\n"
             f"  expectation: {{kind: bound, hi: 0.9, abs: true, elements: offdiag, {PROV}}}\n  significance: {{nsigma: 3}}\n")

    def files(self, corr):
        return {"m.json": json.dumps({"corr": corr, "unc": [[0.0, 0.01, 0.01], [0.01, 0.0, 0.01], [0.01, 0.01, 0.0]]})}

    def test_a_symmetric_matrix_marks_each_element_once_from_the_upper_triangle(self):
        self.make(self.WATCH, self.files([[1, 0.95, 0.2], [0.95, 1, -0.3], [0.2, -0.3, 1]]))
        r = self.view(self.build(), "f1_overlay", "m")[1]
        self.assertEqual(r.columns, ["row", "col", "y", "unc", "outside"])
        self.assertEqual(len(r.rows), 9)
        self.assertEqual([row["outside"] for row in r.rows].count(True), 2)  # both cells are outlined in the image
        self.assertEqual(r.marked, [{"element": "[0,1]", "label": "outside", "reason": "ρ[0,1]: 0.95 > 0.9 (and its mirror [1,0])"}])

    def test_an_asymmetric_matrix_marks_every_violating_cell(self):
        self.make(self.WATCH, self.files([[1, 0.95, 0.2], [0.1, 1, -0.97], [0.2, -0.3, 1]]))
        r = self.view(self.build(), "f1_overlay", "m")[1]
        self.assertEqual([m["element"] for m in r.marked], ["[0,1]", "[1,2]"])
        self.assertIn("(|x| = 0.97)", r.marked[1]["reason"])

    def test_the_heatmap_is_diverging_with_the_values_written_in_the_cells_and_blind_has_no_outline(self):
        self.make(self.WATCH, self.files([[1, 0.95, 0.2], [0.95, 1, -0.3], [0.2, -0.3, 1]]))
        res = self.build()
        _, r = self.view(res, "f1_overlay", "m")
        text, fig = self.texts(r)
        for cell in ("0.95", "-0.3", "0.2", "1"):
            self.assertIn(cell, text)
        self.assertEqual(fig.axes[0].images[0].cmap.name, style.DIVERGING)  # values of both signs: diverging, centred on 0
        self.assertEqual(len(fig.axes[0].patches), 2)  # the two outlined cells
        _, b = self.view(res, "f1_overlay", "m", blind=True)
        self.assertEqual((b.marked, b.columns), ([], ["row", "col", "y", "unc"]))
        _, bfig = self.texts(b)
        self.assertEqual(len(bfig.axes[0].patches), 0)
        self.assertNotIn("0.95 > 0.9", json.dumps(b.__dict__, default=str))

    def test_a_non_negative_matrix_uses_the_sequential_map(self):
        self.make(self.WATCH.replace("elements: offdiag, ", "elements: offdiag, "), self.files([[1, 0.5, 0.2], [0.5, 1, 0.3], [0.2, 0.3, 1]]))
        _, fig = self.texts(self.view(self.build(), "f1_overlay", "m")[1])
        self.assertEqual(fig.axes[0].images[0].cmap.name, style.SEQUENTIAL)


class SampleOverlayTests(ViewCase):
    WATCH = ("- id: s\n  name: the sample\n  form: sample\n  how: {reader: csv, source: s.csv, column: v}\n"
             f"  expectation: {{kind: shape, ref: {{reader: csv, source: r.csv, column: v}}, test: ks, p_min: 0.01, {PROV}}}\n"
             "  significance: {test: ks, nsigma: 3}\n")

    def setUp(self):
        super().setUp()
        rng = np.random.default_rng(5)
        self.make(self.WATCH, {"s.csv": "v\n" + "\n".join(f"{x:.6f}" for x in rng.exponential(1.0, 500)) + "\n",
                               "r.csv": "v\n" + "\n".join(f"{x:.6f}" for x in rng.exponential(1.0, 500)) + "\n"})
        self.build("it1", close=True)
        write_file(self.root / "s.csv", "v\n" + "\n".join(f"{x:.6f}" for x in rng.exponential(1.0, 500)) + "\n")
        self.res = self.build("it2")

    def test_the_layers_are_density_histograms(self):
        _, r = self.view(self.res, "f1_overlay", "s")
        self.assertEqual(r.columns, ["layer", "x_lo", "x_hi", "y"])
        self.assertEqual({row["layer"] for row in r.rows}, {"now", "reference", "previous"})
        for name in ("now", "reference", "previous"):
            area = sum(row["y"] * (row["x_hi"] - row["x_lo"]) for row in self.layer(r, name))
            self.assertAlmostEqual(area, 1.0, places=9, msg=name)  # densities: unit area
        self.assertEqual(len(self.layer(r, "now")), 30)
        self.assertEqual(r.marked, [])
        text, _ = self.texts(r)
        for needle in ("now (it2), n = 500", "reference sample, n = 500", "previous (it1)", "density"):
            self.assertIn(needle, text)

    def test_blind(self):
        _, r = self.view(self.res, "f1_overlay", "s", blind=True)
        self.assertEqual({row["layer"] for row in r.rows}, {"now", "reference", "previous"})
        self.assertEqual(r.notes, [])
        text, _ = self.texts(r)
        for word in VERDICT_WORDS:
            self.assertNotIn(word, text)


class ScalarHasNoOverlayTests(ViewCase):
    def test_a_scalar_is_refused(self):
        watch = (f"- id: x\n  name: x\n  form: scalar\n  how: {{reader: json, source: m.json, value: x.value, unc: x.unc}}\n"
                 f"  expectation: {{kind: band, lo: 0, hi: 2, {PROV}}}\n  significance: {{nsigma: 3}}\n")
        self.make(watch, {"m.json": json.dumps({"x": {"value": 1.0, "unc": 0.1}})})
        with self.assertRaisesRegex(VizError, "no F1 overlay for the form 'scalar'"):
            self.view(self.build(), "f1_overlay", "x")


# ----------------------------------------------------------------------------------------------------------------------
# F1R

class ResidualViewTests(ViewCase):
    RES = "  residuals: {pattern_p: 0.01, regions: {low: [0, 10], high: [10, 20]}}\n"

    def curve_entry2(self, pid, extra=None):
        return self.curve_entry(pid, "reference", extra if extra is not None else self.RES)

    def files(self, a=None, b=None):
        pattern = [11.0] * 10 + [9.0] * 10  # R = 2: p = 4.7e-5
        noise = [10.5, 9.4, 10.2, 9.9, 10.8, 9.2, 10.1, 9.7, 10.4, 9.6, 10.3, 9.5, 10.6, 9.3, 9.8, 10.2, 9.9, 10.1, 9.7, 10.4]
        return {"curve.csv": csv_text(a or pattern, [1.0] * 20), "curve2.csv": csv_text(b or noise, [1.0] * 20),
                "ref.csv": csv_text([10.0] * 20, [0.0] * 20)}

    def two_curves(self):
        second = self.curve_entry2("d").replace("source: curve.csv", "source: curve2.csv")
        self.make(self.curve_entry2("c") + second, self.files())
        return self.build("it1", close=True)

    def test_the_per_curve_figure_has_a_bar_per_element_regions_and_the_annotation(self):
        res = self.two_curves() and None
        write_file(self.root / "curve.csv", csv_text([11.0] * 10 + [9.0] * 10, [1.0] * 20))
        res = self.build("it2")
        _, r = self.view(res, "f1r_residuals", "c")
        self.assertEqual(r.columns, ["element", "x_lo", "x_hi", "residual", "pull", "region"])
        self.assertEqual(len(r.rows), 20)
        self.assertEqual([row["pull"] for row in r.rows], [1.0] * 10 + [-1.0] * 10)
        self.assertEqual([row["region"] for row in r.rows], ["low"] * 10 + ["high"] * 10)
        text, fig = self.texts(r)
        for needle in ("χ²/ndf = 20/20", "runs: n₊ = 10, n₋ = 10, R = 2, p = 4.7e-05", "pattern", "low", "high", "pull (σ)"):
            self.assertIn(needle, text)
        bars = [p for p in fig.axes[0].patches if p.get_zorder() == 3]  # the region shading is drawn below the bars
        self.assertEqual(len(bars), 20)
        # purple above, orange below: the ends of PuOr, never red (C7); the colours of the pulls' signs and nothing else
        self.assertEqual({tuple(np.round(p.get_facecolor()[:3], 3)) for p in bars},
                         {tuple(np.round(matplotlib_rgb(style.SIGN_POSITIVE), 3)), tuple(np.round(matplotlib_rgb(style.SIGN_NEGATIVE), 3))})
        self.assertEqual(sorted({tuple(np.round(p.get_facecolor()[:3], 3)) for p in bars if p.get_height() > 0}), [tuple(np.round(matplotlib_rgb(style.SIGN_POSITIVE), 3))])
        self.assertEqual(sorted({tuple(np.round(p.get_facecolor()[:3], 3)) for p in bars if p.get_height() < 0}), [tuple(np.round(matplotlib_rgb(style.SIGN_NEGATIVE), 3))])
        self.assertEqual(r.marked, [])

    def render_cards(self, res, blind=False):
        """The cards (and the directory) of the three F1R figures of a build, drawn for real."""
        specs = [FigureSpec("F1R-c", "F1R", "f1r_residuals", ["c"]), FigureSpec("F1R-map", "F1R", "f1r_map", ["c", "d"], overview=True),
                 FigureSpec("F1R-trend", "F1R", "f1r_trend", ["c", "d"], overview=True)]
        out = self.root / "viz" / "out" / ("blind-x" if blind else "figures")
        report = render_figures(self.context(res, blind=blind), specs, out)
        self.assertEqual(report.failures, [])
        return {c["id"]: c for c in report.cards}, out

    def test_the_cards_of_the_residual_figures_carry_the_statistics_and_the_label(self):
        """Step 3-0, C10: an F1R card names what the figure shows in numbers, and says pattern or noise."""
        from vizkit.cards import validate_card

        self.two_curves()
        res = self.build("it2")
        cards, out = self.render_cards(res)
        for card in cards.values():
            validate_card(card)
        c = cards["F1R-c"]["residuals"]
        self.assertEqual(list(c), ["c"])
        rec = c["c"]
        self.assertEqual((rec["label"], rec["ndf"], rec["chi2ndf"], rec["pattern_p"]), ("pattern", 20, 1.0, 0.01))
        self.assertEqual((rec["runs"]["n_plus"], rec["runs"]["n_minus"], rec["runs"]["runs"]), (10, 10, 2))
        self.assertAlmostEqual(rec["runs"]["p"], 4.7e-05, delta=1e-6)
        self.assertEqual((rec["top_region"], rec["max_pull_label"]), ("low", "bin 0 [0, 1)"))
        self.assertEqual(set(rec["shares"]), {"low", "high"})
        # the map and the trend carry every curve they show
        for fid in ("F1R-map", "F1R-trend"):
            self.assertEqual(list(cards[fid]["residuals"]), ["c", "d"], fid)
        self.assertEqual({k: v["label"] for k, v in cards["F1R-map"]["residuals"].items()}, {"c": "pattern", "d": "noise"})
        # and the terminal rendering says it too
        txt = (out / "F1R-c.txt").read_text(encoding="utf-8")
        self.assertIn("residuals:", txt)
        self.assertRegex(txt, r"  c: chi2/ndf 1 \(chi2 20, ndf 20\); largest pull \+1\.00 at bin 0 \[0, 1\); pattern \(runs-test p = 4\.7e-05, n\+ 10, n- 10, 2 runs\); largest share: low")
        self.assertIn("  d: ", (out / "F1R-map.txt").read_text(encoding="utf-8"))

    def test_a_blind_residual_card_carries_no_statistics_and_no_label(self):
        self.two_curves()
        res = self.build("it2")
        cards, out = self.render_cards(res, blind=True)
        for fid, card in cards.items():
            self.assertNotIn("residuals", card, fid)
            self.assertNotIn("residuals:", (out / f"{fid}.txt").read_text(encoding="utf-8"), fid)
            self.assertNotIn('"label"', json.dumps(card))  # (the prose may say "pattern"; the statistics and their label are absent)

    def test_the_signs_use_purple_and_orange_and_nothing_red(self):
        """C7: the colours of the pulls' signs and of the residual map are the ends of PuOr; red is reserved for a verdict."""
        import colorsys
        from matplotlib import colormaps
        from matplotlib.colors import to_rgb

        pos, neg = (colorsys.rgb_to_hsv(*to_rgb(c)) for c in (style.SIGN_POSITIVE, style.SIGN_NEGATIVE))
        self.assertTrue(0.70 < pos[0] < 0.80, pos)  # a purple hue
        self.assertTrue(0.05 < neg[0] < 0.12, neg)  # an orange hue: red is 0.0, and the verdict colours sit at hue 0.0 to 0.03
        for verdict_colour in style.STATUS.values():
            self.assertNotEqual(style.SIGN_NEGATIVE, verdict_colour)
        cmap = colormaps[style.RESIDUAL_MAP]
        purple_end, orange_end = (colorsys.rgb_to_hsv(*cmap(x)[:3]) for x in (1.0, 0.0))
        self.assertTrue(0.70 < purple_end[0] < 0.85 and 0.05 < orange_end[0] < 0.12, (purple_end, orange_end))  # positive is purple
        self.assertEqual(style.RESIDUAL_MAP, "PuOr")

    def test_blind_shows_the_bars_and_regions_but_no_annotation(self):
        res = self.two_curves() and None
        res = self.build("it2")
        _, r = self.view(res, "f1r_residuals", "c", blind=True)
        text, fig = self.texts(r)
        for word in ("pattern", "noise", "runs", "χ²", "p = "):
            self.assertNotIn(word, text, word)
        self.assertIn("low", text)
        self.assertEqual(len(r.rows), 20)

    def test_a_curve_whose_residuals_failed_gives_a_text_figure(self):
        self.make(self.curve_entry2("c"), {"curve.csv": csv_text([11.0] * 6, [1.0] * 6), "ref.csv": csv_text([10.0] * 4, [0.0] * 4)})
        _, r = self.view(self.build(), "f1r_residuals", "c")
        self.assertIsNone(r.draw)
        self.assertIn("no residuals", r.title)
        self.assertTrue(r.notes and "reference" in r.notes[0])

    def test_the_map_has_a_row_per_curve_and_a_column_per_region(self):
        self.two_curves()
        res = self.build("it2")
        ctx, r = self.view(res, "f1r_map", None, **{})
        spec = FigureSpec("F1R-map", "F1R", "f1r_map", ["c", "d"], overview=True)
        r = self.project.view("f1r_map").func(ctx, spec)
        self.assertEqual(r.columns, ["curve", "region", "mean_pull", "chi2_share"])
        cells = {(row["curve"], row["region"]): row for row in r.rows}
        self.assertEqual(sorted(cells), [("c", "all"), ("c", "high"), ("c", "low"), ("d", "all"), ("d", "high"), ("d", "low")])
        self.assertAlmostEqual(cells[("c", "low")]["mean_pull"], 1.0)
        self.assertAlmostEqual(cells[("c", "high")]["mean_pull"], -1.0)
        self.assertAlmostEqual(cells[("c", "all")]["mean_pull"], 0.0)
        self.assertAlmostEqual(cells[("c", "low")]["chi2_share"], 0.5)
        self.assertAlmostEqual(cells[("c", "all")]["chi2_share"], 1.0)
        for curve in ("c", "d"):  # shares of tiling regions sum to one
            self.assertAlmostEqual(cells[(curve, "low")]["chi2_share"] + cells[(curve, "high")]["chi2_share"], 1.0)
        text, fig = self.texts(r)
        self.assertIn("+1.00", text)
        self.assertIn("-1.00", text)
        self.assertEqual(fig.axes[0].images[0].cmap.name, style.RESIDUAL_MAP)  # PuOr centred at 0, never red (C7)
        self.assertEqual(r.params_served, ["c", "d"])

    def test_the_map_without_any_residuals_says_so(self):
        self.make(self.curve_entry("c", "band"), {"curve.csv": csv_text([10.0] * 4)})
        ctx = self.context(self.build())
        r = self.project.view("f1r_map").func(ctx, FigureSpec("F1R-map", "F1R", "f1r_map", [], overview=True))
        self.assertEqual((r.rows, r.params_served), ([], []))
        self.assertIsNone(r.draw)

    def test_the_trend_has_a_point_per_curve_and_iteration(self):
        self.two_curves()
        write_file(self.root / "curve.csv", csv_text([10.5] * 10 + [9.5] * 10, [1.0] * 20))
        res = self.build("it2")
        ctx = self.context(res)
        r = self.project.view("f1r_trend").func(ctx, FigureSpec("F1R-trend", "F1R", "f1r_trend", ["c", "d"], overview=True))
        self.assertEqual(r.columns, ["curve", "iteration", "chi2ndf"])
        got = {(row["curve"], row["iteration"]): row["chi2ndf"] for row in r.rows}
        self.assertAlmostEqual(got[("c", "it1")], 1.0 * 20 / 20 * 1.0)  # (1)^2 each: chi2/ndf = 1
        self.assertAlmostEqual(got[("c", "it2")], 0.25)  # pulls of 0.5
        self.assertEqual(len(got), 4)
        text, fig = self.texts(r)
        self.assertEqual(len(fig.axes), 1)  # two curves: one panel
        self.assertIn("it1", text)
        self.assertIn("it2", text)

    def test_more_than_six_curves_become_small_multiples(self):
        entries = "".join(self.curve_entry2(f"c{i}").replace("source: curve.csv", f"source: curve{i}.csv") for i in range(7))
        files = {f"curve{i}.csv": csv_text([10.0 + 0.1 * i] * 20, [1.0] * 20) for i in range(7)}
        files["ref.csv"] = csv_text([10.0] * 20, [0.0] * 20)
        self.make(entries, files)
        ctx = self.context(self.build())
        pids = [f"c{i}" for i in range(7)]
        r = self.project.view("f1r_trend").func(ctx, FigureSpec("F1R-trend", "F1R", "f1r_trend", pids, overview=True))
        _, fig = self.texts(r)
        visible = [ax for ax in fig.axes if ax.get_visible()]
        self.assertEqual(len(visible), 7)  # one panel per curve, never more than six series side by side
        self.assertEqual({ax.get_title(loc="left") for ax in visible}, set(pids))
        six = self.project.view("f1r_trend").func(ctx, FigureSpec("F1R-trend", "F1R", "f1r_trend", pids[:6], overview=True))
        self.assertEqual(len(self.texts(six)[1].axes), 1)


class DefaultInventoryTests(ViewCase):
    def test_the_default_inventory_draws_every_view_it_plans(self):
        watch = (SPECTRUM + "  residuals: {against: " + REF_SPEC + ", regions: {low: [0, 5]}}\n"
                 + "- id: x\n  name: x\n  form: scalar\n  how: {reader: json, source: m.json, value: x.value, unc: x.unc}\n  expectation: {kind: watch}\n")
        files = {"spec.csv": spec_csv([100] * 10), "band.csv": band_csv(80, 120), "m.json": json.dumps({"x": {"value": 1.0, "unc": 0.1}}),
                 "ref.csv": "x_lo,x_hi,y,unc\n" + "\n".join(f"{i},{i + 1},100,0" for i in range(10)) + "\n"}
        self.make(watch, files)
        res = self.build()
        previous = {it.param.id: it.previous is not None for it in res.gathered.items}
        specs = plan_inventory(self.project, self.watch, self.products, lambda pid: previous.get(pid, False))
        self.assertEqual([s.id for s in specs], ["F2-panel" if False else s.id for s in specs])
        ids = [s.id for s in specs]
        for want in ("F1-spec", "F1R-spec", "F1R-map", "F1R-trend"):
            self.assertIn(want, ids)
        report = render_figures(self.context(res), [s for s in specs if s.view in ("f1_overlay", "f1r_residuals", "f1r_map", "f1r_trend")],
                                self.root / "viz" / "out" / "figures")
        self.assertEqual(report.failures, [])
        self.assertEqual(report.ids, ["F1-spec", "F1R-spec", "F1R-map", "F1R-trend"])


# ----------------------------------------------------------------------------------------------------------------------
# the scorecard

class ResidualSectionTests(ViewCase):
    RES = "  residuals: {pattern_p: 0.01, regions: {low: [0, 10], high: [10, 20]}}\n"

    def setUp(self):
        super().setUp()
        entry = self.curve_entry("c", "reference", self.RES)
        self.make(entry, {"curve.csv": csv_text([11.0] * 10 + [9.0] * 10, [1.0] * 20), "ref.csv": csv_text([10.0] * 20, [0.0] * 20)})

    def card(self, res):
        card = scorecard.write_scorecard(res)
        return card, (self.project.out_dir / "SCORECARD.md").read_text(encoding="utf-8")

    def test_one_line_per_curve_after_attention(self):
        card, md = self.card(self.build())
        self.assertLess(md.index("## Attention"), md.index("## Residuals"))
        self.assertLess(md.index("## Residuals"), md.index("## Parameters"))
        line = [l for l in md.split("## Residuals")[1].split("## Parameters")[0].splitlines() if l.startswith("- ")]
        self.assertEqual(len(line), 1)
        self.assertEqual(line[0], "- `c` — chi2/ndf 1 (no earlier iteration with residuals); largest pull +1.00 at bin 0 [0, 1); "
                                  "**pattern** (runs-test p = 4.7e-05, n+ 10, n- 10, 2 runs); largest share: low (0.50).")
        row = card["residuals"][0]
        self.assertEqual((row["param"], row["available"], row["label"], row["top_region"]), ("c", True, "pattern", "low"))
        self.assertEqual((row["previous_iteration"], row["chi2ndf_change"]), (None, None))
        self.assertEqual(row["runs"], {"n_plus": 10, "n_minus": 10, "runs": 2, "p": row["runs"]["p"]})

    def test_the_change_since_the_earlier_iteration(self):
        self.build("it1", close=True)
        write_file(self.root / "curve.csv", csv_text([12.0] * 10 + [8.0] * 10, [1.0] * 20))
        card, md = self.card(self.build("it2"))
        row = card["residuals"][0]
        self.assertEqual((row["previous_iteration"], row["chi2ndf"], row["chi2ndf_previous"], row["chi2ndf_change"]), ("it1", 4.0, 1.0, 3.0))
        self.assertIn("chi2/ndf 4 (+3 since it1)", md)
        self.assertIn("largest pull +2.00 at bin 0 [0, 1)", md)

    def test_a_decrease_is_signed(self):
        write_file(self.root / "curve.csv", csv_text([12.0] * 10 + [8.0] * 10, [1.0] * 20))
        self.build("it1", close=True)
        write_file(self.root / "curve.csv", csv_text([11.0] * 10 + [9.0] * 10, [1.0] * 20))
        _, md = self.card(self.build("it2"))
        self.assertIn("chi2/ndf 1 (-3 since it1)", md)

    def test_a_curve_whose_residuals_cannot_be_computed_is_listed_with_the_reason(self):
        write_file(self.root / "ref.csv", csv_text([10.0] * 5, [0.0] * 5))
        card, md = self.card(self.build())
        self.assertFalse(card["residuals"][0]["available"])
        self.assertRegex(md, r"- `c` — residuals not available: .*reference")

    def test_no_residuals_no_section(self):
        self.make(self.curve_entry("c", "band"), {"curve.csv": csv_text([10.0] * 4)})
        card, md = self.card(self.build())
        self.assertEqual(card["residuals"], [])
        self.assertNotIn("## Residuals", md)

    def test_an_unclassified_curve(self):
        self.make(self.curve_entry("c", "reference", "  residuals: {}\n"),
                  {"curve.csv": csv_text([11.0] * 10 + [9.0] * 10, [1.0] * 20), "ref.csv": csv_text([10.0] * 20, [0.0] * 20)})
        _, md = self.card(self.build())
        self.assertIn("not classified, no pattern_p set", md)

    def test_the_markdown_and_json_agree(self):
        card, md = self.card(self.build())
        self.assertEqual(json.loads((self.project.out_dir / "scorecard.json").read_text(encoding="utf-8"))["residuals"], card["residuals"])
        self.assertEqual(scorecard.residual_line(card["residuals"][0]), [l for l in md.splitlines() if l.startswith("- `c` — chi2/ndf")][0])


if __name__ == "__main__":
    unittest.main()
