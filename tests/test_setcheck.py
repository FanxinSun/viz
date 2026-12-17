"""Tests for what a reader sees across a figure and a figure set (docs/DESIGN.md, sections 1, 2, 5 and 6): panel letters, the case of
interest, the two fills of a comparison, and the checks of ``vizkit.figures.setcheck``. Every check is shown to fail on a planted fault."""

from __future__ import annotations

import unittest

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.colors import to_hex
from matplotlib.figure import Figure
from matplotlib.lines import Line2D

from vizkit import style
from vizkit.figures import craft, setcheck


def two_panels(titles, figsize=(9.0, 4.0)):
    fig = Figure(figsize=figsize)
    FigureCanvasAgg(fig)
    axes = [fig.add_subplot(1, len(titles), i + 1) for i in range(len(titles))]
    for ax, title in zip(axes, titles):
        ax.plot([0, 1], [0, 1])
        if title:
            ax.set_title(title, loc="left")
    return fig, axes


def kinds(findings, severity=None):
    return sorted(f["kind"] for f in findings if severity is None or f["severity"] == severity)


class TraceTests(unittest.TestCase):
    def setUp(self):
        self.ax = Figure().subplots()
        self.sample = ([0, 1, 1, 2, 3], [1, 2, 1, 2, 5])
        self.expected = {"first": self.sample, "short": ([0, 1], [1, 2])}
        self.first, = self.ax.plot(*self.sample, gid="observed:first")
        self.short, = self.ax.plot(*self.expected["short"], gid="observed:short")
        self.ax.plot([0, 3], [1, 4], "--", label="fit")
        self.ax.axvline(2, linestyle=":")

    def check(self, **kwargs):
        return setcheck.check_traces(self.ax, self.expected, figure="trial", **kwargs)

    def test_short_run_belongs_in_overview_but_cannot_test_late_fit(self):
        self.assertEqual(self.check(), [])
        issue, = self.check(window=(1, 3))
        self.assertEqual((issue["kind"], issue["figure"], issue["severity"]), ("window_unsupported", "trial", "fail"))
        self.assertIn("short", issue["what"])
        self.assertEqual(self.check(window=(0, 1)), [])

    def test_line_crossing_empty_interval_is_not_a_measurement(self):
        self.assertEqual(kinds(self.check(window=(0.2, 0.8))), ["window_unsupported"] * 2)

    def test_crop_between_samples_cannot_hide_part_of_the_question(self):
        self.ax.set_xlim(0.5, 2.5)
        self.assertEqual(kinds(self.check(window=(0.25, 1))), ["window_clipped"])

    def test_zoom_checks_only_required_pairs_and_accepts_reversed_axes(self):
        self.ax.set(xlim=(1, 0), ylim=(2, 1))
        self.assertEqual(self.check(window=(0, 1)), [])
        issue, = self.check()
        self.assertEqual(issue["kind"], "trace_clipped")
        self.assertIn("3 of 5", issue["what"])
        self.ax.set_ylim(1, 1.9)
        self.assertEqual(kinds(self.check(window=(0, 1))), ["trace_clipped"] * 2)

    def test_mismatched_run_order_or_values_fail_even_at_the_same_count(self):
        self.first.set_ydata([1, 1, 2, 2, 5])
        self.assertEqual(kinds(self.check()), ["trace_changed"])
        self.first.set_data([0, 1, 2, 3], [1, 2, 2, 5])
        self.assertEqual(kinds(self.check()), ["trace_changed"])

    def test_missing_duplicate_extra_or_hidden_runs(self):
        self.short.set_visible(False)
        self.assertEqual(kinds(self.check()), ["hidden_trace"])
        self.short.set_gid("observed:first")
        self.assertEqual(kinds(self.check()), ["trace_count"] * 2)
        self.short.set_gid("observed:other")
        self.assertEqual(kinds(self.check()), ["trace_count", "unexpected_trace"])

    def test_gap_and_all_missing_are_distinct(self):
        import numpy as np

        for values, issues in [([1, np.nan], []), ([np.nan, np.nan], ["empty_trace"])]:
            self.expected["short"] = ([0, 1], values)
            self.short.set_data(*self.expected["short"])
            self.assertEqual(kinds(self.check()), issues)
            self.assertTrue(self.check(window=(0, 1)))

    def test_empty_roster_and_bad_intervals_are_refused(self):
        with self.assertRaises(ValueError):
            setcheck.check_traces(self.ax, {})
        with self.assertRaises(ValueError):
            setcheck.check_traces(self.ax, {"first": ([1, 2], [1])})
        for window in ((1, 1), (2, 1), (0, float("inf")), (float("nan"), 1)):
            with self.assertRaises(ValueError):
                self.check(window=window)


