"""Step 4-1: ``INDEX.md`` and ``index.json``, what an agent reads first (the sections and their order, the Attention and Checks blocks
repeated verbatim, one table per layer, links that resolve)."""

import json
import re
import unittest

from common import write_file

from test_status import StatusCase
from vizkit import index, scorecard


def block(md: str, title: str) -> str:
    """The text under ``## <title>`` up to the next ``## ``."""
    return md.split(f"## {title}\n", 1)[1].split("\n## ", 1)[0].strip("\n")


class IndexCase(StatusCase):
    def build_with_figures(self):
        self.ledgers()
        self.blocker("approve the compute for step s5", "user_decision", "user", "2026-11-08", "steps=s5")
        self.blocker("a download returns HTTP 403", "external_access", "external", "2026-11-01")
        self.iteration("it1", close=True)
        self.iteration("it2", a=11.0, flags=("--targets", "a", "--question", "Q2"))
        self.assertEqual(self.build(figures=True)[0], 0)

    def index_md(self):
        return (self.root / "viz" / "out" / "INDEX.md").read_text(encoding="utf-8")

    def index_json(self):
        return json.loads((self.root / "viz" / "out" / "index.json").read_text(encoding="utf-8"))

    def scorecard_md(self):
        return (self.root / "viz" / "out" / "SCORECARD.md").read_text(encoding="utf-8")


class SectionsTests(IndexCase):
    def test_the_sections_and_their_order(self):
        self.build_with_figures()
        md = self.index_md()
        self.assertEqual(re.findall(r"^#{1,2} (.+)$", md, flags=re.M),
                         ["INDEX — proj — iteration it2", "Attention", "Checks", "Data (D)", "Results (R)", "Progress (P)", "Commands"])
        self.assertTrue(md.startswith("# INDEX — proj — iteration it2\n"))

    def test_the_header_says_what_the_build_did_in_words_and_links_the_surfaces_that_exist(self):
        self.build_with_figures()
        head = self.index_md().split("## Attention")[0]
        self.assertIn("Built 2026-11-11T09:00:00; the build of it2: exit 0 (no check failed, no value unknown).", head)
        self.assertIn("Read next: [SCORECARD.md](SCORECARD.md) (each parameter's verdict and the action), then [STATUS.md](STATUS.md) (the project's state, written for the user); "
                      "the user's pages: [status.html](status.html), [index.html](index.html).", head)  # C40: the agents' files in their reading order, then the user's pages; no snapshot.pdf yet
        write_file(self.root / "viz" / "out" / "snapshot.pdf", "%PDF-1.5\n")  # a built snapshot is linked from the next build on
        self.assertEqual(self.build()[0], 0)
        self.assertIn("[snapshot.pdf](snapshot.pdf)", self.index_md().split("## Attention")[0])

    def test_the_build_in_words_follows_the_exit_status(self):
        self.ledgers()
        self.iteration("it1")
        write_file(self.root / "m.json", '{"a": {"value": NaN, "unc": 0.1}, "b": {"value": 5.0, "unc": 0.1}, "w": {"value": 1.0, "unc": 0.1}}')
        code = self.build()[0]
        self.assertEqual(code, 3)
        self.assertIn("the build of it1: exit 3 (a check failed): non_finite on parameter a; 1 value unknown (a).", self.index_md())
        self.assertIn("- **fail** `non_finite` — parameter a:", block(self.index_md(), "Checks"))


class VerbatimTests(IndexCase):
    def test_the_attention_and_checks_blocks_are_the_scorecards_own(self):
        self.build_with_figures()
        for title in ("Attention", "Checks"):
            self.assertEqual(block(self.index_md(), title), block(self.scorecard_md(), title), title)
        card = json.loads((self.root / "viz" / "out" / "scorecard.json").read_text(encoding="utf-8"))
        self.assertEqual(block(self.index_md(), "Attention").splitlines(), scorecard.attention_block(card))
        self.assertEqual(self.index_json()["attention"], scorecard.attention_block(card))

    def test_the_sentences_for_nothing_to_attend_to_are_repeated_too(self):
        self.ledgers()
        write_file(self.root / "m.json", '{"a": {"value": 5.0, "unc": 0.1}, "b": {"value": 5.0, "unc": 0.1}, "w": {"value": 1.0, "unc": 0.1}}')
        self.iteration("it1")
        write_file(self.root / "c.csv", self.root.joinpath("r.csv").read_text())  # the curve equals its reference: nothing to look at
        self.build()
        self.assertEqual(block(self.index_md(), "Attention"), block(self.scorecard_md(), "Attention"))
        self.assertEqual(block(self.index_md(), "Checks"), "No check failed or warned.")


