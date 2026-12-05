"""Step 2-3: the F2 trend of a parameter across the iterations, and the instrument panel."""

import json
import math
import os
import unittest
from unittest import mock

from matplotlib.colors import to_rgb
from matplotlib.figure import Figure

from common import write_file
from test_figures_f1 import VERDICT_WORDS, ViewCase
from test_residuals import PROV, REF_SPEC, csv_text
from vizkit import build, eye, iterations, style
from vizkit.figures import FigureSpec, drawn_texts
from vizkit.figures.f2_trend import panel_shape
from vizkit.figures.inventory import file_names
from vizkit.figures.render import render_figures


def scalar_entry(pid, kind="band", form="scalar", sig="{nsigma: 3}", extra=""):
    exp = {"band": f"{{kind: band, lo: 4, hi: 6, {PROV}}}",
           "reference": f"{{kind: reference, ref: 5.0, tolerance: {{abs: 1.0}}, {PROV}}}",
           "bound": f"{{kind: bound, hi: 8, {PROV}}}",
           "abs_bound": f"{{kind: bound, hi: 8, abs: true, {PROV}}}",
           "direction": f"{{kind: direction, better: lower, {PROV}}}",
           "watch": "{kind: watch}"}[kind]
    return (f"- id: {pid}\n  name: parameter {pid}\n  form: {form}\n  how: {{reader: json, source: m.json, value: {pid}.value, unc: {pid}.unc}}\n"
            f"  expectation: {exp}\n" + (f"  significance: {sig}\n" if sig else "") + extra)


def mj(**vals):
    return json.dumps({k: {"value": v, "unc": 0.1} for k, v in vals.items()})


class F2Case(ViewCase):
    def f2(self, res, pid, blind=False):
        ctx = self.context(res, blind)
        return ctx, self.project.view("f2_trend").func(ctx, FigureSpec(f"F2-{pid}", "F2", "f2_trend", [pid]))

    def series(self, entry, values, close_last=False, **make_kw):
        """Run one parameter through iterations it1.. with m.json values; returns the last (open) build."""
        self.make(entry, {"m.json": mj(**{"a": values[0]})})
        res = None
        for i, v in enumerate(values, start=1):
            write_file(self.root / "m.json", mj(a=v) if v is not None else "{}")
            res = self.build(f"it{i}", close=(i < len(values)) or close_last)
        return res


class RebuildTests(F2Case):
    def test_a_second_build_of_the_open_iteration_writes_the_same_trend_figures(self):
        """Found by the acceptance run of 2-9: the trend cards listed the snapshot of the iteration being built among their inputs, and
        every build rewrites that snapshot (with its own time), so two builds of the same inputs wrote different cards."""
        res = self.series(scalar_entry("a"), [5.0, 5.2, 4.8, 5.1])  # it1..it3 closed, it4 open and built once
        specs = [FigureSpec("F2-a", "F2", "f2_trend", ["a"]), FigureSpec("F2-panel", "F2", "f2_panel", ["a"], overview=True)]
        out = self.root / "viz" / "out" / "figures"
        names = [n for s in specs for n in file_names(s.id)]
        render_figures(self.context(res), specs, out)
        first = {n: (out / n).read_bytes() for n in names}
        with mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-10T09:05:00"}):  # five minutes later: the snapshot of it4 is written again
            again = build.run_build(self.project, self.products, self.watch)
        render_figures(self.context(again), specs, out)
        self.assertEqual({n: (out / n).read_bytes() for n in names}, first)
        card = json.loads((out / "F2-a.json").read_text(encoding="utf-8"))
        self.assertEqual([i["path"] for i in card["inputs"] if i["path"].startswith("viz/out/snapshots/")],
                         ["viz/out/snapshots/it1.json", "viz/out/snapshots/it2.json", "viz/out/snapshots/it3.json"])


