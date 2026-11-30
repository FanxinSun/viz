"""Step 2-7: `viz blind` (the figures of an iteration without any computed verdict, an eye sheet in pdf and markdown) and
`viz eye report` (the eye against the computed verdicts)."""

import json
import os
import re
import shlex
import unittest
from pathlib import Path
from unittest import mock

from common import TempCase, call_main, load_all, make_project, write_file
from test_checks import tree
from vizkit import blind, eye, io, iterations
from vizkit.errors import Refused
from vizkit.verdict import CODES

VERDICT_WORDS = ("as_expected", "as expected", "improved", "worse", "unexpected", "unchanged", "still outside", "attention", "computed")
PROV = "source: test, set_on: '2026-11-10'"

WATCH = (
    "- id: a\n  name: parameter a\n  form: scalar\n  how: {reader: json, source: m.json, value: a.value, unc: a.unc}\n"
    f"  expectation: {{kind: band, lo: 0, hi: 10, {PROV}}}\n  significance: {{nsigma: 3}}\n"
    "- id: b\n  name: parameter b\n  form: scalar\n  how: {reader: json, source: m.json, value: b.value, unc: b.unc}\n"
    f"  expectation: {{kind: band, lo: 0, hi: 10, {PROV}}}\n  significance: {{nsigma: 3}}\n"
    "- id: w\n  name: watch only\n  form: scalar\n  how: {reader: json, source: m.json, value: w.value, unc: w.unc}\n  expectation: {kind: watch}\n"
    "- id: c\n  name: a curve\n  form: curve\n  how: {reader: csv, source: c.csv, x_lo: lo, x_hi: hi, y: y, unc: u}\n"
    "  expectation: {kind: reference, ref: {reader: csv, source: r.csv, x_lo: lo, x_hi: hi, y: y, unc: u}, tolerance: {chi2ndf_max: 2}, " + PROV + "}\n"
    "  significance: {nsigma: 3}\n  residuals: {pattern_p: 0.05, regions: {low: [0, 4], high: [4, 8]}}\n"
)
PRODUCTS = "- {id: raw, stage: acquisition, role: input, path: raw.csv, format: csv, expected: {rows: 3}}\n"


def mj(**vals):
    return json.dumps({k: {"value": v, "unc": 0.1} for k, v in vals.items()})


def curve_csv(ys):
    return "lo,hi,y,u\n" + "\n".join(f"{i},{i + 1},{y},1" for i, y in enumerate(ys)) + "\n"


class BlindCase(TempCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-10T09:00:00"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.root = make_project(self.tmp, "proj", watch=WATCH, products=PRODUCTS, files={
            "m.json": mj(a=5.0, b=5.0, w=1.0), "c.csv": curve_csv([11, 11, 11, 11, 9, 9, 9, 9]), "r.csv": curve_csv([10] * 8), "raw.csv": "x\n1\n2\n3\n"})
        self.project, self.products, self.watch = load_all(self.root)
        self.blind_root = self.root / "viz" / "out" / "blind"

    def viz(self, *args):
        return call_main("--project", str(self.root), *args)

    def iteration(self, iid, a=5.0, b=5.0, close=True, figures=False):
        write_file(self.root / "m.json", mj(a=a, b=b, w=1.0))
        write_file(self.root / "cfg" / f"{iid}.yaml", f"c: {iid}\n")
        self.assertEqual(self.viz("iter", "open", f"hypothesis {iid}", "--id", iid, "--config", f"cfg/{iid}.yaml")[0], 0)
        self.assertEqual(self.viz("build", *(() if figures else ("--no-figures",)))[0], 0)  # the ordinary figures only where a test needs them
        if close:
            self.assertEqual(self.viz("iter", "close", "--reason", "done")[0], 0)

    def two_iterations(self, figures=False):
        self.iteration("it1")
        self.iteration("it2", a=11.0, close=False, figures=figures)  # a leaves its band: the computed verdict is unexpected

    def planned_ids(self, iid):
        from vizkit.figures.render import render_figures  # noqa: F401

        return sorted({p.stem for p in (self.blind_root / iid).glob("*.json")})


