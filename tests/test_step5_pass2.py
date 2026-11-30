"""Step 5-6, the second pass of step 5: what the rehearsal and the manager's check found (C31 to C40).

C32 (outside an expectation, not judged), C31 (a missing product), C37 (sealed products) and C33 (the seeder) have their own classes below;
the figure and PDF side of C39 is tested here on the F4 blocker figure of a small project and on the demo's in ``test_synthetic.py``.
"""

import json
import os
import re
import unittest
from unittest import mock

from common import call_main, load_all, write_file

from test_blockers import NOW, Case, mj
from test_step5_carried import PageCase
from vizkit import blockers, doc, io, text
from vizkit.products import ProductSet


# --------------------------------------------------------------------------------------------------------------
# C34 — record text on one line, whoever wrote it

OLD_BLOCKERS = """\
- id: B1
  what: |
    the drive cannot be read:
       ls -ld shows   d?????????
    step 3 needs it
  kind: data_not_available
  owner: user
  since: '2026-11-09'
  unblocks_by: |
    the drive is mounted again,
    and the user says yes
  blocks: {steps: [s3]}
- id: auto-check-figure_failed-figure-F0-x
  what: "a check fails (figure_failed): figure F0-x: ValueError: \\ne^+e^-\\\\rightarrow\\\\textrm{Hadrons}\\n          ^\\nParseSyntaxException"
  kind: technical
  owner: agent
  since: '2026-11-10'
  resolved: '2026-11-11'
  resolution: "cause disappeared at it1\\nand then some"
  auto: true
  cause: {family: check, key: "figure_failed|figure F0-x"}
"""


class RecordTextTests(PageCase):
    def setUp(self):
        super().setUp()
        write_file(self.root / "viz" / "ledger" / "steps.yaml", "- {id: s3, title: the third step, status: open}\n")
        write_file(self.root / "viz" / "ledger" / "blockers.yaml", OLD_BLOCKERS)
        self.iteration("it1")
        self.assertEqual(self.build()[0], 0)

    def test_text_collapses_every_run_of_white_space(self):
        self.assertEqual(text.one_line("a\n  b\t\tc   d \r\n"), "a b c d")
        self.assertEqual(text.md_cell("x |\n y"), "x \\| y")
        self.assertEqual(doc.para("a\nb")["text"], "a b")
        self.assertEqual(doc.table(["h\n1"], [["a\n b", "c"]])["rows"], [["a b", "c"]])
        self.assertEqual(doc.bullets(["a\nb", {"text": "c\nd", "children": []}])["items"], ["a b", {"text": "c d", "children": []}])
        self.assertEqual(doc.raw(["  - a\n  b", "c"])["lines"], ["  - a b", "c"])  # the indentation of a nested list stays

    def test_a_blocker_record_with_a_multi_line_description_is_on_one_line_on_every_page_C34(self):
        page = self.page()
        self.assertIn("| B1 | the drive cannot be read: ls -ld shows d????????? step 3 needs it |", page)
        self.assertIn("the drive is mounted again, and the user says yes", page)
        for n, line in enumerate(page.splitlines()):  # nothing of the record is left on a line of its own
            self.assertNotEqual(line.strip(), "step 3 needs it", f"line {n + 1}")
            self.assertNotIn("ParseSyntaxException", line.strip()[:20] if not line.startswith(("-", "|")) else "", f"line {n + 1}")
        html = (self.root / "viz" / "out" / "status.html").read_text(encoding="utf-8")
        self.assertIn("the drive cannot be read: ls -ld shows d????????? step 3 needs it", html)

    def test_a_resolved_record_written_by_an_older_tool_keeps_its_bullet_on_one_line_C34(self):
        page = self.page()
        resolved = [ln for ln in page.splitlines() if "auto-check-figure_failed-figure-F0-x" in ln]
        self.assertEqual(len(resolved), 1)
        self.assertIn("ParseSyntaxException", resolved[0])  # the whole record is on that line
        self.assertIn("cause disappeared at it1 and then some", resolved[0])
        self.assertTrue(resolved[0].startswith("- "))
        i = page.splitlines().index(resolved[0])
        self.assertTrue(page.splitlines()[i + 1] == "" or page.splitlines()[i + 1].startswith(("-", "#")))  # and the next line is not its tail


# --------------------------------------------------------------------------------------------------------------
# C35 — json keys that contain dots

from test_readers import ReaderCase  # noqa: E402
from vizkit.errors import ReaderError  # noqa: E402

DOTTED = {
    "0.000125.R.c9": {"value": 0.9897728817774935, "sigma": 0.0001015884, "n": 2000},
    "0.000125.R.vec": {"value": [1.0, 2.0, 3.0], "sigma": [0.1, 0.2, 0.3]},
    "plain": {"value": 1.5},
    "rows": [{"n_sel": 383}, {"n_sel": 170}],
}


class DottedKeyTests(ReaderCase):
    def setUp(self):
        super().setUp()
        write_file(self.root / "work" / "dotted.json", json.dumps(DOTTED))

    def test_a_key_that_contains_dots_is_addressed_by_a_list_of_keys_C35(self):
        v = self.read("scalar", {"reader": "json", "source": "dotted.json", "value": ["0.000125.R.c9", "value"], "unc": ["0.000125.R.c9", "sigma"]})
        self.assertEqual(v, {"value": 0.9897728817774935, "unc": 0.0001015884})
        v = self.read("vector", {"reader": "json", "source": "dotted.json", "value": ["0.000125.R.vec", "value"], "unc": ["0.000125.R.vec", "sigma"]})
        self.assertEqual((v["value"], v["unc"]), ([1.0, 2.0, 3.0], [0.1, 0.2, 0.3]))

    def test_the_dotted_string_cannot_address_it_and_says_which_key_is_missing_C35(self):
        with self.assertRaisesRegex(ReaderError, r"there is no key '0' \(keys: 0\.000125\.R\.c9"):
            self.read("scalar", {"reader": "json", "source": "dotted.json", "value": "0.000125.R.c9.value"})

    def test_a_list_of_keys_keeps_every_other_path_working_C35(self):
        self.assertEqual(self.read("scalar", {"reader": "json", "source": "dotted.json", "value": ["plain", "value"]})["value"], 1.5)
        self.assertEqual(self.read("scalar", {"reader": "json", "source": "dotted.json", "value": ["rows", "1", "n_sel"]})["value"], 170)  # a list index, as a key
        self.assertEqual(self.read("scalar", {"reader": "json", "source": "dotted.json", "value": "rows.0.n_sel"})["value"], 383)  # the dotted form as before

    def test_a_missing_key_in_a_list_path_is_named_and_the_path_is_shown_as_a_list_C35(self):
        with self.assertRaisesRegex(ReaderError, r"""key path \["0\.000125\.R\.c9", "nope"\]: there is no key 'nope' \(keys: value, sigma, n\)"""):
            self.read("scalar", {"reader": "json", "source": "dotted.json", "value": ["0.000125.R.c9", "nope"]})
        with self.assertRaisesRegex(ReaderError, r"'5' is not an index into a list of 2"):
            self.read("scalar", {"reader": "json", "source": "dotted.json", "value": ["rows", "5", "n_sel"]})

    def test_the_spec_is_validated_C35(self):
        for bad in ([], [""], [1], ["a", 2], [["a"]], {"a": 1}, 3):
            self.bad_spec("scalar", {"reader": "json", "source": "dotted.json", "value": bad})
        self.bad_spec("scalar", {"reader": "json", "source": "dotted.json", "value": ["a"], "unc": []})
        self.bad_spec("scalar", {"reader": "json", "source": "dotted.json", "value": ["a"], "unc": [1]})
        # and a good one passes validation
        self.project.extractor("json").validate({"reader": "json", "source": "dotted.json", "value": ["a.b", "c"], "unc": ["a.b", "d"]}, self.project.form("scalar"))


