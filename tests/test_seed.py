"""Step 3-2: seeding the steps ledger from a project's own plan and progress documents (a proposal, never the ledger).

The fixtures are small plan trees written under a temporary directory (so under /tmp): a table of steps with a Gate narrative and a
sub-plan tree (the format of the alpha project), bold bullets and headings (the format of this project's own plan).
"""

import hashlib
import os
from pathlib import Path
from unittest import mock
import unittest

from common import TempCase, call_main, load_all, make_project, write_file

from test_scorecard import PRODUCTS, p
from vizkit import io, seed, steps
from vizkit.errors import Refused, ValidationError

PLAN_TABLE = """\
# PLAN — Demo

## Gate

**Opened 2026-10-01 for step 0 only.** The user opened the project.

**Step 1 opened 2026-10-02.** The user said go.

**Step 1 closed 2026-10-04.** The note is locked.

**Step 2 opened on 2026-10-05 (D3).** The scope is the sub-plan.

**Step 2's first pass was sent back on 2026-10-06 (D4).**
- The check failed.
- Step 2 is not closed.

**Step 2 was accepted on 2026-10-09 (D6).**

**Step 3 opened on 2026-10-10 (D7).**

**Step 3's report was not accepted on 2026-10-11 (D8).**
- Correction step 3-1 follows, by the same executor.

**Replanned on 2026-10-08 (D5).** The record table, numbered step 7 until now, is step 2a, and the number 7 is retired.

## Decisions taken

- D1. A sentence about step 5 that was done long ago: Step 5 closed. It has no date, so it counts for nothing.

## Execution order

| Step | What | Done when |
|---|---|---|
| 0 | Re-run the check: queries and a report. *Amended (D1): delegated.* | Logged. *Done 2026-10-03: `notes/x.md`.* |
| 1 | Write the note: the cuts and the regions; more text. *Amended (D2): reviewed.* | Note committed. *Done 2026-10-04: locked.* |
| 2 | Smoke test: the dump on one file. *Accepted 2026-10-09 (D6): the verdict.* | Dump runs on `a|b` data |
| ~~7~~ 2a | Record table: per-energy records. *Amended (D5): renumbered 2a; the number 7 is retired.* | Table in notes |
| 3 | Skim the stream and run the closure. *Amended (D7): opened 2026-10-10.* | Closure agrees |
| 4 | Download the rest | All skimmed |
| 5 | Write-up: a note or nothing | The user decides |
"""

PROGRESS = """\
# Progress (newest first)

## 2026-10-11

- **Step 3's report not accepted (D8).** Correction 3-1 follows, with exact rules.

## 2026-10-09

- **Step 2 accepted (D6).** The reviewer's verdict.
"""


def md(title, *more):
    return f"# {title}\n\n" + "\n".join(more) + "\n"


def make_tree(base: Path) -> Path:
    """The alpha-like fixture: PLAN.md with its table, sub-plan files, PROGRESS.md; returns the plan document's path."""
    plan = base / "demo" / "plan"
    write_file(plan / "PLAN.md", PLAN_TABLE)
    write_file(base / "demo" / "PROGRESS.md", PROGRESS)
    write_file(plan / "subplan_0" / "0-0.md", md("0-0 — Baseline and identities", "text"))
    write_file(plan / "subplan_0" / "0-1.md", md("0-1 — The queries", "text"))
    write_file(plan / "subplan_1" / "1-0.md", md("1-0 — Read the paper", "text"))
    write_file(plan / "subplan_1" / "1-1.md", md("1-1 — The review", "## What", "", "Check it.", "", "## Done", "", "2026-10-03. Verdict: revise."))
    write_file(plan / "subplan_3" / "3-0.md", md("3-0 — Skim", "text"))
    write_file(plan / "subplan_3" / "3-1.md", md("3-1 — Corrections", "text"))
    write_file(plan / "subplan_3" / "3-2.md", md("3-2 — Closure", "text"))
    write_file(plan / "subplan_9" / "9-0.md", md("9-0 — Orphan of an unknown step", "text"))
    return plan / "PLAN.md"