class SheetFilesTests(BlindCase):
    def test_every_figure_has_its_five_files_and_the_sheet_has_a_page_for_each(self):
        self.two_iterations()
        code, out, err = self.viz("blind")
        self.assertEqual((code, err), (0, ""))
        d = self.blind_root / "it2"
        ids = self.planned_ids("it2")
        self.assertIn("F2-panel", ids)
        self.assertEqual(sorted(ids), sorted(p.stem for p in d.glob("*.json")))
        for fid in ids:
            for ext in ("png", "pdf", "csv", "json", "txt"):
                self.assertTrue((d / f"{fid}.{ext}").is_file(), f"{fid}.{ext}")
        self.assertTrue((d / "eye-sheet.pdf").is_file() and (d / "eye-sheet.md").is_file())
        raw = (d / "eye-sheet.pdf").read_bytes()
        self.assertEqual(len(re.findall(rb"/Type /Page\b(?!s)", raw)), len(ids))  # one page per figure
        self.assertEqual(raw[:5], b"%PDF-")
        self.assertIn(f"blind sheet of iteration it2: {len(ids)} figures", out)
        self.assertIn("record what you see with viz eye BEFORE you read the scorecard", out)

    def test_the_figures_are_the_whole_inventory_of_the_iteration(self):
        from vizkit.figures.inventory import plan_from_items
        from vizkit import build
        from vizkit.products import ProductSet

        self.two_iterations()
        self.viz("blind")
        records = iterations.load_iterations(self.project)
        _, history, baseline = build.load_history(self.project, records, "it2")
        g = build.gather(self.project, self.watch, ProductSet(self.products, self.project.products_root()), history, baseline)
        expected = [s.id for s in plan_from_items(self.project, self.watch, self.products, g.items)]
        self.assertEqual(self.planned_ids("it2"), sorted(expected))
        for want in ("F1-c", "F1R-c", "F1R-map", "F1R-trend", "F0-raw", "F2-a", "F2-c"):
            self.assertIn(want, expected)
        # the sheet lists them in the inventory's order
        md = (self.blind_root / "it2" / "eye-sheet.md").read_text(encoding="utf-8")
        headings = re.findall(r"^## \d+\. (\S+) — ", md, flags=re.M)
        self.assertEqual(headings, expected)


class IterationChoiceTests(BlindCase):
    def test_default_is_the_open_iteration_else_the_newest_closed_one(self):
        self.two_iterations()
        self.viz("blind")
        self.assertTrue((self.blind_root / "it2").is_dir())
        self.assertFalse((self.blind_root / "it1").exists())
        self.assertEqual(self.viz("iter", "close", "--reason", "done")[0], 0)
        self.viz("blind")  # nothing is open now: the newest closed one, it2, whose products are still on disk
        self.assertTrue((self.blind_root / "it2" / "eye-sheet.md").is_file())

    def test_a_closed_iteration_whose_products_have_changed_is_refused(self):
        self.two_iterations()
        self.viz("iter", "close", "--reason", "done")
        code, out, err = self.viz("blind", "--iteration", "it1")  # m.json holds it2's values now
        self.assertEqual(code, 1)
        self.assertIn("the products on disk no longer give the values of iteration 'it1' (a", err)
        self.assertIn("make the blind sheet while the iteration is current", err)
        self.assertFalse((self.blind_root / "it1").exists())

    def test_a_closed_iteration_whose_products_are_unchanged_is_fine(self):
        self.iteration("it1")
        self.assertEqual(self.viz("blind", "--iteration", "it1")[0], 0)
        self.assertTrue((self.blind_root / "it1" / "eye-sheet.pdf").is_file())

    def test_unknown_iteration_and_no_iteration(self):
        code, out, err = self.viz("blind")
        self.assertEqual(code, 1)
        self.assertIn("there is no iteration yet", err)
        self.iteration("it1", close=False)
        code, out, err = self.viz("blind", "--iteration", "nope")
        self.assertEqual(code, 1)
        self.assertIn("no iteration 'nope'", err)