# --------------------------------------------------------------------------------------------------------------
# C39 — figures wrap ids as the PDF does

LONG_IDS = """\
- {id: auto-open-point-U4, what: "open point U4: choose the binning of the spectrum (2026-11-04): the user's choice.", kind: user_decision, owner: user, since: '2026-11-04', auto: true,
   cause: {family: open_point, key: U4}}
- {id: auto-unexpected-res.model_pattern.runs_p-it1, what: "decide what this unexpected result triggers: res.model_pattern.runs_p (outside_at_first)", kind: user_decision, owner: user,
   since: '2026-11-11', blocks: {params: [res.model_pattern.runs_p]}, auto: true, cause: {family: unexpected, key: res.model_pattern.runs_p}}
- {id: B1, what: a download returns HTTP 403, kind: external_access, owner: external, since: '2026-11-01'}
- {id: auto-product-expone98_stream-missing, what: "the input expone98_stream cannot be read: no file matches /viz-test-no-such-drive/alpha-project/hadr98_beta/* (the folder /viz-test-no-such-drive is not there)",
   kind: data_not_available, owner: user, since: '2026-11-11', blocks: {steps: ["3"]}, auto: true, cause: {family: product_missing, key: expone98_stream}}
- {id: auto-check-non_finite-parameter-noise_level, what: "a check fails (non_finite): parameter noise_level: NaN or infinite value", kind: technical, owner: agent,
   since: '2026-11-11', blocks: {params: [noise_level_with_a_long_name_that_is_one_word_without_any_break]}, auto: true, cause: {family: check, key: "non_finite|parameter noise_level"}}
"""


class FigureIdTests(Case):
    def view(self, ledger=LONG_IDS):
        import matplotlib
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure

        from vizkit import steps as steps_mod
        from vizkit import style
        from vizkit.figures import f4_process
        from vizkit.figures.base import FigureSpec
        from vizkit.style import Series

        write_file(self.root / "viz" / "ledger" / "blockers.yaml", ledger)
        ctx = f4_process.ProcessContext(project=self.project, products=None, watch=self.watch, iteration=None, blind=False, data={}, iterations=[], baseline_id=None,
                                        code_digest="x", series=Series.load(self.project), checks=[], steps=steps_mod.load_steps(self.project),
                                        blockers=blockers.load_blockers(self.project), questions=[])
        r = f4_process.f4_blockers(ctx, FigureSpec("F4-blockers", "F4", "f4_blockers", [], overview=True))
        fig = Figure(figsize=r.figsize)
        FigureCanvasAgg(fig)
        with matplotlib.rc_context(style.rc()):
            r.draw(fig)
            fig.canvas.draw()
            renderer = fig.canvas.get_renderer()
            boxes = [(t, t.get_window_extent(renderer)) for t in fig.axes[0].texts]
        return r, fig, boxes

    def test_an_id_in_the_blocker_figure_breaks_only_after_a_dash_an_underscore_or_a_dot_C39(self):
        r, fig, boxes = self.view()
        drawn = [t.get_text() for t, _ in boxes]
        for row in r.rows:
            lines = next(t.split("\n") for t in drawn if "".join(t.split("\n")) == row["id"])  # the id is drawn whole, as lines
            for line in lines[:-1]:
                self.assertIn(line[-1], "-_.", f"{row['id']!r} is broken after {line[-1]!r}")
            self.assertEqual("".join(lines), row["id"])
        wrapped = [t for t in drawn if "\n" in t and t.startswith("auto-check-non_finite-")]
        self.assertEqual(wrapped, ["auto-check-non_finite-\nparameter-noise_level"])
        # the column that names what a row blocks keeps a long identifier whole as well (it used to be cut at 22 characters)
        blocks = [t for t in drawn if t.startswith("params: noise_")]
        self.assertEqual(len(blocks), 1)
        self.assertIn("noise_level_with_a_long_name_that_is_one_word_without_any_break", blocks[0].replace("\n", ""))  # whole, over lines
        for line in blocks[0].split("\n")[:-1]:
            self.assertTrue(line.endswith(("_", "-", ".", " ", ":")) or line.endswith("params:"), line)  # a break after a break character, or between words
        self.assertFalse(any(t.endswith("res.model_patt") for t in drawn))

    def test_no_text_of_the_blocker_figure_runs_into_another_or_off_the_figure_C39(self):
        r, fig, boxes = self.view()
        for i, (ta, a) in enumerate(boxes):
            for tb, b in boxes[i + 1:]:
                overlap = a.x0 < b.x1 and b.x0 < a.x1 and a.y0 < b.y1 and b.y0 < a.y1
                self.assertFalse(overlap, f"{ta.get_text()!r} runs into {tb.get_text()!r}")
        self.assertLessEqual(max(b.x1 for _, b in boxes), fig.bbox.x1 + 1)
        self.assertGreaterEqual(min(b.x0 for _, b in boxes), -1)

    def test_every_pair_of_adjacent_cells_in_a_row_keeps_the_gap_C44(self):
        """The longest kind, ``data_not_available``, used to end a few pixels before the age column (the alpha copy's figure): each column is as wide as its
        longest text plus a fixed gap, and the figure widens when the gap does not fit."""
        from vizkit.figures import f4_process

        r, fig, boxes = self.view()
        rows = {}
        for t, b in boxes:
            rows.setdefault(round(t.get_position()[1], 6), []).append((t, b))
        self.assertGreaterEqual(len(rows), 5)  # the heads and four or more rows
        gap_px = f4_process.GAP_IN * fig.dpi
        for y, cells in rows.items():
            cells.sort(key=lambda tb: tb[1].x0)
            self.assertGreaterEqual(len(cells), 6)  # id, owner, kind, age, what it blocks, what
            for (ta, a), (tb, b) in zip(cells, cells[1:]):
                self.assertGreaterEqual(b.x0 - a.x1, gap_px - 0.5, f"{ta.get_text()!r} and {tb.get_text()!r} are {b.x0 - a.x1:.1f} px apart, the gap is {gap_px:.1f} px")
        self.assertIn("data_not_available", [t.get_text() for t, _ in boxes])  # the longest kind is in the figure under test

    def test_the_figure_widens_when_the_gap_does_not_fit_and_keeps_every_text_inside_C44(self):
        wide = ("- {id: " + "x" * 70 + ", what: an identifier with no break character in it, kind: data_not_available, owner: user, since: '2026-11-11', auto: false}\n"
                "- {id: B2, what: a short one, kind: technical, owner: agent, since: '2026-11-10'}\n")
        r, fig, boxes = self.view(wide)
        self.assertGreater(r.figsize[0], 10.0)  # 70 characters that cannot be broken are wider than the 10 inches leave
        self.assertLessEqual(max(b.x1 for _, b in boxes), fig.bbox.x1 + 1)
        rows = {}
        for t, b in boxes:
            rows.setdefault(round(t.get_position()[1], 6), []).append(b)
        for cells in rows.values():
            cells.sort(key=lambda b: b.x0)
            for a, b in zip(cells, cells[1:]):
                self.assertGreaterEqual(b.x0 - a.x1, 0.2 * fig.dpi - 0.5)
        self.assertEqual(self.view()[0].figsize[0], 10.0)  # and the ordinary board is as wide as before

    def test_a_text_is_cut_only_at_the_end_of_a_word_or_after_a_break_character_C39(self):
        self.assertEqual(text.cut_words("short", 22), "short")
        self.assertEqual(text.cut_words("decide what this unexpected result triggers: bkg_ratio (outside_at_first)", 46), "decide what this unexpected result triggers:…")
        self.assertEqual(text.cut_words("params: res.model_pattern.runs_p", 22), "params: res.model_…")
        self.assertEqual(text.cut_words("averyveryverylongfirstword and more", 10), "averyveryverylongfirstword…")  # a first word that does not fit is kept whole
        self.assertEqual(text.wrap_ids("auto-check-non_finite-parameter-noise_level", 25), ["auto-check-non_finite-", "parameter-noise_level"])
        self.assertEqual(text.wrap_ids("a, b, c", 4), ["a,", "b, c"])
        self.assertEqual(text.wrap_ids("longwordwithoutbreaks tail", 5), ["longwordwithoutbreaks", "tail"])
        self.assertEqual(text.wrap_ids("", 5), [""])
        self.assertEqual("".join(text.id_pieces("auto-check-non_finite.x")), "auto-check-non_finite.x")

    def test_the_stage_labels_of_the_flow_figure_break_an_id_only_at_a_break_character_C39(self):
        from vizkit.figures import f0_stages

        label = f0_stages.stage_label("measurement", ["a_very_long_product_identifier_that_exceeds_the_column", "short"])
        lines = label.split("\n")[1:]
        self.assertEqual(re.sub(r"[ ,]", "", "".join(lines)), "a_very_long_product_identifier_that_exceeds_the_columnshort")
        for line in lines[:-1]:
            self.assertTrue(line.endswith(("_", "-", ".", ",")), line)  # ended at a break character, or at the comma after an id