class TableFormatTests(TempCase):
    def setUp(self):
        super().setUp()
        self.doc = make_tree(self.tmp)
        self.prog = self.tmp / "demo" / "PROGRESS.md"
        self.proposal = seed.seed_proposal(self.doc, self.prog)
        self.by = {r["id"]: r for r in self.proposal["steps"]}

    def test_the_steps_of_the_table_with_their_status_dates_and_confidence(self):
        got = {sid: (r["status"], r["opened"], r["closed"], r["confidence"]) for sid, r in self.by.items() if "-" not in sid}
        self.assertEqual(got, {
            "0": ("closed", "2026-10-01", "2026-10-03", "high"),   # the Gate says it opened on 10-01; the row says Done 10-03
            "1": ("closed", "2026-10-02", "2026-10-04", "high"),
            "2": ("closed", "2026-10-05", "2026-10-09", "high"),   # sent back on 10-06, then accepted: the newest dated event wins
            "2a": ("planned", None, None, "none"),                 # "the number 7 is retired" is about a number, not about the step
            "3": ("sent_back", "2026-10-10", None, "high"),        # opened 10-10, not accepted 10-11
            "4": ("planned", None, None, "none"),
            "5": ("planned", None, None, "none"),                  # an undated sentence in the decisions counts for nothing
            "7": ("retired", None, None, "high"),                  # the struck-through number
        })
        self.assertEqual(self.by["7"]["title"], "(number 7, renumbered 2a)")

    def test_titles_keep_the_heading_in_full_and_are_never_duplicated(self):
        self.assertEqual({sid: self.by[sid]["title"] for sid in ("0", "1", "2", "2a", "3", "4", "5")},
                         {"0": "Re-run the check: queries and a report", "1": "Write the note: the cuts and the regions; more text",
                          "2": "Smoke test: the dump on one file. Accepted 2026-10-09 (D6): the verdict", "2a": "Record table: per-energy records",
                          "3": "Skim the stream and run the closure", "4": "Download the rest", "5": "Write-up: a note or nothing"})  # no longer cut at the colon (C20)
        titles = [r["title"] for r in self.proposal["steps"]]
        self.assertEqual(len(titles), len(set(titles)))

    def test_status_since_is_the_date_of_the_cue_that_gave_the_status_or_none(self):
        since = {sid: r["status_since"] for sid, r in self.by.items()}
        self.assertEqual({k: since[k] for k in ("0", "1", "2", "3", "1-1")},
                         {"0": "2026-10-03", "1": "2026-10-04", "2": "2026-10-09", "3": "2026-10-11", "1-1": "2026-10-03"})  # Done, Done, accepted, not accepted, a ## Done section
        for sid in ("2a", "4", "5", "7", "0-0", "1-0", "3-0", "3-1", "3-2", "9-0"):  # planned, retired without a date, or inferred from a parent: no cue of their own
            self.assertIsNone(since[sid], sid)

    def test_a_substep_of_a_closed_step_is_closed_inferred_and_one_with_a_done_section_is_closed_stated(self):
        self.assertEqual((self.by["0-0"]["status"], self.by["0-0"]["confidence"], self.by["0-0"]["parent"]), ("closed", "inferred", "0"))
        self.assertIn("closed because its step 0 is closed", self.by["0-0"]["notes"][0])
        self.assertEqual((self.by["1-1"]["status"], self.by["1-1"]["closed"], self.by["1-1"]["confidence"]), ("closed", "2026-10-03", "high"))
        self.assertEqual((self.by["1-0"]["status"], self.by["1-0"]["confidence"]), ("closed", "inferred"))

    def test_a_step_that_is_not_closed_has_got_as_far_as_the_substep_that_follows(self):
        got = {sid: (self.by[sid]["status"], self.by[sid]["confidence"]) for sid in ("3-0", "3-1", "3-2")}
        self.assertEqual(got, {"3-0": ("closed", "inferred"), "3-1": ("open", "inferred"), "3-2": ("planned", "inferred")})
        self.assertIn("3-1 follows", " ".join(self.by["3-0"]["source"]))

    def test_a_directory_that_names_no_step_gives_no_parent_and_says_so(self):
        rec = self.by["9-0"]
        self.assertEqual((rec["parent"], rec["status"], rec["confidence"]), (None, "planned", "none"))
        self.assertIn("names '9', which is no step of the plan", rec["notes"][0])

    def test_every_record_has_its_source_lines_with_the_file_and_the_line(self):
        for r in self.proposal["steps"]:
            self.assertTrue(r["source"], r["id"])
        src = self.by["2"]["source"]
        row = next(n for n, line in enumerate(PLAN_TABLE.splitlines(), start=1) if line.startswith("| 2 |"))
        self.assertTrue(any(s.startswith(f"plan/PLAN.md:{row}:") for s in src), src)  # the table row of step 2, by its line number
        self.assertTrue(any("Accepted 2026-10-09" in s for s in src))
        self.assertTrue(any(s.startswith("PROGRESS.md:") for s in self.by["3"]["source"]), self.by["3"]["source"])  # and the progress ledger's line
        self.assertTrue(any(s.startswith("plan/subplan_0/0-0.md:1:") for s in self.by["0-0"]["source"]))

    def test_the_summary_counts_what_was_found(self):
        pr = self.proposal["proposal"]
        self.assertEqual((pr["steps_in_the_plan"], pr["step_files"], pr["records"]), (7, 8, 16))  # 7 rows (0,1,2,2a,3,4,5) + the retired 7 + 8 files
        self.assertEqual(pr["by_status"], {"closed": 8, "open": 1, "planned": 5, "retired": 1, "sent_back": 1})
        self.assertEqual(pr["how_sure"], {"high": 6, "inferred": 6, "none": 4})
        self.assertEqual(sum(pr["by_status"].values()), 16)

    def test_the_records_are_sorted_by_id_like_the_ledger(self):
        ids = [r["id"] for r in self.proposal["steps"]]
        self.assertEqual(ids, sorted(ids))

    def test_without_the_progress_ledger_the_plan_alone_is_read(self):
        alone = seed.seed_proposal(self.doc)
        self.assertEqual({r["id"]: r["status"] for r in alone["steps"] if "-" not in r["id"]},
                         {r["id"]: r["status"] for r in self.proposal["steps"] if "-" not in r["id"]})
        self.assertIsNone(alone["proposal"]["progress_ledger"])