class NothingNamesAVerdictTests(unittest.TestCase):
    """The blind directory names no computed verdict, no reason code and no Attention; its cards, images and sheets carry none.
    One project and one sheet are made for all the tests of this class (they only read)."""

    QUESTION_LINES = ("Question for each parameter:", "Record the answer with the command")  # the sheet's own question and its options

    @classmethod
    def setUpClass(cls):
        import shutil
        import tempfile

        cls._tmp = tempfile.mkdtemp(prefix="vizkit-blind-")
        cls._patch = mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-10T09:00:00"})
        cls._patch.start()
        helper = BlindCase("setUp")
        helper.tmp = Path(cls._tmp)
        helper.root = make_project(helper.tmp, "proj", watch=WATCH, products=PRODUCTS, files={
            "m.json": mj(a=5.0, b=5.0, w=1.0), "c.csv": curve_csv([11, 11, 11, 11, 9, 9, 9, 9]), "r.csv": curve_csv([10] * 8), "raw.csv": "x\n1\n2\n3\n"})
        helper.project, helper.products, helper.watch = load_all(helper.root)
        helper.blind_root = helper.root / "viz" / "out" / "blind"
        helper.iteration("it1")
        helper.iteration("it2", a=11.0, close=False, figures=True)
        helper.viz("eye", "a", "worse", "--by", "someone else (already looked)")  # recorded before: a blind sheet must not show it
        assert helper.viz("blind")[0] == 0
        cls.helper = helper
        cls.root, cls.project, cls.watch, cls.products = helper.root, helper.project, helper.watch, helper.products
        cls.d = helper.blind_root / "it2"
        cls.blind_root = helper.blind_root

    @classmethod
    def tearDownClass(cls):
        import shutil

        cls._patch.stop()
        shutil.rmtree(cls._tmp, ignore_errors=True)

    def scrub(self, text):
        return "\n".join(l for l in text.splitlines() if not l.startswith(self.QUESTION_LINES))

    def test_the_markdown(self):
        md = self.scrub((self.d / "eye-sheet.md").read_text(encoding="utf-8")).lower()
        for word in VERDICT_WORDS + ("someone else", "unexpected"):
            self.assertNotIn(word, md, word)
        for code in CODES:
            self.assertNotIn(code, md, code)
        self.assertIn("These figures and this page give no judgement of the data.", (self.d / "eye-sheet.md").read_text(encoding="utf-8"))

    def test_the_cards_csv_and_txt_of_every_figure(self):
        for card_path in sorted(self.d.glob("*.json")):
            card = json.loads(card_path.read_text(encoding="utf-8"))
            self.assertEqual((card["verdicts"], card["marked"], card["checks"]), ({}, [], []), card["id"])
            self.assertEqual(set(card["links"]), {"png", "pdf", "csv", "txt"})  # no `viz show`, no `viz why`: they would reveal the verdicts
            for ext in ("json", "csv", "txt"):
                text = (self.d / f"{card['id']}.{ext}").read_text(encoding="utf-8").lower()
                for word in VERDICT_WORDS + ("someone else", "verdicts:"):
                    self.assertNotIn(word, text, (card["id"], ext, word))
                for code in CODES:
                    self.assertNotIn(code, text, (card["id"], ext, code))

    def test_the_image_metadata_of_every_png_and_pdf(self):
        from PIL import Image

        for png in sorted(self.d.glob("*.png")):
            with Image.open(png) as img:
                self.assertEqual({k for k in img.info if k != "dpi"}, set(), png.name)  # no text chunk: no software, no date, no verdict
        for pdf in sorted(self.d.glob("*.pdf")):
            raw = pdf.read_bytes()
            for key in (b"/Producer", b"/Creator", b"/CreationDate", b"/Title", b"/Author", b"/Subject", b"/Keywords"):
                self.assertNotIn(key, raw, (pdf.name, key))
            low = raw.lower()
            for word in (b"as_expected", b"unexpected", b"within_first", b"left_expectation", b"attention"):
                self.assertNotIn(word, low, (pdf.name, word))

    def test_no_attention_and_no_scorecard_in_the_directory(self):
        names = {p.name for p in self.d.iterdir()}
        self.assertFalse(any("score" in n.lower() or "attention" in n.lower() for n in names))
        self.assertEqual(sorted(p.name for p in self.blind_root.iterdir()), ["it2"])

    def test_what_every_figure_draws_names_no_verdict_either(self):
        from matplotlib.figure import Figure

        from vizkit import build
        from vizkit.figures import drawn_texts
        from vizkit.figures.context import build_context
        from vizkit.figures.inventory import plan_from_items
        from vizkit.products import ProductSet

        records = iterations.load_iterations(self.project)
        _, history, baseline = build.load_history(self.project, records, "it2")
        g = build.gather(self.project, self.watch, ProductSet(self.products, self.project.products_root()), history, baseline)
        ctx = build_context(g, records[1], blind=True)
        specs = plan_from_items(self.project, self.watch, self.products, g.items)
        self.assertGreater(len(specs), 8)
        for spec in specs:
            rendered = self.project.view(spec.view).func(ctx, spec)
            fig = Figure(figsize=rendered.figsize)
            if rendered.draw is not None:
                rendered.draw(fig)
            text = " | ".join(drawn_texts(fig) + [rendered.title, rendered.caption, rendered.what_to_look_for] + rendered.notes).lower()
            if spec.family == "F1R":  # the guidance of a residual figure speaks of coherent runs and scatter, not of a result
                text = text.replace("pattern", "").replace("noise", "")
            for word in VERDICT_WORDS + ("someone else", "outside the expectation"):
                self.assertNotIn(word, text, (spec.id, word))

    def test_the_blind_figures_hold_the_same_data_as_the_ordinary_ones(self):
        # the ordinary build of it2 wrote viz/out/figures; every number of a blind figure is in it too
        import csv as _csv

        for fid in ("F1-c", "F2-a", "F0-raw"):
            with (self.root / "viz" / "out" / "figures" / f"{fid}.csv").open(encoding="utf-8") as fh:
                ordinary = list(_csv.DictReader(fh))
            with (self.d / f"{fid}.csv").open(encoding="utf-8") as fh:
                blind_rows = list(_csv.DictReader(fh))
            self.assertEqual(len(ordinary), len(blind_rows), fid)
            for o, b in zip(ordinary, blind_rows):
                for key in b:
                    self.assertEqual(o[key], b[key], (fid, key))


