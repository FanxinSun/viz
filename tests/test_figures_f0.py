"""Step 2-4: F0, data at every stage: one figure per product (by format) and the flow of events through the stages."""

import json
import math
import unittest

import numpy as np

from common import load_all, make_project, write_file
from test_figures_f1 import VERDICT_WORDS, ViewCase
from test_residuals import PROV
from vizkit import build, iterations, io, style
from vizkit.errors import ValidationError
from vizkit.figures import FigureSpec
from vizkit.figures import f0_stages
from vizkit.figures.base import csv_cell
from vizkit.figures.inventory import plan_inventory
from vizkit.figures.render import render_figures
from vizkit.products import ProductSet, load_products


class F0Case(ViewCase):
    def make_products(self, products, files, watch="[]\n", project_yaml=None):
        self.count = getattr(self, "count", 0) + 1
        self.root = make_project(self.tmp, f"proj{self.count}", watch=watch, products=products, files=files, project_yaml=project_yaml)
        self.project, self.products, self.watch = load_all(self.root)

    def stage_view(self, res, pid, blind=False):
        ctx = self.context(res, blind)
        return ctx, self.project.view("f0_stage").func(ctx, FigureSpec(f"F0-{pid}", "F0", "f0_stage", [], {"product": pid}))

    def flow_view(self, res, blind=False):
        ctx = self.context(res, blind)
        spec = FigureSpec("F0-flow", "F0", "f0_flow", [], {"stages": list(self.project.stages)}, overview=True)
        return ctx, self.project.view("f0_flow").func(ctx, spec)

    @staticmethod
    def series_rows(r, name):
        return [row for row in r.rows if row["series"] == name]


def prod(pid, fmt, path, stage="s", role="product", expected="", extra=""):
    return (f"- id: {pid}\n  stage: {stage}\n  role: {role}\n  path: {path}\n  format: {fmt}\n"
            + (f"  expected: {expected}\n" if expected else "") + extra)


