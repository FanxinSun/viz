"""Step 2-1: the figure infrastructure: house style, inventory, the five files and cards, blind mode, determinism, viz show.

The views of the real families come in later sub-steps; here a project-local test view ("bars", registered the way a project
registers its own) exercises everything the infrastructure does around a view.
"""

import json
import os
import re
import unittest
from pathlib import Path
from unittest import mock

from common import TempCase, call_main, load_all, make_project, write_file

from test_scorecard import PRODUCTS, PROV, p
from test_scorecard_reading import mj
from vizkit import __version__
from vizkit import build, cards, eye, io, iterations, schemas, style
from vizkit.errors import SpecError, ValidationError
from vizkit.figures import FigureSpec, Rendered, drawn_texts
from vizkit.figures.context import build_context
from vizkit.figures.inventory import file_names, load_figures_config, plan_inventory
from vizkit.figures.render import orphans, render_figures
from vizkit.products import ProductSet

VERDICT_WORDS = ("as_expected", "improved", "worse", "unexpected", "unchanged", "unknown", "still outside", "as expected",
                 "outside_no_change", "left_expectation", "within_first")

BARS = '''
from vizkit.figures import Rendered, register_view


@register_view("bars", family="X")
def bars(ctx, spec):
    pids = spec.params or list(ctx.data)
    rows = [{"parameter": pid, "y": ctx.data[pid].now.value, "unc": ctx.data[pid].now.unc, "d": ctx.data[pid].now.d} for pid in pids]
    marked = [] if ctx.blind else [{"element": r["parameter"], "label": "outside", "reason": "d = %.2f" % r["d"]} for r in rows if r["d"] is not None and r["d"] > 1]
    title = "values of " + ", ".join(pids)
    if not ctx.blind:
        title += "; " + ", ".join("%s is %s" % (pid, ctx.data[pid].now.verdict) for pid in pids)

    def draw(fig):
        ax = fig.subplots()
        ax.bar(range(len(rows)), [r["y"] for r in rows], color="#5790fc")
        ax.set_xticks(range(len(rows)), [r["parameter"] for r in rows])
        ax.set_title(title)

    return Rendered(title=title, caption="a bar per value", what_to_look_for="the tallest bar", params_served=pids,
                    columns=["parameter", "y", "unc", "d"], rows=rows, marked=marked, draw=draw, inputs=["extra.txt"])


@register_view("broken", family="X")
def broken(ctx, spec):
    raise RuntimeError("this view always fails")


@register_view("wrongtype", family="X")
def wrongtype(ctx, spec):
    return {"not": "a Rendered"}
'''

WATCH = p("a") + p("b") + p("c", exp="{kind: watch}", sig=None)
AGAINST = "{reader: csv, source: ref.csv, x_lo: lo, x_hi: hi, y: y}"