class WhatTheCommandWritesTests(BlindCase):
    def test_it_writes_nothing_but_the_blind_directory(self):
        self.two_iterations()
        before = tree(self.root)
        self.assertEqual(self.viz("blind")[0], 0)
        after = tree(self.root)
        changed = {k for k in set(before) | set(after) if before.get(k) != after.get(k)}
        self.assertTrue(changed)
        self.assertTrue(all(k.startswith("viz/out/blind/it2/") for k in changed), sorted(k for k in changed if not k.startswith("viz/out/blind/it2/")))

    def test_a_regenerated_sheet_replaces_the_old_one_whole(self):
        self.two_iterations()
        self.viz("blind")
        stale = self.blind_root / "it2" / "stale-file.png"
        stale.write_text("old", encoding="utf-8")
        self.viz("blind")
        self.assertFalse(stale.exists())
        self.assertTrue((self.blind_root / "it2" / "eye-sheet.md").is_file())

    def test_a_view_that_fails_is_reported_and_the_rest_of_the_sheet_is_still_written(self):
        self.iteration("it1", close=False)  # built before the failing figure is added to the inventory
        local = ('from vizkit.figures import register_view\n\n@register_view("boom", family="X")\ndef boom(ctx, spec):\n    raise RuntimeError("no way")\n')
        write_file(self.root / "viz" / "local" / "boom.py", local)
        write_file(self.root / "viz" / "figures.yaml", "extra:\n  - {id: X-boom, view: boom, params: [a]}\n")
        self.project, self.products, self.watch = load_all(self.root)
        code, out, err = self.viz("blind")
        self.assertEqual(code, 3)
        self.assertIn("figure X-boom could not be drawn: RuntimeError: no way", err)
        md = (self.blind_root / "it1" / "eye-sheet.md").read_text(encoding="utf-8")
        self.assertIn("F2-a", md)
        self.assertNotIn("X-boom", md)


