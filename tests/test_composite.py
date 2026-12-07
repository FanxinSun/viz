"""Tests for F5 composite views (diagnostic_triptych and timeline_summary), viz layout-check, and viz set-check on a set of the two."""

from __future__ import annotations

import csv
import json
import math
import unittest
from pathlib import Path

import matplotlib
from common import TempCase, call_main, make_project, write_file
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.colors import to_hex
from matplotlib.figure import Figure
from matplotlib.text import Text
from test_figures_f1 import VERDICT_WORDS
from vizkit import build, cards, iterations, style
from vizkit.figures import craft, setcheck
from vizkit.figures.context import build_context
from vizkit.figures.inventory import plan_inventory


def _samples_csv() -> str:
    rows = ["run_id,group,mode,coord,ch_a,ch_b"]
    for g, slope, offset in (("grp_1", 1.03, 0.015), ("grp_2", 0.99, 0.005), ("grp_3", 1.01, -0.004)):
        for mode, factor in (("mode_a", 1.0), ("mode_b", 1.02)):
            for k in range(25):
                xa = 0.02 + k * 0.045
                xb = slope * factor * xa + offset + 0.008 * math.sin(k * 0.6)
                coord = 100.0 + k * 2.5
                rows.append(f"{g}_{mode},{g},{mode},{coord:.2f},{xa:.5f},{xb:.5f}")
    return "\n".join(rows) + "\n"


def _timeline_csv(scale: float = 1.0) -> str:
    rows = ["t_s,pos_mm,log_mb"]
    for i in range(60):
        t = i * 2.0
        pos = 105.0 + 45.0 * math.sin(i / 10.0) * scale
        mb = 0.03 * i
        rows.append(f"{t:.1f},{pos:.2f},{mb:.3f}")
    return "\n".join(rows) + "\n"


def _breakdown_csv() -> str:
    return (
        "run_label,phase_ms,end_ms,pct_budget\n"
        "run_01,620,82,0.57\n"
        "run_02,590,79,0.54\n"
        "run_03,310,74,0.35\n"
        "run_04,295,69,0.34\n"
    )


def _benchmark_csv() -> str:
    return (
        "case,before_ms,after_ms\n"
        "in_proc_a,703.9,86.9\n"
        "cli_a,1108.0,470.8\n"
        "in_proc_b,547.3,68.3\n"
    )