class OtherFormatTests(TempCase):
    def test_bold_bullets(self):
        doc = self.tmp / "p" / "PLAN.md"
        write_file(doc, "# P\n\n## 9. Execution order\n\n- **Step 0: settle the decisions.** This document. Done 2026-11-07.\n"
                        "- **Step 1: the loop without figures** (shared tools). *Opened 2026-11-10* on the user's words.\n"
                        "  - Sub-plan: more text.\n  *Accepted 2026-11-10* by the manager.\n"
                        "- **Step 2: figures.** *Opened 2026-11-10*.\n- **Step 3: probes.**\n")
        prop = seed.seed_proposal(doc)
        got = {r["id"]: (r["status"], r["opened"], r["closed"], r["title"]) for r in prop["steps"]}
        self.assertEqual(got, {"0": ("closed", None, "2026-11-07", "settle the decisions"),
                               "1": ("closed", "2026-11-10", "2026-11-10", "the loop without figures"),
                               "2": ("open", "2026-11-10", None, "figures"),
                               "3": ("planned", None, None, "probes")})

    def test_headings(self):
        doc = self.tmp / "p" / "PLAN.md"
        write_file(doc, "# P\n\n## Step 1: First\n\nWork. Closed 2026-01-02.\n\n## Step 2: Second\n\nNot opened yet.\n\n## Appendix\n\ntext\n")
        prop = seed.seed_proposal(doc)
        self.assertEqual({r["id"]: (r["status"], r["closed"]) for r in prop["steps"]}, {"1": ("closed", "2026-01-02"), "2": ("planned", None)})

    def test_a_document_without_steps_is_refused(self):
        doc = self.tmp / "p" / "PLAN.md"
        write_file(doc, "# P\n\nJust prose, no steps.\n")
        with self.assertRaisesRegex(Refused, "no step found"):
            seed.seed_proposal(doc)


