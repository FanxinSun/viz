"""``viz decisions`` (steps 6-0-2 and 6-0-4): the file's checks against the watch list, the PDF, the user's answers. Every check has a negative case. The tests
work on copies of the synthetic project (its toy decisions file is the sample); nothing is written in the repository."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import yaml

from common import SYNTHETIC, TempCase, call_main, forbid, load_all
from vizkit import decisions
from vizkit.errors import Refused


def text_of(pdf: Path) -> str:
    return subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True, check=True).stdout


class DecCase(TempCase):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "proj"
        shutil.copytree(SYNTHETIC, self.root, ignore=shutil.ignore_patterns("__pycache__", "work", "out"))
        shutil.copy(Path(__file__).resolve().parent / "fixtures" / "decisions.yaml", self.root / "viz" / "decisions.yaml")  # step 6-0-5 moved the sample decisions spec here (check and build are retired; the library stays tested)
        env = mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-11T09:00:00"})
        env.start()
        self.addCleanup(env.stop)

    def spec(self) -> dict:
        return yaml.safe_load((self.root / "viz" / "decisions.yaml").read_text(encoding="utf-8"))

    def write_spec(self, spec: dict) -> None:
        (self.root / "viz" / "decisions.yaml").write_text(yaml.safe_dump(spec, sort_keys=False, allow_unicode=True), encoding="utf-8")

    def problems(self, spec=None) -> list:
        project, products, watch = load_all(self.root)
        return decisions.problems(project, spec if spec is not None else self.spec(), products, watch)

    def add_sealed_parameter(self):
        """A product sealed until step s6 and a parameter that reads it."""
        with (self.root / "viz" / "products.yaml").open("a", encoding="utf-8") as fh:
            fh.write("- id: hidden_counts\n  stage: measurement\n  produced_by: measure\n  role: product\n  path: hidden_counts.json\n  format: json\n  sealed:\n    until_step: s6\n")
        with (self.root / "viz" / "watch.yaml").open("a", encoding="utf-8") as fh:
            fh.write("- id: hidden_value\n  name: a hidden value\n  form: scalar\n  how:\n    reader: json\n    source: hidden_counts.json\n    value: x.value\n    unc: x.unc\n"
                     "  uncertainty: from the file\n  why_it_matters: a toy sealed value\n  expectation:\n    kind: band\n    lo: 0\n    hi: 1\n    source: toy\n    set_by: toy\n"
                     "    approved_by: n/a\n    set_on: 2026-11-10\n  significance:\n    nsigma: 3\n")
        spec = self.spec()
        spec["parameters"]["hidden_value"] = {"topic": "measurements", "what": "a value that is not looked at yet", "expectation": "D3", "rule": "D1", "action": "D2", "sealed": True}
        return spec


class ChecksTests(DecCase):
    def test_the_sample_has_no_problem(self):
        self.assertEqual(self.problems(), [])

    def test_every_parameter_of_the_watch_list_once_and_no_other(self):
        spec = self.spec()
        del spec["parameters"]["sel_eff"]
        self.assertIn("parameter sel_eff of the watch list is not in the file", self.problems(spec))
        spec = self.spec()
        spec["parameters"]["invented"] = dict(spec["parameters"]["sel_eff"])
        self.assertIn("parameter invented is in the file but not in the watch list", self.problems(spec))

    def test_a_watch_part_is_exactly_that_of_a_watch_expectation(self):
        spec = self.spec()
        spec["parameters"]["sel_eff"]["expectation"] = "watch"
        self.assertTrue(any("sel_eff, expectation: is watch, but the watch list gives sel_eff an expectation of kind reference" in p for p in self.problems(spec)))
        spec = self.spec()
        spec["parameters"]["raw_events"]["expectation"] = "D3"
        self.assertTrue(any("raw_events, expectation: the watch list gives raw_events no expectation (kind watch)" in p for p in self.problems(spec)))
        spec = self.spec()
        spec["parameters"]["raw_events"]["action"] = "D2"
        self.assertTrue(any("raw_events, action:" in p for p in self.problems(spec)))

    def test_a_project_part_needs_a_file_and_a_quote_found_in_it(self):
        spec = self.spec()
        spec["parameters"]["calib_offset"]["expectation"]["quote"] = "a sentence that is not in the file"
        self.assertIn("parameter calib_offset, expectation: the quote is not in docs/open-points.md", self.problems(spec))
        spec = self.spec()
        spec["parameters"]["calib_offset"]["expectation"]["file"] = "docs/missing.md"
        self.assertIn("parameter calib_offset, expectation: the file docs/missing.md does not exist", self.problems(spec))
        spec = self.spec()
        del spec["parameters"]["calib_offset"]["expectation"]["quote"]
        self.assertIn("parameter calib_offset, expectation: a project part gives a file and a quote", self.problems(spec))
        spec = self.spec()  # whitespace and line breaks do not matter, the words do
        spec["parameters"]["calib_offset"]["expectation"]["quote"] = "it1,   the first\nmeasurement"
        self.assertEqual(self.problems(spec), [])

    def test_a_project_file_under_a_forbidden_root_is_refused(self):
        spec = self.spec()
        spec["parameters"]["calib_offset"]["expectation"]["file"] = str(forbid(self) / "x.md")
        self.assertTrue(any("vizkit-forbidden-" in p for p in self.problems(spec)))

    def test_an_article_part_names_the_article_and_the_place(self):
        spec = self.spec()
        del spec["parameters"]["sel_eff"]["expectation"]["where"]
        self.assertTrue(any("sel_eff, expectation: an article part names the article and the figure, table or section" in p for p in self.problems(spec)))
        spec = self.spec()
        spec["parameters"]["sel_eff"]["expectation"]["article"] = " "
        self.assertTrue(any("an article part names" in p for p in self.problems(spec)))

    def test_a_part_that_is_nothing_known_is_refused(self):
        spec = self.spec()
        spec["parameters"]["sel_eff"]["rule"] = "D9"
        self.assertTrue(any("sel_eff, rule: 'D9' is neither watch, a decision id" in p for p in self.problems(spec)))
        spec = self.spec()
        spec["parameters"]["sel_eff"]["action"] = {"by": "somebody"}
        self.assertTrue(any("sel_eff, action:" in p for p in self.problems(spec)))

    def test_a_decision_has_wording_for_every_part_it_sets_and_sets_at_least_one(self):
        spec = self.spec()
        del spec["decisions"][0]["rule"]
        self.assertTrue(any("decision D1 has no wording for rule" in p for p in self.problems(spec)))
        spec["parameters"]["sel_eff"]["proposal"] = {"rule": "its own words"}  # one parameter's own wording is enough for that parameter, not for the others
        self.assertTrue(any("decision D1 has no wording for rule" in p for p in self.problems(spec)))
        spec = self.spec()
        spec["decisions"].append({"id": "D5", "title": "t", "what": "w", "propose": ["p"], "why": "y", "if_no": "n", "rule": "r"})
        self.assertTrue(any("decision D5 sets no part of any parameter" in p for p in self.problems(spec)))

    def test_a_general_decision_sets_no_part_and_has_no_table_R6(self):
        spec = self.spec()
        self.assertEqual(self.problems(spec), [])  # D4 of the sample (the questions) is general and no part names it
        spec["parameters"]["sel_eff"]["rule"] = "D4"
        probs = self.problems(spec)
        self.assertTrue(any("decision D4 is general (it sets no part of a parameter), but 1 parts name it" in p for p in probs))
        self.assertTrue(any("sel_eff, rule: decision D4 has no wording for rule" in p for p in probs))
        spec = self.spec()
        del spec["decisions"][3]["general"]
        self.assertTrue(any("decision D4 sets no part of any parameter (a decision that is about something else" in p for p in self.problems(spec)))
        project, products, watch = load_all(self.root)
        tex = decisions.build(project, products, watch, self.tmp / "out")["tex"].read_text(encoding="utf-8")
        d4 = tex.split("D4. Are these the right questions?")[1].split("\\clearpage")[0]
        self.assertIn("Keep the three questions as they stand.", d4)
        self.assertNotIn("longtable", d4)  # no table: it is not about a quantity
        self.assertIn("-- \\\\", tex.split("\\textbf{quantities}")[1].split("\\end{tabular}")[0])  # the decisions table shows no count for it

    def test_decisions_are_complete_and_unique(self):
        spec = self.spec()
        spec["decisions"][1]["id"] = "D1"
        self.assertIn("decision D1 appears twice", self.problems(spec))
        spec = self.spec()
        del spec["decisions"][0]["why"]
        self.assertIn("decision D1: no why", self.problems(spec))
        spec = self.spec()
        spec["decisions"][0]["propose"] = []
        self.assertTrue(any("decision D1: propose must be a list" in p for p in self.problems(spec)))

    def test_topics_definitions_and_required_keys(self):
        spec = self.spec()
        spec["parameters"]["sel_eff"]["topic"] = "nowhere"
        self.assertTrue(any("sel_eff: topic 'nowhere'" in p for p in self.problems(spec)))
        spec = self.spec()
        spec["parameters"]["sel_eff"]["what"] = ""
        self.assertTrue(any("sel_eff: no one-line plain definition" in p for p in self.problems(spec)))
        spec = self.spec()
        del spec["glossary"]
        self.assertEqual(self.problems(spec), ["the file has no glossary"])
        spec = self.spec()
        spec["glossary"].append(["only a word"])
        self.assertTrue(any("is not [word, meaning]" in p for p in self.problems(spec)))

    def test_a_sealed_parameter_is_marked_sealed_and_its_words_may_hold_numbers_R3(self):
        spec = self.add_sealed_parameter()
        self.assertEqual(self.problems(spec), [])
        unmarked = json.loads(json.dumps(spec))
        del unmarked["parameters"]["hidden_value"]["sealed"]
        self.assertTrue(any("hidden_value: reads a sealed product and must be marked sealed: true" in p for p in self.problems(unmarked)))
        wrong = self.spec()
        wrong["parameters"]["sel_eff"]["sealed"] = True
        self.assertTrue(any("sel_eff: is marked sealed but reads no sealed product" in p for p in self.problems(wrong)))
        # numbers that are not a value (a trigger level, a range, a scale) are allowed in a sealed parameter's words (step 6-0-4-1 R3)
        numbers = json.loads(json.dumps(spec))
        numbers["parameters"]["hidden_value"]["what"] = "how many events pass a trigger of 3 sigma or more in the range 130 to 136, in units where 1 is the claimed signal"
        numbers["parameters"]["hidden_value"]["proposal"] = {"expectation": "a value near the 0.8 of the first measurement, as a share of 1"}
        self.assertEqual(self.problems(numbers), [])

    def test_the_build_shows_a_sealed_parameter_without_a_value(self):
        spec = self.add_sealed_parameter()
        self.write_spec(spec)
        project, products, watch = load_all(self.root)
        res = decisions.build(project, products, watch, self.tmp / "out")
        t = text_of(res["pdf"])
        self.assertIn("hidden_value", t)
        self.assertIn("(sealed)", t)


class BuildTests(DecCase):
    def test_build_writes_the_pdf_with_every_section_and_no_overfull_box(self):
        project, products, watch = load_all(self.root)
        res = decisions.build(project, products, watch, self.tmp / "out")
        self.assertEqual((res["decisions"], res["parameters"], res["overfull"]), (4, 19, []))
        self.assertEqual(res["pages"], 4)  # five before step 6-0-4-1 R4: a shared proposal is said once
        t = " ".join(text_of(res["pdf"]).replace("\u2019", "'").split())
        for w in ("The synthetic project: what you decide", "What synthetic is", "Who decides what", "How to answer", "Words used",
                  "D1. When does a change between two runs count?", "D2. What happens", "D3. What should each quantity be?", "D4. Are these the right questions?",
                  "What the project's own documents set", "Every part a project document sets", "Appendix: every quantity in plain words (19)"):
            self.assertIn(w, t)
        self.assertIn("quantities", t)
        # every parameter of the watch list is defined in the appendix, with its one-line definition
        for pid, p in self.spec()["parameters"].items():
            self.assertIn(p["what"].split()[0], t)
        # the counts of "who decides what" are the file's: 1 article, 1 project, 16 proposals, 1 watch for expectations
        self.assertIn("expectations 1 1 16 1", t)
        self.assertIn("change rules 0 0 18 1", t)

    def test_a_decision_section_lists_exactly_the_parameters_it_sets(self):
        project, products, watch = load_all(self.root)
        res = decisions.build(project, products, watch, self.tmp / "out")
        tex = res["tex"].read_text(encoding="utf-8")
        d3 = tex.split("D3. What should each quantity be?")[1].split("\\bigskip")[0]
        self.assertIn(decisions.code("mean_pt"), d3)
        self.assertNotIn(decisions.code("sel_eff"), d3)  # sel_eff's expectation is an article's, not D3's
        self.assertNotIn(decisions.code("raw_events"), d3)  # all three of its parts are watch
        self.assertNotIn(decisions.code("calib_offset"), d3)  # its expectation is a project document's

    def sections(self, spec=None):
        if spec is not None:
            self.write_spec(spec)
        project, products, watch = load_all(self.root)
        tex = decisions.build(project, products, watch, self.tmp / "out")["tex"].read_text(encoding="utf-8")
        body = tex.split("\\clearpage")[1]  # from the first decision's heading to the keeper's page
        parts = re.split(r"\\bigskip", body)
        return parts, tex

    def test_a_shared_proposal_is_said_once_and_a_row_shows_only_its_own_R4(self):
        parts, tex = self.sections()
        d1, d2, d3 = parts[0], parts[1], parts[2].split("\\clearpage")[0]
        for d, wording in ((d1, "a change counts when it is larger than three times the value's own uncertainty"), (d2, "tell the user on the status page and go on")):
            self.assertEqual(d.count(wording), 1)  # said once, above the table
            self.assertNotIn("its own proposal", d)  # every row is the decision's own: two columns
            self.assertIn("\\textbf{what it is} \\\\ \\hline", d)
            self.assertEqual(d.count("\\textit{rule:}") + d.count("\\textit{action:}"), 0)  # no row repeats it
            self.assertEqual(len(re.findall(r"\\texttt", d)), 18)  # all 18 parameters still listed
        # D3: sixteen rows share the wording, mean_pt has its own
        shared = "the value of the first measurement, with the tolerance written in the watch list"
        self.assertEqual(d3.count("\\item \\textit{its expectation:} " + shared), 1)  # the shared line, once
        self.assertEqual(d3.count("\\textit{expectation:}"), 1)  # and only mean_pt's row shows words of its own
        self.assertIn("its own proposal", d3)
        self.assertEqual(d3.count("\\textit{expectation:}"), 1)
        self.assertIn("with a tolerance of one tenth of the spread of the sample", d3)
        self.assertIn("except where a quantity shows its own proposal", d3)

    def test_a_decision_whose_rows_all_have_their_own_wording_has_no_shared_text_R4(self):
        spec = self.spec()
        for pid, p in spec["parameters"].items():
            if p["expectation"] == "D3":
                p["proposal"] = {"expectation": f"the value of the first measurement of {pid}"}
        parts, tex = self.sections(spec)
        d3 = parts[2].split("\\clearpage")[0]
        self.assertNotIn("\\item \\textit{its expectation:}", d3)  # nothing shared to say
        self.assertNotIn("except where a quantity shows its own proposal", d3)
        self.assertEqual(d3.count("\\textit{expectation:}"), 16)
        self.assertIn("its own proposal", d3)

    def test_the_build_refuses_a_problem_and_writes_nothing(self):
        spec = self.spec()
        del spec["parameters"]["sel_eff"]
        self.write_spec(spec)
        project, products, watch = load_all(self.root)
        out = self.tmp / "out"
        with self.assertRaises(Refused) as cm:
            decisions.build(project, products, watch, out)
        self.assertIn("parameter sel_eff of the watch list is not in the file", str(cm.exception))
        self.assertFalse(out.exists())

    def test_an_overfull_box_is_refused(self):
        spec = self.spec()
        spec["glossary"].append(["x" * 300, "an unbreakable word that cannot fit in its column"])
        self.write_spec(spec)
        project, products, watch = load_all(self.root)
        with mock.patch.object(decisions.vpdf, "tex_inline", side_effect=lambda s, breakable=False, min_piece=0: str(s).replace("_", "\\_") if "x" * 300 not in str(s) else "\\mbox{" + "x" * 300 + "}"):
            with self.assertRaises(Refused) as cm:
                decisions.build(project, products, watch, self.tmp / "out")
        self.assertIn("overfull", str(cm.exception))

    def test_check_and_build_and_the_status_link(self):
        project, products, watch = load_all(self.root)
        self.assertEqual(decisions.problems(project, decisions.load_spec(project), products, watch), [])
        decisions.build(project, products, watch)  # (the commands are retired; the library builds, and a status refresh follows)
        self.assertTrue((self.root / "viz" / "out" / "decisions.pdf").is_file())
        self.assertEqual(call_main("--project", str(self.root), "status")[0], 0)
        self.assertIn("the decisions, `viz/out/decisions.pdf`", (self.root / "viz" / "out" / "STATUS.md").read_text(encoding="utf-8"))
        spec = self.spec()
        del spec["decisions"][0]["title"]
        self.assertIn("decision D1: no title", decisions.problems(project, spec, products, watch))


class AnswerTests(DecCase):
    def test_answers_are_appended_verbatim_and_dated(self):
        project, _, _ = load_all(self.root)
        recs = decisions.answer(project, ["D1: yes", "D2:   no, stop the work instead  "], by="the user, in the project's session")
        self.assertEqual([(r["decision"], r["answer"], r["date"]) for r in recs], [("D1", "yes", "2026-11-11"), ("D2", "no, stop the work instead", "2026-11-11")])
        lines = (self.root / "viz" / "ledger" / "decisions.jsonl").read_text(encoding="utf-8").split("\n")
        self.assertEqual(len([l for l in lines if l]), 2)
        first = json.loads(lines[0])
        self.assertEqual((first["text"], first["by"], first["at"]), ("D1: yes", "the user, in the project's session", "2026-11-11T09:00:00"))
        self.assertEqual(json.loads(lines[1])["text"], "D2:   no, stop the work instead  ")  # the text as given
        decisions.answer(project, ["D3: no"])  # a later call appends
        self.assertEqual(len(decisions.load_answers(project)), 3)

    def test_an_unknown_id_or_a_bad_form_writes_nothing(self):
        project, _, _ = load_all(self.root)
        with self.assertRaises(Refused) as cm:
            decisions.answer(project, ["D1: yes", "D9: yes"])
        self.assertIn("'D9' is not a decision", str(cm.exception))
        self.assertFalse((self.root / "viz" / "ledger" / "decisions.jsonl").exists())  # D1 was fine, and is not written either
        for bad in ("yes", "D1", "D1:", ": yes"):
            with self.assertRaises(Refused, msg=bad):
                decisions.answer(project, [bad])
        self.assertFalse((self.root / "viz" / "ledger" / "decisions.jsonl").exists())

    def test_status_lists_the_decisions_and_the_newest_answer_of_each(self):
        project, _, _ = load_all(self.root)
        self.assertEqual([(r["id"], r["answered"]) for r in decisions.status_rows(project)], [("D1", False), ("D2", False), ("D3", False), ("D4", False)])
        decisions.answer(project, ["D1: yes"])
        decisions.answer(project, ["D1: no, two sigma instead"])
        rows = {r["id"]: r for r in decisions.status_rows(project)}
        self.assertEqual((rows["D1"]["answered"], rows["D1"]["answer"]), (True, "no, two sigma instead"))
        self.assertFalse(rows["D2"]["answered"])

    def test_the_commands_answer_and_status(self):
        code, out, err = call_main("--project", str(self.root), "decisions", "status")
        self.assertEqual(code, 0, err)
        self.assertIn("0 of 4 answered", out)
        code, out, err = call_main("--project", str(self.root), "decisions", "answer", "D1: yes", "D2: no", "--by", "the user")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("recorded: D1: yes (2026-11-11, by the user)", out)
        code, out, err = call_main("--project", str(self.root), "decisions", "status")
        self.assertIn("2 of 4 answered", out)
        code, out, err = call_main("--project", str(self.root), "decisions", "answer", "D7: yes")
        self.assertEqual(code, 1)
        self.assertIn("'D7' is not a decision", err)

    def test_the_decisions_file_is_missing(self):
        (self.root / "viz" / "decisions.yaml").unlink()
        with self.assertRaises(Refused) as cm:
            decisions.load_spec(load_all(self.root)[0])
        self.assertIn("viz/decisions.yaml does not exist", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