class CompositeViewsTests(TempCase):
    def setUp(self):
        super().setUp()
        self.root = make_project(
            self.tmp / "proj",
            products=(
                "- id: samples\n  stage: s1\n  role: product\n  format: csv\n  path: samples.csv\n"
                "- id: trace_a\n  stage: s1\n  role: product\n  format: csv\n  path: trace_a.csv\n"
                "- id: trace_b\n  stage: s1\n  role: product\n  format: csv\n  path: trace_b.csv\n"
                "- id: breakdown\n  stage: s2\n  role: product\n  format: csv\n  path: breakdown.csv\n"
                "- id: benchmark\n  stage: s2\n  role: product\n  format: csv\n  path: benchmark.csv\n"
            ),
            watch=(
                "- id: ch_b_dist\n  name: channel B distribution\n  form: sample\n"
                "  how: {reader: csv, source: samples.csv, column: ch_b}\n"
                "  expectation: {kind: watch}\n"
            ),
            files={
                "samples.csv": _samples_csv(),
                "trace_a.csv": _timeline_csv(1.0),
                "trace_b.csv": _timeline_csv(0.85),
                "breakdown.csv": _breakdown_csv(),
                "benchmark.csv": _benchmark_csv(),
            },
        )
        write_file(
            self.root / "viz" / "figures.yaml",
            "extra:\n"
            "  - id: F5-triptych\n"
            "    view: diagnostic_triptych\n"
            "    params: [ch_b_dist]\n"
            "    options:\n"
            "      product: samples\n"
            "      x: ch_a\n"
            "      y: ch_b\n"
            "      coord: coord\n"
            "      group: group\n"
            "      style_by: mode\n"
            "      series_id: run_id\n"
            "      title: Channel A vs Channel B Diagnostic Summary\n"
            "      xlabel: Channel A (N)\n"
            "      ylabel: Channel B (N)\n"
            "      coord_label: Coordinate (mm)\n"
            "      bias_label: B minus A (N)\n"
            "      zoom:\n"
            "        xlim: [0.0, 0.25]\n"
            "        ylim: [0.0, 0.28]\n"
            "        hlines: [{y: 0.08, label: 'Limit B = 0.08 N'}]\n"
            "        vlines: [{x: 0.08, label: 'Limit A = 0.08 N', ls: '-.'}]\n"
            "        shade_regions: [{kind: v, lo: 0.0, hi: 0.08}]\n"
            "        markers: [{x: [0.04, 0.07], y: [0.11, 0.14], label: 'Settled points'}]\n"
            "      regimes: [{x0: 100.0, x1: 112.0, label: 'Idle'}]\n"
            "      callouts:\n"
            "        B: [{text: 'Threshold crossing', xy: [0.08, 0.08], xytext: [0.11, 0.03], kind: critical, bold: true}]\n"
            "  - id: F5-timeline\n"
            "    view: timeline_summary\n"
            "    params: [ch_b_dist]\n"
            "    options:\n"
            "      title: Execution Timeline & Budget Summary\n"
            "      timelines:\n"
            "        - product: trace_a\n"
            "          time: t_s\n"
            "          y: pos_mm\n"
            "          y2: log_mb\n"
            "          ylabel: Position (mm)\n"
            "          y2label: Stream (MB)\n"
            "          title: Run A Synchronized Stream\n"
            "          phases:\n"
            "            - {x0: 20.0, x1: 42.0, label: Phase 1, sublabel: 22s, tail_window: [39.0, 42.0]}\n"
            "            - {x0: 68.0, x1: 92.0, label: Phase 2, sublabel: 24s, tail_window: [89.0, 92.0]}\n"
            "          events:\n"
            "            - {x: 40.0, y: 120.0, label: 'E1 95ms'}\n"
            "            - {x: 43.0, y: 118.0, label: 'E2 104ms'}\n"
            "            - {x: 90.0, y: 125.0, label: 'E3 88ms'}\n"
            "        - product: trace_b\n"
            "          time: t_s\n"
            "          y: pos_mm\n"
            "          ylabel: Position (mm)\n"
            "          xlabel: Elapsed Time (s)\n"
            "          title: Run B Synchronized Stream\n"
            "          phases:\n"
            "            - {x0: 22.0, x1: 44.0, label: Phase 1, sublabel: 22s}\n"
            "      breakdown:\n"
            "        product: breakdown\n"
            "        category: run_label\n"
            "        pct_col: pct_budget\n"
            "        ylabel: Overhead (ms)\n"
            "        title: Per-Run Budget\n"
            "        stacks:\n"
            "          - {col: phase_ms, label: Mid-stroke}\n"
            "          - {col: end_ms, label: End-of-stroke, color: '#c41e3a'}\n"
            "      benchmark:\n"
            "        product: benchmark\n"
            "        category: case\n"
            "        before_col: before_ms\n"
            "        after_col: after_ms\n"
            "        before_label: Before (full load)\n"
            "        after_label: After (indexed)\n"
            "        ylabel: Median Wall Time (ms)\n"
            "        title: Before vs After Benchmark\n",
        )

    def test_build_renders_both_composite_views_cleanly_and_deterministically(self):
        code, out, err = call_main("--project", str(self.root), "iter", "open", "composite test", "--id", "it1")
        self.assertEqual((code, err), (0, ""), out)
        code, out, err = call_main("--project", str(self.root), "build")
        self.assertIn(code, (0, 2), out + err)
        self.assertEqual(err, "")

        fig_dir = self.root / "viz" / "out" / "figures"
        for fid in ("F5-triptych", "F5-timeline"):
            for ext in ("png", "pdf", "csv", "json", "txt"):
                self.assertTrue((fig_dir / f"{fid}.{ext}").is_file(), f"missing {fid}.{ext}")
            card = json.loads((fig_dir / f"{fid}.json").read_text(encoding="utf-8"))
            cards.validate_card(card, fid)
            self.assertEqual(card["family"], "F5")

        # Verify CSV stats match computed data
        with (fig_dir / "F5-triptych.csv").open(encoding="utf-8") as fh:
            triptych_rows = list(csv.DictReader(fh))
        pooled = next(r for r in triptych_rows if r["group"] == "pooled")
        self.assertEqual(int(pooled["n"]), 150)
        self.assertGreater(float(pooled["pearson_r"]), 0.99)

        with (fig_dir / "F5-timeline.csv").open(encoding="utf-8") as fh:
            tl_rows = list(csv.DictReader(fh))
        bm_row = next(r for r in tl_rows if r["panel"] == "benchmark" and r["item"] == "in_proc_a")
        self.assertAlmostEqual(float(bm_row["value"]), 703.9 / 86.9, places=4)

        # Verify index.html lists F5 figures under Results
        index_html = (self.root / "viz" / "out" / "index.html").read_text(encoding="utf-8")
        self.assertIn("F5-triptych", index_html)
        self.assertIn("F5-timeline", index_html)

        # Verify deterministic PNG/CSV rebuild
        png1 = (fig_dir / "F5-triptych.png").read_bytes()
        code, out, err = call_main("--project", str(self.root), "build")
        self.assertIn(code, (0, 2), out + err)
        self.assertEqual((fig_dir / "F5-triptych.png").read_bytes(), png1)

        # Verify viz layout-check CLI passes with 0 warnings
        code, out, err = call_main("--project", str(self.root), "layout-check")
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("0 warnings", out)

    def test_sealed_product_is_never_opened(self):
        code, out, err = call_main("--project", str(self.root), "ledger", "open", "s9")
        self.assertEqual((code, err), (0, ""), out)
        write_file(
            self.root / "viz" / "products.yaml",
            "- id: samples\n  stage: s1\n  role: product\n  format: csv\n  path: samples.csv\n  sealed: {until_step: s9}\n"
            "- id: trace_a\n  stage: s1\n  role: product\n  format: csv\n  path: trace_a.csv\n"
            "- id: trace_b\n  stage: s1\n  role: product\n  format: csv\n  path: trace_b.csv\n"
            "- id: breakdown\n  stage: s2\n  role: product\n  format: csv\n  path: breakdown.csv\n"
            "- id: benchmark\n  stage: s2\n  role: product\n  format: csv\n  path: benchmark.csv\n",
        )
        from vizkit.products import load_products
        from vizkit.project import Project
        from vizkit.watch import load_watch

        project = Project.discover(self.root).load()
        products = load_products(project)
        watch = load_watch(project, products)
        iterations.open_iteration(project, "sealed test", iid="it1", watch=watch)
        res = build.run_build(project, products, watch)
        ctx = build_context(res.gathered, res.record, blind=True, results=None, code_digest=res.code_digest)
        specs = plan_inventory(project, watch, products, lambda _: False)
        trip_spec = next(s for s in specs if s.id == "F5-triptych")
        rendered = project.view(trip_spec.view).func(ctx, trip_spec)
        self.assertIsNone(rendered.draw)
        self.assertTrue(any("sealed" in n for n in rendered.notes))

    def test_blind_mode_has_no_verdict_words(self):
        from vizkit.products import load_products
        from vizkit.project import Project
        from vizkit.watch import load_watch

        project = Project.discover(self.root).load()
        products = load_products(project)
        watch = load_watch(project, products)
        iterations.open_iteration(project, "blind test", iid="it1", watch=watch)
        res = build.run_build(project, products, watch)
        ctx = build_context(res.gathered, res.record, blind=True, results=None, code_digest=res.code_digest)
        specs = plan_inventory(project, watch, products, lambda _: False)
        for fid in ("F5-triptych", "F5-timeline"):
            spec = next(s for s in specs if s.id == fid)
            rendered = project.view(spec.view).func(ctx, spec)
            fig = Figure(figsize=rendered.figsize)
            FigureCanvasAgg(fig)
            rendered.draw(fig)
            self.assertEqual(craft.check_layout(fig), [])
            joined = " ".join(t.get_text() for t in fig.findobj(lambda o: hasattr(o, "get_text")) if t.get_text())
            for w in VERDICT_WORDS + ("d = ",):
                self.assertNotIn(w, joined.lower(), f"{fid}: {w}")



