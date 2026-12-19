"""``viz brief`` (step 6-0-5, phase A): the one document that replaces the primer and the decisions page. Every check has a negative case, and the edges are tested on both
sides. The tests work on copies of the synthetic project: its sample brief (``examples/synthetic/viz/brief.yaml``) is built once, after a first iteration (the steps of
6-0-5 R10), and the checks are run on changed copies of its spec in memory; nothing is written in the repository."""

from __future__ import annotations

import atexit
import copy
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from common import REPO, SYNTHETIC, TempCase, call_main, forbid, load_all
from vizkit import brief, decisions, pdf as vpdf, primer
from vizkit.errors import Refused

NOW = "2026-11-26T09:00:00"
SAMPLE_PDF = REPO / "docs" / "samples" / "synthetic-brief.pdf"
_BUILT: dict = {}


def text_of(pdf: Path) -> str:
    return subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True, check=True).stdout


def pdf_producer(pdf: Path) -> str:
    out = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True, check=True).stdout
    for line in out.split("\n"):
        if line.startswith("Producer:"):
            return line.split(":", 1)[1].strip()
    return ""


def copy_example(dest: Path) -> Path:
    shutil.copytree(SYNTHETIC, dest, ignore=shutil.ignore_patterns("__pycache__", "work", "out"))
    return dest


def built_root() -> Path:
    """The synthetic example after R10's steps 1 to 4 (a fresh copy, the products generated, ``viz iter open "data as found" --id it1 --step s2``, ``viz build``,
    ``viz iter close``), made once for the whole module; the brief itself is built by the tests."""
    if "root" not in _BUILT:
        tmp = Path(tempfile.mkdtemp(prefix="vizkit-brief-"))
        atexit.register(shutil.rmtree, str(tmp), True)
        root = copy_example(tmp / "proj")
        env = dict(os.environ, VIZ_NOW=NOW)
        subprocess.run([sys.executable, "-P", "generate.py", "--config", "configs/it1.yaml", "--out", "work"], cwd=root, check=True, env=env, capture_output=True)
        with mock.patch.dict(os.environ, {"VIZ_NOW": NOW}):
            for argv in (["iter", "open", "data as found", "--id", "it1", "--step", "s2", "--config", "configs/it1.yaml"], ["build"],
                         ["iter", "close", "--reason", "data as found, before the decisions: nothing is judged yet"]):
                code, out, err = call_main("--project", str(root), *argv)
                assert code == 0, (argv, out[-500:], err[-500:])
        _BUILT["root"] = root
    return _BUILT["root"]


class BriefCase(unittest.TestCase):
    """The built example and helpers to check changed copies of its spec in memory."""

    @classmethod
    def setUpClass(cls):
        cls.root = built_root()
        cls._env = mock.patch.dict(os.environ, {"VIZ_NOW": NOW})
        cls._env.start()
        cls.project, cls.products, cls.watch = load_all(cls.root)

    @classmethod
    def tearDownClass(cls):
        cls._env.stop()

    def spec(self) -> dict:
        return copy.deepcopy(yaml.safe_load((self.root / "viz" / "brief.yaml").read_text(encoding="utf-8")))

    def problems(self, spec: dict, measure: bool = False) -> list:
        return brief.problems(self.project, self.products, self.watch, spec, measure=measure)

    def fig(self, spec: dict, fid: str) -> dict:
        return next(f for _, f in brief._all_figure_dicts(spec) if f.get("id") == fid)

    def part(self, spec: dict, pid: str) -> dict:
        return next(p for p in spec["parts"] if p["id"] == pid)

    def kq(self, spec: dict, qid: str) -> dict:
        return next(q for q in spec["key_quantities"] if q["id"] == qid)

    def assertProblem(self, spec: dict, needle: str, measure: bool = False):
        probs = self.problems(spec, measure)
        self.assertTrue(any(needle in p for p in probs), f"{needle!r} not in {probs}")
        return probs

    def assertNoProblemWith(self, spec: dict, needle: str):
        self.assertFalse([p for p in self.problems(spec) if needle in p])


def bars_figure(fid: str, shows=None, **extra) -> dict:
    f = {"id": fid, "kind": "bars", "ylabel": "x", "groups": ["a", "b"], "series": [{"name": "s", "values": [1, 2]}], "caption": "A toy bar figure.", "source": "[@toy_note], Table I"}
    if shows is not None:
        f["shows"] = shows
    f.update(extra)
    return f