class CsvProductTests(F0Case):
    def csv(self, n=100):
        return "run,event,pt,label\n" + "\n".join(f"{101 + i % 4},{i},{0.5 * (i % 10) + 0.1},{'a' if i % 2 else 'b'}" for i in range(n)) + "\n"

    def setUp(self):
        super().setUp()
        self.make_products(prod("t", "csv", "t.csv", expected="{exists: true, rows: 100, columns: [run, event, pt, label]}"), {"t.csv": self.csv()})
        self.res = self.build("it1", close=True)

    def test_a_histogram_of_each_numeric_column_and_the_rest_listed(self):
        ctx, r = self.stage_view(self.res, "t")
        self.assertEqual(r.columns, f0_stages.COLUMNS)
        self.assertEqual({row["series"] for row in r.rows}, {"run", "event", "pt"})
        self.assertTrue(any("not drawn: label" in n for n in r.notes))  # a text column is listed, not drawn
        run = self.series_rows(r, "run")
        self.assertEqual([(row["x_lo"], row["x_hi"], row["count"]) for row in run], [(100.5, 101.5, 25), (101.5, 102.5, 25), (102.5, 103.5, 25), (103.5, 104.5, 25)])
        self.assertEqual(sum(row["count"] for row in self.series_rows(r, "event")), 100)
        self.assertEqual(len(self.series_rows(r, "pt")), 30)  # not integer data: thirty bins
        text, fig = self.texts(r)
        self.assertEqual(len([ax for ax in fig.axes if ax.get_visible() and ax.get_title(loc="left")]), 3)
        for needle in ("run", "event", "pt", "entries", "rows 100 as expected", "columns as expected", "stage s, product"):
            self.assertIn(needle, text)

    def test_the_title_gives_stage_role_and_the_check_in_words(self):
        _, r = self.stage_view(self.res, "t")
        self.assertEqual(r.title, "t: stage s, product; rows 100 as expected; columns as expected")

    def test_the_text_has_the_statistics_and_duplicates(self):
        _, r = self.stage_view(self.res, "t")
        self.assertIn("run  numeric  n=100  missing=0  distinct=4  min=101  max=104", r.text)
        self.assertIn("label  text  n=100  distinct=2", r.text)
        self.assertIn("duplicate rows: 0", r.text)

    def test_a_product_that_breaks_its_expectation_says_so_in_words(self):
        write_file(self.root / "t.csv", self.csv(90))
        res = self.build("it2", close=True)
        _, r = self.stage_view(res, "t")
        self.assertIn("rows differ from the declared: expected 100, found 90", r.title)
        self.assertIn("columns as expected", r.title)
        write_file(self.root / "t.csv", "run,event,pt,extra\n1,2,3,4\n" + "\n".join("1,2,3,4" for _ in range(99)) + "\n")
        _, r = self.stage_view(self.build("it3"), "t")
        self.assertIn("columns differ from the declared: expected [run, event, pt, label], found [run, event, pt, extra]; missing: label; unexpected: extra", r.title)

    def test_blind_states_facts_only(self):
        write_file(self.root / "t.csv", self.csv(90))
        res = self.build("it2")
        _, r = self.stage_view(res, "t", blind=True)
        self.assertEqual(r.title, "t: stage s, product; 90 rows, 4 columns")
        text, _ = self.texts(r)
        for word in VERDICT_WORDS + ("differ", "expected"):
            self.assertNotIn(word, text)
        self.assertEqual({row["series"] for row in r.rows}, {"run", "event", "pt"})  # the same drawing

    def test_more_than_six_numeric_columns_draw_six_and_list_the_rest(self):
        cols = [f"c{i}" for i in range(8)]
        self.make_products(prod("w", "csv", "w.csv"), {"w.csv": ",".join(cols) + "\n" + "\n".join(",".join(str(i + j) for j in range(8)) for i in range(20)) + "\n"})
        _, r = self.stage_view(self.build(), "w")
        self.assertEqual(sorted({row["series"] for row in r.rows}), cols[:6])
        self.assertTrue(any("not drawn: c6, c7" in n for n in r.notes))

    def test_missing_values_and_duplicates_are_reported(self):
        self.make_products(prod("m", "csv", "m.csv"), {"m.csv": "x,y\n1,2\n1,2\n,5\n4,\n"})
        _, r = self.stage_view(self.build(), "m")
        self.assertIn("x  numeric  n=4  missing=1", r.text)
        self.assertIn("y  numeric  n=4  missing=1", r.text)
        self.assertIn("duplicate rows: 1", r.text)

    def test_integer_data_with_few_values_gets_a_bin_per_integer_and_a_constant_one_bin(self):
        edges, counts = f0_stages.histogram(np.array([1.0, 2.0, 2.0, 5.0]))
        self.assertEqual(list(edges), [0.5, 1.5, 2.5, 3.5, 4.5, 5.5])
        self.assertEqual(list(counts), [1, 2, 0, 0, 1])
        edges, counts = f0_stages.histogram(np.array([3.0, 3.0]))
        self.assertEqual((list(edges), list(counts)), ([2.5, 3.5], [2]))
        edges, counts = f0_stages.histogram(np.linspace(0.1, 0.9, 50))
        self.assertEqual(len(counts), f0_stages.HIST_BINS)
        self.assertIsNone(f0_stages.histogram(np.array([math.nan])))

    def test_a_text_column_only_product_has_nothing_to_draw(self):
        self.make_products(prod("t2", "csv", "t2.csv"), {"t2.csv": "a,b\nx,y\nz,w\n"})
        _, r = self.stage_view(self.build(), "t2")
        self.assertIsNone(r.draw)
        self.assertTrue(any("nothing in the product can be drawn" in n for n in r.notes))

    def test_many_files_are_joined(self):
        self.make_products(prod("many", "csv", "parts/*.csv", extra="  many: true\n"), {"parts/a.csv": "x\n1\n2\n", "parts/b.csv": "x\n3\n"})
        _, r = self.stage_view(self.build(), "many")
        self.assertEqual(sum(row["count"] for row in r.rows), 3)
        self.assertEqual(r.inputs, ["parts/a.csv", "parts/b.csv"])