class ScalarTrendTests(F2Case):
    def test_a_scalar_plots_its_value_with_its_uncertainty_iteration_by_iteration(self):
        res = self.series(scalar_entry("a"), [5.0, 5.2, 4.8, 5.1])
        ctx, r = self.f2(res, "a")
        self.assertEqual(r.columns, ["iteration", "x", "known", "y", "unc", "d", "expect_lo", "expect_hi", "baseline",
                                     "verdict", "reason", "within", "eye", "eye_disagrees"])
        self.assertEqual([(row["iteration"], row["x"], row["y"], row["unc"]) for row in r.rows],
                         [("it1", 0, 5.0, 0.1), ("it2", 1, 5.2, 0.1), ("it3", 2, 4.8, 0.1), ("it4", 3, 5.1, 0.1)])
        self.assertEqual([row["known"] for row in r.rows], [True] * 4)
        self.assertEqual({(row["expect_lo"], row["expect_hi"]) for row in r.rows}, {(4.0, 6.0)})  # the band [4, 6], shaded
        self.assertEqual([row["verdict"] for row in r.rows][-1], "as_expected")
        self.assertEqual(r.marked, [])
        self.assertEqual(r.params_served, ["a"])
        # the earlier iterations' snapshots only: the iteration being drawn is read from its products, and its snapshot is rewritten by every build
        self.assertEqual(r.inputs, ["viz/out/snapshots/it1.json", "viz/out/snapshots/it2.json", "viz/out/snapshots/it3.json"])
        text, fig = self.texts(r)
        for needle in ("it1", "it4", "iteration", "parameter a", "as expected · d = ", "as expected"):
            self.assertIn(needle, text)
        ax = fig.axes[0]
        self.assertEqual([t.get_text() for t in ax.get_xticklabels()], ["it1", "it2", "it3", "it4"])  # oldest to newest, this one last

    def test_the_band_is_shaded_and_sets_the_axis_limits_when_it_is_near(self):
        res = self.series(scalar_entry("a"), [5.0, 5.2, 4.8, 5.1])
        _, fig = self.texts(self.f2(res, "a")[1])
        ax = fig.axes[0]
        spans = [p for p in ax.patches if tuple(p.get_facecolor()[:3]) == to_rgb("#e3e3e3")]
        self.assertEqual(len(spans), 1)
        self.assertEqual(ax.get_ylim()[0] <= 4.0 and ax.get_ylim()[1] >= 6.0, True)  # data span 0.5, band edges 1 away: shown whole

    def test_a_far_band_does_not_squash_the_data(self):
        res = self.series(scalar_entry("a").replace("lo: 4, hi: 6", "lo: -4000, hi: 4000"), [5.0, 5.2, 4.8, 5.1])
        _, fig = self.texts(self.f2(res, "a")[1])
        lo, hi = fig.axes[0].get_ylim()
        self.assertLess(hi - lo, 5.0)  # zoomed on the data: the band edges are far beyond 25 data spans

    def test_the_points_have_the_colour_and_marker_of_their_computed_verdict(self):
        res = self.series(scalar_entry("a"), [5.0, 7.0, 7.0])  # as expected, unexpected (left the band), still outside
        ctx, r = self.f2(res, "a")
        self.assertEqual([row["verdict"] for row in r.rows], ["as_expected", "unexpected", "unchanged"])
        _, fig = self.texts(r)
        ax = fig.axes[0]
        markers = {(line.get_marker(), line.get_color()) for line in ax.lines if line.get_marker() not in ("None", None, "")}
        # errorbar draws the data points as Line2D with the verdict's marker and colour
        got = {m for m, _ in markers}
        self.assertTrue({"o", "D", "s"} <= got)
        legend = [t.get_text() for t in ax.get_legend().get_texts()]
        self.assertEqual(legend[:3], ["as expected", "still outside", "unexpected"])  # in the fixed order of the verdicts

    def test_a_ring_marks_an_eye_verdict_that_disagrees(self):
        res = self.series(scalar_entry("a"), [5.0, 5.2, 5.1])
        eye.add_eye(self.project, self.watch, "a", "worse", "user (test)", iteration="it2")
        eye.add_eye(self.project, self.watch, "a", "as_expected", "agent (test)", iteration="it1")  # agrees: no ring
        ctx, r = self.f2(res, "a")
        self.assertEqual([(row["iteration"], row["eye"], row["eye_disagrees"]) for row in r.rows],
                         [("it1", "as_expected", False), ("it2", "worse", True), ("it3", "", False)])
        self.assertEqual(r.marked, [{"element": "it2", "label": "eye disagrees", "reason": "the eye said worse by user (test); computed as_expected"}])
        text, fig = self.texts(r)
        rings = [c for c in fig.axes[0].collections if len(c.get_edgecolor()) and tuple(c.get_edgecolor()[0][:3]) == (0.0, 0.0, 0.0)
                 and c.get_facecolor().shape[0] == 0 or (len(c.get_facecolor()) and c.get_facecolor()[0][3] == 0)]
        self.assertEqual(len(rings), 1)
        self.assertEqual(len(rings[0].get_offsets()), 1)  # one ring, around the it2 point
        self.assertIn("eye disagrees", [t.get_text() for t in fig.axes[0].get_legend().get_texts()])

    def test_an_iteration_without_a_value_is_a_gap_with_a_cross_on_the_axis(self):
        res = self.series(scalar_entry("a"), [5.0, None, 5.2])
        ctx, r = self.f2(res, "a")
        row = r.rows[1]
        self.assertEqual((row["iteration"], row["known"], row["y"], row["verdict"], row["reason"]), ("it2", False, None, "unknown", "extract_failed"))
        self.assertEqual(len(r.marked), 1)
        self.assertEqual((r.marked[0]["element"], r.marked[0]["label"]), ("it2", "unknown"))
        self.assertIn("a", r.marked[0]["reason"])  # the extraction error, which names the key path
        _, fig = self.texts(r)
        crosses = [ln for ln in fig.axes[0].lines if ln.get_marker() == "x"]
        self.assertEqual(len(crosses), 1)
        self.assertEqual(list(crosses[0].get_xdata()), [1])
        self.assertEqual(list(crosses[0].get_ydata()), [0.0])  # on the axis (axes coordinate 0)
        line = fig.axes[0].lines[0]  # the thin line through the points is broken at the gap
        self.assertTrue(math.isnan(line.get_ydata()[1]))
        self.assertIn("unknown", [t.get_text() for t in fig.axes[0].get_legend().get_texts()])

    def test_the_locked_baseline_is_a_vertical_line_labelled_baseline(self):
        res = self.series(scalar_entry("a"), [5.0, 5.2], close_last=True)
        iterations.lock_baseline(self.project, "it2")
        write_file(self.root / "m.json", mj(a=5.1))
        res = self.build("it3")
        ctx, r = self.f2(res, "a")
        self.assertEqual([row["baseline"] for row in r.rows], [False, True, False])
        text, fig = self.texts(r)
        lines = [ln for ln in fig.axes[0].lines if ln.get_linestyle() == ":" and len(set(ln.get_xdata())) == 1]
        self.assertEqual([ln.get_xdata()[0] for ln in lines], [1])
        self.assertEqual(to_rgb(lines[0].get_color()), to_rgb("#52514e"))  # neutral dark grey, not a series colour (C7)
        self.assertIn("baseline", text)
        self.assertEqual(ctx.baseline_id, "it2")
        legend = fig.axes[0].get_legend()
        handles = {t.get_text(): h for t, h in zip(legend.get_texts(), legend.legend_handles)}
        self.assertEqual(to_rgb(handles["baseline"].get_color()), to_rgb("#52514e"))

    def test_log_axis_follows_the_rule_and_the_view_option(self):
        wide = self.series(scalar_entry("a", "watch", sig=None), [1.0, 30.0, 500.0])
        self.assertEqual(self.texts(self.f2(wide, "a")[1])[1].axes[0].get_yscale(), "log")  # three decades... two or more
        off = self.series(scalar_entry("a", "watch", sig=None, extra="  view: {logy: false}\n"), [1.0, 30.0, 500.0])
        self.assertEqual(self.texts(self.f2(off, "a")[1])[1].axes[0].get_yscale(), "linear")
        narrow = self.series(scalar_entry("a", "watch", sig=None), [1.0, 3.0, 5.0])
        self.assertEqual(self.texts(self.f2(narrow, "a")[1])[1].axes[0].get_yscale(), "linear")

    def test_a_requested_log_axis_with_a_non_positive_value_falls_back_and_says_so(self):
        res = self.series(scalar_entry("a", "watch", sig=None, extra="  view: {logy: true}\n"), [1.0, 0.0, 5.0])
        _, r = self.f2(res, "a")
        self.assertTrue(any("log axis requested" in n for n in r.notes))
        self.assertEqual(self.texts(r)[1].axes[0].get_yscale(), "linear")