# --------------------------------------------------------------------------------------------------------------
# C40 — the how-to, from a fresh reader

from pathlib import Path  # noqa: E402

from common import REPO  # noqa: E402
from vizkit import index as index_mod  # noqa: E402
from vizkit.eye import normalize_verdict  # noqa: E402
from vizkit.verdict import VERDICTS  # noqa: E402

HOWTO = (REPO / "docs" / "HOWTO-agents.md").read_text(encoding="utf-8")


class HowtoTests(unittest.TestCase):
    def test_one_reading_order_the_howto_and_index_md_agree_C40(self):
        section = HOWTO.split("## Read, in this order")[1].split("\n## ")[0]
        in_howto = [m.group(1) for m in re.finditer(r"`viz/out/([A-Za-z_.]+\.md)`", section)]
        self.assertEqual(in_howto, ["INDEX.md", "SCORECARD.md", "STATUS.md"])
        self.assertEqual(list(index_mod.AGENT_FILES), in_howto[1:])  # INDEX.md first, then these two, in that order
        self.assertEqual([s for s in index_mod.SURFACES if s in index_mod.AGENT_FILES], in_howto[1:])
        line = index_mod.read_next([{"label": n, "path": n} for n in index_mod.SURFACES])
        self.assertLess(line.index("SCORECARD.md"), line.index("STATUS.md"))
        self.assertLess(line.index("STATUS.md"), line.index("status.html"))  # the user's pages after the agents' files
        self.assertIn("the user's pages:", line)
        self.assertIn("written for the user", HOWTO)  # the reason in one line

    def test_the_blind_look_is_in_sequence_and_the_values_of_viz_eye_are_listed_C40(self):
        eye = HOWTO.split("## Eye verdicts: blind first")[1].split("\n## ")[0]
        self.assertLess(eye.index("`viz build`"), eye.index("`viz blind`"))
        self.assertLess(eye.index("`viz blind`"), eye.index("`viz eye <param>"))
        self.assertLess(eye.index("`viz eye <param>"), eye.index("open `SCORECARD.md`"))
        for verdict in VERDICTS:  # every value the command accepts is named
            self.assertIn(f"`{verdict}`", eye)
        self.assertEqual(normalize_verdict("cannot tell"), "unknown")
        self.assertIn("cannot tell", eye)

    def test_unexpected_says_it_may_be_a_discovery_or_a_fault_and_what_to_check_first_C40(self):
        row = next(ln for ln in HOWTO.splitlines() if ln.startswith("| `unexpected` |"))
        self.assertIn("discovery or a fault", row)
        self.assertLess(row.index("`viz why`"), row.index("`on_unexpected`"))  # check the extraction and the inputs first
        self.assertIn("`viz check`", row)
        self.assertIn("ask the user and record the answer", row)

    def test_the_howto_stays_within_two_pages_and_names_the_new_declarations(self):
        self.assertLessEqual(len(HOWTO.split()), 1000)
        self.assertLessEqual(len(HOWTO.splitlines()), 110)
        for word in ("sealed", "auto-product-<id>-missing", "outside, not judged"):  # the declarations themselves moved to ADOPTING.md item 4 (step 6-0-4-3, R1.3)
            self.assertIn(word, HOWTO)
        self.assertIn("`ADOPTING.md`, item 4", HOWTO)
        self.assertIn("consumed_by", (REPO / "docs" / "ADOPTING.md").read_text(encoding="utf-8"))


# --------------------------------------------------------------------------------------------------------------
# a project with its own products, for C31, C32 and C37

import builtins  # noqa: E402
import shutil  # noqa: E402
import stat  # noqa: E402

from common import load_all, make_project  # noqa: E402
from test_scorecard import p as watch_json  # noqa: E402