class TheCommandsInTheSheetWorkTests(BlindCase):
    def test_a_ready_command_records_the_eye_verdict_for_that_figure_and_iteration(self):
        self.two_iterations()
        self.viz("blind")
        md = (self.blind_root / "it2" / "eye-sheet.md").read_text(encoding="utf-8")
        lines = [l.strip() for l in md.splitlines() if l.strip().startswith("viz eye ")]
        self.assertTrue(lines)
        for line in lines:
            self.assertRegex(line, r'^viz eye [\w.]+ <verdict> --by "<who>" --figure [\w.-]+ --iteration it2$')
        # one command per parameter per figure: the panel serves every parameter
        panel = [l for l in lines if "--figure F2-panel" in l]
        self.assertEqual([l.split()[2] for l in panel], [p.id for p in self.watch])
        command = next(l for l in lines if "--figure F1-c " in l)
        argv = shlex.split(command.replace("<verdict>", '"as expected"').replace("<who>", "agent (test)"))  # two-word verdicts go in quotes
        self.assertEqual(argv[0:2], ["viz", "eye"])
        code, out, err = self.viz(*argv[1:])
        self.assertEqual((code, err), (0, ""))
        (rec,) = [r for r in eye.load_eye(self.project) if r["figure"] == "F1-c"]
        self.assertEqual((rec["param"], rec["verdict"], rec["by"], rec["iteration"], rec["seen_computed"]), ("c", "as_expected", "agent (test)", "it2", False))

    def test_the_words_of_the_question_are_all_accepted(self):
        self.two_iterations()
        for word, token in (("as expected", "as_expected"), ("improved", "improved"), ("worse", "worse"), ("unexpected", "unexpected"),
                            ("unchanged", "unchanged"), ("cannot tell", "unknown"), ("Cannot-Tell", "unknown"), ("As_Expected", "as_expected")):
            self.assertEqual(self.viz("eye", "a", word, "--by", f"t-{token}")[0], 0, word)
        self.assertEqual([r["verdict"] for r in eye.load_eye(self.project)],
                         ["as_expected", "improved", "worse", "unexpected", "unchanged", "unknown", "unknown", "as_expected"])
        code, out, err = self.viz("eye", "a", "great", "--by", "t")
        self.assertEqual(code, 1)
        self.assertIn("eye verdict must be one of as_expected, improved, worse, unexpected, unchanged, watch, unknown (or 'cannot tell' for unknown)", err)

    def test_normalize_verdict(self):
        self.assertEqual([eye.normalize_verdict(t) for t in ("as_expected", " As Expected ", "as-expected", "CANNOT TELL", "cannot_tell", "worse")],
                         ["as_expected", "as_expected", "as_expected", "unknown", "unknown", "worse"])