class ExpectationDrawingTests(F2Case):
    def lines(self, fig):
        return [ln for ln in fig.axes[0].lines if ln.get_linestyle() == "--" and len(set(ln.get_ydata())) == 1]

    def test_a_reference_is_shaded_by_its_tolerance(self):
        res = self.series(scalar_entry("a", "reference"), [5.0, 5.5])
        _, r = self.f2(res, "a")
        self.assertEqual({(row["expect_lo"], row["expect_hi"]) for row in r.rows}, {(4.0, 6.0)})  # 5 +- 1.0
        self.assertEqual(r.notes, [])
        self.assertIn("expectation (shaded)", [t.get_text() for t in self.texts(r)[1].axes[0].get_legend().get_texts()])  # one swatch for every shaded expectation (C7)

    def test_a_scalar_null_is_shaded_by_its_nsigma_tolerance(self):
        entry = f"- id: a\n  name: a\n  form: scalar\n  how: {{reader: json, source: m.json, value: a.value, unc: a.unc}}\n  expectation: {{kind: 'null', nsigma: 3, {PROV}}}\n"
        res = self.series(entry, [0.05, -0.02])  # unc = 0.1 -> +-0.3 band
        _, r = self.f2(res, "a")
        self.assertEqual(r.notes, [])
        lo, hi = r.rows[0]["expect_lo"], r.rows[0]["expect_hi"]
        self.assertAlmostEqual(lo, -0.3)
        self.assertAlmostEqual(hi, 0.3)
        self.assertIn("expectation (shaded)", [t.get_text() for t in self.texts(r)[1].axes[0].get_legend().get_texts()])

    def test_a_bound_is_a_line_and_an_absolute_bound_is_two(self):
        res = self.series(scalar_entry("a", "bound"), [5.0, 5.5])
        _, r = self.f2(res, "a")
        self.assertEqual({(row["expect_lo"], row["expect_hi"]) for row in r.rows}, {(None, 8.0)})
        fig = self.texts(r)[1]
        self.assertEqual([ln.get_ydata()[0] for ln in self.lines(fig)], [8.0])
        res = self.series(scalar_entry("a", "abs_bound"), [5.0, 5.5])
        _, r = self.f2(res, "a")
        self.assertEqual({(row["expect_lo"], row["expect_hi"]) for row in r.rows}, {(-8.0, 8.0)})
        self.assertEqual(sorted(ln.get_ydata()[0] for ln in self.lines(self.texts(r)[1])), [-8.0, 8.0])

    def test_other_kinds_are_not_drawn_and_the_card_says_so(self):
        res = self.series(scalar_entry("a", "direction", sig="{rel: 0.05}"), [5.0, 4.0])
        _, r = self.f2(res, "a")
        self.assertEqual({(row["expect_lo"], row["expect_hi"]) for row in r.rows}, {(None, None)})
        self.assertEqual(r.notes, ["the expectation kind 'direction' has no drawing geometry: nothing is shaded"])
        fig = self.texts(r)[1]
        self.assertEqual([p for p in fig.axes[0].patches], [])  # nothing shaded
        res = self.series(scalar_entry("a", "watch", sig=None), [5.0, 4.0])
        self.assertEqual(self.f2(res, "a")[1].notes, ["no expectation yet: nothing is shaded"])

    def test_a_non_scalar_plots_its_distance_with_the_line_at_one(self):
        watch = (f"- id: v\n  name: vals\n  form: vector\n  how: {{reader: csv, source: v.csv, column: y, unc: u}}\n"
                 f"  expectation: {{kind: band, lo: 0, hi: 10, {PROV}}}\n  significance: {{nsigma: 3}}\n")
        self.make(watch, {"v.csv": "y,u\n5,0.1\n5,0.1\n"})
        self.build("it1", close=True)
        write_file(self.root / "v.csv", "y,u\n5,0.1\n9,0.1\n")
        res = self.build("it2")
        ctx, r = self.f2(res, "v")
        self.assertEqual([row["y"] for row in r.rows], [0.0, 0.8])  # the distance: the worst element, 9 in [0, 10]
        self.assertEqual({(row["expect_lo"], row["expect_hi"]) for row in r.rows}, {(0.0, 1.0)})
        self.assertEqual([row["unc"] for row in r.rows], [None, None])
        text, fig = self.texts(r)
        self.assertIn("distance to expectation d", text)
        self.assertIn([1.0], [list(set(ln.get_ydata())) for ln in fig.axes[0].lines if ln.get_linestyle() == "--"])  # the line d = 1

    def test_an_infinite_distance_is_an_arrow_at_the_top_and_a_mark(self):
        watch = (f"- id: c\n  name: model\n  form: curve\n  how: {{reader: csv, source: c.csv, x_lo: x_lo, x_hi: x_hi, y: y, unc: unc}}\n"
                 f"  expectation: {{kind: reference, ref: {REF_SPEC}, tolerance: {{abs: 0}}, {PROV}}}\n  significance: {{nsigma: 3}}\n")
        self.make(watch, {"c.csv": csv_text([1.0, 2.0, 3.0]), "ref.csv": csv_text([1.0, 2.0, 3.0], [0.0] * 3)})
        self.build("it1", close=True)
        write_file(self.root / "c.csv", csv_text([1.0, 2.5, 3.0]))
        res = self.build("it2")
        ctx, r = self.f2(res, "c")
        self.assertEqual([row["y"] for row in r.rows], [0.0, math.inf])
        self.assertEqual([row["d"] for row in r.rows], [0.0, math.inf])
        self.assertEqual(r.marked, [{"element": "it2", "label": "infinite distance", "reason": "d = inf: no tolerance is left to measure against"}])
        _, fig = self.texts(r)
        arrows = [a for a in fig.axes[0].texts if a.arrowprops is not None]
        self.assertEqual(len(arrows), 1)
        self.assertEqual(arrows[0].xy, (1, 1.0))  # at the top of the axis, above the it2 tick
        # the CSV text of the infinity is the word
        from vizkit.figures.base import csv_cell

        self.assertEqual(csv_cell(r.rows[1]["y"]), "inf")

    def test_a_non_scalar_without_any_distance_has_nothing_to_plot(self):
        watch = (f"- id: v\n  name: vals\n  form: vector\n  how: {{reader: csv, source: v.csv, column: y}}\n  expectation: {{kind: watch}}\n")
        self.make(watch, {"v.csv": "y\n1\n2\n"})
        _, r = self.f2(self.build(), "v")
        self.assertIsNone(r.draw)
        self.assertIn("nothing to plot", r.title)
        self.assertIn("the expectation gives no distance", r.notes[-1])