class TsvTests(F0Case):
    def test_tsv_is_a_product_format_with_rows_and_columns_and_a_figure(self):
        self.make_products(prod("t", "tsv", "t.tsv", expected="{rows: 3, columns: [x, y]}"), {"t.tsv": "x\ty\n1\t10\n2\t20\n3\t30\n"})
        ps = ProductSet(self.products, self.project.products_root())
        self.assertEqual((ps.prop("t", "rows"), ps.prop("t", "columns")), (3, ["x", "y"]))
        self.assertEqual(ps.problems("t"), [])
        res = self.build()
        _, r = self.stage_view(res, "t")
        self.assertEqual(r.title, "t: stage s, product; rows 3 as expected; columns as expected")
        self.assertEqual({row["series"] for row in r.rows}, {"x", "y"})

    def test_viz_products_list_shows_the_rows_of_a_tsv(self):
        from common import call_main

        self.make_products(prod("t", "tsv", "t.tsv"), {"t.tsv": "x\ty\n1\t10\n"})
        code, out, err = call_main("--project", str(self.root), "products", "list")
        self.assertEqual(code, 0, err)
        self.assertRegex(out, r"t\s+s\s+product\s+t\.tsv\s+yes\s+1")

    def test_table_data_caps_the_rows_but_counts_them_all(self):
        self.make_products(prod("t", "csv", "t.csv"), {"t.csv": "x\n" + "\n".join(str(i) for i in range(50)) + "\n"})
        ps = ProductSet(self.products, self.project.products_root())
        header, rows, total = ps.table_data("t", 10)
        self.assertEqual((header, len(rows), total), (["x"], 10, 50))
        self.assertEqual(ps.table_data("t")[2], 50)

    def test_the_schema_knows_tsv(self):
        with self.assertRaises(ValidationError):
            self.make_products(prod("t", "psv", "t.psv"), {})


class NpzProductTests(F0Case):
    def test_histograms_of_1d_arrays_heatmaps_of_2d_and_the_rest_listed(self):
        import io as _io

        buf = _io.BytesIO()
        rng = np.random.default_rng(1)
        np.savez(buf, pt=rng.exponential(1.0, 400), cube=np.zeros((2, 2, 2)), img=np.arange(12.0).reshape(3, 4) - 5.0, names=np.array(["a", "b"]),
                 scalar=np.array(3.0))
        self.make_products(prod("n", "npz", "n.npz"), {"n.npz": buf.getvalue()})
        _, r = self.stage_view(self.build(), "n")
        self.assertEqual({(row["series"], row["kind"]) for row in r.rows}, {("pt", "histogram"), ("img", "heatmap")})
        self.assertEqual(sum(row["count"] for row in self.series_rows(r, "pt")), 400)
        cells = [row for row in self.series_rows(r, "img")]
        self.assertEqual((len(cells), cells[0]["value"], cells[-1]["value"], (cells[5]["row"], cells[5]["col"])), (12, -5.0, 6.0, (1, 1)))
        self.assertTrue(any("not drawn: cube, names, scalar" in n for n in r.notes))
        self.assertIn("pt  shape (400,)  dtype float64", r.text)
        text, fig = self.texts(r)
        images = [im for ax in fig.axes for im in ax.images]
        self.assertEqual(len(images), 1)
        self.assertEqual(images[0].cmap.name, style.DIVERGING)  # values of both signs: diverging, centred on 0

    def test_a_large_heatmap_is_averaged_down(self):
        import io as _io

        buf = _io.BytesIO()
        np.savez(buf, big=np.ones((100, 100)))
        self.make_products(prod("n", "npz", "n.npz"), {"n.npz": buf.getvalue()})
        _, r = self.stage_view(self.build(), "n")
        self.assertEqual(len(r.rows), 50 * 50)
        self.assertTrue(any("averaged in blocks of 2×2" in n for n in r.notes))