SET = (
    "sets:\n"
    "  - id: field-report\n"
    "    reader: the laboratory that wrote the test procedure and has not seen the recordings\n"
    "    reference: the test procedure, revision C\n"
    "    focus:\n"
    "      - {case: run 03, why: the one run whose budget share is the lowest}\n"
    "    hidden:\n"
    "      - {term: estimator B, why: our own method}\n"
    "    must_show:\n"
    "      - {term: Limit A, why: the reader's own limit, in: [F5-triptych]}\n"
    "    figures:\n"
    "      - {id: F5-triptych, point: the two channels agree over the whole range}\n"
    "      - {id: F5-timeline, point: the time goes into the two phases}\n"
)
TRIPTYCH_FOCUS = "      focus: {case: run 03, series: [grp_3_mode_a, grp_3_mode_b], label: 'run 03 (lowest share)'}\n"
TIMELINE_FOCUS = "      focus: {case: run 03, categories: [run_03]}\n"


class FigureSetTests(CompositeViewsTests):
    """The two composite figures as one set made for a reader: lettered panels, the case of interest in both, the set's declarations."""

    def declare(self, sets: str = SET, triptych: str = TRIPTYCH_FOCUS, timeline: str = TIMELINE_FOCUS, keep_stack_colour: bool = False) -> None:
        path = self.root / "viz" / "figures.yaml"
        text = path.read_text(encoding="utf-8")
        head, tail = text.split("  - id: F5-timeline\n")
        tail_view, tail_rest = tail.split("    options:\n", 1)
        if not keep_stack_colour:  # the bed gives one stack the focus colour by hand
            tail_rest = tail_rest.replace(", color: '#c41e3a'}", "}")
        write_file(path, head.replace("    options:\n", "    options:\n" + triptych, 1) + "  - id: F5-timeline\n" + tail_view + "    options:\n" + timeline + tail_rest + sets)

    def figures(self) -> dict:
        from vizkit.products import load_products
        from vizkit.project import Project
        from vizkit.watch import load_watch

        project = Project.discover(self.root).load()
        products = load_products(project)
        watch = load_watch(project, products)
        if not iterations.load_iterations(project):
            iterations.open_iteration(project, "set test", iid="it1", watch=watch)
        res = build.run_build(project, products, watch)
        ctx = build_context(res.gathered, res.record, blind=False, results=None, code_digest=res.code_digest)
        out = {}
        for spec in plan_inventory(project, watch, products, lambda _: False):
            if spec.id.startswith("F5-"):
                rendered = project.view(spec.view).func(ctx, spec)
                fig = Figure(figsize=rendered.figsize)
                FigureCanvasAgg(fig)
                with matplotlib.rc_context(style.rc()):
                    rendered.draw(fig)
                    fig.canvas.draw()
                out[spec.id] = fig
        return out

    def test_the_panels_are_lettered_in_reading_order_and_none_is_named_by_its_position(self):
        figs = self.figures()
        self.assertEqual([t.split(".")[0] for _, t in setcheck.panels(figs["F5-triptych"])], ["A", "B", "C"])
        self.assertEqual([t.split("\n")[0] for _, t in setcheck.panels(figs["F5-timeline"])],
                         ["A. Run A Synchronized Stream", "B. Run B Synchronized Stream", "C. Per-Run Budget", "D. Before vs After Benchmark"])
        for fig in figs.values():
            self.assertEqual([f for f in setcheck.check_conventions(fig) if f["severity"] != "note"], [])

    def test_no_colour_of_the_timeline_summary_has_two_meanings(self):
        found = setcheck.check_conventions(self.figures()["F5-timeline"])
        self.assertEqual([f["what"] for f in found if f["kind"] == "colour_two_meanings"], [])

    def test_without_the_option_no_case_is_marked_and_with_it_every_figure_marks_it(self):
        self.assertEqual({k: setcheck.focus_cases(f) for k, f in self.figures().items()}, {"F5-triptych": set(), "F5-timeline": set()})
        self.declare(sets="")
        figs = self.figures()
        self.assertEqual({k: setcheck.focus_cases(f) for k, f in figs.items()}, {"F5-triptych": {"run 03"}, "F5-timeline": {"run 03"}})
        trip = figs["F5-triptych"].findobj(lambda a: a.get_gid() == "viz-focus:run 03")
        self.assertEqual(len(trip), 6)  # two series of the case, in each of the three panels
        self.assertEqual({to_hex(a.get_color()) for a in trip}, {style.FOCUS["color"]})
        groups = {e["label"]: e["color"] for e in setcheck.legend_entries(figs["F5-triptych"]) if e["label"].startswith("grp_")}
        self.assertEqual(groups, {"grp_1": style.PETROFF6[0], "grp_2": style.PETROFF6[1], "grp_3": style.PETROFF6[3]})  # the palette's red is left to the case
        ticks = [a.get_text() for a in figs["F5-timeline"].findobj(Text) if a.get_gid() == "viz-focus:run 03"]
        self.assertEqual(ticks, ["run_03"])
        legend = [t.get_text() for t in figs["F5-triptych"].axes[0].get_legend().get_texts()]
        self.assertIn("run 03 (lowest share)", legend)
        for fig in figs.values():
            self.assertEqual(craft.check_layout(fig), [])

    def test_a_case_that_the_data_does_not_hold_is_refused(self):
        self.declare(sets="", timeline="      focus: {case: run 09, categories: [run_09]}\n")
        code, out, err = call_main("--project", str(self.root), "iter", "open", "bad focus", "--id", "it1")
        code, out, err = call_main("--project", str(self.root), "layout-check")
        self.assertEqual(code, 1, out + err)
        self.assertIn("options.focus.categories: run_09 is not in the data", out + err)

    def test_set_check_passes_a_set_that_keeps_what_it_declared(self):
        self.declare()
        call_main("--project", str(self.root), "iter", "open", "set test", "--id", "it1")
        code, out, err = call_main("--project", str(self.root), "set-check")
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("set field-report (reader: the laboratory that wrote the test procedure and has not seen the recordings): 2 of 2 figures drawn", out)
        self.assertIn("OK    field-report", out)
        self.assertIn("set-check (it1): 1 set checked, 0 failed, 0 warned, 0 noted", out)
        code, out, err = call_main("--project", str(self.root), "set-check", "--set", "field-report", "--iteration", "it1")
        self.assertEqual((code, err), (0, ""), out)
        code, out, err = call_main("--project", str(self.root), "layout-check")
        self.assertEqual((code, err), (0, ""), out)

    def test_the_case_under_its_own_name_in_both_figures_is_one_thing_in_one_colour(self):
        self.declare(triptych="      focus: {case: run 03, series: [grp_3_mode_a, grp_3_mode_b]}\n")  # a line here, a band in the timeline summary
        call_main("--project", str(self.root), "iter", "open", "set test", "--id", "it1")
        code, out, err = call_main("--project", str(self.root), "set-check")
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("set-check (it1): 1 set checked, 0 failed, 0 warned, 0 noted", out)

    def test_set_check_finds_a_forgotten_mark_a_drawn_and_a_read_hidden_term_and_a_term_that_must_show(self):
        self.declare(timeline="", sets=SET.replace("estimator B", "Limit B").replace("term: Limit A,", "term: from the recorded trace,"))
        text = (self.root / "viz" / "figures.yaml").read_text(encoding="utf-8")
        write_file(self.root / "viz" / "figures.yaml", text.replace("      - {term: Limit B, why: our own method}\n",
                                                                     "      - {term: Limit B, why: our own method}\n      - {term: pct_budget, why: its column}\n"))
        call_main("--project", str(self.root), "iter", "open", "set test", "--id", "it1")
        code, out, err = call_main("--project", str(self.root), "set-check")
        self.assertEqual((code, err), (1, ""), out)
        lines = out.splitlines()
        self.assertIn("WARN  F5-timeline  focus_not_marked  figure: the case of interest 'run 03' is not marked: mark it as in the other figures, "
                      "or give this figure a no_focus reason", lines)
        self.assertIn("FAIL  F5-triptych  hidden_term_drawn  text: 'Limit B' must stay hidden from this reader and is written on the figure", lines)
        self.assertTrue(any(l.startswith("FAIL  F5-timeline  hidden_term_read  inputs: 'pct_budget' must stay hidden") for l in lines), out)
        self.assertIn("FAIL  F5-triptych  must_show_missing  text: 'from the recorded trace' must stay visible and is not written on the figure", lines)
        self.assertNotIn("OK    field-report", out)
        self.assertIn("set-check (it1): 1 set checked, 3 failed, 1 warned, 0 noted", out)

    def test_the_focus_colour_given_to_something_else_is_found_and_a_limit_line_leaves_it_to_the_case(self):
        self.declare(keep_stack_colour=True)
        call_main("--project", str(self.root), "iter", "open", "set test", "--id", "it1")
        code, out, err = call_main("--project", str(self.root), "set-check")
        self.assertEqual((code, err), (1, ""), out)
        warned = [l for l in out.splitlines() if l.startswith("WARN")]
        self.assertEqual(len(warned), 1, out)  # the stack coloured by hand; the limit lines of the triptych are not in the focus colour
        self.assertTrue(warned[0].startswith("WARN  F5-timeline  focus_colour_reused  C. Per-Run Budget: 'End-of-stroke' is drawn in the colour of the case of interest"), out)

    def test_a_no_focus_reason_exempts_a_figure_and_an_unknown_figure_or_set_is_refused(self):
        self.declare(timeline="", sets=SET.replace("point: the time goes into the two phases}", "point: the time goes into the two phases, no_focus: one run only}"))
        call_main("--project", str(self.root), "iter", "open", "set test", "--id", "it1")
        code, out, err = call_main("--project", str(self.root), "set-check")
        self.assertEqual((code, err), (0, ""), out)
        code, out, err = call_main("--project", str(self.root), "set-check", "--set", "other")
        self.assertEqual(code, 1, out + err)
        self.assertIn("declares no figure set 'other'", out + err)
        text = (self.root / "viz" / "figures.yaml").read_text(encoding="utf-8")
        write_file(self.root / "viz" / "figures.yaml", text.replace("{id: F5-triptych, point", "{id: F5-missing, point"))
        code, out, err = call_main("--project", str(self.root), "set-check")
        self.assertEqual(code, 1, out + err)
        self.assertIn("figure set 'field-report': F5-missing is not in the figure inventory", out + err)

    def test_a_project_without_a_set_is_told_so_and_a_set_without_its_reader_is_refused(self):
        call_main("--project", str(self.root), "iter", "open", "set test", "--id", "it1")
        code, out, err = call_main("--project", str(self.root), "set-check")
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("declares no figure set", out)
        self.declare(sets=SET.replace("    reader: the laboratory that wrote the test procedure and has not seen the recordings\n", ""))
        code, out, err = call_main("--project", str(self.root), "set-check")
        self.assertEqual(code, 1, out + err)
        self.assertIn("'reader' is a required property", out + err)


if __name__ == "__main__":
    unittest.main()