class PanelLetterTests(unittest.TestCase):
    def test_the_prefix_is_a_letter_in_reading_order(self):
        self.assertEqual([craft.panel_prefix(i) for i in range(4)], ["A.", "B.", "C.", "D."])
        with self.assertRaises(ValueError):
            craft.panel_prefix(26)

    def test_lettered_panels_in_reading_order_pass(self):
        fig = Figure(figsize=(9.0, 7.0))
        FigureCanvasAgg(fig)
        gs = fig.add_gridspec(2, 2)
        for k, cell in enumerate((gs[0, :], gs[1, 0], gs[1, 1])):
            ax = fig.add_subplot(cell)
            craft.panel_title(ax, f"Panel {k}", prefix=craft.panel_prefix(k))
        self.assertEqual([t for _, t in setcheck.panels(fig)], ["A. Panel 0", "B. Panel 1", "C. Panel 2"])
        self.assertEqual(setcheck.check_conventions(fig), [])

    def test_a_panel_named_by_its_position_is_found(self):
        for title in ("Top. Timeline", "Bottom-Left. Breakdown", "Upper right: Benchmark", "(left) Overview"):
            fig, _ = two_panels([title, "B. Other"])
            self.assertIn("panel_named_by_position", kinds(setcheck.check_conventions(fig)), title)
        fig, _ = two_panels(["Topology of the network", "Right-handed share"])  # a word that only begins like a position
        self.assertEqual(setcheck.check_conventions(fig), [])

    def test_letters_out_of_reading_order_or_missing_on_one_panel_are_found(self):
        for titles in (["B. First", "A. Second"], ["A. First", "Second"], ["A. First", "C. Second"]):
            fig, _ = two_panels(titles)
            self.assertEqual(kinds(setcheck.check_conventions(fig)), ["panel_letters"], titles)

    def test_small_multiples_without_letters_pass_alone_and_are_asked_for_letters_in_a_set(self):
        fig, _ = two_panels(["offset", "width"])
        self.assertEqual(setcheck.check_conventions(fig), [])
        self.assertEqual(kinds(setcheck.check_set({"fig1": fig})), ["panel_letters"])
        self.assertEqual(setcheck.check_set({"fig1": fig}, lettered=False), [])
        one, _ = two_panels(["only one panel"])
        self.assertEqual(setcheck.check_set({"fig1": one}), [])  # a single panel needs no letter