class FigureCase(TempCase):
    """A project with three scalars, one outside its band, a local test view, and one closed iteration plus an open one."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-10T09:00:00"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.root = make_project(self.tmp, watch=WATCH, products=PRODUCTS, local={"bars.py": BARS},
                                 files={"m.json": mj(a=5.0, b=11.0, c=1.0), "extra.txt": "extra\n"})
        self.reload()

    def reload(self):
        self.project, self.products, self.watch = load_all(self.root)

    def open(self, iid, values=None):
        if values is not None:
            write_file(self.root / "m.json", mj(**values))
        write_file(self.root / "cfg" / f"{iid}.yaml", f"c: {iid}\n")
        iterations.open_iteration(self.project, f"hypothesis {iid}", iid=iid, watch=self.watch, config_files=[f"cfg/{iid}.yaml"])

    def built(self, iid, values=None, close=False):
        self.open(iid, values)
        res = build.run_build(self.project, self.products, self.watch)
        if close:
            iterations.close_iteration(self.project, "done")
        return res

    def context(self, res, blind=False):
        return build_context(res.gathered, res.record, blind=blind, results=None if blind else res.results, code_digest=res.code_digest)

    def figures_yaml(self, text):
        write_file(self.root / "viz" / "figures.yaml", text)

    def spec(self, fid="X-bars", params=("a", "b")):
        return FigureSpec(fid, "X", "bars", list(params))

    def viz(self, *args):
        return call_main("--project", str(self.root), *args)


class StyleTests(unittest.TestCase):
    def test_the_palette_is_the_petroff_six_in_slot_order(self):
        self.assertEqual(style.PETROFF6, ("#5790fc", "#f89c20", "#e42536", "#964a8b", "#9c9ca1", "#7a21dd"))
        self.assertEqual([style.slot_color(i) for i in range(1, 7)], list(style.PETROFF6))
        with self.assertRaises(SpecError):
            style.slot_color(7)
        with self.assertRaises(SpecError):
            style.slot_color(0)

    def test_roles_take_fixed_slots(self):
        s = style.Series()
        ref, now, base, prev = (s.role(r) for r in ("reference", "now", "baseline", "previous"))
        self.assertEqual((ref.color, ref.linestyle, ref.marker), ("#000000", "none", "o"))  # black points: the measurement
        self.assertEqual((now.color, now.linestyle), (style.PETROFF6[0], "-"))  # slot 1, solid, with markers
        self.assertIsNotNone(now.marker)
        self.assertEqual((base.color, base.linestyle), (style.PETROFF6[1], ":"))  # slot 2, dotted
        self.assertEqual((prev.color, prev.linestyle), (style.PETROFF6[4], "--"))  # slot 5, dashed
        self.assertEqual([s.further(i).color for i in range(3)], [style.PETROFF6[2], style.PETROFF6[3], style.PETROFF6[5]])  # slots 3, 4, 6
        with self.assertRaises(style.SeriesOverflow):
            s.further(3)
        with self.assertRaises(SpecError):
            s.role("nonsense")

    def test_never_more_than_six_series_in_a_panel(self):
        style.check_series_count(6)
        with self.assertRaisesRegex(style.SeriesOverflow, "small multiples"):
            style.check_series_count(7)
        s = style.Series()
        self.assertEqual([s.entity(f"e{i}", i).color for i in range(6)], list(style.PETROFF6))
        with self.assertRaises(style.SeriesOverflow):
            s.entity("seventh", 6)

    def test_verdict_colours_always_come_with_a_marker_and_a_label(self):
        seen = set()
        for key in style.VERDICT_ORDER:
            st = style.verdict_style(key)
            self.assertTrue(st["marker"] and st["label"], key)
            seen.add((st["color"], st["marker"], st["filled"]))  # `watch` (hollow) and `unchanged` (filled) differ by the fill
        self.assertEqual(len(seen), len(style.VERDICT_ORDER))  # no two verdicts share colour, marker and fill
        self.assertEqual(style.verdict_style("as_expected")["color"], "#0ca30c")
        self.assertEqual(style.verdict_style("improved")["marker"], "^")
        self.assertEqual((style.verdict_style("still_outside")["color"], style.verdict_style("still_outside")["marker"]), ("#fab219", "s"))
        self.assertEqual((style.verdict_style("worse")["color"], style.verdict_style("worse")["marker"]), ("#ec835a", "v"))
        self.assertEqual((style.verdict_style("unexpected")["color"], style.verdict_style("unexpected")["marker"]), ("#d03b3b", "D"))
        for key in ("watch", "unknown", "unchanged"):
            self.assertEqual(style.verdict_style(key)["color"], "#9c9ca1")
        self.assertFalse(style.verdict_style("watch")["filled"])  # a hollow circle
        self.assertEqual(style.verdict_style("unknown")["marker"], "x")

    def test_unchanged_while_outside_is_the_warning_style(self):
        self.assertEqual(style.verdict_key("unchanged", False), "still_outside")
        self.assertEqual(style.verdict_key("unchanged", True), "unchanged")
        self.assertEqual(style.verdict_key("unchanged", None), "unchanged")
        self.assertEqual(style.verdict_key("worse", False), "worse")
        self.assertEqual(style.verdict_key(None, None), "unknown")

    def test_maps_and_surface(self):
        self.assertEqual(style.SEQUENTIAL, "viridis")
        self.assertEqual((style.DIVERGING, style.RESIDUAL_MAP, style.SEQUENTIAL), ("PuOr", "PuOr", "viridis"))  # one diverging map (C22); red is for verdicts
        rc = style.rc()
        self.assertEqual(rc["figure.facecolor"], "white")
        self.assertEqual(rc["savefig.facecolor"], "white")
        self.assertTrue(rc["axes.grid"])
        self.assertFalse(rc["axes.spines.top"])
        self.assertEqual(rc["savefig.dpi"], 200)

    def test_the_font_chain(self):
        self.assertIn(style.font_name(), style.FONT_CHAIN)
        self.assertEqual(style.rc()["font.family"][0], style.font_name())
        self.assertEqual(sorted(style.rc()["font.family"]), sorted(style.FONT_CHAIN))
        if (style.TEXGYRE_DIR / "texgyreheros-regular.otf").is_file():
            self.assertEqual(style.font_name(), "TeX Gyre Heros")  # registered from the TeX Live tree

    def test_log_axis_rules(self):
        self.assertEqual(style.wants_log([1, 10, 200]), (True, None))  # positive and two decades
        self.assertEqual(style.wants_log([1, 10, 50]), (False, None))  # fewer than two decades
        self.assertEqual(style.wants_log([0, 10, 1000]), (False, None))  # not all positive: auto never uses a log axis
        self.assertEqual(style.wants_log([1, 10, 1000], {"logy": False}), (False, None))
        self.assertEqual(style.wants_log([1, 2], {"logy": True}), (True, None))
        use, note = style.wants_log([0, 5], {"logy": True})
        self.assertFalse(use)
        self.assertIn("linear", note)
        self.assertEqual(style.wants_log([]), (False, None))
        self.assertEqual(style.wants_log([None, float("nan")]), (False, None))


class SeriesYamlTests(FigureCase):
    def test_no_file_means_the_defaults(self):
        self.assertEqual(style.Series.load(self.project).role("now").color, style.PETROFF6[0])

    def test_roles_and_entities_can_be_mapped_for_the_projects_life(self):
        write_file(self.root / "viz" / "series.yaml", "roles:\n  now: {slot: 3, marker: s, linestyle: '-.'}\n"
                   "  reference: {slot: 6}\nentities:\n  epos: {slot: 4, marker: D}\n  pythia: {color: black}\n")
        s = style.Series.load(self.project)
        now = s.role("now")
        self.assertEqual((now.color, now.marker, now.linestyle), (style.PETROFF6[2], "s", "-."))
        self.assertEqual(s.role("reference").color, style.PETROFF6[5])  # a slot replaces the default black
        self.assertEqual(s.role("previous").color, style.PETROFF6[4])  # untouched
        self.assertEqual((s.entity("epos", 0).color, s.entity("epos", 0).marker), (style.PETROFF6[3], "D"))
        self.assertEqual(s.entity("pythia", 5).color, "#000000")
        self.assertEqual(s.entity("other", 1).color, style.PETROFF6[1])  # an unmapped entity takes the slot of its position

    def test_a_bad_file_names_the_file(self):
        write_file(self.root / "viz" / "series.yaml", "roles:\n  now: {slot: 7}\n")
        with self.assertRaisesRegex(ValidationError, "series.yaml"):
            style.Series.load(self.project)
        write_file(self.root / "viz" / "series.yaml", "colours: {}\n")
        with self.assertRaisesRegex(ValidationError, "series.yaml"):
            style.Series.load(self.project)


class InventoryTests(FigureCase):
    def plan(self, watch_text, products="[]\n", stages=None, previous=(), available=lambda v: True):
        write_file(self.root / "viz" / "watch.yaml", watch_text)
        write_file(self.root / "viz" / "products.yaml", products)
        if stages is not None:
            write_file(self.root / "viz" / "project.yaml", "stages: [" + ", ".join(stages) + "]\n")
        self.reload()
        return plan_inventory(self.project, self.watch, self.products, lambda pid: pid in previous, available)

    def ids(self, *a, **kw):
        return [s.id for s in self.plan(*a, **kw)]

    @staticmethod
    def entry(pid, form, kind, extra=""):
        exp = {"band": f"{{kind: band, lo: 0, hi: 10, {PROV}}}", "watch": "{kind: watch}",
               "reference": f"{{kind: reference, ref: 1.0, tolerance: {{abs: 1}}, {PROV}}}",
               "bound": f"{{kind: bound, hi: 1, {PROV}}}", "shape": f"{{kind: shape, ref: [1, 2, 3], test: ks, p_min: 0.01, {PROV}}}",
               "direction": f"{{kind: direction, better: lower, {PROV}}}"}[kind]
        how = "{reader: json, source: m.json, value: " + pid + ".value, unc: " + pid + ".unc}"
        if form == "sample":
            how = "{reader: npz, source: s.npz, value: pt}"
        if form == "curve":
            how = "{reader: csv, source: s.csv, x_lo: lo, x_hi: hi, y: y, unc: u}"
        return f"- id: {pid}\n  name: {pid}\n  form: {form}\n  how: {how}\n  expectation: {exp}\n" + extra

    def test_every_parameter_gets_an_f2_and_there_is_one_panel(self):
        ids = self.ids(self.entry("a", "scalar", "band") + self.entry("b", "scalar", "watch"))
        self.assertEqual(ids[0], "F2-panel")
        self.assertEqual(ids.count("F2-panel"), 1)
        self.assertEqual([i for i in ids if i.startswith("F2-") and i != "F2-panel"], ["F2-a", "F2-b"])

    def test_f1_for_array_forms_with_a_reference_band_bound_or_shape_or_a_previous_value(self):
        watch = (self.entry("sc", "scalar", "band")  # a scalar never has an F1
                 + self.entry("cb", "curve", "band") + self.entry("cw", "curve", "watch") + self.entry("cp", "curve", "watch")
                 + self.entry("sh", "sample", "shape") + self.entry("sw", "sample", "watch")
                 + self.entry("vr", "vector", "reference") + self.entry("mb", "matrix", "bound"))
        ids = self.ids(watch, previous=("cp",))
        f1 = [i for i in ids if i.startswith("F1-")]
        self.assertEqual(f1, ["F1-cb", "F1-cp", "F1-sh", "F1-vr", "F1-mb"])  # cw and sw: watch and no previous
        self.assertNotIn("F1-sc", ids)

    def test_a_curve_with_a_direction_like_expectation_but_a_previous_value_has_an_f1(self):
        ids = self.ids(self.entry("v", "vector", "watch"), previous=("v",))
        self.assertIn("F1-v", ids)
        self.assertNotIn("F1-v", self.ids(self.entry("v", "vector", "watch")))

    def test_f1r_only_for_curves_with_a_residuals_block_and_the_overviews_once(self):
        watch = (self.entry("c1", "curve", "band", f"  residuals: {{pattern_p: 0.01, against: {AGAINST}}}\n") + self.entry("c2", "curve", "band")
                 + self.entry("c3", "curve", "reference", "  residuals: {regions: {low: [0, 5]}}\n"))
        specs = self.plan(watch)
        ids = [s.id for s in specs]
        self.assertEqual([i for i in ids if i.startswith("F1R-")], ["F1R-c1", "F1R-c3", "F1R-map", "F1R-trend"])
        overview = {s.id: s.overview for s in specs}
        self.assertTrue(overview["F1R-map"] and overview["F1R-trend"] and overview["F2-panel"])
        self.assertFalse(overview["F1R-c1"] or overview["F2-c1"])
        self.assertEqual(next(s for s in specs if s.id == "F1R-map").params, ["c1", "c3"])
        self.assertNotIn("F1R-map", self.ids(self.entry("c2", "curve", "band")))  # no residuals anywhere: no overview

    def test_residuals_on_a_form_that_is_not_a_curve_are_rejected(self):
        with self.assertRaisesRegex(ValidationError, "residuals are defined for curves"):
            self.plan(self.entry("v", "vector", "band", "  residuals: {pattern_p: 0.01}\n"))

    def test_f0_for_every_product_and_the_flow_when_stages_are_declared(self):
        products = ("- {id: raw, stage: acquisition, role: input, path: raw.csv, format: csv}\n"
                    "- {id: skim, stage: selection, role: product, path: skim.csv, format: csv}\n")
        watch = self.entry("a", "scalar", "band").replace("source: m.json", "source: raw.csv") + ""
        ids = self.ids(watch, products=products)
        self.assertEqual([i for i in ids if i.startswith("F0-")], ["F0-raw", "F0-skim"])
        self.assertNotIn("F0-flow", ids)
        ids = self.ids(watch, products=products, stages=["acquisition", "selection"])
        self.assertEqual([i for i in ids if i.startswith("F0-")], ["F0-raw", "F0-skim", "F0-flow"])
        spec = next(s for s in self.plan(watch, products=products, stages=["acquisition", "selection"]) if s.id == "F0-flow")
        self.assertTrue(spec.overview)
        self.assertEqual(spec.options["stages"], ["acquisition", "selection"])

    def test_a_product_serves_the_parameters_that_use_it(self):
        products = "- {id: m, stage: measure, role: product, path: m.json, format: json}\n"
        specs = self.plan(self.entry("a", "scalar", "band"), products=products)
        self.assertEqual(next(s for s in specs if s.id == "F0-m").params, ["a"])  # a's source is m.json, the product's path

    def test_only_registered_views_are_planned(self):
        watch = self.entry("a", "scalar", "band") + self.entry("cb", "curve", "band")
        self.assertEqual(self.ids(watch, available=lambda v: v == "f2_trend"), ["F2-a", "F2-cb"])  # no panel, no F1, no F0
        self.assertEqual(self.ids(watch, available=lambda v: False), [])

    def test_the_order_groups_each_parameters_figures(self):
        watch = self.entry("cb", "curve", "band", f"  residuals: {{against: {AGAINST}}}\n") + self.entry("a", "scalar", "band")
        self.assertEqual(self.ids(watch), ["F2-panel", "F2-cb", "F1-cb", "F1R-cb", "F2-a", "F1R-map", "F1R-trend"])

    def test_figures_yaml_disables_by_id_and_by_glob(self):
        watch = self.entry("a", "scalar", "band") + self.entry("b", "scalar", "band") + self.entry("cb", "curve", "band")
        self.figures_yaml("disable: [F2-panel, 'F2-b*', F1-cb]\n")
        self.assertEqual(self.ids(watch), ["F2-a", "F2-cb"])
        self.figures_yaml("disable: ['*']\n")
        self.assertEqual(self.ids(watch), [])

    def test_figures_yaml_extra_figures_use_project_views(self):
        self.figures_yaml("extra:\n  - {id: X-two, view: bars, params: [a, b]}\n  - {id: X-all, view: bars, options: {k: 1}}\n")
        specs = self.plan(self.entry("a", "scalar", "band") + self.entry("b", "scalar", "band"))
        extra = [s for s in specs if s.id.startswith("X-")]
        self.assertEqual([(s.id, s.view, s.params, s.family, s.options) for s in extra],
                         [("X-two", "bars", ["a", "b"], "X", {}), ("X-all", "bars", [], "X", {"k": 1})])

    def test_figures_yaml_errors_name_the_file_and_the_item(self):
        watch = self.entry("a", "scalar", "band")
        for text, needle in (("extra:\n  - {id: X-1, view: nosuchview}\n", "no view 'nosuchview'"),
                             ("extra:\n  - {id: X-1, view: bars, params: [zzz]}\n", "not in the watch list"),
                             ("extra:\n  - {id: F2-a, view: bars}\n", "already in the inventory"),
                             ("extra:\n  - {id: 'bad id', view: bars}\n", "id"),
                             ("disable: 3\n", "disable"),
                             ("surprise: 1\n", "surprise")):
            self.figures_yaml(text)
            with self.assertRaises(ValidationError, msg=text) as cm:
                self.plan(watch)
            self.assertIn("figures.yaml", str(cm.exception))
            self.assertIn(needle, str(cm.exception))

    def test_the_five_file_names(self):
        self.assertEqual(file_names("F2-a"), ["F2-a.png", "F2-a.pdf", "F2-a.csv", "F2-a.json", "F2-a.txt"])


class FiveFilesTests(FigureCase):
    def render(self, blind=False, close=False, outdir=None, specs=None):
        res = self.built("it1", close=close) if not hasattr(self, "_res") else self._res
        self._res = res
        ctx = self.context(res, blind=blind)
        out = outdir or (self.tmp / ("blind" if blind else "figs"))
        return ctx, render_figures(ctx, specs or [self.spec()], out), out

    def test_all_five_files_exist_and_the_card_is_valid(self):
        ctx, report, out = self.render()
        self.assertEqual(report.failures, [])
        self.assertEqual(sorted(p.name for p in out.iterdir()), sorted(file_names("X-bars")))
        card = json.loads((out / "X-bars.json").read_text(encoding="utf-8"))
        self.assertEqual(card, report.cards[0])
        cards.validate_card(card)  # the schema
        self.assertEqual(set(card), {"id", "family", "title", "params_served", "caption", "what_to_look_for", "inputs", "producer",
                                     "iteration", "verdicts", "marked", "checks", "links"})
        self.assertEqual((card["id"], card["family"], card["iteration"], card["params_served"]), ("X-bars", "X", "it1", ["a", "b"]))
        self.assertEqual(card["producer"], {"view": "bars", "code_digest": ctx.code_digest, "tools_version": __version__, "font": style.font_name()})

    def test_the_png_is_dpi_200_and_the_pdf_is_a_pdf(self):
        _, _, out = self.render()
        from PIL import Image

        with Image.open(out / "X-bars.png") as img:
            self.assertEqual(img.size, (1400, 900))  # 7.0 x 4.5 inches at 200 dpi
            self.assertEqual(round(img.info["dpi"][0]), 200)
        self.assertEqual((out / "X-bars.pdf").read_bytes()[:5], b"%PDF-")

    def test_the_csv_holds_every_number_drawn(self):
        _, _, out = self.render()
        lines = (out / "X-bars.csv").read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[0], "parameter,y,unc,d")
        self.assertEqual([l.split(",")[0] for l in lines[1:]], ["a", "b"])
        self.assertEqual(lines[1], "a,5,0.1,0")  # a = 5 is the centre of the band [0, 10]
        self.assertEqual(lines[2], "b,11,0.1,1.1")  # b = 11: outside

    def test_the_card_carries_verdicts_marked_elements_and_inputs(self):
        _, report, _ = self.render()
        card = report.cards[0]
        self.assertEqual(card["verdicts"]["a"], {"computed": "as_expected", "eye": []})
        self.assertEqual(card["verdicts"]["b"], {"computed": "unexpected", "eye": []})  # first value outside its band
        self.assertEqual(card["marked"], [{"element": "b", "label": "outside", "reason": "d = 1.10"}])
        paths = [i["path"] for i in card["inputs"]]
        self.assertEqual(paths, sorted(paths))
        self.assertIn("m.json", paths)  # what a and b read
        self.assertIn("extra.txt", paths)  # what the view added
        for i in card["inputs"]:
            self.assertEqual(i["sha256"], io.sha256_file(self.root / i["path"]))
        self.assertTrue(all(not os.path.isabs(p) for p in paths))  # no absolute path of the project
        self.assertEqual(card["links"]["show"], "viz show X-bars")
        self.assertEqual(card["links"]["why"], ["viz why a", "viz why b"])

    def test_the_card_names_the_eye_verdicts_too(self):
        res = self.built("it1")
        eye.add_eye(self.project, self.watch, "a", "worse", "user (test)")
        res = build.run_build(self.project, self.products, self.watch)
        card = render_figures(self.context(res), [self.spec()], self.tmp / "figs").cards[0]
        self.assertEqual(card["verdicts"]["a"]["eye"], [{"verdict": "worse", "by": "user (test)", "seen_computed": False}])
        self.assertIn("worse (user (test))", (self.tmp / "figs" / "X-bars.txt").read_text(encoding="utf-8"))

    def test_the_text_rendering(self):
        _, _, out = self.render()
        txt = (out / "X-bars.txt").read_text(encoding="utf-8")
        for needle in ("X-bars  [X]  iteration it1", "params served: a, b", "caption: a bar per value", "what to look for: the tallest bar",
                       "verdicts:", "a: computed as_expected", "b: computed unexpected", "marked:", "b — outside: d = 1.10",
                       "inputs:", "m.json", "producer: view bars", f"font {style.font_name()}", "numbers (2 rows):", "parameter  y   unc  d"):
            self.assertIn(needle, txt)

    def test_a_missing_input_is_a_null_hash(self):
        res = self.built("it1")
        (self.root / "extra.txt").unlink()
        card = render_figures(self.context(res), [self.spec()], self.tmp / "figs").cards[0]
        self.assertEqual([i["sha256"] for i in card["inputs"] if i["path"] == "extra.txt"], [None])
        cards.validate_card(card)

    def test_the_card_schema_rejects_what_it_should(self):
        _, report, _ = self.render()
        good = report.cards[0]
        for mutate, why in ((lambda c: c.pop("caption"), "a missing field"),
                            (lambda c: c.update(surprise=1), "an unknown field"),
                            (lambda c: c["inputs"].append({"path": "x", "sha256": "abc"}), "a short hash"),
                            (lambda c: c["producer"].pop("font"), "no font named"),
                            (lambda c: c["marked"].append({"element": "x"}), "an incomplete mark"),
                            (lambda c: c.update(id="has space"), "a bad id")):
            bad = json.loads(json.dumps(good))
            mutate(bad)
            with self.assertRaises(ValidationError, msg=why):
                cards.validate_card(bad)

    def test_a_view_that_fails_is_reported_and_the_others_are_still_drawn(self):
        specs = [FigureSpec("X-ok", "X", "bars", ["a"]), FigureSpec("X-broken", "X", "broken", ["a"]),
                 FigureSpec("X-wrong", "X", "wrongtype", ["a"]), FigureSpec("X-ok2", "X", "bars", ["b"])]
        _, report, out = self.render(specs=specs)
        self.assertEqual(report.ids, ["X-ok", "X-ok2"])
        self.assertEqual([f[0] for f in report.failures], ["X-broken", "X-wrong"])
        self.assertIn("this view always fails", report.failures[0][1])
        self.assertIn("not a figures.Rendered", report.failures[1][1])
        self.assertFalse((out / "X-broken.json").exists())  # nothing half-written: no card, no image


class BlindTests(FigureCase):
    def both(self):
        res = self.built("it1")
        ordinary = render_figures(self.context(res), [self.spec()], self.tmp / "figs")
        blind = render_figures(self.context(res, blind=True), [self.spec()], self.tmp / "blind")
        return ordinary.cards[0], blind.cards[0]

    def test_a_blind_card_names_no_verdict_no_mark_and_no_check(self):
        ordinary, blind = self.both()
        self.assertEqual((blind["verdicts"], blind["marked"], blind["checks"]), ({}, [], []))
        self.assertTrue(ordinary["verdicts"] and ordinary["marked"])
        self.assertEqual(blind["params_served"], ordinary["params_served"])
        self.assertEqual(blind["inputs"], ordinary["inputs"])
        cards.validate_card(blind)
        # the links point at the files only: no `viz show` and no `viz why`, which would reveal the verdicts
        self.assertEqual(set(blind["links"]), {"png", "pdf", "csv", "txt"})
        text = json.dumps(blind).lower()
        for word in VERDICT_WORDS:
            self.assertNotIn(word, text, word)

    def test_a_blind_context_has_no_computed_result_in_it(self):
        res = self.built("it1")
        ctx = self.context(res, blind=True)
        for pid, d in ctx.data.items():
            self.assertEqual((d.now.verdict, d.now.reason, d.now.within, d.eye), (None, None, None, []), pid)
            self.assertTrue(all(h.verdict is None and h.within is None for h in d.history))
        self.assertIsNotNone(ctx.data["b"].now.d)  # the distance is data, not a verdict
        self.assertEqual(ctx.data["b"].now.value, 11.0)

    def test_a_blind_context_ignores_eye_verdicts_already_recorded(self):
        res = self.built("it1")
        eye.add_eye(self.project, self.watch, "a", "worse", "someone else")
        res = build.run_build(self.project, self.products, self.watch)
        self.assertEqual(self.context(res, blind=False).data["a"].eye[0]["verdict"], "worse")
        self.assertEqual(self.context(res, blind=True).data["a"].eye, [])

    def test_the_blind_image_text_the_csv_and_the_txt_name_no_verdict(self):
        ordinary, blind = self.both()
        out = self.tmp / "blind"
        for name in ("X-bars.csv", "X-bars.txt"):
            text = (out / name).read_text(encoding="utf-8").lower()
            for word in VERDICT_WORDS + ("verdicts:", "marked:"):
                if name == "X-bars.txt" and word == "marked:":
                    continue  # the txt always says "marked: none"; it must say none
                self.assertNotIn(word, text, (name, word))
        self.assertIn("marked: none", (out / "X-bars.txt").read_text(encoding="utf-8"))
        # the ordinary rendering does name them
        self.assertIn("unexpected", (self.tmp / "figs" / "X-bars.txt").read_text(encoding="utf-8"))

    def test_the_blind_image_metadata_and_drawn_text(self):
        from matplotlib.figure import Figure
        from PIL import Image

        res = self.built("it1")
        render_figures(self.context(res, blind=True), [self.spec()], self.tmp / "blind")
        with Image.open(self.tmp / "blind" / "X-bars.png") as img:
            info = dict(img.info)
        self.assertEqual({k for k in info if k != "dpi"}, set())  # no text chunk at all: no software name, no date, no verdict
        raw = (self.tmp / "blind" / "X-bars.pdf").read_bytes()
        for key in (b"/Producer", b"/Creator", b"/CreationDate", b"/Title", b"/Author", b"/Subject", b"/Keywords"):
            self.assertNotIn(key, raw, key)
        for word in VERDICT_WORDS:
            self.assertNotIn(word.encode(), raw.lower(), word)
        # what the figure itself draws: the same view, called with a blind context, onto a figure
        fig = Figure()
        self.project.view("bars").func(self.context(res, blind=True), self.spec()).draw(fig)
        texts = " ".join(drawn_texts(fig)).lower()
        for word in VERDICT_WORDS:
            self.assertNotIn(word, texts, word)
        self.assertIn("values of a, b", texts)
        # and the ordinary figure does draw the verdicts, so the test would notice
        fig = Figure()
        self.project.view("bars").func(self.context(res), self.spec()).draw(fig)
        self.assertIn("unexpected", " ".join(drawn_texts(fig)))


class DeterminismTests(FigureCase):
    @staticmethod
    def snapshot(out, specs):
        return {name: (out / name).read_bytes() for spec in specs for name in file_names(spec.id)}

    def test_two_renderings_of_the_same_inputs_are_byte_identical_in_all_five_files(self):
        res = self.built("it1")
        specs = [self.spec(), FigureSpec("X-all", "X", "bars", [])]
        out = self.root / "viz" / "out" / "figures"
        render_figures(self.context(res), specs, out)
        first = self.snapshot(out, specs)
        for f in out.iterdir():
            f.unlink()
        render_figures(self.context(res), specs, out)
        self.assertEqual(self.snapshot(out, specs), first)
        self.assertEqual(len(first), 10)

    def test_a_rebuild_of_the_open_iteration_is_byte_identical_too(self):
        self.open("it1")
        out = self.root / "viz" / "out" / "figures"
        render = lambda: render_figures(self.context(build.run_build(self.project, self.products, self.watch)), [self.spec()], out)
        render()
        first = self.snapshot(out, [self.spec()])
        render()
        self.assertEqual(self.snapshot(out, [self.spec()]), first)

    def test_a_changed_value_changes_the_files(self):
        res = self.built("it1")
        out = self.root / "viz" / "out" / "figures"
        render_figures(self.context(res), [self.spec()], out)
        first = self.snapshot(out, [self.spec()])
        write_file(self.root / "m.json", mj(a=6.0, b=11.0, c=1.0))
        render_figures(self.context(build.run_build(self.project, self.products, self.watch)), [self.spec()], out)
        second = self.snapshot(out, [self.spec()])
        for ext in ("png", "csv", "json"):
            self.assertNotEqual(first[f"X-bars.{ext}"], second[f"X-bars.{ext}"], ext)

    def test_no_date_and_no_absolute_path_in_the_text_files(self):
        res = self.built("it1")
        out = self.root / "viz" / "out" / "figures"
        render_figures(self.context(res), [self.spec()], out)
        for ext in ("json", "csv", "txt"):
            text = (out / f"X-bars.{ext}").read_text(encoding="utf-8")
            self.assertNotIn(str(self.root), text, ext)
            self.assertNotIn("2026-11-10T", text, ext)  # VIZ_NOW is frozen to that date: it must not be written in a card
        card = json.loads((out / "X-bars.json").read_text(encoding="utf-8"))
        self.assertEqual(card["links"]["png"], "viz/out/figures/X-bars.png")  # project-relative


class CommandsTests(FigureCase):
    def setUp(self):
        super().setUp()
        # the default figures are switched off so that only the project's own two are drawn
        self.figures_yaml("disable: ['F*']\nextra:\n  - {id: X-bars, view: bars, params: [a, b]}\n  - {id: X-c, view: bars, params: [c]}\n")
        self.open("it1")

    def test_build_draws_the_inventory_and_names_it_in_the_scorecard(self):
        code, out, err = self.viz("build")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("drew 2 figures in viz/out/figures/", out)
        figs = self.project.figures_dir
        self.assertEqual(sorted(p.name for p in figs.iterdir()), sorted(file_names("X-bars") + file_names("X-c") + ["X-bars.html", "X-c.html"]))  # (and the page of each figure, step 4-2)
        card = json.loads((self.project.out_dir / "scorecard.json").read_text(encoding="utf-8"))
        rows = {r["id"]: r for r in card["parameters"]}
        self.assertEqual((rows["a"]["rendered_figures"], rows["b"]["rendered_figures"], rows["c"]["rendered_figures"]),
                         (["X-bars"], ["X-bars"], ["X-c"]))
        self.assertEqual(card["header"]["figures"], {"rendered": ["X-bars", "X-c"], "overview": [], "skipped": False, "directory": "viz/out/figures"})
        md = (self.project.out_dir / "SCORECARD.md").read_text(encoding="utf-8")
        self.assertIn("- **figures:** 2 under `viz/out/figures/`; `viz show <id>` prints one", md)
        header = [l for l in md.splitlines() if l.startswith("| Parameter")][0]
        self.assertIn("| Trend | Figures | Why | Hint |", header)
        cells = [l for l in md.splitlines() if l.startswith("| `a`")][0]
        self.assertIn("| X-bars |", cells)

    def test_no_figures_draws_nothing_and_says_so(self):
        code, out, err = self.viz("build", "--no-figures")
        self.assertEqual(code, 0)
        self.assertNotIn("drew", out)
        self.assertFalse(self.project.figures_dir.exists())
        card = json.loads((self.project.out_dir / "scorecard.json").read_text(encoding="utf-8"))
        self.assertTrue(card["header"]["figures"]["skipped"])
        self.assertEqual({tuple(r["rendered_figures"]) for r in card["parameters"]}, {()})
        md = (self.project.out_dir / "SCORECARD.md").read_text(encoding="utf-8")
        self.assertIn("- **figures:** not rendered (viz build --no-figures)", md)

    def test_a_figure_that_cannot_be_drawn_is_loud_and_exits_3(self):
        self.figures_yaml("disable: ['F*']\nextra:\n  - {id: X-ok, view: bars, params: [a]}\n  - {id: X-bad, view: broken, params: [a]}\n")
        code, out, err = self.viz("build")
        self.assertEqual(code, 3)
        self.assertIn("figure X-bad could not be drawn: RuntimeError: this view always fails", err)
        self.assertTrue((self.project.figures_dir / "X-ok.json").is_file())
        self.assertTrue((self.project.out_dir / "SCORECARD.md").is_file())  # the scorecard is still written

    def test_show_prints_the_card_and_the_file_paths(self):
        self.viz("build")
        code, out, err = self.viz("show", "X-bars")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith("X-bars  [X]  iteration it1"))
        self.assertIn("a: computed as_expected", out)  # the verdicts
        self.assertIn("b — outside: d = 1.10", out)
        self.assertIn("files:\n  viz/out/figures/X-bars.png\n  viz/out/figures/X-bars.pdf\n  viz/out/figures/X-bars.csv\n"
                      "  viz/out/figures/X-bars.json\n  viz/out/figures/X-bars.txt\n", out)

    def test_show_of_an_unknown_figure_lists_the_known_ones(self):
        self.viz("build")
        code, out, err = self.viz("show", "F9-nothing")
        self.assertEqual(code, 1)
        self.assertIn("no figure 'F9-nothing' (known: X-bars, X-c)", err)

    def test_show_before_any_build(self):
        code, out, err = self.viz("show", "X-bars")
        self.assertEqual(code, 1)
        self.assertIn("none: run viz build", err)

    def test_orphans_are_the_files_no_planned_figure_produces(self):
        self.viz("build")
        write_file(self.project.figures_dir / "old-figure.png", "x")
        write_file(self.project.figures_dir / "X-bars.extra", "x")
        specs = [FigureSpec("X-bars", "X", "bars", ["a"]), FigureSpec("X-c", "X", "bars", ["c"])]
        self.assertEqual(orphans(self.project.figures_dir, specs), ["X-bars.extra", "old-figure.png"])
        self.assertEqual(orphans(self.project.figures_dir / "nowhere", specs), [])


if __name__ == "__main__":
    unittest.main()