class OwnProducts(Case):
    """``Case`` with the products of the test: ``make(products=..., watch=..., files=...)``."""

    PRODUCTS_YAML = ""
    FILES: dict = {}
    STEPS = ""  # the steps ledger, written before the project is loaded (a seal names a step of it)

    def make(self, watch=None, project_yaml=None, files=None, products=None):
        """The project of the class: its own products and files (``Case.setUp`` calls this with no argument)."""
        self.root = make_project(self.tmp, "proj", watch=watch or self.WATCH, products=products if products is not None else (self.PRODUCTS_YAML or PRODUCTS_DEFAULT),
                                 project_yaml=project_yaml, files={"m.json": mj(a=5.0, b=5.0), **(self.FILES if files is None else files)})
        if self.STEPS:
            write_file(self.root / "viz" / "ledger" / "steps.yaml", self.STEPS)
        self.project, self.products, self.watch = load_all(self.root)

    def steps(self, text):
        write_file(self.root / "viz" / "ledger" / "steps.yaml", text)

    def out(self, name):
        return (self.root / "viz" / "out" / name).read_text(encoding="utf-8")

    def card(self):
        return {r["id"]: r for r in json.loads(self.out("scorecard.json"))["parameters"]}, json.loads(self.out("scorecard.json"))


from test_scorecard import PRODUCTS as PRODUCTS_DEFAULT  # noqa: E402


# --------------------------------------------------------------------------------------------------------------
# C32 — outside an expectation with no significance rule: shown, not judged

class OutsideNotJudgedTests(OwnProducts):
    WATCH = watch_json("o", sig=None) + watch_json("i", sig=None) + watch_json("w")  # outside and inside with no rule; and one with a rule
    FILES = {"m.json": mj(o=99.0, i=5.0, w=99.0)}

    def test_a_value_outside_its_expectation_with_no_rule_is_listed_and_not_judged_C32(self):
        self.iteration("it1")
        code, out, err = self.build()
        self.assertEqual((code, err), (0, ""))  # the exit code does not change
        rows, card = self.card()
        self.assertEqual((rows["o"]["verdict"], rows["o"]["reason"]), ("watch", "no_significance_rule"))  # no verdict is made
        self.assertEqual((rows["o"]["attention"], rows["o"]["outside_not_judged"], rows["o"]["still_outside"]), ("outside_not_judged", True, False))
        self.assertEqual((rows["i"]["verdict"], rows["i"]["attention"], rows["i"]["outside_not_judged"]), ("watch", None, False))  # inside: not listed
        self.assertEqual(card["attention"], ["w", "o"])  # the unexpected first (it has a rule and is outside at first), the not-judged one after it
        self.assertIsNotNone(rows["o"]["d"])
        self.assertEqual([k for k in self.ledger() if "-o-" in k or k.endswith("-o")], [])  # no blocker for it, and nothing defaults a significance rule
        line = "- `o` — **outside, not judged** (no significance rule): outside its expectation since it1, d = "
        self.assertIn(line, self.out("SCORECARD.md"))
        self.assertIn(line, self.out("INDEX.md"))  # the Attention block, verbatim
        self.assertNotIn("`i` — **outside", self.out("SCORECARD.md"))

    def test_the_status_page_lists_it_under_its_own_words_and_only_when_there_is_one_C32(self):
        self.iteration("it1")
        self.build()
        page = self.out("STATUS.md")
        self.assertIn("**Outside an expectation, not judged** (no significance rule set):", page)
        self.assertRegex(page, r"- `o` — outside its expectation since it1, d = [\d.]+; expected [^\n]*; a significance rule, set with the user, would have it judged")
        self.assertNotRegex(page, r"- `i` — outside")
        self.assertIn("Outside an expectation, not judged", self.out("status.html"))
        write_file(self.root / "m.json", mj(o=5.0, i=5.0, w=5.0))  # all inside now: the line is not there
        self.build()
        self.assertNotIn("Outside an expectation, not judged", self.out("STATUS.md"))

    def test_a_row_that_is_outside_and_judged_keeps_its_own_class_and_comes_first_C32(self):
        self.iteration("it1")
        self.build()
        self.close()
        self.iteration("it2")
        self.build()
        rows, card = self.card()
        self.assertEqual((rows["w"]["verdict"], rows["w"]["reason"], rows["w"]["attention"]), ("unchanged", "outside_no_change", "still_outside"))
        self.assertEqual(card["attention"], ["w", "o"])  # still outside, then outside not judged, though o stands before w in the watch list
        self.assertEqual(rows["o"]["outside_since"], "it1")  # the run it has been outside, counted as for a judged row
        self.assertIn("outside its expectation since it1", self.out("SCORECARD.md"))

    def test_viz_all_counts_it_on_its_own_C32(self):
        from vizkit import overview

        self.iteration("it1")
        self.build()
        row = overview._row_of({"name": "proj", "root": str(self.root), "machine": "wsl"}, "wsl")
        self.assertEqual((row["outside_not_judged"], row["still_outside"], row["unexpected"]), (1, 0, 1))
        self.assertIn("Outside, not judged", overview.HEADER)

    def test_a_direction_has_no_distance_and_is_not_listed_C32(self):
        self.make(watch=watch_json("dir", exp=f"{{kind: direction, better: lower, source: t, set_on: '2026-11-10'}}", sig=None), files={"m.json": mj(dir=99.0)})
        self.iteration("it1")
        self.build()
        rows, card = self.card()
        self.assertEqual((rows["dir"]["verdict"], rows["dir"]["attention"], card["attention"]), ("watch", None, []))


# --------------------------------------------------------------------------------------------------------------
# C31 — a missing product raises an automatic blocker

C31_PRODUCTS = """
- {id: raw, stage: acquired, role: input, path: data/raw.csv, format: csv, consumed_by: [s3, s9]}
- {id: skim, stage: selection, role: product, produced_by: "s2", path: skim.csv, format: csv}
- {id: later, stage: results, role: product, produced_by: "s4", path: later.csv, format: csv}
- {id: nowhere, stage: results, role: product, path: nowhere.csv, format: csv}
"""
C31_STEPS = """\
- {id: s2, title: make the skim, status: closed, status_since: '2026-11-05'}
- {id: s3, title: use the raw data, status: open}
- {id: s4, title: the results, status: planned}
"""