class ColourMeaningTests(unittest.TestCase):
    @staticmethod
    def figure(left, right):
        """Two panels, each with a legend of ``[(label, colour)]``."""
        fig, axes = two_panels(["A. Left", "B. Right"])
        for ax, entries in zip(axes, (left, right)):
            ax.legend(handles=[Line2D([], [], color=c, label=lab) for lab, c in entries])
        return fig

    def test_one_thing_in_two_colours_is_a_warning(self):
        fig = self.figure([("unit 1", style.PETROFF6[0])], [("unit 1", style.PETROFF6[1])])
        found = setcheck.check_conventions(fig)
        self.assertEqual(kinds(found, "warn"), ["label_two_colours"])
        self.assertIn("'unit 1' is drawn in 2 colours", found[0]["what"])

    def test_one_colour_with_two_meanings_in_two_legends_is_a_note(self):
        fig = self.figure([("unit 1", style.PETROFF6[0])], [("mean", style.PETROFF6[0])])
        found = setcheck.check_conventions(fig)
        self.assertEqual((kinds(found, "note"), kinds(found, "warn")), (["colour_two_meanings"], []))

    def test_a_second_dimension_inside_one_legend_and_greys_are_not_findings(self):
        fig = self.figure([("limit low", style.ACCENTS["crimson"]), ("limit high", style.ACCENTS["crimson"])], [("fit", "#333333")])
        self.assertEqual(setcheck.check_conventions(fig), [])
        fig = self.figure([("fit", "#333333")], [("parity", "#333333")])
        self.assertEqual(setcheck.check_conventions(fig), [])

    def test_the_same_thing_keeps_its_colour_across_the_figures_of_a_set(self):
        fig1 = self.figure([("unit 1", style.PETROFF6[0])], [("unit 2", style.PETROFF6[1])])
        fig2 = self.figure([("unit 1", style.PETROFF6[2])], [("unit 2", style.PETROFF6[1])])
        self.assertEqual(setcheck.check_set({"fig1": fig1}), [])
        other = self.figure([("mean", style.PETROFF6[0])], [("spread", style.PETROFF6[1])])  # a palette of six is used again in the next figure
        self.assertEqual(setcheck.check_set({"fig1": fig1, "fig3": other}), [])
        found = setcheck.check_set({"fig1": fig1, "fig2": fig2})
        self.assertEqual(kinds(found, "warn"), ["label_two_colours"])
        self.assertIn("fig1", found[0]["what"])
        self.assertIn("fig2", found[0]["what"])

    def test_handles_of_every_kind_give_their_colour(self):
        fig, (ax, _) = two_panels(["A. Left", "B. Right"])
        ax.bar([0, 1], [1, 2], color=style.PETROFF6[1], label="bars")
        ax.scatter([0, 1], [1, 2], c=style.PETROFF6[2], label="points")
        ax.plot([0, 1], [1, 2], color=style.PETROFF6[3], label="line")
        ax.plot([0], [1], color="black", marker="s", markerfacecolor=style.PETROFF6[5], linestyle="none", label="marker")
        ax.legend()
        got = {e["label"]: e["color"] for e in setcheck.legend_entries(fig)}
        self.assertEqual(got, {"bars": style.PETROFF6[1], "points": style.PETROFF6[2], "line": style.PETROFF6[3], "marker": style.PETROFF6[5]})