class FarExpectationTests(F2Case):
    """Found by looking at the demo: a bound that lies far above the data was in the legend but nowhere on the plot."""

    @staticmethod
    def legend(fig):
        legend = fig.axes[0].get_legend()
        return [t.get_text() for t in legend.get_texts()] if legend else []

    def far_bound(self):
        return scalar_entry("a", "bound").replace("hi: 8", "hi: 5000")

    def test_a_bound_far_above_the_data_is_said_in_words_and_is_not_in_the_legend(self):
        res = self.series(self.far_bound(), [5.0, 5.2, 4.8, 5.1])
        ctx, r = self.f2(res, "a")
        shown = ctx.data["a"].expect.ref_display
        text, fig = self.texts(r)
        self.assertIn(f"expectation {shown} lies above the plotted range", text)
        self.assertNotIn("bound", self.legend(fig))
        self.assertEqual(r.notes, [f"expectation {shown} lies above the plotted range, so it is not drawn"])
        self.assertEqual({(row["expect_lo"], row["expect_hi"]) for row in r.rows}, {(None, 5000.0)})  # the numbers are still in the csv
        self.assertLess(fig.axes[0].get_ylim()[1], 10)  # and the data are not squashed

    def test_the_baseline_label_makes_room_for_a_note_at_the_top(self):
        def baseline_label_y(entry):
            res = self.series(entry, [5.0, 5.2, 4.8, 5.1])
            ctx = self.context(res)
            ctx.baseline_id = "it2"  # a locked baseline, so that the label is drawn
            r = self.project.view("f2_trend").func(ctx, FigureSpec("F2-a", "F2", "f2_trend", ["a"]))
            fig = self.texts(r)[1]
            return [t.get_position()[1] for t in fig.axes[0].texts if "baseline" in t.get_text()]

        self.assertEqual(baseline_label_y(self.far_bound()), [0.01])  # the note about the bound above the window is at the top
        self.assertEqual(baseline_label_y(scalar_entry("a")), [0.99])

    def test_a_bound_below_the_data_and_a_band_off_the_window_say_below_and_above(self):
        res = self.series(scalar_entry("a", "bound").replace("hi: 8", "lo: -5000"), [5.0, 5.2, 4.8, 5.1])
        ctx, r = self.f2(res, "a")
        self.assertIn("lies below the plotted range", self.texts(r)[0])
        res = self.series(scalar_entry("a").replace("lo: 4, hi: 6", "lo: 400, hi: 600"), [5.0, 5.2, 4.8, 5.1])
        ctx, r = self.f2(res, "a")
        text, fig = self.texts(r)
        self.assertIn(f"expectation {ctx.data['a'].expect.ref_display} lies above the plotted range", text)
        self.assertNotIn("band", self.legend(fig))

    def test_two_bounds_on_both_sides_of_the_window_are_said_to_enclose_it(self):
        res = self.series(scalar_entry("a", "abs_bound").replace("hi: 8", "hi: 5000"), [5.0, 5.2, 4.8, 5.1])  # |x| <= 5000: the data sit between the lines
        text, fig = self.texts(self.f2(res, "a")[1])
        self.assertIn("lies on both sides of the plotted range", text)
        self.assertNotIn("bound", self.legend(fig))

    def test_an_expectation_that_shows_is_drawn_and_listed_without_a_note(self):
        res = self.series(scalar_entry("a", "bound"), [5.0, 5.2, 4.8, 5.1])  # the bound 8 is within reach: it sets the window
        _, r = self.f2(res, "a")
        text, fig = self.texts(r)
        self.assertIn("bound", self.legend(fig))
        self.assertNotIn("plotted range", text)
        self.assertEqual(r.notes, [])
        res = self.series(scalar_entry("a").replace("lo: 4, hi: 6", "lo: -4000, hi: 4000"), [5.0, 5.2, 4.8, 5.1])  # a band that covers the whole window
        _, r = self.f2(res, "a")
        text, fig = self.texts(r)
        self.assertIn("expectation (shaded)", self.legend(fig))
        self.assertNotIn("plotted range", text)

    def test_the_blind_figure_says_it_too_and_names_no_verdict(self):
        res = self.series(self.far_bound(), [5.0, 5.2, 4.8, 5.1])
        ctx, r = self.f2(res, "a", blind=True)
        text, fig = self.texts(r)
        self.assertIn("lies above the plotted range", text)
        for word in VERDICT_WORDS:
            self.assertNotIn(word, text.lower(), word)

    def test_the_panel_says_it_briefly(self):
        res = self.series(self.far_bound(), [5.0, 5.2, 4.8, 5.1])
        ctx = self.context(res)
        r = self.project.view("f2_panel").func(ctx, FigureSpec("F2-panel", "F2", "f2_panel", ["a"], overview=True))
        text, _ = self.texts(r)
        self.assertIn(f"{ctx.data['a'].expect.ref_display}: above the plot", text)