class JsonProductTests(F0Case):
    DOC = {"stage": "selection", "events_in": 5000, "removed": 1000, "ok": True, "note": None, "ratio": 0.8123456789,
           "params": [1.0, 2.0, 0.5], "errors": [0.05, 0.1, 0.02], "corr": [[1, 0.5], [0.5, 1]], "names": ["a", "b"],
           "items": [{"x": 1}, {"x": 2}]}

    def setUp(self):
        super().setUp()
        self.make_products(prod("j", "json", "j.json"), {"j.json": json.dumps(self.DOC)})
        self.res = self.build("it1", close=True)

    def test_a_table_of_the_scalar_leaves_and_histograms_of_the_numeric_lists(self):
        _, r = self.stage_view(self.res, "j")
        leaves = {row["series"]: row["value"] for row in r.rows if row["kind"] == "leaf"}
        self.assertEqual(leaves, {"stage": "selection", "events_in": "5000", "removed": "1000", "ok": "True", "note": "None", "ratio": "0.812346",
                                  "names.0": "a", "names.1": "b", "items.0.x": "1", "items.1.x": "2"})
        self.assertEqual({row["series"] for row in r.rows if row["kind"] == "histogram"}, {"params", "errors", "corr"})  # corr: a list of lists
        self.assertEqual(sum(row["count"] for row in self.series_rows(r, "corr")), 4)  # flattened
        self.assertIn("params: list of 3 numbers = [1, 2, 0.5]", r.text)
        text, fig = self.texts(r)
        for needle in ("stage", "selection", "events_in", "5000", "params", "errors", "corr"):
            self.assertIn(needle, text)

    def test_the_table_stops_at_thirty_leaves(self):
        doc = {f"k{i:02d}": i for i in range(45)}
        self.make_products(prod("j", "json", "j.json"), {"j.json": json.dumps(doc)})
        _, r = self.stage_view(self.build(), "j")
        self.assertEqual(len([row for row in r.rows if row["kind"] == "leaf"]), 30)
        self.assertTrue(any("first 30 of 45 scalar leaves" in n for n in r.notes))

    def test_an_invalid_file_gives_a_text_figure_with_the_error(self):
        write_file(self.root / "j.json", "{not json")
        _, r = self.stage_view(self.build("it2"), "j")
        self.assertIsNone(r.draw)
        self.assertIn("cannot be read", r.title)
        self.assertIn("not valid JSON", r.notes[0])

    def test_an_empty_object_has_nothing_to_draw(self):
        write_file(self.root / "j.json", "{}")
        _, r = self.stage_view(self.build("it2"), "j")
        self.assertIsNone(r.draw)
        self.assertTrue(any("nothing in the product can be drawn" in n for n in r.notes))