class FocusTests(unittest.TestCase):
    def marked(self):
        fig, (ax_a, ax_b) = two_panels(["A. Traces", "B. Per run"])
        craft.focus_line(ax_a, [0, 1], [0.2, 0.9], "run 5", label="run 5")
        craft.focus_points(ax_a, [1.0], [0.9], "run 5")
        ax_b.clear()
        ax_b.set_title("B. Per run", loc="left")
        ax_b.bar([0, 1, 2], [3, 4, 5])
        ax_b.set_xticks([0, 1, 2], ["run 4", "run 5", "run 6"])
        craft.focus_band(ax_b, 0.5, 1.5, "run 5")
        tick = craft.focus_tick(ax_b, "run 5", "run 5")
        return fig, tick

    def test_the_helpers_draw_one_visual_language_and_tag_it(self):
        fig, tick = self.marked()
        self.assertEqual(setcheck.focus_cases(fig), {"run 5"})
        self.assertEqual(to_hex(tick.get_color()), style.FOCUS["color"])
        self.assertEqual(tick.get_fontweight(), "bold")
        tagged = fig.findobj(lambda a: a.get_gid() == f"{style.FOCUS['gid']}:run 5")
        self.assertEqual(len(tagged), 4)  # the line, the points, the band, the tick label
        handle = craft.focus_handle("run 5 (the failed check)")
        self.assertEqual((to_hex(handle.get_color()), handle.get_marker()), (style.FOCUS["color"], style.FOCUS["marker"]))

    def test_a_tick_that_is_not_there_and_a_case_without_a_name_are_refused(self):
        fig, (ax, _) = two_panels(["A. Left", "B. Right"])
        ax.set_xticks([0, 1], ["run 4", "run 5"])
        with self.assertRaises(ValueError):
            craft.focus_tick(ax, "run 9", "run 9")
        with self.assertRaises(ValueError):
            craft.focus_tick(ax, 7, "run 9")
        with self.assertRaises(ValueError):
            craft.focus_points(ax, [0], [0], " ")
        self.assertEqual(craft.focus_tick(ax, 1, "run 5").get_text(), "run 5")

    def test_a_figure_of_the_set_that_does_not_mark_the_case_is_found(self):
        marked, _ = self.marked()
        plain, _ = two_panels(["A. Left", "B. Right"])
        self.assertEqual(setcheck.check_set({"fig1": marked}, focus=["run 5"]), [])
        found = setcheck.check_set({"fig1": marked, "fig2": plain}, focus=["run 5"])
        self.assertEqual([(f["kind"], f["figure"]) for f in found], [("focus_not_marked", "fig2")])
        found = setcheck.check_set({"fig1": marked, "fig2": plain}, focus=["run 5", "run 6"], no_focus={"fig2": "a workflow, not a plot of runs"})
        self.assertEqual([(f["kind"], f["figure"]) for f in found], [("focus_not_marked", "fig1")])  # run 6 is marked nowhere
        self.assertIn("'run 6'", found[0]["what"])

    def test_the_focus_colour_is_the_cases_alone_in_a_set_that_declares_one(self):
        fig, _ = self.marked()
        ax = fig.axes[0]
        ax.axhline(0.5, color=style.FOCUS["color"], linestyle="--", label="limit")
        ax.legend(handles=[craft.focus_handle("run 5 (the failed check)", kind="line"), *ax.get_legend_handles_labels()[0][-1:]])
        self.assertEqual(setcheck.check_set({"fig1": fig}), [])  # no case declared: the colour is free
        found = setcheck.check_set({"fig1": fig}, focus=["run 5"])
        self.assertEqual([(f["kind"], f["severity"], f["figure"]) for f in found], [("focus_colour_reused", "warn", "fig1")])
        self.assertIn("'limit' is drawn in the colour of the case of interest", found[0]["what"])

    def test_the_case_is_one_thing_whether_a_line_a_marker_or_a_band_marks_it(self):
        figs = {}
        for name, kind in (("fig1", "line"), ("fig2", "band"), ("fig3", "marker")):
            figs[name], _ = self.marked()
            figs[name].axes[0].legend(handles=[craft.focus_handle("run 5", kind=kind)])
        self.assertEqual({e["color"] for f in figs.values() for e in setcheck.legend_entries(f)}, {style.FOCUS["color"]})
        self.assertEqual(setcheck.check_set(figs, focus=["run 5"]), [])
        with self.assertRaises(ValueError):
            craft.focus_handle("run 5", kind="box")

    def test_a_colour_too_close_to_the_focus_colour_is_found_too(self):
        for color, close in ((style.PETROFF6[2], True), (style.STATUS["critical"], True), (style.PETROFF6[1], False), (style.PETROFF6[3], False)):
            fig, _ = self.marked()
            fig.axes[0].legend(handles=[Line2D([], [], color=color, label="unit 3")])
            found = setcheck.check_set({"fig1": fig}, focus=["run 5"])
            self.assertEqual(kinds(found), ["focus_colour_reused"] if close else [], color)
            if close:
                self.assertIn(f"'unit 3' is drawn in {color}, too close to the colour of the case of interest", found[0]["what"])