class PartsTests(unittest.TestCase):
    def test_cells_split_outside_backticks_and_escapes(self):
        self.assertEqual(seed.split_cells("| a | `x|y` | b \\| c |"), ["a", "`x|y`", "b \\| c"])
        self.assertEqual(seed.split_cells("| 0 | one | two |"), ["0", "one", "two"])

    def test_the_step_cell(self):
        self.assertEqual(seed._id_cell("2a"), ("2a", []))
        self.assertEqual(seed._id_cell("~~4~~ 2a"), ("2a", ["4"]))
        self.assertEqual(seed._id_cell("Step 3"), ("3", []))
        self.assertEqual(seed._id_cell("**5a**"), ("5a", []))
        self.assertEqual(seed._id_cell("~~4~~"), (None, ["4"]))

    def test_titles(self):
        # the heading in full, up to 100 characters (C20): not cut at the first colon or full stop; an *Amended ...* note is not part of it
        self.assertEqual(seed._title("Environment smoke: the dump in the image on one file. *Amended (D11): delegated.*"), "Environment smoke: the dump in the image on one file")
        self.assertEqual(seed._title("Write-up: a note or nothing"), "Write-up: a note or nothing")
        self.assertEqual(seed._title("Skim the stream and run the closure. *Amended (D8): later.*"), "Skim the stream and run the closure")
        self.assertEqual(seed._title("Re-read the paper by hand (preselection text: the cuts, the thresholds). Logged."),
                         "Re-read the paper by hand (preselection text: the cuts, the thresholds). Logged")
        # a cut never lands inside a parenthesis: the open parenthetical is dropped
        self.assertEqual(seed._title("Read the 2001 batch (4096, 1.5 GB; a first pass over every file, one file per job, then the rest) and then run the check"),
                         "Read the 2001 batch (4096, 1.5 GB; a first pass over every file, one file per job, then the rest)…")  # the new text closes its parenthesis before the cut
        # the cut that lands inside an open parenthesis keeps its test with a longer parenthetical (step 6-6-3 R8.5: the new line is shorter than the old one)
        self.assertEqual(seed._title("Read the 2001 batch (4096, 1.5 GB; a first pass over every file, one file per job, then the rest of the files in the folder, in order) and then run the check"),
                         "Read the 2001 batch…")
        self.assertEqual(seed._title("alpha beta gamma (" + "x " * 80 + ") tail"), "alpha beta gamma…")
        self.assertEqual(seed._title("(number 7, renumbered 2a)"), "(number 7, renumbered 2a)")
        long = seed._title("word " * 60)
        self.assertTrue(len(long) <= 101 and long.endswith("…"))

    def test_natural_order_reads_numbers_as_numbers(self):
        ids = ["2a-10", "2a-6c", "2a-6", "2a-7", "2a-6a", "2a-2", "2-1"]
        self.assertEqual(sorted(ids, key=seed.natural_key), ["2-1", "2a-2", "2a-6", "2a-6a", "2a-6c", "2a-7", "2a-10"])

    def test_the_cues_do_not_read_not_closed_as_closed(self):
        ev = seed.sentence_events("Step 2 is not closed. Step 3 was not accepted on 2026-01-02. Step 4 was accepted on 2026-01-03.", "x", {"2", "3", "4"}, 1,
                                  default_date=None, dated_only=True)
        self.assertEqual([(e.step, e.status, e.date) for e in ev], [("3", "sent_back", "2026-01-02"), ("4", "closed", "2026-01-03")])

    def test_the_newest_dated_event_wins_and_a_closure_beats_a_stop_on_the_same_day(self):
        E = lambda status, date, order=0: seed.Event("s", status, date, "src", order)  # noqa: E731
        self.assertEqual(seed.decide([E("open", "2026-01-01"), E("closed", "2026-01-03"), E("sent_back", "2026-01-02")])[0], "closed")
        self.assertEqual(seed.decide([E("closed", "2026-01-03"), E("sent_back", "2026-01-04")])[0], "sent_back")
        self.assertEqual(seed.decide([E("sent_back", "2026-01-05"), E("closed", "2026-01-05")])[0], "closed")
        self.assertEqual(seed.decide([E("open", "2026-01-05"), E("sent_back", "2026-01-05")])[0], "sent_back")
        self.assertEqual(seed.decide([E("sent_back", None), E("closed", "2026-01-05")])[0], "closed")  # an undated cue only counts when nothing is dated
        self.assertEqual(seed.decide([E("sent_back", None)])[0], "sent_back")
        self.assertEqual(seed.decide([])[0], "planned")