class OtherProductTests(F0Case):
    def test_text_and_any_have_no_image_and_the_card_gives_size_and_sha256(self):
        self.make_products(prod("log", "text", "run.log") + prod("blob", "any", "blob.bin"), {"run.log": "hello\nworld\n", "blob.bin": b"\x00\x01\x02"})
        res = self.build()
        for pid, size in (("log", 12), ("blob", 3)):
            _, r = self.stage_view(res, pid)
            self.assertIsNone(r.draw)
            self.assertEqual(r.notes, [f"no image view for format '{'text' if pid == 'log' else 'any'}': the card's txt gives the size and sha256"])
            self.assertIn(f"size: {size} bytes", r.text)
            self.assertIn("sha256: " + io.sha256_file(self.root / ("run.log" if pid == "log" else "blob.bin")), r.text)
        # the image of such a figure holds one line of text saying so
        ctx = self.context(res)
        report = render_figures(ctx, [FigureSpec("F0-log", "F0", "f0_stage", [], {"product": "log"})], self.root / "viz" / "out" / "figures")
        self.assertEqual(report.failures, [])
        from PIL import Image

        with Image.open(self.root / "viz" / "out" / "figures" / "F0-log.png") as img:
            self.assertEqual(img.size, (1400, 900))
        self.assertIn("size: 12 bytes", (self.root / "viz" / "out" / "figures" / "F0-log.txt").read_text(encoding="utf-8"))

    def test_a_missing_product_says_it_is_missing(self):
        self.make_products(prod("gone", "csv", "gone.csv", expected="{exists: true, rows: 3}"), {})
        res = self.build()
        _, r = self.stage_view(res, "gone")
        self.assertIsNone(r.draw)
        self.assertIn("expected to exist but is missing", r.title)
        self.assertIn("nothing at gone.csv", r.notes[0])
        _, rb = self.stage_view(res, "gone", blind=True)
        self.assertEqual(rb.title, "gone: stage s, product; missing")

    def test_a_product_expected_to_be_absent(self):
        self.make_products(prod("opt", "csv", "opt.csv", expected="{exists: false}"), {})
        _, r = self.stage_view(self.build(), "opt")
        self.assertIn("absent as expected", r.title)

    def test_check_words_cases(self):
        self.make_products(prod("a", "csv", "a.csv") + prod("b", "csv", "b.csv", expected="{exists: true}") + prod("c", "csv", "c.csv", expected="{exists: false}"),
                           {"a.csv": "x\n1\n", "b.csv": "x\n1\n", "c.csv": "x\n1\n"})
        ps = ProductSet(self.products, self.project.products_root())
        by = {p.id: p for p in self.products}
        self.assertEqual(f0_stages.check_words(ps, by["a"]), (True, "no expectations declared"))
        self.assertEqual(f0_stages.check_words(ps, by["b"]), (True, "present as expected"))
        self.assertEqual(f0_stages.check_words(ps, by["c"]), (False, "expected to be absent but is present"))

    def test_the_card_of_a_product_lists_only_its_own_files(self):
        watch = (f"- id: x\n  name: x\n  form: scalar\n  how: {{reader: expr, expr: \"P['a']['rows'] + P['b']['rows']\"}}\n  expectation: {{kind: watch}}\n")
        self.make_products(prod("a", "csv", "a.csv") + prod("b", "csv", "b.csv"), {"a.csv": "x\n1\n", "b.csv": "x\n1\n2\n"}, watch=watch)
        res = self.build()
        ctx = self.context(res)
        report = render_figures(ctx, [FigureSpec("F0-a", "F0", "f0_stage", [], {"product": "a"})], self.root / "viz" / "out" / "figures")
        card = report.cards[0]
        self.assertEqual([i["path"] for i in card["inputs"]], ["a.csv"])  # not b.csv, although the parameter that uses a also uses b
        self.assertEqual(card["params_served"], ["x"])


# ----------------------------------------------------------------------------------------------------------------------
# the flow

STAGES = "stages: [raw, selection, measurement]\n"
FLOW_PRODUCTS = (prod("raw", "csv", "raw.csv", stage="raw", role="input", extra="  count: rows\n")
                 + prod("cutflow", "json", "cutflow.json", stage="selection", extra="  removed: data.removed\n")
                 + prod("skim", "csv", "skim.csv", stage="selection", extra="  count: rows\n")
                 + prod("result", "json", "result.json", stage="measurement"))
FLOW_WATCH = ("- id: events_lost\n  name: events lost without a cut\n  form: scalar\n"
              "  how: {reader: expr, expr: \"P['raw']['rows'] - P['cutflow']['data']['removed'] - P['skim']['rows']\"}\n"
              f"  expectation: {{kind: stage_consistency, expect: 0, atol: 0, stages: [raw, selection], {PROV}}}\n  significance: {{abs: 0.5}}\n")


def flow_files(skim_rows=80, removed=20, raw_rows=100):
    return {"raw.csv": "x\n" + "\n".join(str(i) for i in range(raw_rows)) + "\n", "skim.csv": "x\n" + "\n".join(str(i) for i in range(skim_rows)) + "\n",
            "cutflow.json": json.dumps({"events_in": raw_rows, "removed": removed}), "result.json": json.dumps({"v": 1})}