class HiddenAndMustShowTests(unittest.TestCase):
    def figure(self, text):
        fig, (ax, _) = two_panels(["A. Left", "B. Right"])
        ax.text(0.5, 0.5, text, transform=ax.transAxes)
        return fig

    def test_a_hidden_term_that_is_drawn_fails_whatever_its_case_and_across_a_line_break(self):
        for text in ("Estimator B minus estimator A", "computed with ESTIMATOR\nB", "estimator  b"):
            found = setcheck.check_set({"fig1": self.figure(text)}, hidden=["estimator B"])
            self.assertEqual([(f["kind"], f["severity"]) for f in found], [("hidden_term_drawn", "fail")], text)
        self.assertEqual(setcheck.check_set({"fig1": self.figure("estimator A only")}, hidden=["estimator B"]), [])

    def test_a_hidden_quantity_that_is_only_read_fails_too(self):
        fig = self.figure("difference of the two estimates (mm)")  # no word names the hidden method: the column does
        found = setcheck.check_set({"fig1": fig}, hidden=["est_b"], exposed={"fig1": ["x", "est_a", "EST_B"]})
        self.assertEqual([(f["kind"], f["severity"]) for f in found], [("hidden_term_read", "fail")])
        self.assertEqual(setcheck.check_set({"fig1": fig}, hidden=["est_b"], exposed={"fig1": ["x", "est_a"]}), [])
        self.assertEqual(list(setcheck.strings_of({"x": "est_a", "zoom": {"markers": [{"label": "settled"}], "n": 3}, "y": ["est_b"]})), ["est_a", "settled", "est_b"])

    def test_a_term_that_must_show_and_is_gone_fails(self):
        with_it, without = self.figure("values read from the recorded trace"), self.figure("values")
        self.assertEqual(setcheck.check_set({"fig1": with_it, "fig2": without}, must_show=["from the recorded trace"]), [])
        found = setcheck.check_set({"fig1": without, "fig2": self.figure("more values")}, must_show=["from the recorded trace"])
        self.assertEqual([(f["kind"], f["severity"], f["figure"]) for f in found], [("must_show_missing", "fail", "")])
        found = setcheck.check_set({"fig1": with_it, "fig2": without}, must_show=[{"term": "from the recorded trace", "in": ["fig1", "fig2"]}])
        self.assertEqual([(f["kind"], f["figure"]) for f in found], [("must_show_missing", "fig2")])

    def test_the_counts_and_the_line_of_a_finding(self):
        found = setcheck.check_set({"fig1": self.figure("estimator B")}, hidden=["estimator B"], focus=["run 5"])
        self.assertEqual(setcheck.counts(found), {"fail": 1, "warn": 1, "note": 0})
        self.assertEqual(setcheck.line(found[0]), "WARN  fig1  focus_not_marked  figure: the case of interest 'run 5' is not marked: mark it as in the other figures, "
                                                 "or give this figure a no_focus reason")


class StepBoxTests(unittest.TestCase):
    def test_one_flag_sets_the_fill_and_the_bold(self):
        fig = Figure(figsize=(6.0, 4.0))
        FigureCanvasAgg(fig)
        ax = fig.add_subplot(1, 1, 1)
        ax.set_xlim(0, 10)
        ax.set_ylim(0, 10)
        same, same_texts = craft.step_box(ax, 1, 6, 8, 2, ["4. Warm up the sensor", "Wait for 60 s"])
        new, new_texts = craft.step_box(ax, 1, 2, 8, 3, ["5. Zero the scale", ("Read the offset from the recorded trace", True), ("Correct the two readings with it", True)])
        fills = style.CHANGE_FILLS
        self.assertEqual((to_hex(same.get_facecolor()), to_hex(new.get_facecolor())), (fills["unchanged"]["facecolor"], fills["changed"]["facecolor"]))
        self.assertEqual((same.get_gid(), new.get_gid()), ("viz-step:unchanged", "viz-step:changed"))
        self.assertEqual([t.get_fontweight() for t in same_texts], ["normal", "normal"])
        self.assertEqual([t.get_fontweight() for t in new_texts], ["normal", "bold", "bold"])  # every changed line, and no other
        self.assertEqual(same.get_linewidth(), new.get_linewidth())  # the border says nothing
        legend = craft.change_legend(ax)
        self.assertEqual([t.get_text() for t in legend.get_texts()], ["unchanged", "changed (the changed lines are bold)"])
        self.assertEqual([to_hex(h.get_facecolor()) for h in legend.legend_handles], [fills["unchanged"]["facecolor"], fills["changed"]["facecolor"]])
        with self.assertRaises(ValueError):
            craft.step_box(ax, 0, 0, 1, 1, [])


if __name__ == "__main__":
    unittest.main()