class MissingProductTests(OwnProducts):
    PRODUCTS_YAML = C31_PRODUCTS
    STEPS = C31_STEPS

    def raised(self):
        return {k: v for k, v in self.ledger().items() if k.startswith("auto-product-")}

    def test_an_input_that_cannot_be_read_raises_a_blocker_for_the_user_that_blocks_its_steps_C31(self):
        self.iteration("it1")
        code, out, err = self.build()
        self.assertEqual((code, err), (0, ""))  # the exit code does not change
        b = self.raised()["auto-product-raw-missing"]
        self.assertEqual((b["kind"], b["owner"], b["auto"]), ("data_not_available", "user", True))
        self.assertEqual(b["blocks"]["steps"], ["s3"])  # s9 is not in the steps ledger: only the steps that exist are blocked
        self.assertEqual(b["unblocks_by"], "the path can be read again")
        self.assertIn("the input raw cannot be read: no such file: data/raw.csv", b["what"])
        self.assertEqual(b["since_basis"], "first seen")
        page = self.out("STATUS.md")
        self.assertIn("auto-product-raw-missing", page)
        self.assertRegex(page, r"\| auto-product-raw-missing \|[^\n]*\| steps: s3 \| data_not_available \| user \|")

    def test_the_blocker_resolves_itself_when_the_path_can_be_read_again_C31(self):
        self.iteration("it1")
        self.build()
        self.assertIsNone(self.raised()["auto-product-raw-missing"]["resolved"])
        write_file(self.root / "data" / "raw.csv", "a,b\n1,2\n")
        self.assertEqual(self.build()[0], 0)
        b = self.raised()["auto-product-raw-missing"]
        self.assertEqual((b["resolved"], b["resolution"]), ("2026-11-11", "cause disappeared at it1"))
        (self.root / "data" / "raw.csv").unlink()  # lost again: a new blocker, not the old one reopened
        self.build()
        self.assertIsNone(self.raised()["auto-product-raw-missing~2"]["resolved"])

    @unittest.skipIf(os.geteuid() == 0, "root can read a folder whatever its mode")
    def test_a_folder_without_read_permission_is_not_readable_C31(self):
        write_file(self.root / "data" / "raw.csv", "a,b\n1,2\n")
        os.chmod(self.root / "data", 0o000)
        self.addCleanup(os.chmod, self.root / "data", 0o755)
        self.iteration("it1")
        self.assertEqual(self.build()[0], 0)
        b = self.raised()["auto-product-raw-missing"]
        self.assertIn("no such file: data/raw.csv (the folder data cannot be read: permission denied)", b["what"])  # C42 names the folder and the cause
        os.chmod(self.root / "data", 0o755)
        os.chmod(self.root / "data" / "raw.csv", 0o000)  # the folder can be listed now, the file cannot be read
        self.assertEqual(self.build()[0], 0)  # an input that exists but cannot be opened is a blocker, never a crashed build
        self.assertIsNone(self.raised()["auto-product-raw-missing"]["resolved"])  # the same cause goes on: one blocker, still open
        ps = ProductSet.for_project(self.project, self.products)
        self.assertEqual(ps.readability("raw"), (False, "no read permission on data/raw.csv"))
        os.chmod(self.root / "data" / "raw.csv", 0o644)
        self.build()
        self.assertEqual(self.raised()["auto-product-raw-missing"]["resolved"], "2026-11-11")

    def test_the_product_of_a_closed_step_that_is_lost_raises_one_for_the_agent_C31(self):
        self.iteration("it1")
        self.build()
        b = self.raised()["auto-product-skim-missing"]
        self.assertEqual((b["kind"], b["owner"]), ("data_not_available", "agent"))
        self.assertIn("the product skim of step s2, which is closed, cannot be read any more", b["what"])
        self.assertEqual(b["blocks"]["steps"], [])  # no consumer is named
        write_file(self.root / "skim.csv", "x\n1\n")
        self.build()
        self.assertEqual(self.raised()["auto-product-skim-missing"]["resolved"], "2026-11-11")

    def test_the_product_of_a_step_that_is_not_closed_is_not_produced_yet_and_raises_none_C31(self):
        self.iteration("it1")
        self.assertEqual(self.build()[0], 0)
        self.assertNotIn("auto-product-later-missing", self.raised())  # step s4 is planned
        self.assertNotIn("auto-product-nowhere-missing", self.raised())  # no step at all
        index = self.out("INDEX.md")
        self.assertRegex(index, r"\| `later` \| results \| product \| not produced yet \|")
        self.assertRegex(index, r"\| `nowhere` \| results \| product \| not produced yet \|")
        self.assertRegex(index, r"\| `raw` \| acquired \| input \| no \|")  # an input that cannot be read is just "no": there is a blocker
        self.assertRegex(index, r"\| `skim` \| selection \| product \| no \|")
        listing = self.viz("products", "list")[1]
        self.assertRegex(listing, r"later\s+results\s+product\s+later.csv\s+not produced yet")
        step4 = self.viz("ledger", "set", "s4", "status=open")[0]  # opened, still not closed: still not a fault
        self.assertEqual(step4, 0)
        self.build()
        self.assertNotIn("auto-product-later-missing", self.raised())
        self.assertEqual(self.viz("ledger", "close", "s4")[0], 0)  # closed, and the file is not there: now it is lost
        self.build()
        self.assertEqual(self.raised()["auto-product-later-missing"]["owner"], "agent")

    def test_a_product_declared_absent_is_not_a_fault_and_a_glob_that_matches_nothing_is_missing_C31(self):
        write_file(self.root / "viz" / "products.yaml", C31_PRODUCTS + "- {id: lock, stage: acquired, role: input, path: lock.txt, format: text, expected: {exists: false}}\n"
                   "- {id: shards, stage: acquired, role: input, path: 'shards/part-*.csv', format: csv, many: true}\n")
        self.iteration("it1")
        self.build()
        self.assertNotIn("auto-product-lock-missing", self.raised())
        self.assertIn("no file matches shards/part-*.csv", self.raised()["auto-product-shards-missing"]["what"])

    def test_the_reason_names_the_first_folder_that_is_not_there_C31(self):
        write_file(self.root / "viz" / "products.yaml", C31_PRODUCTS + "- {id: stream, stage: acquired, role: input, path: 'mnt/drive/stream/*', format: any, many: true}\n")
        self.iteration("it1")
        self.build()
        self.assertIn("no file matches mnt/drive/stream/* (the folder mnt is not there)", self.raised()["auto-product-stream-missing"]["what"])
        self.project, self.products, self.watch = load_all(self.root)
        (self.root / "mnt").mkdir()
        ps = ProductSet.for_project(self.project, self.products)
        self.assertEqual(ps.readability("stream")[1], "no file matches mnt/drive/stream/* (the folder mnt/drive is not there)")
        (self.root / "mnt" / "drive" / "stream").mkdir(parents=True)  # the folder is there, the files are not: nothing more to say
        ps = ProductSet.for_project(self.project, self.products)
        self.assertEqual(ps.readability("stream")[1], "no file matches mnt/drive/stream/*")


# --------------------------------------------------------------------------------------------------------------
# C37 — sealed products