class SampleTests(BriefCase):
    def test_the_sample_has_no_problem_and_its_lengths_are_within_limits_R10(self):
        self.assertEqual(self.problems(self.spec(), measure=True), [])
        counts = brief.line_counts(self.spec())
        self.assertEqual(len([k for k in counts if k.startswith("lead:")]), 4)
        self.assertEqual(len([k for k in counts if k.startswith("why:")]), 4)
        self.assertEqual(len([k for k in counts if k.startswith("caption:")]), 16)
        self.assertEqual(brief.length_problems(counts), [])

    def test_the_sample_is_made_as_R10_asks(self):
        spec = self.spec()
        self.assertTrue(150 <= brief.abstract_words(spec["abstract"]) <= 300)
        target = self.part(spec, "target")
        figs = target["figures"]
        self.assertGreaterEqual(len(target["observables"]), 6)
        self.assertGreaterEqual(len(figs), 6)
        self.assertGreaterEqual(len({f["kind"] for f in figs}), 3)
        thirds = [f for f in figs if f["kind"] == "points" and f.get("width") == "third"]
        self.assertTrue(thirds and all(f["file"].endswith(".csv") for f in thirds))
        self.assertEqual({r["type"] for r in spec["references"].values()}, {"article", "data", "document"})
        kqs = spec["key_quantities"]
        self.assertTrue(3 <= len(kqs) <= 5)
        self.assertTrue(any(q["figure"]["kind"] == "viz" for q in kqs) and any(q["figure"]["kind"] != "viz" for q in kqs))
        # every decision that sets a part of a quantity has a key quantity among them
        for d in spec["decisions"]:
            if not d.get("general"):
                self.assertTrue(set(brief.decision_quantities(spec, d["id"])) & {q["id"] for q in kqs}, d["id"])

    def _assert_matches_sample(self, built_pdf: Path):
        self.assertEqual(vpdf.page_count(built_pdf), vpdf.page_count(SAMPLE_PDF))
        text = text_of(built_pdf)
        marks = ["What synthetic is", "1. What it is about", "2. The target", "3. The purpose", "4. The goal and the road",
                 "What you decide", "The key quantities in pictures", "D1. When does a change",
                 "D4. Are these the right questions?", "own documents set (each quote", "References",
                 "Appendix: every quantity in plain words"]
        at = [text.index(m) for m in marks]
        self.assertEqual(at, sorted(at), marks)
        for n in range(1, 17):
            self.assertIn(f"Fig. {n}.", text)
        self.assertNotIn("Fig. 17.", text)
        self.assertNotIn("[@", text)
        self.assertIn("Source: viz, iteration it1, built 2026-11-26", text)
        first_lines = {}
        for i, page in enumerate(text.split("\f")):
            lines = [l.strip() for l in page.split("\n") if l.strip()]
            if len(lines) > 1:
                first_lines[lines[1]] = i
        self.assertIn("What you decide", first_lines)
        self.assertNotIn("References", first_lines)
        if pdf_producer(built_pdf) == pdf_producer(SAMPLE_PDF):
            self.assertEqual(built_pdf.read_bytes(), SAMPLE_PDF.read_bytes())

    def test_the_sample_rebuilds_byte_for_byte_R10(self):
        with tempfile.TemporaryDirectory() as out1, tempfile.TemporaryDirectory() as out2:
            res1 = brief.build(self.project, self.products, self.watch, Path(out1))
            res2 = brief.build(self.project, self.products, self.watch, Path(out2))
            self.assertEqual(res1["overfull"], [])
            self.assertEqual(res2["overfull"], [])
            self.assertEqual(Path(res1["pdf"]).read_bytes(), Path(res2["pdf"]).read_bytes())
            self._assert_matches_sample(Path(res1["pdf"]))

    def test_the_document_is_in_the_order_R2_with_numbered_figures_and_references_R4(self):
        text = text_of(SAMPLE_PDF)
        marks = ["What synthetic is", "1. What it is about", "2. The target", "3. The purpose", "4. The goal and the road", "What you decide", "The key quantities in pictures",
                 "D1. When does a change", "D4. Are these the right questions?", "own documents set (each quote", "References", "Appendix: every quantity in plain words"]
        at = [text.index(m) for m in marks]
        self.assertEqual(at, sorted(at), marks)
        for n in range(1, 17):
            self.assertIn(f"Fig. {n}.", text)
        self.assertNotIn("Fig. 17.", text)
        self.assertIn("Fig. 13", text.split("D1. When does a change")[1])  # a decision names the key quantity's figure
        refs = text.split("\nReferences\n")[1].split("Appendix:")[0]
        for n, needle in ((1, "A toy reference note"), (2, "HEPData-style CSV"), (3, "steps ledger"), (4, "list of open points")):
            self.assertRegex(refs, rf"\[{n}\]\s+.*{needle}" if n != 2 else rf"\[{n}\]\s+The toy note")
        self.assertNotIn("[@", text)  # every citation was turned into its number
        self.assertIn("Source: viz, iteration it1, built 2026-11-26", text)

    def test_what_you_decide_starts_a_new_page_R2_and_references_follow_without_forced_break_R13_2(self):
        first_lines = {}
        for i, page in enumerate(text_of(SAMPLE_PDF).split("\f")):
            lines = [l.strip() for l in page.split("\n") if l.strip()]
            if len(lines) > 1:
                first_lines[lines[1]] = i  # the line under the running head
        self.assertIn("What you decide", first_lines)
        self.assertNotIn("References", first_lines)

    def test_the_decisions_no_longer_hold_the_table_of_ids_and_say_the_typical_ones_R7(self):
        text = text_of(SAMPLE_PDF)
        d1 = text.split("D1. When does a change")[1].split("D2. What happens")[0]
        self.assertIn("Its typical quantities:", d1)
        self.assertRegex(d1, r"and 14 more quantities: the appendix, column rule")
        self.assertNotIn("what it is", d1.split("Its typical quantities:")[1].split("\n\n")[0])
        d3 = text.split("D3. What should each quantity be?")[1].split("D4.")[0]
        self.assertIn("Its exceptions:", d3)
        self.assertIn("mean_pt", d3)  # a quantity's own proposal
        self.assertRegex(d3, r"column expect\.\s")

    def test_a_brief_made_before_step_6_6_3_with_the_old_wording_still_passes_the_check(self):
        """The spec keys ``keeper_confirms`` and ``keeper_open`` keep their names, and an old glossary entry and old words in the lists are only text."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "p"
            shutil.copytree(self.root, root)
            path = root / "viz" / "brief.yaml"
            spec = yaml.safe_load(path.read_text(encoding="utf-8"))
            spec["glossary"].append(["plan keeper", "the person or session that keeps the project's own plan and confirms what its documents say"])
            spec["keeper_confirms"] = [x + " The plan keeper confirms it." for x in spec["keeper_confirms"]]
            spec["keeper_open"] = ["Open point, for the plan keeper: none in the toy project."]
            path.write_text(yaml.safe_dump(spec, sort_keys=False, allow_unicode=True), encoding="utf-8")
            self.assertIn("plan keeper", path.read_text(encoding="utf-8"))
            code, out, err = call_main("--project", str(root), "brief", "check")
            self.assertEqual((code, err), (0, ""), out)
            self.assertIn("no problem", out)
            self.assertEqual(set(spec) & {"keeper_confirms", "keeper_open"}, {"keeper_confirms", "keeper_open"})

    def test_the_cli_checks_and_builds_the_sample(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "p"
            shutil.copytree(self.root, root)
            code, out, err = call_main("--project", str(root), "brief", "check")
            self.assertEqual((code, err), (0, ""), out)
            self.assertIn("abstract 245 words, 4 references, 16 figures, 4 key quantities, 4 decisions, 19 parameters; no problem", out)
            code, out, err = call_main("--project", str(root), "brief", "build")
            self.assertEqual(code, 0, err)
            self.assertIn("wrote viz/out/brief.pdf (8 pages, 16 figures; 4 references, 4 decisions, 19 parameters; overfull boxes: 0)", out)
            self._assert_matches_sample(root / "viz" / "out" / "brief.pdf")
            self.assertTrue((root / "viz" / "out" / "brief.tex").is_file() and len(list((root / "viz" / "out" / "brief").glob("*.pdf"))) == 16)
            status = (root / "viz" / "out" / "STATUS.md").read_text(encoding="utf-8")
            self.assertIn("the brief, `viz/out/brief.pdf`", status)  # the status page links the brief


class EdgeTests(BriefCase):
    def with_abstract(self, n: int) -> dict:
        spec = self.spec()
        words = spec["abstract"].split()
        keep = [w for w in words if not CITE_WORD.match(w)]
        cites = [w for w in words if CITE_WORD.match(w)]
        body = (keep + ["word"] * n)[:n - len(cites)] if n >= len(cites) else keep[:n]
        spec["abstract"] = " ".join(body + cites)
        self.assertEqual(brief.abstract_words(spec["abstract"]), n)
        return spec

    def test_the_abstract_at_149_150_300_and_301_words_R3(self):
        for n, bad in ((149, True), (150, False), (300, False), (301, True)):
            probs = [p for p in self.problems(self.with_abstract(n)) if p.startswith("abstract:")]
            self.assertEqual(bool(probs), bad, (n, probs))
            if bad:
                self.assertEqual(probs, [f"abstract: {n} words; an abstract has 150 to 300"])

    def test_a_citation_counts_as_one_word_R3(self):
        self.assertEqual(brief.abstract_words("one [@toy_note] two  three"), 4)

    def kqs_of(self, n: int) -> dict:
        spec = self.spec()
        ids = [p.id for p in self.watch if p.id not in ("hidden_value",)][:n]
        spec["key_quantities"] = [{"id": pid, "why": "A toy reason.", "figure": bars_figure("x", **{}) | {"id": None}} for pid in ids]
        for q in spec["key_quantities"]:
            del q["figure"]["id"]
        return spec

    def test_the_key_quantities_at_0_1_12_and_13_R7(self):
        for n, bad in ((0, True), (1, False), (12, False), (13, True)):
            probs = [p for p in self.problems(self.kqs_of(n)) if p.startswith("key_quantities:")]
            self.assertEqual(bool(probs), bad, (n, probs))
            if bad:
                self.assertEqual(probs, [f"key_quantities: {n} key quantities; 1 to 12 are asked"])

    def test_the_target_at_16_and_17_figures_and_another_part_at_3_and_4_R5(self):
        for n, bad in ((16, False), (17, True)):
            spec = self.spec()
            target = self.part(spec, "target")
            target["figures"] = [bars_figure(f"t{i}", shows=["efficiency"]) for i in range(n)]
            for k in list(target["observables"]):
                if k != "efficiency":
                    del target["observables"][k]
            probs = [p for p in self.problems(spec) if p.startswith("parts.target:")]
            self.assertEqual(bool(probs), bad, (n, probs))
            if bad:
                self.assertEqual(probs, ["parts.target: 17 figures (one to 16)"])
        for n, bad in ((3, False), (4, True)):
            spec = self.spec()
            self.part(spec, "purpose")["figures"] = [bars_figure(f"p{i}") for i in range(n)]
            probs = [p for p in self.problems(spec) if p.startswith("parts.purpose:")]
            self.assertEqual(bool(probs), bad, (n, probs))
            if bad:
                self.assertEqual(probs, ["parts.purpose: 4 figures (one to 3)"])

    def test_a_part_with_no_figure_is_refused(self):
        spec = self.spec()
        self.part(spec, "purpose")["figures"] = []
        self.assertProblem(spec, "parts.purpose: 0 figures (one to 3)")


CITE_WORD = re.compile(r"^\[@[A-Za-z0-9_.\-]+\]$")


class ReferenceTests(BriefCase):
    def test_an_unknown_citation_is_refused_R4(self):
        spec = self.spec()
        spec["abstract"] += " More [@nobody_has_this]."
        self.assertProblem(spec, "citation [@nobody_has_this]: 'nobody_has_this' is not an entry of references")

    def test_a_reference_that_is_never_cited_is_refused_R4(self):
        spec = self.spec()
        spec["references"]["unused"] = {"type": "document", "path": "docs/open-points.md", "what": "a document nobody cites"}
        self.assertProblem(spec, "references.unused: never cited")

    def test_a_reference_cited_only_by_a_figure_or_a_part_is_cited(self):
        spec = self.spec()
        spec["references"]["only_from"] = {"type": "article", "authors": "a", "title": "t", "year": 2026, "report": "r", "pdf": "docs/toy-reference.pdf"}
        self.fig(spec, "spectrum_cut")["from"] = "only_from"  # cited by `from`, not by a text; toy_note is still cited by the texts
        self.assertEqual([p for p in self.problems(spec) if "never cited" in p], [])
        spec2 = self.spec()
        spec2["references"]["by_part"] = {"type": "article", "authors": "a", "title": "t", "year": 2026, "report": "r"}
        spec2["parameters"]["sel_eff"]["expectation"] = {"by": "article", "ref": "by_part", "where": "Table I"}
        self.assertEqual([p for p in self.problems(spec2) if "never cited" in p], [])

    def test_an_article_without_a_year_is_refused_R4(self):
        spec = self.spec()
        del spec["references"]["toy_note"]["year"]
        self.assertProblem(spec, "references.toy_note: article needs year")

    def test_an_article_with_none_of_journal_arxiv_doi_report_is_refused_R4(self):
        spec = self.spec()
        del spec["references"]["toy_note"]["report"]
        self.assertProblem(spec, "references.toy_note: article needs at least one of journal, arxiv, doi, report")
        spec["references"]["toy_note"]["arxiv"] = "2601.00001"  # any one of them is enough
        self.assertNoProblemWith(spec, "needs at least one")

    def test_a_data_entry_needs_its_title_a_record_and_a_local_copy_and_a_document_its_path_and_what_R4(self):
        spec = self.spec()
        del spec["references"]["toy_tables"]["record"]
        del spec["references"]["toy_tables"]["dir"]
        del spec["references"]["open_points"]["what"]
        probs = self.problems(spec)
        for needle in ("references.toy_tables: data needs at least one of record, doi, url", "references.toy_tables: data needs at least one of file, dir",
                       "references.open_points: document needs what"):
            self.assertTrue(any(needle in p for p in probs), (needle, probs))

    def test_an_unknown_type_is_refused(self):
        spec = self.spec()
        spec["references"]["steps"]["type"] = "blog"
        self.assertProblem(spec, "references.steps: type 'blog' is none of article, data, document")

    def test_a_reference_file_that_does_not_exist_is_refused_R4(self):
        spec = self.spec()
        spec["references"]["toy_note"]["pdf"] = "docs/not-there.pdf"
        self.assertProblem(spec, "references.toy_note: the file docs/not-there.pdf (pdf) does not exist")
        spec = self.spec()
        spec["references"]["toy_tables"]["dir"] = "docs/not-a-folder"
        self.assertProblem(spec, "references.toy_tables: the folder docs/not-a-folder (dir) does not exist")

    def test_a_reference_file_that_is_a_declared_product_is_refused_R4(self):
        spec = self.spec()
        spec["references"]["open_points"]["path"] = "work/scalars.json"
        self.assertProblem(spec, "references.open_points: work/scalars.json (path) is the file of the declared product scalars")

    def test_a_reference_under_a_forbidden_root_is_refused_R4(self):
        spec = self.spec()
        spec["references"]["toy_note"]["pdf"] = str(forbid(self) / "x.pdf")
        self.assertTrue(any("vizkit-forbidden-" in p for p in self.problems(spec)))

    def test_a_reference_entry_must_be_a_mapping_and_a_brief_needs_references(self):
        spec = self.spec()
        spec["references"]["steps"] = "a string"
        self.assertProblem(spec, "references.steps: an entry is a mapping")
        spec = self.spec()
        spec["references"] = {}
        self.assertEqual(self.problems(spec)[0], "references: the brief has no references (a mapping of keys to entries)")

    def test_the_numbers_follow_the_order_of_first_citation_R4(self):
        cites = brief.Cites()
        self.assertEqual(cites.sub("first [@b], then [@a] and [@b] again, then [@c]"), "first [1], then [2] and [1] again, then [3]")
        self.assertEqual(cites.order, {"b": 1, "a": 2, "c": 3})


class FigureTests(BriefCase):
    def test_a_figure_source_that_cites_nothing_is_refused_R4(self):
        spec = self.spec()
        self.fig(spec, "efficiency")["source"] = "the note's Table I"
        self.assertProblem(spec, "figure efficiency: the source cites no reference ([@key])")

    def test_drawn_is_allowed_only_for_a_ring_or_a_tree_R4(self):
        spec = self.spec()
        self.assertEqual([p for p in self.problems(spec) if "source" in p], [])  # the sample's ring and trees begin drawn:
        self.fig(spec, "efficiency")["source"] = "drawn: the author's words"
        self.assertProblem(spec, "figure efficiency: the source cites no reference ([@key])")
        spec = self.spec()
        self.fig(spec, "stations")["source"] = "the author's words"
        self.assertProblem(spec, "figure stations: the source cites no reference ([@key]) and does not begin drawn:")

    def test_a_figure_needs_a_caption_and_a_source_and_a_known_kind_and_width(self):
        spec = self.spec()
        f = self.fig(spec, "efficiency")
        f["caption"], f["source"], f["width"] = "", "", "wide"
        probs = self.problems(spec)
        for needle in ("figure efficiency: no caption", "figure efficiency: no source", "figure efficiency: width 'wide' is none of full, half, third"):
            self.assertTrue(any(needle in p for p in probs), (needle, probs))
        spec = self.spec()
        self.fig(spec, "efficiency")["kind"] = "pie"
        self.assertProblem(spec, "figure efficiency: unknown kind pie")

    def test_a_figure_id_may_not_repeat_and_a_from_must_be_a_reference(self):
        spec = self.spec()
        self.fig(spec, "events")["id"] = "efficiency"
        self.assertProblem(spec, "figure id efficiency appears twice")
        spec = self.spec()
        self.fig(spec, "spectrum_cut")["from"] = "nobody"
        self.assertProblem(spec, "figure spectrum_cut: from 'nobody' is not an entry of references")

    def test_a_crop_is_cut_from_an_article_and_points_are_read_from_data_or_an_article(self):
        spec = self.spec()
        self.fig(spec, "spectrum_cut")["from"] = "toy_tables"
        self.assertProblem(spec, "figure spectrum_cut: a crop is cut from an article, and toy_tables is a data")
        spec = self.spec()
        self.fig(spec, "spectrum_p1")["from"] = "steps"
        self.assertProblem(spec, "figure spectrum_p1: points are read from a data or article reference, and steps is a document")

    def test_the_checks_of_the_primer_figures_stay(self):
        spec = self.spec()
        self.fig(spec, "efficiency")["series"][0]["values"] = [1]
        self.assertProblem(spec, "figure efficiency: series 'toy simulation' has 1 values for 3 groups")
        spec = self.spec()
        self.fig(spec, "spectrum_cut")["box_pt"] = [0, 0, 700, 100]
        self.assertProblem(spec, "figure spectrum_cut: the box [0, 0, 700, 100] is not on the page")
        spec = self.spec()
        self.fig(spec, "road")["names"]["s9"] = "a step that is not in the ledger"
        self.assertProblem(spec, "'s9', which is not a step of the steps ledger")
        spec = self.spec()
        del self.fig(spec, "outcomes")["branches"]
        self.assertProblem(spec, "figure outcomes: a tree figure needs branches")

    def test_a_figure_that_names_a_sealed_product_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = copy_example(Path(tmp) / "p")
            with (root / "viz" / "products.yaml").open("a", encoding="utf-8") as fh:
                fh.write("- id: hidden_counts\n  stage: measurement\n  produced_by: measure\n  role: product\n  path: hidden_counts.csv\n  format: csv\n  sealed:\n    until_step: s6\n")
            project, products, watch = load_all(root)
            spec = yaml.safe_load((root / "viz" / "brief.yaml").read_text(encoding="utf-8"))
            self.fig(spec, "efficiency")["caption"] = "How the hidden_counts compare."
            probs = brief.problems(project, products, watch, spec, measure=False)
            self.assertTrue(any("figure efficiency: names the sealed product hidden_counts" in p for p in probs), probs)

    def test_the_layout_puts_halves_two_in_a_row_thirds_three_and_a_road_alone_R5(self):
        def f(w):
            return brief.Fig(w, {}, "bars", "target", None, 1, w, brief.WIDTH_MM[w])
        names = lambda rows: [[x.id for x in r] for r in brief.rows_of(rows)]  # noqa: E731
        self.assertEqual(names([f("half"), f("half"), f("half")]), [["half", "half"], ["half"]])
        self.assertEqual(names([f("third")] * 4), [["third"] * 3, ["third"]])
        self.assertEqual(names([f("full"), f("half"), f("third"), f("third")]), [["full"], ["half", "third"], ["third"]])
        self.assertEqual(names([f("half"), f("full")]), [["half"], ["full"]])
        spec = self.spec()
        self.fig(spec, "road")["width"] = "third"
        self.assertEqual([x.wname for x in brief.placed(spec) if x.kind == "road"], ["full"])  # a road is always full
        self.assertEqual(brief.width_name({"kind": "bars"}), "half")  # the default

    def test_the_figures_are_numbered_through_the_document_parts_first_then_the_key_quantities(self):
        placed = brief.placed(self.spec())
        self.assertEqual([x.number for x in placed], list(range(1, 17)))
        self.assertEqual([x.part for x in placed][:2], ["about", "about"])
        self.assertEqual([x.id for x in placed][-4:], ["kq_calib_offset", "kq_peak_width", "kq_spectrum", "kq_sel_eff"])


class TargetTests(BriefCase):
    def test_a_target_with_no_observable_is_refused_R5(self):
        spec = self.spec()
        del self.part(spec, "target")["observables"]
        self.assertProblem(spec, "parts.target: the target lists no observable")

    def test_an_observable_that_no_figure_shows_is_refused_R5(self):
        spec = self.spec()
        self.part(spec, "target")["observables"]["lonely"] = "an observable no figure shows"
        self.assertProblem(spec, "parts.target.observables.lonely: no figure shows it")

    def test_shows_that_names_an_unknown_observable_is_refused_R5(self):
        spec = self.spec()
        self.fig(spec, "efficiency")["shows"] = ["efficiency", "nothing_like_it"]
        self.assertProblem(spec, "figure efficiency: shows 'nothing_like_it', which is not an observable of the target")

    def test_shows_outside_the_target_is_refused_R5(self):
        spec = self.spec()
        self.fig(spec, "stations")["shows"] = ["efficiency"]
        self.assertProblem(spec, "figure stations: shows belongs to the target only")

    def test_a_target_figure_without_shows_is_refused_R5(self):
        spec = self.spec()
        del self.fig(spec, "events")["shows"]
        self.assertProblem(spec, "figure events: no shows")


class PointsTests(BriefCase):
    def points(self, **change) -> dict:
        spec = self.spec()
        f = self.fig(spec, "peak_width")
        f.update(change)
        return spec

    def test_the_sample_reads_its_points_from_the_csv_files_R6(self):
        spec = self.spec()
        data, probs = brief.points_data(self.project, spec, self.fig(spec, "peak_width"))
        self.assertEqual(probs, [])
        self.assertEqual(data["x"], [1.0, 2.0, 3.0])
        self.assertEqual(data["series"][0]["y"], [1.0, 1.05, 0.98])
        self.assertEqual((data["series"][0]["lo"], data["series"][0]["hi"]), ([0.03, 0.04, 0.03], [0.03, 0.05, 0.04]))  # asymmetric errors, from two columns

    def test_the_numbers_may_be_written_in_the_spec_R6(self):
        f = {"id": "w", "kind": "points", "from": "toy_tables", "x": [1, 2, 3], "series": [{"name": "w", "y": [1.0, 1.1, 0.9], "yerr": [0.1, 0.1, 0.1], "style": "line"}],
             "caption": "c", "source": "[@toy_tables]"}
        data, probs = brief.points_data(self.project, self.spec(), f)
        self.assertEqual(probs, [])
        self.assertEqual(data["series"][0]["lo"], [0.1, 0.1, 0.1])

    def test_a_file_without_the_named_column_is_refused_R6(self):
        spec = self.spec()
        self.fig(spec, "peak_width")["series"][0]["y"] = "no_such_column"
        self.assertProblem(spec, "figure peak_width: the file table3_peak.csv has no column 'no_such_column' (it has period, position")

    def test_series_of_unequal_length_are_refused_R6(self):
        spec = self.spec()
        self.fig(spec, "peak_width")["series"][0]["y"] = [1.0, 1.1]
        self.assertProblem(spec, "figure peak_width: series 'width': y has 2 values for 3 x values")
        spec = self.spec()
        self.fig(spec, "peak_width")["series"][0]["yerr"] = [0.1]
        self.assertProblem(spec, "figure peak_width: series 'width': yerr has 1 values for 3 x values")

    def test_a_file_that_does_not_exist_or_lies_outside_the_reference_is_refused_R6(self):
        spec = self.spec()
        self.fig(spec, "peak_width")["file"] = "missing.csv"
        self.assertProblem(spec, "figure peak_width: the file missing.csv does not exist")
        spec = self.spec()
        self.fig(spec, "peak_width")["file"] = "../open-points.md"
        self.assertProblem(spec, "figure peak_width: the file ../open-points.md lies outside the reference's dir docs/hepdata")
        spec = self.spec()
        self.fig(spec, "peak_width")["file"] = "table3_peak.csv"
        self.fig(spec, "peak_width")["from"] = "toy_note"  # an article has no file or dir
        self.assertProblem(spec, "has no file or dir, so a figure cannot read the file table3_peak.csv from it")

    def test_a_number_that_is_not_finite_or_not_a_number_is_refused_R6(self):
        spec = self.spec()
        self.fig(spec, "peak_width")["x"] = [1, float("nan"), 3]
        self.assertProblem(spec, "figure peak_width: x: a number that is not finite")
        spec = self.spec()
        self.fig(spec, "peak_width")["series"][0]["y"] = [1, "abc", 3]
        self.assertProblem(spec, "figure peak_width: series 'width': y: 'abc' is not a number")

    def test_no_series_is_refused_R6(self):
        spec = self.spec()
        self.fig(spec, "peak_width")["series"] = []
        probs = self.problems(spec)
        self.assertTrue(any("a points figure needs series" in p for p in probs), probs)

    def test_a_column_name_needs_a_file_and_a_style_is_points_or_line(self):
        spec = self.spec()
        f = self.fig(spec, "peak_width")
        del f["file"]
        self.assertProblem(spec, "figure peak_width: 'period' names a column, but the figure has no file")
        spec = self.spec()
        self.fig(spec, "peak_width")["series"][0]["style"] = "bars"
        self.assertProblem(spec, "figure peak_width: series 'width': style 'bars' is neither points nor line")

    def test_a_points_figure_is_drawn_with_both_styles(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = self.spec()
            f = self.fig(spec, "peak_width")
            f["series"].append({"name": "again", "y": [1.0, 1.0, 1.0], "yerr": [0.1, 0.1, 0.1], "style": "line"})
            f["logy"] = True
            data, probs = brief.points_data(self.project, spec, f)
            self.assertEqual(probs, [])
            out = Path(tmp) / "p.pdf"
            brief.draw_points(f, data, 56.0, 50.0, out)
            self.assertTrue(out.stat().st_size > 1000)


class KeyQuantityTests(BriefCase):
    def test_a_key_quantity_that_is_not_in_the_watch_list_is_refused_R7(self):
        spec = self.spec()
        self.kq(spec, "sel_eff")["id"] = "not_a_parameter"
        self.assertProblem(spec, "key_quantities.not_a_parameter: 'not_a_parameter' is not a parameter of both the watch list and parameters")

    def test_a_key_quantity_that_is_in_the_watch_list_but_not_in_parameters_is_refused_R7(self):
        spec = self.spec()
        del spec["parameters"]["sel_eff"]
        self.assertProblem(spec, "key_quantities.sel_eff: 'sel_eff' is not a parameter of both the watch list and parameters")

    def test_the_same_key_quantity_twice_is_refused_R7(self):
        spec = self.spec()
        spec["key_quantities"].append(copy.deepcopy(self.kq(spec, "sel_eff")))
        self.assertProblem(spec, "key_quantities.sel_eff: appears twice")

    def test_a_decision_with_no_typical_quantity_is_refused_R7(self):
        spec = self.spec()
        spec["key_quantities"] = [q for q in spec["key_quantities"] if q["id"] in ("calib_offset", "sel_eff")]  # D1 and D2 are covered, D3 is not
        probs = self.problems(spec)
        self.assertTrue(any(p.startswith("decisions.D3: sets a part of 16 quantities and none of them is a key quantity") for p in probs), probs)
        self.assertFalse([p for p in probs if p.startswith("decisions.D1") or p.startswith("decisions.D2")])

    def test_a_general_decision_needs_no_key_quantity_and_an_all_sealed_decision_neither_R7(self):
        spec = self.spec()
        self.assertFalse([p for p in self.problems(spec) if "decisions.D4" in p])  # D4 is general
        # the decision whose quantities are all sealed: see the sealed case below

    def test_kind_viz_before_any_build_is_refused_R7(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = copy_example(Path(tmp) / "p")  # no build: viz/out/figures does not exist
            project, products, watch = load_all(root)
            spec = yaml.safe_load((root / "viz" / "brief.yaml").read_text(encoding="utf-8"))
            probs = brief.problems(project, products, watch, spec, measure=False)
            self.assertIn("key_quantities.calib_offset: no built figure F2-calib_offset: build first (KICKOFF step 6), or draw it from a reference", probs)
            self.assertEqual(len([p for p in probs if "no built figure" in p]), 3)
            code, out, err = call_main("--project", str(root), "brief", "build")
            self.assertEqual(code, 1)
            self.assertIn("PROBLEM: key_quantities.calib_offset: no built figure F2-calib_offset: build first (KICKOFF step 6), or draw it from a reference", out)
            self.assertFalse((root / "viz" / "out" / "brief.pdf").exists())  # nothing was written

    def test_kind_viz_of_a_sealed_parameter_is_refused_R7(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = copy_example(Path(tmp) / "p")
            with (root / "viz" / "products.yaml").open("a", encoding="utf-8") as fh:
                fh.write("- id: hidden_counts\n  stage: measurement\n  produced_by: measure\n  role: product\n  path: hidden_counts.json\n  format: json\n  sealed:\n    until_step: s6\n")
            with (root / "viz" / "watch.yaml").open("a", encoding="utf-8") as fh:
                fh.write("- id: hidden_value\n  name: a hidden value\n  form: scalar\n  how:\n    reader: json\n    source: hidden_counts.json\n    value: x.value\n    unc: x.unc\n"
                         "  uncertainty: from the file\n  why_it_matters: a toy sealed value\n  expectation:\n    kind: band\n    lo: 0\n    hi: 1\n    source: toy\n    set_by: toy\n"
                         "    approved_by: n/a\n    set_on: 2026-11-10\n  significance:\n    nsigma: 3\n")
            project, products, watch = load_all(root)
            spec = yaml.safe_load((root / "viz" / "brief.yaml").read_text(encoding="utf-8"))
            spec["parameters"]["hidden_value"] = {"topic": "measurements", "what": "a value that is not looked at yet", "expectation": "D3", "rule": "D1", "action": "D2", "sealed": True}
            spec["key_quantities"].append({"id": "hidden_value", "why": "A toy reason.", "figure": {"kind": "viz", "figure": "F2-hidden_value", "caption": "A sealed value."}})
            probs = brief.problems(project, products, watch, spec, measure=False)
            self.assertIn("key_quantities.hidden_value: sealed: no value of it is shown before its step", probs)
            # a decision whose quantities are all sealed needs no key quantity of its own (R7)
            spec["decisions"].append({"id": "D6", "title": "t", "what": "w", "propose": ["p"], "why": "y", "if_no": "n", "rule": "a rule for the sealed value only"})
            spec["parameters"]["hidden_value"]["rule"] = "D6"
            self.assertEqual([p for p in brief.problems(project, products, watch, spec, measure=False) if "D6" in p], [])
            spec["parameters"]["hidden_value"]["rule"] = "D1"
            spec["decisions"].pop()
            # a sealed quantity drawn from a reference is refused too: no value of it is shown
            spec["key_quantities"][-1]["figure"] = {"kind": "bars", "ylabel": "x", "groups": ["a"], "series": [{"name": "s", "values": [1]}], "caption": "c", "source": "[@toy_note]"}
            self.assertIn("key_quantities.hidden_value: sealed: no value of it is shown before its step", brief.problems(project, products, watch, spec, measure=False))

    def test_a_decision_that_sets_a_part_of_a_quantity_that_is_no_key_quantity_is_refused_R7(self):
        spec = self.spec()
        spec["decisions"].append({"id": "D5", "title": "t", "what": "w", "propose": ["p"], "why": "y", "if_no": "n", "action": "a sealed action"})
        # the toy example has no sealed quantity, so D5 on a normal one that is no key quantity must be refused: that shows the rule runs
        spec["parameters"]["fit_corr"]["action"] = "D5"
        self.assertProblem(spec, "decisions.D5: sets a part of 1 quantity and none of them is a key quantity")

    def test_a_viz_figure_that_viz_does_not_list_for_that_parameter_is_refused_R7(self):
        spec = self.spec()
        self.kq(spec, "calib_offset")["figure"]["figure"] = "F2-sel_eff"
        self.assertProblem(spec, "key_quantities.calib_offset: F2-sel_eff is not a figure that viz lists for calib_offset (F1-calib, ")

    def test_a_viz_figure_needs_its_card_a_name_and_a_caption(self):
        spec = self.spec()
        del self.kq(spec, "calib_offset")["figure"]["figure"]
        self.assertProblem(spec, "key_quantities.calib_offset: a viz figure names the figure (figure: <id>)")
        spec = self.spec()
        del self.kq(spec, "calib_offset")["figure"]["caption"]
        self.assertProblem(spec, "key_quantities.calib_offset: no caption")
        spec = self.spec()
        del self.kq(spec, "calib_offset")["why"]
        self.assertProblem(spec, "key_quantities.calib_offset: no why")

    def test_the_source_line_of_a_viz_figure_names_its_iteration_and_date(self):
        self.assertEqual(brief.viz_source(self.project, "F2-calib_offset"), "viz, iteration it1, built 2026-11-26")

    def test_the_how_to_read_paragraph_appears_in_the_sample_text_R13_1(self):
        sample_words = " ".join(text_of(SAMPLE_PDF).replace("’", "'").split())
        self.assertIn("How to read these pictures. Each is viz's own figure of the quantity, from its record of iteration it1 "
                      "(one run of the project's pipeline, built 2026-11-26). The point, or the curve, is the measured value with its "
                      "uncertainty. The shaded band is the expectation that the watch list holds for it, proposed or approved. "
                      "The words at the top right are viz's verdict at that run; watch means not judged, because no rule is set yet. "
                      "d is how far the value is from the expectation, counted in the tolerance that the watch list allows: below 1 is inside the band, above 1 outside.",
                      sample_words)

    def test_the_how_to_read_paragraph_is_omitted_without_a_viz_figure_R13_1(self):
        spec = self.spec()
        for q in spec["key_quantities"]:
            if q["figure"]["kind"] == "viz":
                q["figure"] = {"kind": "ruler", "axis": "a", "range": [0, 1], "caption": "c", "source": "[@toy_note]"}
        tex = brief.render(self.project, spec, "brief")
        self.assertNotIn("How to read these pictures", tex)


class DecisionTests(BriefCase):
    def test_the_checks_of_the_decisions_file_run_on_the_brief_R1(self):
        spec = self.spec()
        del spec["parameters"]["sel_eff"]
        del spec["key_quantities"][-1]
        self.assertProblem(spec, "parameter sel_eff of the watch list is not in the file")
        spec = self.spec()
        spec["parameters"]["calib_offset"]["expectation"] = "watch"
        self.assertProblem(spec, "parameter calib_offset, expectation: is watch, but the watch list gives calib_offset an expectation of kind reference")

    def test_a_part_set_by_an_article_names_its_reference_R1(self):
        spec = self.spec()
        spec["parameters"]["sel_eff"]["expectation"] = {"by": "article", "where": "Table I"}
        self.assertProblem(spec, "parameter sel_eff, expectation: an article part names the article and the figure, table or section (ref, where)")
        spec = self.spec()
        spec["parameters"]["sel_eff"]["expectation"] = {"by": "article", "ref": "nobody", "where": "Table I"}
        self.assertProblem(spec, "parameter sel_eff, expectation: ref 'nobody' is not an entry of references")

    def test_a_project_quote_is_found_in_its_file_R1(self):
        spec = self.spec()
        spec["parameters"]["calib_offset"]["expectation"]["quote"] = "words that the open points do not hold"
        self.assertProblem(spec, "the quote is not in docs/open-points.md")

    def test_answers_are_read_from_the_brief_and_an_unknown_id_is_refused_R1(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = copy_example(Path(tmp) / "p")
            (root / "viz" / "decisions.yaml").unlink(missing_ok=True)  # only the brief holds the decisions (the example has no decisions.yaml since step 6-0-5)
            code, out, err = call_main("--project", str(root), "decisions", "answer", "D1: yes", "D4: keep them")
            self.assertEqual((code, err), (0, ""), out)
            code, out, err = call_main("--project", str(root), "decisions", "status")
            self.assertEqual(code, 0)
            self.assertIn("2 of 4 answered", out)
            code, out, err = call_main("--project", str(root), "decisions", "answer", "D9: yes")
            self.assertEqual(code, 1)
            self.assertIn("'D9' is not a decision of viz/brief.yaml (decisions: D1, D2, D3, D4)", err)
            lines = (root / "viz" / "ledger" / "decisions.jsonl").read_text(encoding="utf-8").strip().split("\n")
            self.assertEqual(len(lines), 2)  # nothing was written for the refused one


class LengthTests(BriefCase):
    LONG = " ".join(["word"] * 120)

    def test_a_lead_of_six_lines_is_refused_and_five_is_not_R1(self):
        spec = self.spec()
        self.part(spec, "about")["lead"] = " ".join(["word"] * 150)
        probs = brief.problems(self.project, self.products, self.watch, spec)
        self.assertTrue(any(p.startswith("the lead of part about is ") and p.endswith("lines long (at most 5)") for p in probs), probs)
        self.assertEqual(brief.length_problems({"lead:about": 5, "caption:x": 4, "why:y": 2}), [])
        self.assertEqual(brief.length_problems({"lead:about": 6}), ["the lead of part about is 6 lines long (at most 5)"])

    def test_a_caption_of_five_lines_is_refused_R7(self):
        spec = self.spec()
        self.fig(spec, "efficiency")["caption"] = self.LONG
        self.assertTrue(any(p.startswith("the caption of figure efficiency is ") and p.endswith("lines long (at most 4)") for p in self.problems(spec, True)))
        self.assertEqual(brief.length_problems({"caption:x": 5}), ["the caption of figure x is 5 lines long (at most 4)"])

    def test_a_why_of_three_lines_is_refused_R7(self):
        spec = self.spec()
        self.kq(spec, "sel_eff")["why"] = self.LONG
        self.assertTrue(any(p.startswith("the why of sel_eff is ") and p.endswith("lines long (at most 2)") for p in self.problems(spec, True)))
        self.assertEqual(brief.length_problems({"why:x": 3}), ["the why of x is 3 lines long (at most 2)"])

    def test_the_lengths_are_not_measured_when_something_else_is_wrong(self):
        spec = self.spec()
        spec["abstract"] = "short"
        probs = self.problems(spec, True)
        self.assertEqual(len(probs), 1)  # the abstract only: no xelatex run was spent on the lengths


class DraftTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="vizkit-brief-draft-"))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.root = copy_example(self.tmp / "p")
        (self.root / "viz" / "brief.yaml").unlink()
        (self.root / "viz" / "primer.yaml").unlink(missing_ok=True)  # the example has neither since step 6-0-5
        (self.root / "viz" / "decisions.yaml").unlink(missing_ok=True)
        env = mock.patch.dict(os.environ, {"VIZ_NOW": NOW})
        env.start()
        self.addCleanup(env.stop)

    def test_the_draft_has_every_parameter_the_road_and_nothing_filled_in_R1(self):
        code, out, err = call_main("--project", str(self.root), "brief", "inventory", "--refs", str(self.root / "docs"))
        self.assertEqual((code, err), (0, ""), out)
        self.assertTrue((self.root / "viz" / "brief" / "inventory" / "synthetic-files.tsv").is_file())  # into viz/brief/inventory/
        code, out, err = call_main("--project", str(self.root), "brief", "draft")
        self.assertEqual((code, err), (0, ""), out)
        spec = yaml.safe_load((self.root / "viz" / "brief.yaml").read_text(encoding="utf-8"))
        project, products, watch = load_all(self.root)
        self.assertEqual(list(spec["parameters"]), [p.id for p in watch])
        self.assertEqual(spec["parameters"]["raw_events"]["expectation"], "watch")  # a watch-kind parameter is watch in all three parts
        self.assertEqual(spec["parameters"]["calib_offset"]["expectation"], "TODO")
        road = next(f for p in spec["parts"] for f in p["figures"] if f["kind"] == "road")
        self.assertEqual(list(road["names"]), [f"s{i}" for i in range(7)])
        self.assertEqual([p["id"] for p in spec["parts"]], list(brief.PARTS))
        self.assertIn("toy_reference", spec["references"])  # from the inventory
        code, out, err = call_main("--project", str(self.root), "brief", "check")
        self.assertEqual(code, 1)
        self.assertIn("PROBLEM: title: TODO is still there", out)
        self.assertIn("PROBLEM: abstract: TODO is still there", out)

    def test_the_draft_never_overwrites_a_file_R1(self):
        self.assertEqual(call_main("--project", str(self.root), "brief", "draft")[0], 0)
        before = (self.root / "viz" / "brief.yaml").read_bytes()
        code, out, err = call_main("--project", str(self.root), "brief", "draft")
        self.assertEqual(code, 1)
        self.assertIn("exists: viz brief draft never overwrites a file", err)
        self.assertEqual((self.root / "viz" / "brief.yaml").read_bytes(), before)

    def test_a_sealed_parameter_is_marked_sealed_in_the_draft(self):
        with (self.root / "viz" / "products.yaml").open("a", encoding="utf-8") as fh:
            fh.write("- id: hidden_counts\n  stage: measurement\n  produced_by: measure\n  role: product\n  path: hidden_counts.json\n  format: json\n  sealed:\n    until_step: s6\n")
        with (self.root / "viz" / "watch.yaml").open("a", encoding="utf-8") as fh:
            fh.write("- id: hidden_value\n  name: a hidden value\n  form: scalar\n  how:\n    reader: json\n    source: hidden_counts.json\n    value: x.value\n    unc: x.unc\n"
                     "  uncertainty: from the file\n  why_it_matters: a toy sealed value\n  expectation:\n    kind: band\n    lo: 0\n    hi: 1\n    source: toy\n    set_by: toy\n"
                     "    approved_by: n/a\n    set_on: 2026-11-10\n  significance:\n    nsigma: 3\n")
        self.assertEqual(call_main("--project", str(self.root), "brief", "draft")[0], 0)
        spec = yaml.safe_load((self.root / "viz" / "brief.yaml").read_text(encoding="utf-8"))
        self.assertIs(spec["parameters"]["hidden_value"].get("sealed"), True)
        self.assertNotIn("sealed", spec["parameters"]["sel_eff"])


class GuardTests(BriefCase):
    def test_the_brief_is_refused_until_the_products_and_their_seals_are_declared_R3_1(self):
        expected = ["no product is declared in viz/products.yaml: declare the products and their seals first (docs/ADOPTING.md, item 4)"]
        self.assertEqual(brief.problems(self.project, [], self.watch, self.spec()), expected)
        self.assertEqual(brief.problems(self.project, [], self.watch, self.spec(), measure=False), expected)

    def test_a_todo_anywhere_is_the_only_thing_reported(self):
        spec = self.spec()
        self.fig(spec, "efficiency")["caption"] = "TODO"
        spec["abstract"] = "short"
        probs = self.problems(spec)
        self.assertEqual(probs, ["parts[1].figures[1].caption: TODO is still there"])  # nothing else is reported while a TODO is left

    def test_a_build_with_a_problem_writes_nothing_and_the_cli_prints_every_problem_R1(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "p"
            shutil.copytree(self.root, root)
            bad = yaml.safe_load((root / "viz" / "brief.yaml").read_text(encoding="utf-8"))
            bad["abstract"] = "short"
            (root / "viz" / "brief.yaml").write_text(yaml.safe_dump(bad, sort_keys=False, allow_unicode=True), encoding="utf-8")
            code, out, err = call_main("--project", str(root), "brief", "build")
            self.assertEqual(code, 1)
            self.assertIn("PROBLEM: abstract: 1 words; an abstract has 150 to 300", out)
            self.assertFalse((root / "viz" / "out" / "brief.pdf").exists())
            with self.assertRaises(Refused):
                brief.build(Project(root).load(), *load_all(root)[1:])

    def test_check_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "p"
            shutil.copytree(self.root, root)
            def listing():
                return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() and "history" not in p.parts)
            before = listing()
            self.assertEqual(call_main("--project", str(root), "brief", "check")[0], 0)
            self.assertEqual(listing(), before)

    def test_a_missing_brief_names_the_draft_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = copy_example(Path(tmp) / "p")
            (root / "viz" / "brief.yaml").unlink()
            code, out, err = call_main("--project", str(root), "brief", "check")
            self.assertEqual(code, 1)
            self.assertIn("viz/brief.yaml does not exist (viz brief draft writes a skeleton)", err)


from vizkit.project import Project  # noqa: E402  (used by GuardTests)


if __name__ == "__main__":
    unittest.main()