class NeverTheLedgerTests(TempCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-11T09:00:00"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.doc = make_tree(self.tmp)
        self.root = make_project(self.tmp, "proj", watch=p("a"), products=PRODUCTS, files={"m.json": "{}"})

    def viz(self, *args):
        return call_main("--project", str(self.root), *args)

    def tree_hash(self):
        out = {}
        for f in sorted((self.tmp / "demo").rglob("*")):
            if f.is_file():
                out[str(f)] = hashlib.sha256(f.read_bytes()).hexdigest()
        return out

    def test_the_command_writes_the_proposal_and_nothing_else(self):
        before = self.tree_hash()
        out = self.tmp / "proposal.yaml"
        code, text, err = self.viz("ledger", "seed", "--doc", str(self.doc), "--progress", str(self.tmp / "demo" / "PROGRESS.md"), "--out", str(out))
        self.assertEqual((code, err), (0, ""))
        self.assertIn("7 steps in the plan, 8 step files, 16 records (closed 8, open 1, planned 5, retired 1, sent_back 1)", text)
        self.assertIn("how sure: stated", text)
        self.assertIn("a proposal; review it, then viz ledger accept; no ledger was written", text)
        self.assertEqual(self.tree_hash(), before)  # the documents were only read
        self.assertFalse(self.root.joinpath("viz", "ledger", "steps.yaml").exists())  # and the ledger was not touched
        data = io.read_yaml(out)
        self.assertEqual(sorted(data), ["proposal", "steps"])
        self.assertEqual(len(data["steps"]), 16)

    def test_a_proposal_is_never_written_over_a_source_or_the_ledger(self):
        for out in (self.doc, self.tmp / "demo" / "PROGRESS.md"):
            code, text, err = self.viz("ledger", "seed", "--doc", str(self.doc), "--progress", str(self.tmp / "demo" / "PROGRESS.md"), "--out", str(out))
            self.assertEqual(code, 1)
            self.assertIn("a document the proposal was read from", err)
        code, text, err = self.viz("ledger", "seed", "--doc", str(self.doc), "--out", str(self.root / "viz" / "ledger" / "steps.yaml"))
        self.assertEqual(code, 1)
        self.assertIn("seeding never writes the ledger itself", err)
        self.assertFalse((self.root / "viz" / "ledger" / "steps.yaml").exists())

    def test_seed_needs_no_viz_project(self):
        out = self.tmp / "p2.yaml"
        stray = self.tmp / "elsewhere"
        stray.mkdir()
        cwd = os.getcwd()
        os.chdir(stray)
        try:
            code, text, err = call_main("ledger", "seed", "--doc", str(self.doc), "--out", str(out))
        finally:
            os.chdir(cwd)
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.is_file())