class BlindTrendTests(F2Case):
    def setUp(self):
        super().setUp()
        res = self.series(scalar_entry("a"), [5.0, 7.0, None, 7.0], close_last=False)
        eye.add_eye(self.project, self.watch, "a", "worse", "user (test)", iteration="it2")
        self.res = res

    def test_a_blind_trend_has_the_same_points_and_no_verdict_anywhere(self):
        _, ordinary = self.f2(self.res, "a")
        ctx, blind = self.f2(self.res, "a", blind=True)
        self.assertEqual(blind.columns, ["iteration", "x", "known", "y", "unc", "d", "expect_lo", "expect_hi", "baseline"])
        for col in blind.columns:
            self.assertEqual([r[col] for r in blind.rows], [r[col] for r in ordinary.rows], col)
        self.assertEqual(blind.marked, [])
        text, fig = self.texts(blind)
        for word in VERDICT_WORDS + ("eye", "d = ", "unknown"):
            self.assertNotIn(word, text, word)
        self.assertNotIn("ring", blind.caption)
        # every point has the one neutral style: no verdict colour
        colours = {tuple(ln.get_color()) if not isinstance(ln.get_color(), str) else ln.get_color() for ln in fig.axes[0].lines if ln.get_marker() == "o"}
        self.assertEqual(colours, {style.BLIND_POINT["color"]})
        legend = [t.get_text() for t in fig.axes[0].get_legend().get_texts()]
        self.assertIn("no value", legend)  # the gap is shown, without calling it a verdict
        self.assertFalse([c for c in fig.axes[0].collections if len(c.get_edgecolor()) and tuple(c.get_edgecolor()[0][:3]) == (0.0, 0.0, 0.0)])  # no eye ring

    def test_the_ordinary_trend_does_name_them(self):
        _, ordinary = self.f2(self.res, "a")
        text, _ = self.texts(ordinary)
        self.assertIn("unexpected", text)
        self.assertIn("eye disagrees", text)
        self.assertEqual({m["label"] for m in ordinary.marked}, {"eye disagrees", "unknown"})