class FlowTests(F0Case):
    def make_flow(self, **kw):
        self.make_products(FLOW_PRODUCTS, flow_files(**kw), watch=FLOW_WATCH, project_yaml=STAGES)

    def test_a_bar_per_stage_the_removed_number_between_the_bars_and_no_mark_without_a_loss(self):
        self.make_flow()
        res = self.build()
        ctx, r = self.flow_view(res)
        self.assertEqual(r.columns, ["stage", "count", "removed", "count_product", "lost"])
        self.assertEqual([(row["stage"], row["count"], row["removed"], row["count_product"], row["lost"]) for row in r.rows],
                         [("raw", 100, None, "raw", None), ("selection", 80, 20, "skim", None), ("measurement", None, None, None, None)])
        self.assertEqual(r.marked, [])
        self.assertEqual(r.params_served, ["events_lost"])
        text, fig = self.texts(r)
        for needle in ("100", "80", "removed: 20", "no count", "events", "raw", "selection", "measurement"):
            self.assertIn(needle, text)
        self.assertNotIn("lost", text)
        ax = fig.axes[0]
        self.assertEqual([p.get_height() for p in ax.patches if p.get_zorder() == 3 and p.get_facecolor()[3] > 0], [100.0, 80.0, 0.0])
        self.assertEqual([t.get_text() for t in ax.get_xticklabels()], ["raw\nraw", "selection\ncutflow, skim", "measurement\nresult"])

    def test_a_long_product_list_is_wrapped_under_its_stage(self):
        ids = ["scalars", "spectrum", "aux", "runs", "pt_sample", "probe", "model_pattern", "model_noise"]
        label = f0_stages.stage_label("measurement", ids)
        first, *rest = label.split("\n")
        self.assertEqual(first, "measurement")
        self.assertTrue(len(rest) >= 3 and all(len(line) <= f0_stages.LABEL_CHARS for line in rest), rest)
        self.assertEqual(" ".join(rest), ", ".join(ids))  # nothing lost by wrapping
        many = f0_stages.stage_label("x", [f"product_{i}" for i in range(20)])
        self.assertTrue(many.endswith(f"+{20 - f0_stages.LABEL_IDS}\u00a0more"), many)  # a very long list is cut, and says by how much
        self.assertNotIn("product_19", many)
        self.assertEqual(f0_stages.stage_label("raw", []), "raw")
        self.assertEqual(f0_stages.stage_label("selection", ["cutflow", "skim"]), "selection\ncutflow, skim")

    def test_the_stage_labels_of_a_flow_with_many_products_do_not_run_into_each_other(self):
        """Found by looking at the demo: the eight products of one stage were written on one line under it and overlapped the label of the
        stage next to it."""
        import matplotlib
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure

        extra = "".join(prod(f"measurement_product_{i}", "json", f"m{i}.json", stage="measurement") for i in range(8))
        files = flow_files()
        files.update({f"m{i}.json": json.dumps({"v": i}) for i in range(8)})
        self.make_products(FLOW_PRODUCTS + extra, files, watch=FLOW_WATCH, project_yaml=STAGES)
        _, r = self.flow_view(self.build())
        fig = Figure(figsize=r.figsize)
        FigureCanvasAgg(fig)
        with matplotlib.rc_context(style.rc()):
            r.draw(fig)
            fig.canvas.draw()
            renderer = fig.canvas.get_renderer()
            boxes = [t.get_window_extent(renderer) for t in fig.axes[0].get_xticklabels()]
        self.assertEqual(len(boxes), 3)
        for a, b in zip(boxes, boxes[1:]):
            self.assertLessEqual(a.x1, b.x0, "the labels of two stages overlap")
        self.assertLessEqual(boxes[-1].x1, fig.bbox.x1)  # and none runs off the figure

    def test_events_lost_without_a_cut_mark_the_stage(self):
        self.make_flow(skim_rows=70)  # 100 - 20 removed = 80 expected, 70 found: 10 vanished
        res = self.build()
        self.assertEqual(res.snapshot["parameters"]["events_lost"]["value"]["value"], 10.0)
        ctx, r = self.flow_view(res)
        self.assertEqual(len(r.marked), 1)
        self.assertEqual((r.marked[0]["element"], r.marked[0]["label"]), ("selection", "lost"))
        self.assertIn("events_lost: x = 10 where 0 is required across raw -> selection (atol 0); not removed by any cut", r.marked[0]["reason"])
        self.assertEqual(r.rows[1]["lost"], 10.0)
        text, fig = self.texts(r)
        self.assertIn("lost: 10 (not removed by any cut)", text)
        from matplotlib.colors import to_rgb

        outlined = [p for p in fig.axes[0].patches if tuple(np.round(p.get_edgecolor()[:3], 2)) == tuple(np.round(to_rgb(style.STATUS["critical"]), 2))]
        self.assertEqual(len(outlined), 1)  # the stage that lost events is outlined in the critical colour

    def test_the_stage_is_the_last_one_named_by_the_parameter(self):
        self.make_flow(skim_rows=70)
        ctx, r = self.flow_view(self.build())
        self.assertEqual([m["element"] for m in r.marked], ["selection"])  # stages: [raw, selection] -> selection, not raw

    def test_blind_draws_the_counts_and_the_removed_number_and_marks_nothing(self):
        self.make_flow(skim_rows=70)
        res = self.build()
        _, r = self.flow_view(res, blind=True)
        self.assertEqual(r.marked, [])
        self.assertEqual(r.columns, ["stage", "count", "removed", "count_product"])
        self.assertEqual([row["count"] for row in r.rows], [100, 70, None])
        text, _ = self.texts(r)
        for word in VERDICT_WORDS + ("lost",):
            self.assertNotIn(word, text, word)
        self.assertIn("removed: 20", text)  # the eye can see that 100 - 20 is not 70

    def test_the_text_lists_every_product(self):
        self.make_flow()
        _, r = self.flow_view(self.build())
        lines = r.text.splitlines()
        self.assertEqual(lines[0], "stage  id  produced_by  role  exists  rows  sha256")
        self.assertEqual(len(lines), 5)
        raw = [l for l in lines if l.startswith("raw  raw ")][0]
        self.assertEqual(raw, f"raw  raw  —  input  yes  100  {io.sha256_file(self.root / 'raw.csv')[:12]}")
        self.assertIn("selection  cutflow  —  product  yes  —  ", r.text)  # a json product has no rows
        self.assertEqual(r.inputs, ["cutflow.json", "raw.csv", "result.json", "skim.csv"])

    def test_products_outside_the_declared_flow_are_noted(self):
        self.make_products(FLOW_PRODUCTS + prod("qc", "json", "qc.json", stage="quality"), dict(flow_files(), **{"qc.json": "{}"}), watch=FLOW_WATCH, project_yaml=STAGES)
        _, r = self.flow_view(self.build())
        self.assertTrue(any("outside the declared flow: quality" in n for n in r.notes))
        self.assertIn("quality  qc ", r.text)  # still in the table of products

    def test_a_count_that_cannot_be_read_is_a_note_and_a_missing_bar(self):
        self.make_products(FLOW_PRODUCTS, {k: v for k, v in flow_files().items() if k != "skim.csv"}, watch=FLOW_WATCH, project_yaml=STAGES)
        _, r = self.flow_view(self.build())
        self.assertEqual([row["count"] for row in r.rows], [100, None, None])
        self.assertTrue(any("stage selection: count of product skim unavailable" in n for n in r.notes))

    def test_a_count_path_that_is_not_a_number_is_reported(self):
        products = FLOW_PRODUCTS.replace("removed: data.removed", "removed: data.stage")
        files = dict(flow_files(), **{"cutflow.json": json.dumps({"events_in": 100, "removed": 20, "stage": "selection"})})
        self.make_products(products, files, watch=FLOW_WATCH, project_yaml=STAGES)
        _, r = self.flow_view(self.build())
        self.assertEqual([row["removed"] for row in r.rows], [None, None, None])
        self.assertTrue(any("is not a number" in n for n in r.notes))

    def test_dotted_paths(self):
        self.make_flow()
        ps = ProductSet(self.products, self.project.products_root())
        self.assertEqual(f0_stages._resolve(ps, "raw", "rows"), 100)
        self.assertEqual(f0_stages._resolve(ps, "cutflow", "data.events_in"), 100)
        with self.assertRaisesRegex(Exception, "no key 'nothing'"):
            f0_stages._resolve(ps, "cutflow", "data.nothing")

    def test_a_flow_without_any_count_still_draws_its_stages(self):
        products = prod("a", "csv", "a.csv", stage="s1") + prod("b", "csv", "b.csv", stage="s2")
        self.make_products(products, {"a.csv": "x\n1\n", "b.csv": "x\n1\n"}, project_yaml="stages: [s1, s2]\n")
        _, r = self.flow_view(self.build())
        self.assertEqual([row["count"] for row in r.rows], [None, None])
        self.assertIn("no count", self.texts(r)[0])

    def test_the_flow_is_planned_only_when_stages_are_declared_and_is_an_overview(self):
        self.make_flow()
        res = self.build()
        previous = {it.param.id: it.previous is not None for it in res.gathered.items}
        specs = plan_inventory(self.project, self.watch, self.products, lambda pid: previous.get(pid, False))
        flow = [s for s in specs if s.id == "F0-flow"]
        self.assertEqual(len(flow), 1)
        self.assertTrue(flow[0].overview)
        self.assertEqual(flow[0].options["stages"], ["raw", "selection", "measurement"])
        self.assertEqual([s.id for s in specs if s.family == "F0"], ["F0-raw", "F0-cutflow", "F0-skim", "F0-result", "F0-flow"])
        self.make_products(FLOW_PRODUCTS, flow_files(), watch=FLOW_WATCH)  # no stages declared
        self.assertNotIn("F0-flow", [s.id for s in plan_inventory(self.project, self.watch, self.products, lambda pid: False)])

    def test_the_whole_inventory_renders(self):
        self.make_flow(skim_rows=70)
        res = self.build()
        previous = {it.param.id: it.previous is not None for it in res.gathered.items}
        specs = plan_inventory(self.project, self.watch, self.products, lambda pid: previous.get(pid, False))
        report = render_figures(self.context(res), specs, self.root / "viz" / "out" / "figures")
        self.assertEqual(report.failures, [])
        flow_card = [c for c in report.cards if c["id"] == "F0-flow"][0]
        self.assertEqual(flow_card["marked"][0]["element"], "selection")
        self.assertEqual(flow_card["verdicts"]["events_lost"]["computed"], "unexpected")
        self.assertEqual(sorted(i["path"] for i in flow_card["inputs"]), ["cutflow.json", "raw.csv", "result.json", "skim.csv"])


class ProjectDeclarationTests(F0Case):
    def test_stages_count_and_removed_are_optional_and_validated(self):
        with self.assertRaises(ValidationError):
            self.make_products("[]\n", {}, project_yaml="stages: [a, a]\n")  # a stage twice
        with self.assertRaises(ValidationError):
            self.make_products("[]\n", {}, project_yaml="stages: [a, '']\n")
        with self.assertRaises(ValidationError):
            self.make_products(prod("p", "csv", "p.csv", extra="  count: 3\n"), {})  # a path, not a number
        self.make_products(prod("p", "csv", "p.csv", extra="  count: rows\n  removed: data.removed\n"), {})
        self.assertEqual([(p.count, p.removed) for p in self.products], [("rows", "data.removed")])
        self.assertEqual(self.project.stages, [])
        self.make_products("[]\n", {}, project_yaml="stages: [a, b]\n")
        self.assertEqual(self.project.stages, ["a", "b"])

    def test_a_project_without_declarations_is_unchanged(self):
        self.make_products(prod("p", "csv", "p.csv"), {})
        self.assertEqual([(p.count, p.removed) for p in self.products], [(None, None)])


if __name__ == "__main__":
    unittest.main()