class LayerTests(IndexCase):
    def test_data_one_row_per_product_with_its_expected_properties_in_words(self):
        self.build_with_figures()
        ix = self.index_json()
        self.assertEqual([x["id"] for x in ix["data"]], ["raw"])  # the fixture declares one product
        raw = ix["data"][0]
        self.assertEqual((raw["stage"], raw["role"], raw["exists"], raw["rows"], raw["expected"]), ("acquisition", "input", True, "3", "as expected"))
        rows = block(self.index_md(), "Data (D)").splitlines()
        self.assertEqual(rows[0], "| Product | Stage | Role | Exists | Rows | Expected properties | Figure |")
        self.assertEqual(rows[2], "| `raw` | acquisition | input | yes | 3 | as expected | [F0-raw](figures/F0-raw.png) |")
        self.assertEqual(len(rows) - 2, len(ix["data"]))  # one row per product

    def test_a_product_that_breaks_what_is_expected_of_it_says_so_in_words(self):
        self.build_with_figures()
        write_file(self.root / "raw.csv", "x\n1\n2\n3\n4\n5\n")  # five rows where three are declared
        self.build(figures=True)
        raw = self.index_json()["data"][0]
        self.assertEqual((raw["exists"], raw["rows"], raw["expected"]), (True, "5", "expected rows 3, found 5"))
        self.assertIn("| `raw` | acquisition | input | yes | 5 | expected rows 3, found 5 |", self.index_md())
        (self.root / "raw.csv").unlink()
        self.build()
        raw = self.index_json()["data"][0]
        self.assertEqual((raw["exists"], raw["rows"]), (False, None))
        self.assertEqual(raw["expected"], "cannot be read: no such file: raw.csv")  # C46: the cause, in the words of the blocker, not the generic "is missing"
        self.assertIn("| `raw` | acquisition | input | no | — | cannot be read: no such file: raw.csv |", self.index_md())

    def test_results_one_row_per_parameter_in_the_scorecards_order_with_both_verdicts(self):
        self.build_with_figures()
        self.assertEqual(self.viz("eye", "b", "worse", "--by", "user (test)")[0], 0)
        self.assertEqual(self.build(figures=True)[0], 0)
        ix = self.index_json()
        card = json.loads((self.root / "viz" / "out" / "scorecard.json").read_text(encoding="utf-8"))
        self.assertEqual([x["id"] for x in ix["results"]], [r["id"] for r in card["parameters"]])
        by = {x["id"]: x for x in ix["results"]}
        self.assertEqual((by["b"]["verdict"], by["b"]["eye"]), ("as_expected", "worse (disagrees)"))
        self.assertEqual(by["a"]["verdict"], "unexpected")
        row = next(r for r in block(self.index_md(), "Results (R)").splitlines() if r.startswith("| `b` |"))
        self.assertIn("as_expected (within_no_change) | worse (disagrees) |", row)
        self.assertTrue(all(f["path"].startswith("figures/") for x in ix["results"] for f in x["figures"]))
        self.assertIn("[F2-b](figures/F2-b.png)", row)

    def test_progress_steps_blockers_by_owner_questions_and_the_process_figures(self):
        self.build_with_figures()
        text = block(self.index_md(), "Progress (P)")
        self.assertIn("- **Steps:** planned 1, open 1, sent_back 1, closed 3, blocked 1", text)
        self.assertRegex(text, r"- \*\*Open blockers by owner:\*\* user \d+, agent \d+, external 1")
        self.assertIn("- **Open questions:** Q2 (under_test), Q3 (open)", text)
        self.assertIn("[F4-board](process/F4-board.png)", text)
        self.assertIn("- **Probes:** none", text)

    def test_commands_one_line_each(self):
        self.build_with_figures()
        lines = block(self.index_md(), "Commands").splitlines()
        self.assertEqual([l.split(":")[0] for l in lines], ["- `viz show <figure>`", "- `viz why <param>`", "- `viz compare <A> <B>`", "- `viz status`"])


class LinkTests(IndexCase):
    def test_every_link_resolves_to_an_existing_file(self):
        self.build_with_figures()
        out = self.root / "viz" / "out"
        links = re.findall(r"\]\(([^)\s]+)\)", self.index_md())
        self.assertGreater(len(links), 12)
        for link in links:
            self.assertFalse(link.startswith(("http:", "https:", "/")), link)  # relative, offline
            self.assertTrue((out / link).is_file(), link)

    def test_a_build_without_figures_links_no_figure_it_did_not_draw(self):
        self.ledgers()
        self.iteration("it1")
        (self.root / "viz" / "out" / "figures").mkdir(parents=True, exist_ok=True)
        self.build()  # no figures drawn, none on disk
        out = self.root / "viz" / "out"
        for link in re.findall(r"\]\(([^)\s]+)\)", self.index_md()):
            self.assertTrue((out / link).is_file(), link)
        self.assertNotIn("figures/F", self.index_md())


class JsonTests(IndexCase):
    def test_index_json_is_the_data_the_markdown_is_rendered_from(self):
        self.build_with_figures()
        self.assertEqual(index.render_markdown(self.index_json()), self.index_md())

    def test_a_second_build_of_the_same_inputs_gives_the_same_page(self):
        self.build_with_figures()
        first = self.index_md(), (self.root / "viz" / "out" / "index.json").read_text(encoding="utf-8")
        self.assertEqual(self.build(figures=True)[0], 0)
        self.assertEqual((self.index_md(), (self.root / "viz" / "out" / "index.json").read_text(encoding="utf-8")), first)


if __name__ == "__main__":
    unittest.main()