class PanelTests(F2Case):
    def project_of(self, n):
        watch = "".join(scalar_entry(f"p{i:02d}", "band" if i % 2 else "watch", sig="{nsigma: 3}" if i % 2 else None) for i in range(n))
        self.make(watch, {"m.json": mj(**{f"p{i:02d}": 5.0 for i in range(n)})})
        for it, shift in (("it1", 0.0), ("it2", 0.3), ("it3", 0.1)):
            write_file(self.root / "m.json", mj(**{f"p{i:02d}": 5.0 + shift for i in range(n)}))
            res = self.build(it, close=(it != "it3"))
        return res

    def panel(self, res, n, blind=False):
        ctx = self.context(res, blind)
        spec = FigureSpec("F2-panel", "F2", "f2_panel", [f"p{i:02d}" for i in range(n)], overview=True)
        return ctx, self.project.view("f2_panel").func(ctx, spec)

    def test_the_layout_is_four_columns_in_the_watch_list_order(self):
        self.assertEqual([panel_shape(n) for n in (0, 1, 2, 4, 5, 8, 19)], [(1, 1), (1, 1), (1, 2), (1, 4), (2, 4), (2, 4), (5, 4)])

    def test_one_parameter(self):
        res = self.project_of(1)
        _, r = self.panel(res, 1)
        _, fig = self.texts(r)
        self.assertEqual(len([ax for ax in fig.axes if ax.get_visible()]), 1)
        self.assertEqual(r.figsize, (2.9 * 1 + 0.6, 2.3 * 1 + 1.0))

    def test_four_parameters_make_one_row(self):
        res = self.project_of(4)
        _, r = self.panel(res, 4)
        _, fig = self.texts(r)
        axes = [ax for ax in fig.axes if ax.get_visible()]
        self.assertEqual(len(axes), 4)
        self.assertEqual(len({round(ax.get_position().y0, 3) for ax in axes}), 1)  # a single row
        self.assertEqual([ax.get_title(loc="left") for ax in axes], [f"p{i:02d}: " + label for i, label in enumerate(["watch", "as expected", "watch", "as expected"])])

    def test_nineteen_parameters_make_five_rows_with_the_last_cell_empty(self):
        res = self.project_of(19)
        _, r = self.panel(res, 19)
        _, fig = self.texts(r)
        self.assertEqual(len(fig.axes), 20)  # a 5 x 4 grid
        self.assertEqual(len([ax for ax in fig.axes if ax.get_visible()]), 19)
        self.assertEqual(len({round(ax.get_position().y0, 3) for ax in fig.axes}), 5)
        titles = [ax.get_title(loc="left") for ax in fig.axes if ax.get_visible()]
        self.assertEqual([t.split(":")[0] for t in titles], [f"p{i:02d}" for i in range(19)])  # the watch-list order
        self.assertEqual(r.figsize, (2.9 * 4 + 0.6, 2.3 * 5 + 1.0))

    def test_one_shared_legend(self):
        res = self.project_of(8)
        _, r = self.panel(res, 8)
        _, fig = self.texts(r)
        self.assertEqual(len(fig.legends), 1)
        labels = [t.get_text() for t in fig.legends[0].get_texts()]
        self.assertEqual(len(labels), len(set(labels)))  # each entry once
        self.assertIn("watch", labels)
        self.assertIn("as expected", labels)
        self.assertEqual([ax.get_legend() for ax in fig.axes], [None] * len(fig.axes))  # none of the panels has its own

    def test_the_numbers_are_every_parameter_at_every_iteration(self):
        res = self.project_of(4)
        _, r = self.panel(res, 4)
        self.assertEqual(r.columns, ["parameter", "iteration", "x", "known", "y", "unc", "d", "verdict"])
        self.assertEqual(len(r.rows), 4 * 3)
        self.assertEqual([row["parameter"] for row in r.rows[:3]], ["p00"] * 3)
        self.assertEqual([row["y"] for row in r.rows[:3]], [5.0, 5.3, 5.1])
        self.assertEqual(r.params_served, ["p00", "p01", "p02", "p03"])

    def test_a_blind_panel_titles_the_parameters_with_their_id_only(self):
        res = self.project_of(4)
        _, r = self.panel(res, 4, blind=True)
        text, fig = self.texts(r)
        self.assertEqual([ax.get_title(loc="left") for ax in fig.axes if ax.get_visible()], ["p00", "p01", "p02", "p03"])
        for word in VERDICT_WORDS + ("watch",):
            self.assertNotIn(word, text, word)
        self.assertNotIn("verdict", r.columns)
        self.assertEqual(r.marked, [])
        self.assertNotIn("verdict", r.caption)

    def test_the_panel_figure_is_a_figure_of_the_inventory(self):
        from vizkit.figures.inventory import plan_inventory

        res = self.project_of(4)
        previous = {it.param.id: it.previous is not None for it in res.gathered.items}
        specs = plan_inventory(self.project, self.watch, self.products, lambda pid: previous.get(pid, False))
        self.assertEqual(specs[0].id, "F2-panel")
        self.assertEqual(specs[0].view, "f2_panel")
        self.assertEqual(specs[0].params, ["p00", "p01", "p02", "p03"])
        self.assertEqual([s.id for s in specs if s.family == "F2"], ["F2-panel", "F2-p00", "F2-p01", "F2-p02", "F2-p03"])

    def test_the_marks_of_the_panel_name_their_parameter(self):
        res = self.project_of(2)
        eye.add_eye(self.project, self.watch, "p01", "worse", "user (test)", iteration="it2")
        _, r = self.panel(res, 2)
        self.assertEqual([m["element"] for m in r.marked], ["p01@it2"])


if __name__ == "__main__":
    unittest.main()
