"""Step 4-3: ``viz pdf``: the PDF snapshot made with xelatex (skipped, with the reason, where xelatex is missing).

The escaping and the column widths are unit-tested without xelatex; the builds need it and pdftotext.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from common import call_main, make_project, write_file

from test_blind import PRODUCTS, curve_csv, mj
from test_index import IndexCase
from vizkit import pdf, status as status_mod

HAVE_TEX = shutil.which("xelatex") is not None and shutil.which("pdftotext") is not None
NEED_TEX = unittest.skipUnless(HAVE_TEX, "xelatex or pdftotext is not installed")
PARAMS = ["a", "b", "w", "c"]


def text_of(path) -> str:
    return subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True, check=True).stdout


def flat(text: str) -> str:
    return re.sub(r"\s+", "", text)


class EscapingTests(unittest.TestCase):
    def test_every_special_character_is_escaped(self):
        self.assertEqual(pdf.tex_text("\\"), r"\textbackslash{}")
        for ch, want in (("#", r"\#"), ("$", r"\$"), ("%", r"\%"), ("&", r"\&"), ("_", r"\_"), ("{", r"\{"), ("}", r"\}"), ("~", r"\textasciitilde{}"),
                         ("^", r"\textasciicircum{}"), ("<", r"\textless{}"), (">", r"\textgreater{}")):
            self.assertEqual(pdf.tex_text(f"x{ch}"), f"x{want}", ch)  # (a_b is an id, see below; x_ is not)
        out = pdf.tex_text("\\#$%&_{}~^<>")
        self.assertNotRegex(re.sub(r"\\(textbackslash|textasciitilde|textasciicircum|textless|textgreater)\{\}|\\[#$%&_{}]", "", out), r"[\\#$%&_{}~^<>]")  # nothing bare is left

    def test_what_latex_cannot_take_is_dropped_and_what_no_font_has_is_named(self):
        self.assertEqual(pdf.tex_text("a\x00b\x07c\x7fd\u0090e"), "abcde")
        self.assertEqual(pdf.tex_text("a\nb\tc  d"), "a b c d")
        main, fallback = pdf.coverage()
        if main is not None and fallback is not None:
            absent = next(c for c in (0x0378, 0x10FFFD, 0xE0001, 0x1FFFD) if c not in main and c not in fallback)  # a code point no font here has
            self.assertEqual(pdf.tex_text(f"x{chr(absent)}y"), f"x[U+{absent:04X}]y")  # it is named, not dropped and not an error
        self.assertIn(pdf.tex_text("χ² ± σ — ρ"), ("χ² ± σ —\\hspace{0pt} ρ", "χ² ± σ — ρ"))
        main, fallback = pdf.coverage()
        if main is not None and fallback is not None:
            missing = next((c for c in "✕●▲◆■" if ord(c) not in main and ord(c) in fallback), None)
            if missing:
                self.assertEqual(pdf.tex_text(missing), "{\\fallbackfont " + missing + "}")  # set in the fallback font

    def test_a_hyphen_is_followed_by_an_empty_box_so_two_hyphens_are_never_a_dash(self):
        self.assertEqual(pdf.tex_text("a -- b"), "a -\\hspace{0pt}-\\hspace{0pt} b")

    def test_a_long_unbroken_token_may_break_and_an_identifier_stays_whole_in_running_text(self):
        long = "x" * 100
        out = pdf.tex_text(long)
        self.assertEqual(out.replace("\\allowbreak{}", ""), long)
        self.assertGreaterEqual(out.count("\\allowbreak{}"), 4)
        self.assertGreaterEqual(pdf.tex_text("f" * 64).count("\\allowbreak{}"), 3)  # a hash has no place to break: every 20 characters
        self.assertEqual(pdf.tex_text("a/b/" + "c" * 50, breakable=True).count("\\allowbreak{}"), 2)  # a path breaks after its slashes
        self.assertNotIn("allowbreak", pdf.tex_text("a/b/c"))  # (in running text a short path stays whole)

    def test_inline_markup_becomes_bold_and_code(self):
        self.assertEqual(pdf.tex_inline("**ab** and `cd` and [t](http://x)"), r"\textbf{ab} and \texttt{cd} and t")
        self.assertEqual(pdf.tex_inline("**a_b** and `c_d`"), r"\textbf{\mbox{a\_}\allowbreak{}\mbox{b}} and \texttt{\mbox{c\_}\allowbreak{}\mbox{d}}")  # an id is boxes

    def test_what_is_an_id_and_what_is_not(self):
        for yes in ("auto-open-point-U4", "res.model_pattern.runs_p", "calib_offset", "F2-sel_eff", "viz.env", "a-b"):
            self.assertTrue(pdf.is_id(yes), yes)
        for no in ("it6", "word", "0.9355", "2026-11-04", "4.7e-05", "1e-05", "3.14.0", "x_", "-", "--", "a/b", "χ²-test", "n-", "10-12"):
            self.assertFalse(pdf.is_id(no), no)
        self.assertEqual(pdf.split_punct('("auto-open-point-U4"),'), ('("', 'auto-open-point-U4', '"),'))
        self.assertEqual(pdf.id_pieces("auto-unexpected-res.model_pattern.runs_p-it1"), ["auto-", "unexpected-", "res.", "model_", "pattern.", "runs_", "p-", "it1"])

    def test_break_pieces_never_leave_one_or_two_characters_alone_step_6_0_4_1(self):
        self.assertEqual(pdf.break_pieces("res.model_pattern.runs_p", 3), ["res.", "model_", "pattern.", "runs_p"])
        self.assertEqual(pdf.break_pieces("auto-unexpected-res.model_pattern.runs_p-it1", 3), ["auto-", "unexpected-", "res.", "model_", "pattern.", "runs_p-", "it1"])
        self.assertEqual(pdf.break_pieces("ab.cd.efgh", 3), ["ab.cd.", "efgh"])  # a short piece joins its neighbour, also at the front
        self.assertEqual(pdf.break_pieces("a.b", 3), ["a.b"])  # a short id stays whole
        self.assertEqual(pdf.break_pieces("res.model_pattern.runs_p"), pdf.id_pieces("res.model_pattern.runs_p"))  # the default leaves the pieces as they were (the snapshot and the review keep it)
        self.assertEqual(pdf.tex_inline("`a_b`", False, 3), r"\texttt{\mbox{a\_b}}")
        self.assertEqual(pdf.tex_inline("`a_b`"), r"\texttt{\mbox{a\_}\allowbreak{}\mbox{b}}")

    @NEED_TEX
    def test_a_typeset_id_leaves_no_line_of_one_or_two_characters_step_6_0_4_1(self):
        def lines(min_piece):
            body = pdf.tex_inline("`res.model_pattern.runs_p`", True, min_piece)
            tex = pdf.PREAMBLE.replace("HEADLEFT", "HDRL").replace("HEADRIGHT", "HDRR") + "\\parbox{44mm}{" + body + "}\n\\end{document}\n"
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "t.tex"
                path.write_text(tex, encoding="utf-8")
                subprocess.run(["xelatex", "-interaction=batchmode", "-halt-on-error", "t.tex"], cwd=tmp, capture_output=True, check=True)
                text = text_of(Path(tmp) / "t.pdf")
            return [l.strip() for l in text.split("\n") if l.strip() and not l.strip().isdigit() and "HDRL" not in l]
        old = lines(0)
        new = lines(pdf.MIN_PIECE)
        self.assertIn("p", old)  # the fault: a line that holds only the last letter
        self.assertTrue(all(len(l) >= 3 for l in new), new)  # fixed
        self.assertEqual("".join(new), "res.model_pattern.runs_p")

    def test_an_id_breaks_only_after_a_hyphen_an_underscore_or_a_dot_and_never_inside_a_word_C26(self):
        out = pdf.tex_text("see (auto-unexpected-res.model_pattern.runs_p-it1), then")
        self.assertEqual(out.count("\\mbox{"), 8)  # eight boxes: TeX cannot hyphenate inside one
        flat = out.replace("\\hspace{0pt}", "")
        self.assertEqual(len(re.findall(r"\\allowbreak\{\}", flat)), 7)
        self.assertEqual(re.findall(r"(?<![-.])(?<!\\_)\}\\allowbreak\{\}", flat), [])  # every break point comes right after a separator
        self.assertTrue(out.startswith("see \\mbox{(auto-"))  # the bracket stays with the first piece,
        self.assertIn("\\mbox{it1),}", out)  # and the comma with the last
        self.assertEqual(pdf.tex_text("0.9355 and 2026-11-04 and 4.7e-05"), "0.9355 and 2026-\\hspace{0pt}11-\\hspace{0pt}04 and 4.7e-\\hspace{0pt}05")  # numbers and dates are no ids

    def test_column_widths_share_the_page_and_keep_a_token_whole_where_they_can(self):
        header = ["Parameter", "Why"]
        rows = [["`res.model_pattern.runs_p`", "a long explanation " * 10], ["`x`", "short"]]
        w = pdf._widths_mm(header, rows, 178.0)
        self.assertAlmostEqual(sum(w) + 2 * pdf.PAD_MM, 178.0, delta=0.5)
        self.assertGreaterEqual(w[0], len("model_pattern") * pdf.CHAR_MM - 0.01)  # the longest piece an identifier cannot be broken into
        narrow = pdf._widths_mm(["a", "b", "c"], [["x" * 19, "y" * 19, "z" * 19]], 60.0)  # more than fits: nobody gets less than the shrinking leaves
        self.assertEqual(len(narrow), 3)

    def test_the_first_column_of_a_table_of_ids_is_as_wide_as_its_longest_id_where_the_page_allows_C26(self):
        # the residual list: the longest id fits, so the column is exactly as wide as that id and no shrinking takes it back
        header = ["Observable", "χ²/ndf", "Change", "Largest pull", "Pattern or noise", "Largest region share"]
        rows = [["`model_pattern`", "1.147", "+0 since it5", "+1.76 at bin 0 [0, 1)", "**pattern** (runs-test p = 4.7e-05, n+ 10, n- 10, 2 runs)", "low (0.50)"],
                ["`model_noise`", "0.9355", "+0 since it5", "+2.29 at bin 1 [1, 2)", "**noise** (runs-test p = 0.73, n+ 15, n- 5, 9 runs)", "low (0.60)"]]
        w = pdf._widths_mm(header, rows, pdf.PORTRAIT_MM)
        self.assertAlmostEqual(w[0], len("model_pattern") * pdf.CHAR_MM, delta=0.01)
        self.assertAlmostEqual(sum(w) + len(w) * pdf.PAD_MM, pdf.PORTRAIT_MM, delta=0.5)
        # the blocker board: its longest id (44 characters) does not fit beside six more columns, so the column takes what the others leave,
        # at most ID_CAP of the width, and never less than the longest piece an id can be cut into
        header = ["Blocker", "What", "Blocks", "Kind", "Owner", "Age (days)", "Unblocked by"]
        ids = ["auto-open-point-U4", "B2", "auto-unexpected-res.model_pattern.runs_p-it1", "auto-check-non_finite-parameter-noise_level"]
        rows = [[i, "decide what this unexpected result triggers: bkg_ratio (outside_at_first)", "params: bkg_ratio", "user_decision", "user", "0 (first seen)",
                 "the user decides, and the decision is recorded (viz block resolve)"] for i in ids]
        w = pdf._widths_mm(header, rows, pdf.PORTRAIT_MM)
        avail = pdf.PORTRAIT_MM - len(w) * pdf.PAD_MM
        pieces = max(len(p) for i in ids for p in pdf.id_pieces(i))
        self.assertGreaterEqual(w[0], pieces * pdf.CHAR_MM - 0.01)
        self.assertLessEqual(w[0], pdf.ID_CAP * avail + 0.01)
        self.assertGreater(w[0], 1.3 * max(w[1:]) * 0.5)  # (it is not squeezed to the width of an ordinary column)
        self.assertAlmostEqual(sum(w), avail, delta=0.5)
        # a table whose first column holds no ids is shared by weight alone
        plain = pdf._widths_mm(["Name", "Text"], [["alpha", "a long text " * 8], ["beta", "short"]], 100.0)
        self.assertLess(plain[0], plain[1])

    def test_the_first_error_is_the_file_line_message_of_the_log(self):
        log = "This is XeTeX\n./snapshot.tex:12: Undefined control sequence.\nl.12 \\undefined\n! Undefined control sequence.\n"
        self.assertEqual(pdf.first_error(log), "./snapshot.tex:12: Undefined control sequence.")
        self.assertEqual(pdf.first_error("blah\n! Emergency stop.\n"), "! Emergency stop.")
        self.assertIn("no error line", pdf.first_error("nothing"))


class BuildCase(IndexCase):
    """A project with two iterations built with figures (IndexCase), and the PDF of it."""

    def runTest(self):  # lets the case be instantiated as a fixture
        pass


@NEED_TEX
class SnapshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.f = BuildCase()
        cls.f.setUp()
        cls.f.build_with_figures()
        cls.root = cls.f.root
        cls.out = cls.f.root / "viz" / "out"
        cls.before = (cls.out / "snapshot.pdf").exists()  # a build does not run xelatex
        cls.code, cls.stdout, cls.stderr = cls.f.viz("pdf")
        cls.text = text_of(cls.out / "snapshot.pdf")

    @classmethod
    def tearDownClass(cls):
        cls.f.doCleanups()

    def test_viz_build_does_not_run_xelatex_and_viz_pdf_writes_the_pdf_and_its_sources(self):
        self.assertFalse(self.before)
        self.assertEqual(self.code, 0, self.stderr)
        self.assertRegex(self.stdout, r"wrote viz/out/snapshot\.pdf \(\d+ pages, iteration it2, \d+ figures from the current build\); sources in viz/out/snapshot/")
        self.assertEqual((self.out / "snapshot.pdf").read_bytes()[:5], b"%PDF-")
        d = self.out / "snapshot"
        self.assertTrue((d / "snapshot.tex").is_file() and (d / "snapshot.log").is_file())
        self.assertTrue((d / "F2-panel.pdf").is_file() and (d / "F1-c.pdf").is_file())  # the figure PDFs it includes, as copies
        self.assertEqual((d / "F2-panel.pdf").read_bytes(), (self.out / "figures" / "F2-panel.pdf").read_bytes())

    def test_the_text_holds_the_status_sections_in_order_then_the_scorecard_the_panel_and_the_figures(self):
        flat_text = flat(self.text)
        order = ["STATUS—proj—built", "1.Whereweare", "2.Whatstilldisagrees", "3.Whatprogressed", "4.Whatisblocked", "5.Theinstrumentpanel",
                 "SCORECARD—proj—iterationit2", "Attention", "Checks", "Residuals", "Parameters", "Howtoreadthisscorecard", "Theinstrumentpanel",
                 "F1-c—", "F1R-c—", "F2-a—", "F2-c—", "F4-board—", "F0-raw—"]
        pos, seen = 0, {}
        for marker in order:  # each marker comes after the one before it: the order of the document
            i = flat_text.find(marker, pos)
            seen[marker] = i
            self.assertNotEqual(i, -1, (marker, seen))
            pos = i + 1
        self.assertIn("STATUS — proj — built", self.text.split("\f")[0])  # the status page is the first page

    def test_every_parameter_id_is_in_the_text(self):
        flat_text = flat(self.text)
        for pid in PARAMS:
            self.assertIn(pid, flat_text)
        ids = [r["id"] for r in json.loads((self.out / "scorecard.json").read_text(encoding="utf-8"))["parameters"]]
        self.assertEqual(sorted(ids), sorted(PARAMS))

    def test_the_status_page_in_the_pdf_has_the_words_of_STATUS_md(self):
        status = json.loads((self.out / "status.json").read_text(encoding="utf-8"))
        flat_text = flat(self.text)
        from vizkit import doc

        for line in doc.plain_text(status_mod.document(status)).splitlines()[:40]:
            if len(line) > 12 and "|" not in line and "—" not in line[:3]:
                self.assertIn(flat(line.replace("’", "'"))[:60], flat_text.replace("’", "'"), line)

    def test_a_second_run_gives_the_same_text(self):
        first = self.text
        code, out, err = self.f.viz("pdf")
        self.assertEqual(code, 0, err)
        self.assertEqual(text_of(self.out / "snapshot.pdf"), first)  # content-deterministic (the dates inside are not what is compared)

    def test_the_pdf_is_dated_with_the_build_not_with_the_run(self):
        info = subprocess.run(["pdfinfo", str(self.out / "snapshot.pdf")], capture_output=True, text=True).stdout
        self.assertRegex(info, r"CreationDate:\s+.*2026")

    def test_a_note_is_printed_when_the_status_page_is_stale(self):
        from vizkit import steps

        steps.add_note(self.f.project, "s5", "changed outside viz")
        code, out, err = self.f.viz("pdf")
        self.assertEqual(code, 0, err)
        self.assertIn("note: STATUS.md is stale (the steps ledger changed): the status pages of the PDF are those on disk; viz status rebuilds them", out)
        self.assertEqual(self.f.viz("status")[0], 0)


@NEED_TEX
class FailureTests(unittest.TestCase):
    def setUp(self):
        self.f = BuildCase()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.f.build_with_figures()
        self.out = self.f.root / "viz" / "out"
        self.assertEqual(self.f.viz("pdf")[0], 0)
        self.good = (self.out / "snapshot.pdf").read_bytes()

    def test_a_latex_error_exits_1_names_the_first_error_and_leaves_the_previous_pdf(self):
        real = pdf.build_tex
        with mock.patch.object(pdf, "build_tex", lambda *a, **k: real(*a, **k).replace("\\begin{document}", "\\begin{document}\n\\thiscommandisnotdefined\n")):
            code, out, err = self.f.viz("pdf")
        self.assertEqual(code, 1)
        self.assertRegex(err, r"viz: error: xelatex failed \(run 1\): \./snapshot\.tex:\d+: Undefined control sequence\.")
        self.assertIn("snapshot.log", err)
        self.assertEqual((self.out / "snapshot.pdf").read_bytes(), self.good)  # the previous snapshot.pdf is where it was
        self.assertIn("thiscommandisnotdefined", (self.out / "snapshot" / "snapshot.tex").read_text(encoding="utf-8"))  # and the sources are there to read

    def test_a_timeout_exits_1_and_leaves_the_previous_pdf(self):
        with mock.patch.object(pdf, "TIMEOUT_S", 0.001):
            code, out, err = self.f.viz("pdf")
        self.assertEqual(code, 1)
        self.assertIn("xelatex did not finish in 0.001 s (run 1)", err)
        self.assertEqual((self.out / "snapshot.pdf").read_bytes(), self.good)

    def test_without_xelatex_it_says_so(self):
        with mock.patch.object(pdf.shutil, "which", lambda name: None):
            code, out, err = self.f.viz("pdf")
        self.assertEqual(code, 1)
        self.assertIn("xelatex is not installed", err)

    def test_before_any_build_and_for_an_unknown_iteration_it_refuses(self):
        code, out, err = self.f.viz("pdf", "--iteration", "nope")
        self.assertEqual(code, 1)
        self.assertIn("no scorecard for iteration 'nope'", err)
        shutil.rmtree(self.out)
        code, out, err = self.f.viz("pdf")
        self.assertEqual(code, 1)
        self.assertIn("nothing has been built yet", err)

    def test_an_iteration_closed_without_its_figures_cannot_be_made_into_a_pdf_but_one_closed_with_them_can(self):
        self.assertEqual(self.f.viz("iter", "close", "--reason", "r")[0], 0)  # it2: closed after a build with figures: kept
        self.f.iteration("it3")  # opens it3 and builds it without figures: the figures on disk are those of the build of it2
        code, out, err = self.f.viz("pdf", "--iteration", "it2")
        self.assertEqual(code, 0, err)
        self.assertIn("iteration it2", out)
        self.assertIn("from the figures kept when it2 closed", out)
        self.assertIn("SCORECARD—proj—iterationit2", flat(text_of(self.out / "snapshot.pdf")))
        code, out, err = self.f.viz("pdf", "--iteration", "it1")
        self.assertEqual(code, 1)
        self.assertIn("iteration 'it1' has no figures on disk", err)


@NEED_TEX
class AdversarialTests(unittest.TestCase):
    """Parameter names, notes, hypotheses and ledger texts that hold every special character, an underscore-heavy id and a long unbroken
    token: the snapshot builds without a LaTeX error."""

    SPECIAL = "a_b#c%d&e{f}g~h^i<j>k\\l|m`n\"o'p [q] (r) *s* **t** ``u`` $one x_{1} y^2"
    LONG = "x" * 200
    IDS = ["weird_id__with_many___underscores_in_it_1", "a-b.c"]

    def setUp(self):
        from common import TempCase

        self.tc = TempCase()
        self.tc.setUp()
        self.addCleanup(self.tc.doCleanups)
        self.env = mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-11T09:00:00"})
        self.env.start()
        self.addCleanup(self.env.stop)
        watch = []
        for i, pid in enumerate(self.IDS):
            watch.append({"id": pid, "name": f"{self.SPECIAL} {pid}", "form": "scalar", "how": {"reader": "json", "source": "m.json", "value": f"v{i}.value", "unc": f"v{i}.unc"},
                          "why_it_matters": self.SPECIAL + " " + self.LONG,
                          "expectation": {"kind": "band", "lo": 0, "hi": 10, "source": self.SPECIAL, "set_by": "t", "approved_by": "t", "set_on": "2026-11-11", "note": self.LONG},
                          "significance": {"nsigma": 3}, "action_hints": [self.SPECIAL]})
        self.root = make_project(self.tc.tmp, "proj", watch=yaml.safe_dump(watch), products=PRODUCTS,
                                 files={"m.json": json.dumps({"v0": {"value": 5.0, "unc": 0.1}, "v1": {"value": 6.0, "unc": 0.1}}), "raw.csv": "x\n1\n2\n3\n"})
        write_file(self.root / "viz" / "ledger" / "steps.yaml", yaml.safe_dump([
            {"id": "s_1", "title": self.SPECIAL, "status": "open", "opened": "2026-11-09", "notes": [self.SPECIAL + " " + self.LONG], "executor": self.SPECIAL},
            {"id": "s_2", "title": self.LONG, "status": "blocked", "notes": ["kind=approval_compute owner=user"]}]))
        write_file(self.root / "viz" / "ledger" / "questions.yaml", yaml.safe_dump([{"id": "Q_1", "question": self.SPECIAL, "state": "open"}]))

    def viz(self, *args):
        return call_main("--project", str(self.root), *args)

    @NEED_TEX
    def test_the_snapshot_builds_and_holds_the_ids(self):
        write_file(self.root / "cfg" / "it1.yaml", "c: 1\n")
        self.assertEqual(self.viz("block", "add", self.SPECIAL + " " + self.LONG, "--kind", "user_decision", "--owner", "user", "--blocks", "steps=s_1")[0], 0)
        code, out, err = self.viz("iter", "open", self.SPECIAL + " " + self.LONG, "--id", "it_1", "--config", "cfg/it1.yaml", "--question", "Q_1", "--targets", self.IDS[0])
        self.assertEqual(code, 0, err)
        code, out, err = self.viz("build")
        self.assertIn(code, (0, 2), out + err)
        self.assertEqual(self.viz("eye", self.IDS[0], "worse", "--by", self.SPECIAL, "--note", self.SPECIAL)[0], 0)
        code, out, err = self.viz("pdf")
        self.assertEqual(code, 0, out + err)
        log = (self.root / "viz" / "out" / "snapshot" / "snapshot.log").read_text(encoding="utf-8", errors="replace")
        self.assertNotRegex(log, r"^! ", "a LaTeX error")
        self.assertNotIn("Missing character", log)
        text = flat(text_of(self.root / "viz" / "out" / "snapshot.pdf"))
        for pid in self.IDS:
            self.assertIn(pid, text)
        self.assertIn("x" * 150, text)  # the long token is there (broken or not)
        self.assertIn("a_b#c%d&e{f}g", text)  # the characters LaTeX treats as special come out as themselves


if __name__ == "__main__":
    unittest.main()