SEALED_PRODUCTS = """
- {id: control, stage: selection, role: product, produced_by: "5", path: control.csv, format: csv}
- {id: signal, stage: selection, role: product, produced_by: "5a", path: signal.csv, format: csv, sealed: {until_step: "5a"}}
"""
SEALED_WATCH = """
- id: control_rows
  name: rows of the control region
  form: scalar
  how: {reader: product, product: control, field: rows}
  expectation: {kind: watch}
- id: signal_rows
  name: rows of the sealed signal region
  form: scalar
  how: {reader: product, product: signal, field: rows}
  expectation: {kind: watch}
- id: signal_twice
  name: twice the sealed rows
  form: scalar
  how: {reader: expr, expr: "V['signal_rows'] * 2"}
  expectation: {kind: watch}
- id: signal_by_path
  name: the sealed file read by its path
  form: scalar
  how: {reader: json, source: viz_signal.json, base: project, value: x}
  expectation: {kind: watch}
"""
SEALED_STEPS = """\
- {id: "5", title: the control regions, status: closed, status_since: '2026-11-08'}
- {id: 5a, title: the unblinding, status: planned}
"""
SEALED_PRODUCTS_BYPATH = SEALED_PRODUCTS + "- {id: signal_json, stage: selection, role: product, produced_by: \"5a\", path: viz_signal.json, format: json, sealed: {until_step: \"5a\"}}\n"


class SealedTests(OwnProducts):
    PRODUCTS_YAML = SEALED_PRODUCTS_BYPATH
    WATCH = SEALED_WATCH
    FILES = {"control.csv": "x\n1\n2\n", "signal.csv": "x\n1\n2\n3\n", "viz_signal.json": '{"x": 7}'}
    STEPS = SEALED_STEPS

    def opened_files(self, build_flags=()):
        """The files that were opened with ``open`` while a build ran."""
        seen = []
        real = builtins.open

        def spy(file, *a, **k):
            seen.append(str(file))
            return real(file, *a, **k)

        self.iteration("it1")
        with mock.patch.object(builtins, "open", spy):
            code = self.build(*build_flags)[0]
        return code, seen

    def test_a_sealed_file_is_never_opened_by_a_build_and_the_parameter_is_watch_sealed_C37(self):
        code, seen = self.opened_files(())
        self.assertEqual(code, 0)  # no value is unknown: sealed is not unknown
        self.assertEqual([s for s in seen if s.endswith(("signal.csv", "viz_signal.json"))], [])  # not opened, not hashed, not counted
        self.assertTrue([s for s in seen if s.endswith("control.csv")])  # the control region is read as any product is
        rows, card = self.card()
        for pid in ("signal_rows", "signal_twice", "signal_by_path"):  # directly, derived, and by the file's own path
            self.assertEqual((rows[pid]["verdict"], rows[pid]["reason"], rows[pid]["now"]), ("watch", "sealed", "sealed"), pid)
        self.assertEqual((rows["control_rows"]["verdict"], rows["control_rows"]["now"]), ("watch", "2"))
        self.assertEqual(card["header"]["verdict_counts"]["unknown"], 0)
        self.assertIn("sealed until step 5a closes", rows["signal_rows"]["detail"])
        self.assertIn("derived from 'signal_rows'", rows["signal_twice"]["detail"])
        self.assertIn("is a file of the product 'signal_json', sealed until step 5a closes", rows["signal_by_path"]["detail"])

    @unittest.skipIf(os.geteuid() == 0, "root can read a file whatever its mode")
    def test_a_sealed_file_without_read_permission_builds_cleanly_C37(self):
        os.chmod(self.root / "signal.csv", 0o000)
        self.addCleanup(os.chmod, self.root / "signal.csv", 0o644)
        self.iteration("it1")
        code, out, err = self.build()
        self.assertEqual((code, err), (0, ""))  # it was never opened, so its mode did not matter
        self.assertEqual(self.card()[0]["signal_rows"]["reason"], "sealed")
        self.assertEqual(self.viz("products", "list")[1].count("sealed until 5a"), 2)

    def test_the_pages_list_it_under_sealed_until_and_as_not_produced_yet_C37(self):
        (self.root / "signal.csv").unlink()
        (self.root / "viz_signal.json").unlink()
        self.iteration("it1")
        self.assertEqual(self.viz("build")[0], 0)  # with its figures
        page = self.out("STATUS.md")
        self.assertIn("**Sealed** (viz never opens these products until their step closes; their parameters are `watch / sealed`):", page)
        self.assertIn("**Sealed until 5a:** `signal` (not produced yet; read by `signal_rows`), `signal_json` (not produced yet)", page)  # (read by a path of its own: no parameter names it)
        self.assertRegex(self.out("INDEX.md"), r"\| `signal` \| selection \| product \| sealed until 5a; not produced yet \|")
        self.assertNotIn("auto-product-signal-missing", self.ledger())  # not produced yet is no blocker
        self.assertIn("sealed until step 5a (not produced yet)", self.out("figures/F0-signal.txt"))  # the F0 figure says so, and shows no data
        card = json.loads(self.out("figures/F0-signal.json"))
        self.assertEqual([(m["label"], m["element"]) for m in card["marked"]], [("sealed", "signal")])
        self.assertEqual(self.viz("pin", "F0-signal")[0], 0)
        self.assertIn("is sealed until step 5a", self.viz("pin", "F0-signal")[1])
        why = self.viz("why", "signal_rows")[1]
        self.assertIn("sealed: it reads the product 'signal', sealed until step 5a closes", why)

    def test_the_eye_sheet_shows_none_of_a_sealed_product_C37(self):
        self.iteration("it1")
        self.assertEqual(self.build()[0], 0)
        self.assertEqual(self.viz("blind")[0], 0)
        sheet = self.root / "viz" / "out" / "blind" / "it1"
        names = sorted(f.name for f in sheet.glob("F0-*.png"))
        self.assertIn("F0-control.png", names)
        self.assertNotIn("F0-signal.png", names)
        self.assertNotIn("F0-signal_json.png", names)

    def test_closing_the_step_opens_the_product_on_the_next_build_C37(self):
        self.iteration("it1")
        self.build()
        self.assertEqual(self.viz("ledger", "open", "5a")[0], 0)  # opened: still sealed (it is the closing that lifts the seal)
        self.build()
        self.assertEqual(self.card()[0]["signal_rows"]["reason"], "sealed")
        self.assertEqual(self.viz("ledger", "close", "5a")[0], 0)
        code, seen = 0, []
        real = builtins.open

        def spy(file, *a, **k):
            seen.append(str(file))
            return real(file, *a, **k)

        with mock.patch.object(builtins, "open", spy):
            code = self.build()[0]
        self.assertEqual(code, 0)
        self.assertTrue([s for s in seen if s.endswith("signal.csv")])  # opened like any other product now
        rows, card = self.card()
        self.assertEqual((rows["signal_rows"]["verdict"], rows["signal_rows"]["now"]), ("watch", "3"))
        self.assertEqual((rows["signal_twice"]["now"], rows["signal_by_path"]["now"]), ("6", "7"))
        self.assertNotIn("**Sealed", self.out("STATUS.md"))
        self.assertRegex(self.out("INDEX.md"), r"\| `signal` \| selection \| product \| yes \|")
        self.assertNotIn("auto-sealed-signal-opened-early", self.ledger())  # the step closed: nothing was opened early

    def products_yaml(self, text):
        write_file(self.root / "viz" / "products.yaml", text)

    def test_removing_the_seal_while_the_step_is_open_raises_a_decision_for_the_user_C37(self):
        self.iteration("it1")
        self.build()
        snap = json.loads((self.root / "viz" / "out" / "snapshots" / "it1.json").read_text(encoding="utf-8"))
        self.assertEqual(snap["sealed"], {"signal": "5a", "signal_json": "5a"})  # the snapshot recorded the seals
        self.assertEqual(snap["product_hashes"]["signal"], None)  # and no hash of a sealed product
        self.products_yaml(SEALED_PRODUCTS_BYPATH.replace(', sealed: {until_step: "5a"}', ""))  # the seal is taken off, step 5a is still planned
        self.assertEqual(self.build()[0], 0)
        b = self.ledger()["auto-sealed-signal-opened-early"]
        self.assertEqual((b["kind"], b["owner"], b["auto"]), ("user_decision", "user", True))
        self.assertIn("a sealed product was opened before its step closed: signal was sealed until step 5a", b["what"])
        self.assertEqual(b["blocks"]["params"], ["signal_rows"])
        self.assertIn("auto-sealed-signal_json-opened-early", self.ledger())
        self.assertRegex(self.out("STATUS.md"), r"\| auto-sealed-signal-opened-early \|[^\n]*\| user_decision \| user \|")
        # like C12, it stays open: the next build does not see the cause any more and only says so
        self.build()
        b = self.ledger()["auto-sealed-signal-opened-early"]
        self.assertIsNone(b["resolved"])
        self.assertEqual(b["note"], "no longer seen since it1")
        self.assertEqual(self.viz("block", "resolve", "auto-sealed-signal-opened-early", "the user knows: opened for a check, results discarded")[0], 0)
        self.assertIsNotNone(self.ledger()["auto-sealed-signal-opened-early"]["resolved"])
        # sealed again and opened early again: a new blocker, not the old one
        self.products_yaml(SEALED_PRODUCTS_BYPATH)
        self.build()
        self.products_yaml(SEALED_PRODUCTS_BYPATH.replace(', sealed: {until_step: "5a"}', ""))
        self.build()
        self.assertIsNone(self.ledger()["auto-sealed-signal-opened-early~2"]["resolved"])

    def test_a_seal_taken_off_after_the_step_closed_is_no_early_opening_C37(self):
        self.iteration("it1")
        self.build()
        self.assertEqual(self.viz("ledger", "open", "5a")[0], 0)
        self.assertEqual(self.viz("ledger", "close", "5a")[0], 0)
        self.products_yaml(SEALED_PRODUCTS_BYPATH.replace(', sealed: {until_step: "5a"}', ""))
        self.build()
        self.assertEqual([k for k in self.ledger() if k.startswith("auto-sealed-")], [])

    def test_a_seal_names_a_step_of_the_steps_ledger_C37(self):
        from vizkit.errors import ValidationError
        from vizkit.products import load_products

        self.products_yaml(SEALED_PRODUCTS.replace('until_step: "5a"', 'until_step: "9z"'))
        with self.assertRaisesRegex(ValidationError, r"item 'signal': field 'sealed.until_step': '9z' is not a step of the steps ledger \(it holds: 5, 5a\)"):
            load_products(self.project)
        self.steps("")
        with self.assertRaisesRegex(ValidationError, r"the steps ledger is empty: enter the step first"):
            load_products(self.project)

    def test_the_default_product_set_keeps_every_seal_in_force_and_a_closed_step_lifts_it_C37(self):
        ps = ProductSet(self.products, self.project.products_root())  # made without the ledger: nothing is closed
        self.assertEqual(ps.sealed(), {"signal": "5a", "signal_json": "5a"})
        with self.assertRaisesRegex(Exception, "sealed until step 5a closes: viz does not open it"):
            ps.files("signal")
        with self.assertRaises(Exception):
            ps.prop("signal", "rows")
        self.assertTrue(ps.exists("signal"))  # stat is allowed
        lifted = ProductSet(self.products, self.project.products_root(), {"5a"})
        self.assertEqual(lifted.sealed(), {})
        self.assertEqual(lifted.prop("signal", "rows"), 3)