class AcceptTests(TempCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-11T09:00:00"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.doc = make_tree(self.tmp)
        self.root = make_project(self.tmp, "proj", watch=p("a"), products=PRODUCTS, files={"m.json": "{}"})
        self.proposal = self.tmp / "proposal.yaml"
        self.assertEqual(self.viz("ledger", "seed", "--doc", str(self.doc), "--progress", str(self.tmp / "demo" / "PROGRESS.md"), "--out", str(self.proposal))[0], 0)

    def viz(self, *args):
        return call_main("--project", str(self.root), *args)

    def ledger(self):
        return io.read_yaml(self.root / "viz" / "ledger" / "steps.yaml")

    def test_a_reviewed_proposal_is_merged_into_a_valid_sorted_ledger(self):
        code, out, err = self.viz("ledger", "accept", str(self.proposal))
        self.assertEqual((code, err), (0, ""))
        self.assertIn("merged 16 steps", out)
        records = self.ledger()
        self.assertEqual([r["id"] for r in records], sorted(r["id"] for r in records))
        by = {r["id"]: r for r in records}
        self.assertEqual((by["2"]["status"], by["2"]["opened"], by["2"]["closed"]), ("closed", "2026-10-05", "2026-10-09"))
        self.assertEqual(by["0-0"]["parent"], "0")
        self.assertTrue(by["2"]["notes"][-1].startswith("seeded from the project's documents (high): plan/PLAN.md:"))
        self.assertNotIn("confidence", by["2"])
        self.assertNotIn("source", by["2"])
        self.assertEqual(len(steps.load_steps(load_all(self.root)[0])), 16)

    def test_an_id_already_in_the_ledger_is_a_conflict_and_nothing_is_merged(self):
        self.assertEqual(self.viz("ledger", "open", "2", "--title", "mine")[0], 0)
        before = self.ledger()
        code, out, err = self.viz("ledger", "accept", str(self.proposal))
        self.assertEqual(code, 1)
        self.assertIn("the ledger already has 2", err)
        self.assertEqual(self.ledger(), before)
        code, out, err = self.viz("ledger", "accept", str(self.proposal), "--skip-existing")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("merged 15 steps", out)
        self.assertIn("skipped 1 already there", out)
        self.assertEqual({r["id"]: r["title"] for r in self.ledger()}["2"], "mine")  # the reviewed record was not overwritten

    def test_an_edited_proposal_is_what_is_merged_and_a_bad_one_is_refused(self):
        data = io.read_yaml(self.proposal)
        for r in data["steps"]:
            if r["id"] == "4":
                r["status"] = "blocked"
                r["title"] = "Download (edited by a person)"
        io.write_yaml(self.proposal, data)
        self.assertEqual(self.viz("ledger", "accept", str(self.proposal))[0], 0)
        self.assertEqual({r["id"]: (r["status"], r["title"]) for r in self.ledger()}["4"], ("blocked", "Download (edited by a person)"))
        data["steps"].append({"id": "zz", "title": "t", "parent": "ghost", "status": "planned"})
        bad = self.tmp / "bad.yaml"
        io.write_yaml(bad, data)
        code, out, err = self.viz("ledger", "accept", str(bad), "--skip-existing")
        self.assertEqual(code, 1)
        self.assertIn("there is no step 'ghost'", err)
        data["steps"][-1] = {"id": "yy", "title": "t", "status": "planned", "order": 3}
        io.write_yaml(bad, data)
        code, out, err = self.viz("ledger", "accept", str(bad), "--skip-existing")
        self.assertEqual(code, 1)
        self.assertIn("the key 'order' is an ordering", err)
        notes = self.tmp / "notes.yaml"
        write_file(notes, "just: text\n")
        self.assertIn("not a seeding proposal", self.viz("ledger", "accept", str(notes))[2])


if __name__ == "__main__":
    unittest.main()