class EyeReportTests(BlindCase):
    def setUp(self):
        super().setUp()
        self.two_iterations()

    def look(self, param, verdict, by, iteration="it2", seen=False):
        args = ["eye", param, verdict, "--by", by, "--iteration", iteration]
        if seen:
            args.append("--seen-computed")
        self.assertEqual(self.viz(*args)[0], 0)

    def test_the_disagreement_comes_first_then_the_agreements_by_observer(self):
        self.look("a", "as_expected", "user (test)")  # computed: unexpected (it left its band): the eye disagrees
        self.look("b", "as_expected", "user (test)")  # computed: as_expected: agrees
        self.look("b", "as_expected", "agent (test)", seen=True)
        self.look("w", "watch", "agent (test)")
        code, out, err = self.viz("eye", "report")
        self.assertEqual((code, err), (0, ""))
        lines = out.splitlines()
        self.assertEqual(lines[0], "eye report: iteration it2 (the computed verdicts are those of its snapshot)")
        self.assertEqual(lines[2:4], ["disagreements (listed first):", "  a: computed unexpected; eye as_expected (user (test))"])
        self.assertIn("agreement by observer:", out)
        self.assertIn("  user (test): 1 of 2 agree (50%)", out)
        # w is watch: no computed judgement, so the agent's look at it is not compared (step 3-0, C9)
        self.assertIn("  agent (test): 1 of 1 agree (100%); 1 on rows with no computed judgement not compared", out)
        table = out.split("every parameter:\n")[1].splitlines()
        self.assertEqual(table[0].split(), ["parameter", "computed", "eye", "eye", "vs", "computed"])
        self.assertTrue(table[1].startswith("a ") and "DISAGREE (user (test))" in table[1])  # the disagreement is the first row
        rows = {l.split()[0]: l for l in table[1:]}
        self.assertIn("agree", rows["b"])
        self.assertIn("as_expected (user (test)), as_expected (agent (test), had seen the computed verdict)", rows["b"])
        self.assertTrue(rows["c"].rstrip().endswith("—"))  # nobody looked at c
        self.assertIn("not comparable (no computed judgement)", rows["w"])
        self.assertNotIn("agree", rows["w"].replace("not comparable", ""))

    def test_no_eye_verdicts_recorded(self):
        code, out, err = self.viz("eye", "report")
        self.assertEqual(code, 0)
        self.assertIn("  none\n", out)
        self.assertIn("  no eye verdict recorded for this iteration", out)

    def test_an_iteration_is_chosen_with_the_option_and_other_iterations_are_not_mixed_in(self):
        self.look("a", "worse", "user (test)", iteration="it1")  # recorded for it1, whose computed verdict is as_expected
        data = eye.report_data(self.project, self.watch, "it1")
        self.assertEqual(data["iteration"], "it1")
        row = next(r for r in data["rows"] if r["param"] == "a")
        self.assertEqual((row["computed"], row["agree"]), ("as_expected", False))
        self.assertEqual(data["observers"], {"user (test)": {"agree": 0, "total": 1, "not_compared": 0}})
        data2 = eye.report_data(self.project, self.watch)  # the default: the open iteration, it2
        self.assertEqual((data2["iteration"], data2["observers"]), ("it2", {}))
        out = self.viz("eye", "report", "--iteration", "it1")[1]
        self.assertIn("iteration it1", out)

    def test_an_iteration_that_was_not_built_has_nothing_to_compare_with(self):
        write_file(self.root / "cfg" / "it3.yaml", "c: it3\n")
        self.viz("iter", "close", "--reason", "done")
        self.assertEqual(self.viz("iter", "open", "h3", "--id", "it3", "--config", "cfg/it3.yaml")[0], 0)
        code, out, err = self.viz("eye", "report")
        self.assertEqual(code, 1)
        self.assertIn("iteration 'it3' has not been built", err)
        self.assertEqual(self.viz("eye", "report", "--iteration", "nope")[0], 1)

    def test_a_verdict_is_still_needed_for_any_other_parameter_and_report_is_not_a_parameter_name_trap(self):
        code, out, err = self.viz("eye", "a")
        self.assertEqual(code, 1)
        self.assertIn("viz eye needs a verdict", err)
        code, out, err = self.viz("eye", "a", "worse")
        self.assertEqual(code, 1)
        self.assertIn("needs --by", err)
        # a parameter that is really called `report` is recorded as usual when a verdict is given
        watch = WATCH + ("- id: report\n  name: a parameter called report\n  form: scalar\n  how: {reader: json, source: m.json, value: w.value, unc: w.unc}\n  expectation: {kind: watch}\n")
        write_file(self.root / "viz" / "watch.yaml", watch)
        code, out, err = self.viz("eye", "report", "improved", "--by", "t")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(eye.load_eye(self.project)[-1]["param"], "report")

    def test_the_report_is_deterministic(self):
        self.look("a", "worse", "user (test)")
        self.assertEqual(self.viz("eye", "report"), self.viz("eye", "report"))

    def test_the_report_text_function(self):
        self.look("a", "unexpected", "user (test)")
        text = eye.report_text(eye.report_data(self.project, self.watch))
        self.assertIn("  none\n", text)  # the eye agreed: no disagreement
        self.assertIn("  user (test): 1 of 1 agree (100%)", text)


if __name__ == "__main__":
    unittest.main()