EXPR_WATCH = """
- id: from_expr
  name: the sealed rows through the P namespace
  form: scalar
  how: {reader: expr, expr: "P['signal']['rows'] + 1"}
  expectation: {kind: watch}
- id: from_expr_twice
  name: twice that
  form: scalar
  how: {reader: expr, expr: "V['from_expr'] * 2"}
  expectation: {kind: watch}
- id: plain
  name: a parameter that reads nothing sealed
  form: scalar
  how: {reader: json, source: m.json, value: a.value}
  expectation: {kind: watch}
"""


class SealedThroughAnExpressionTests(OwnProducts):
    PRODUCTS_YAML = ("- {id: signal, stage: selection, role: product, produced_by: \"5a\", path: signal.csv, format: csv, sealed: {until_step: \"5a\"}}\n"
                     "- {id: scalars, stage: selection, role: product, path: m.json, format: json}\n")
    WATCH = EXPR_WATCH
    FILES = {"signal.csv": "x\n1\n2\n3\n"}
    STEPS = SEALED_STEPS

    def test_a_parameter_that_reads_a_sealed_product_in_an_expression_is_watch_sealed_C37(self):
        self.iteration("it1")
        real = builtins.open
        seen = []

        def spy(file, *a, **k):
            seen.append(str(file))
            return real(file, *a, **k)

        with mock.patch.object(builtins, "open", spy):
            self.assertEqual(self.build()[0], 0)
        self.assertEqual([x for x in seen if x.endswith("signal.csv")], [])
        rows, _ = self.card()
        for pid in ("from_expr", "from_expr_twice"):
            self.assertEqual((rows[pid]["verdict"], rows[pid]["reason"]), ("watch", "sealed"), pid)
        self.assertEqual(rows["plain"]["reason"], "no_expectation")  # a parameter that reads nothing sealed is read as before


# --------------------------------------------------------------------------------------------------------------
# C33 — the seeder reads dates without a year, and only the plan's steps

from common import TempCase  # noqa: E402
from vizkit import seed  # noqa: E402

LANE_PLAN = """\
# Lane plan, 2026-10-28

## Steps

| # | Step | Status | To start | Details |
|---|---|---|---|---|
| A-0 | the first | **DONE** 09-11→13 | — | accepted by the reviewer; the record is closed (`notes/x.md`) |
| A-1 | the second | **DONE** 09-23/24 — PASS | — | |
| A-2 | the third | not yet | **D3** | the file was accepted 2026-10-01 for another purpose |
| A-3 | the fourth | ~~**A-3-0 DONE 10-18 (PASS)**~~ *10-18 (later): A-3-0 corrected, awaiting your acceptance; A-3-1 to be redone* | | |
| A-4 | the fifth | prepared 10-20 — awaiting your word *10-21: rows 1–2 done and accepted by "A-4 head"* *10-22: A-4-0 accepted* *11-06, about 19:55: stage B started 19:06 on the executor* | | |
| A-5 | the sixth | **A-5-0, A-5-1 done; A-5-2 run, not closed** · A-5-0 export done 10-08; a 10-18 "accepted (PASS)" entry was withdrawn | | |
| A-6 | the seventh | | | |

## 2026-11-02 entry

| # | Step | Status |
|---|---|---|
| (this second table is not read: only the first step table is) | | |
"""
DECISIONS_AND_STEPS = """\
# Root plan, 2026-09-27

## 2. Decisions

| # | Decision | Recommendation |
|---|---|---|
| D1 | Paper scope freeze | **Yes** (decided 09-21) |
| D2 | Installs | **Closed.** |

## 3. Execution order

| # | Step (lane) | Unlock | Target |
|---|---|---|---|
| 1 | first step (0) | **done 09-23 — PASS** | Sep |
| 2 | second step (0) | not yet | Oct |
"""


class SeedDatesTests(TempCase):
    def test_a_date_without_a_year_takes_the_year_of_the_nearest_dated_heading_C33(self):
        text = "# Log\n\n## 2027-01-03 — entry\n\n- step 4 closed 01-05\n\n## 2026-12-30 — older\n\n- step 3 closed 12-29\n"
        done, n = seed.complete_dates(text)
        self.assertIn("step 4 closed 2027-01-05", done)
        self.assertIn("step 3 closed 2026-12-29", done)  # the heading above it says 2026, though the document has more of 2027
        self.assertEqual(n, 2)

    def test_else_it_takes_the_year_most_of_the_documents_own_dates_carry_C33(self):
        text = "Written 2026-09-23, revised 2026-10-02 and 2027-01-04.\n\n| 1 | a | DONE 09-11→13 |\n| 2 | b | done 10-02 |\n"
        done, n = seed.complete_dates(text)
        self.assertIn("DONE 2026-09-13 |", done)  # a range takes its last day
        self.assertIn("done 2026-10-02 |", done)
        self.assertEqual(n, 2)

    def test_with_no_year_anywhere_a_date_stays_as_it_is_and_the_record_reads_first_seen_C33(self):
        text = "| 1 | a | DONE 09-11 |\n"
        self.assertEqual(seed.complete_dates(text), (text, 0))

    def test_ids_versions_and_full_dates_are_left_alone_C33(self):
        text = "## 2026-11-01 x\nsteps Epsilon-14, Z1-4 and 1-10; ratio 13-45; the 2026-09-23 stays; a path a/09-23/b; 09-23-5\n"
        done, n = seed.complete_dates(text)
        self.assertEqual((done, n), (text, 0))

    def test_a_slash_and_an_arrow_make_a_range_C33(self):
        done, _ = seed.complete_dates("## 2026-10-01\nDONE 09-12/13 and 09-11 → 09-14 and 09-20–21\n")
        self.assertEqual(done.splitlines()[1], "DONE 2026-09-13 and 2026-09-14 and 2026-09-21")


class SeedStepTableTests(TempCase):
    def lane(self, text=LANE_PLAN):
        doc = self.tmp / "proj" / "plan" / "PLAN_lane0.md"
        write_file(doc, text)
        write_file(self.tmp / "proj" / "PROGRESS.md", "# Progress\n")
        return seed.seed_proposal(doc, self.tmp / "proj" / "PROGRESS.md")

    def by(self, proposal):
        return {r["id"]: (r["status"], r.get("status_since")) for r in proposal["steps"]}

    def test_a_table_of_decisions_is_not_read_as_steps_and_the_step_table_is_C33(self):
        doc = self.tmp / "root" / "PLAN.md"
        write_file(doc, DECISIONS_AND_STEPS)
        write_file(self.tmp / "root" / "PROGRESS.md", "# P\n")
        proposal = seed.seed_proposal(doc, self.tmp / "root" / "PROGRESS.md")
        by = self.by(proposal)
        self.assertEqual(sorted(by), ["1", "2"])  # not D1 and D2
        self.assertEqual(by["1"], ("closed", "2026-09-23"))  # "done 09-23" is read with the year the document gives it
        self.assertEqual(by["2"][0], "planned")
        self.assertTrue(seed._is_step_header(["step", "what"]) and seed._is_step_header(["#", "step (lane)", "unlock"]) and seed._is_step_header(["id", "what", "status"]))
        self.assertFalse(seed._is_step_header(["#", "decision", "recommendation"]) or seed._is_step_header(["lane", "tier", "working title"]))

    def test_the_status_of_a_row_is_read_from_its_status_cell_alone_C33(self):
        by = self.by(self.lane())
        self.assertEqual(by["A-0"], ("closed", "2026-09-13"))  # "**DONE** 09-11→13"
        self.assertEqual(by["A-1"], ("closed", "2026-09-24"))  # "**DONE** 09-23/24 — PASS"
        self.assertEqual(by["A-2"], ("planned", None))  # "not yet": the words of its details ("accepted 2026-10-01") are not its state
        self.assertEqual(by["A-6"], ("planned", None))  # an empty status

    def test_struck_through_text_a_sub_step_and_a_quotation_are_not_the_steps_state_C33(self):
        by = self.by(self.lane())
        self.assertEqual(by["A-3"][0], "sent_back")  # the struck-through DONE is not read; "A-3-1 to be redone" says it needs doing again
        self.assertEqual(by["A-4"], ("open", "2026-11-06"))  # "A-4-0 accepted" accepts a sub-step; "stage B started" (dated by its annotation) opens it
        self.assertEqual(by["A-5"][0], "open")  # "A-5-2 run, not closed"; the "done 10-08" is about A-5-0 and the quoted "accepted (PASS)" was withdrawn

    def test_a_cue_without_a_status_column_is_read_from_the_whole_row_as_before_C33(self):
        text = "# Plan 2026-10-01\n\n| Step | What |\n|---|---|\n| 1 | the first. Done 2026-10-02 |\n| 2 | the second |\n"
        by = self.by(self.lane(text))
        self.assertEqual((by["1"], by["2"][0]), (("closed", "2026-10-02"), "planned"))

    def test_a_pipe_inside_the_status_text_does_not_move_the_columns_C33(self):
        text = ("# Plan 2026-10-01\n\n| # | Step | Status | Details |\n|---|---|---|---|\n"
                "| A-1 | one | started 10-05 | uses a | b pipe |\n| A-2 | two | **DONE** 10-06 | x |\n")
        by = self.by(self.lane(text))
        self.assertEqual((by["A-1"][0], by["A-2"]), ("open", ("closed", "2026-10-06")))

    def test_the_proposal_says_how_many_dates_it_completed_C33(self):
        p = self.lane()["proposal"]
        self.assertGreaterEqual(p["dates_completed"], 8)
        self.assertIn("A date without a year takes the year of the nearest dated heading", p["reading"])
        self.assertIn("completed this way", p["reading"])
