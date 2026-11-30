"""Step 4-0: the items carried from step 3 (C12 to C23).

C12 (a decision asked of the user is never withdrawn) is tested with the automatic blockers in test_blockers.py, and C21 (every command
that writes a ledger refreshes the page) with the status page in test_status.py; the rest is here: the dates of the causes (C13), the
question under test and the build in words (C14), what the fresh reader asked for (C15), a declared blocker that tracks a plan point
(C16), the step board (C17), closing a failed iteration (C18), the digest of a probe run (C19), the seeded titles (C20), one diverging map
(C22) and the version (C23).
"""

import csv
import json
import os
import re
import unittest
from pathlib import Path
from unittest import mock

from common import TempCase, call_main, write_file

from test_blockers import Case, mj
from test_probes import ProbeCase
from vizkit import __version__, blockers, io, iterations, probes, seed, status, steps, style
from vizkit.errors import Refused

REPO = Path(__file__).resolve().parent.parent


class PageCase(Case):
    def page(self):
        return (self.root / "viz" / "out" / "STATUS.md").read_text(encoding="utf-8")


# --------------------------------------------------------------------------------------------------------------
# C13 — an automatic blocker is as old as its cause

class StatusSinceTests(PageCase):
    def test_every_change_of_status_is_dated(self):
        self.assertEqual(self.viz("ledger", "open", "s1", "--title", "first")[0], 0)
        self.assertEqual(str(steps.load_steps(self.project)[0]["status_since"]), "2026-11-11")
        with mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-14T09:00:00"}):
            self.assertEqual(self.viz("ledger", "set", "s1", "status=blocked")[0], 0)
            self.assertEqual(str(steps.load_steps(self.project)[0]["status_since"]), "2026-11-14")
            self.assertEqual(self.viz("ledger", "note", "s1", "a note")[0], 0)  # a note is no change of status
            self.assertEqual(self.viz("ledger", "set", "s1", "passes=2")[0], 0)
            self.assertEqual(str(steps.load_steps(self.project)[0]["status_since"]), "2026-11-14")
        with mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-20T09:00:00"}):
            self.assertEqual(self.viz("ledger", "close", "s1")[0], 0)
            self.assertEqual(str(steps.load_steps(self.project)[0]["status_since"]), "2026-11-20")
            # an explicit date in the same command wins over the stamp; a date that is no date is refused
            self.assertEqual(self.viz("ledger", "set", "s1", "status=sent_back", "status_since=2026-11-16")[0], 0)
            self.assertEqual(str(steps.load_steps(self.project)[0]["status_since"]), "2026-11-16")
            code, out, err = self.viz("ledger", "set", "s1", "status_since=yesterday")
            self.assertEqual(code, 1)
            self.assertIn("status_since must be a date", err)

    def test_accepting_a_proposal_keeps_the_date_of_a_cue_and_stamps_nothing_on_a_record_that_has_none(self):
        # (C25 amends C13: accepting is no change of status; the full scenario with a seeded plan is in test_step5_carried.py)
        proposal = self.tmp / "proposal.yaml"
        io.write_yaml(proposal, {"steps": [{"id": "x", "title": "dated", "status": "closed", "status_since": "2026-10-01", "confidence": "high", "source": ["s:1"]},
                                           {"id": "y", "title": "undated", "status": "planned", "confidence": "none", "source": ["s:2"]}]})
        added, skipped = seed.accept(self.project, proposal)
        got = {r["id"]: str(r["status_since"]) for r in steps.load_steps(self.project)}
        self.assertEqual((added, got), (["x", "y"], {"x": "2026-10-01", "y": "None"}))

    def test_a_blocked_step_is_as_old_as_its_status_since_and_the_board_says_where_the_date_came_from(self):
        write_file(self.root / "viz" / "ledger" / "steps.yaml",
                   "- {id: s4, title: waits, status: blocked, status_since: 2026-11-06}\n- {id: s3, title: checked, status: sent_back}\n")
        self.iteration("it1")
        self.build()
        ledger = self.ledger()
        s4, s3 = ledger["auto-step-s4-blocked"], ledger["auto-step-s3-sent_back"]
        self.assertEqual((s4["since"], s4["since_basis"], blockers.age_days(s4)), ("2026-11-06", "from s4's status_since", 5))
        self.assertEqual((s3["since"], s3["since_basis"], blockers.age_days(s3)), ("2026-11-11", "first seen", 0))  # no date: first seen
        page = self.page()
        self.assertIn("| auto-step-s4-blocked | step s4 is blocked: waits | steps: s4 | technical | agent | 5 (from s4's status_since) |", page)
        self.assertIn("| auto-step-s3-sent_back | step s3 is sent back: checked | steps: s3 | technical | agent | 0 (first seen) |", page)

    def test_an_open_point_is_as_old_as_the_first_date_on_its_line_unless_that_date_lies_ahead(self):
        points = ("# Open points\n\n- **U1** choose the binning (2026-11-04): the user's choice.\n- **U2** a planned review (2026-12-31): not yet.\n"
                  "- **U3** no date at all: on the user's word.\n- **U4** a date on the next line only\n  (2026-11-01) does not count.\n")
        self.make(project_yaml="plan_doc: docs/open-points.md\n")
        write_file(self.root / "docs" / "open-points.md", points)
        self.iteration("it1")
        self.build()
        got = {k: (r["since"], r["since_basis"]) for k, r in self.ledger().items()}
        self.assertEqual(got, {"auto-open-point-U1": ("2026-11-04", "dated in the plan document"), "auto-open-point-U2": ("2026-11-11", "first seen"),
                               "auto-open-point-U3": ("2026-11-11", "first seen"), "auto-open-point-U4": ("2026-11-11", "first seen")})
        self.assertEqual(blockers.age_days(self.ledger()["auto-open-point-U1"]), 7)

    def test_an_unexpected_verdict_is_as_old_as_the_build_where_it_appeared_and_an_eye_disagreement_as_the_eye_record(self):
        with mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-08T09:00:00"}):
            self.iteration("it1", a=5.0, b=5.0)
            self.build()
            self.close()
            self.iteration("it2", with_targets="b", a=6.0, b=5.0)  # a moves, untargeted: unexpected, on the 8th
            self.build()
        with mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-09T09:00:00"}):
            self.assertEqual(self.viz("eye", "b", "worse", "--by", "user (test)")[0], 0)  # the eye looks on the 9th
        with mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-11T09:00:00"}):
            self.build()  # and the build that raises the blocker for it is on the 11th
            ledger = self.ledger()
            self.assertEqual((ledger["auto-unexpected-a-it2"]["since"], blockers.age_days(ledger["auto-unexpected-a-it2"])), ("2026-11-08", 3))
            self.assertEqual((ledger["auto-eye-b-it2"]["since"], blockers.age_days(ledger["auto-eye-b-it2"])), ("2026-11-09", 2))


# --------------------------------------------------------------------------------------------------------------
# C14, C15 — the status page: the question under test, the build in words, what cannot be judged, compute, probes

class QuestionUnderTestTests(PageCase):
    QUESTIONS = ("- {id: Q1, question: is the noise understood, state: open}\n- {id: Q2, question: does the model describe the first bins, state: under_test}\n"
                 "- {id: Q3, question: was the calibration right, state: answered}\n")

    def setUp(self):
        super().setUp()
        write_file(self.root / "viz" / "ledger" / "questions.yaml", self.QUESTIONS)

    def questions(self):
        from vizkit import questions

        return {q["id"]: q for q in questions.load_questions(self.project)}

    def top(self):
        return self.page().split("## 2.")[0]

    def test_opening_an_iteration_for_an_open_question_moves_it_to_under_test_and_adds_the_iteration_to_its_evidence(self):
        write_file(self.root / "cfg" / "it1.yaml", "c: it1\n")
        code, out, err = self.viz("iter", "open", "h", "--id", "it1", "--config", "cfg/it1.yaml", "--question", "Q1")
        self.assertEqual(code, 0, err)
        self.assertIn("question Q1: open → under_test; it1 added to its evidence", out)  # the ledger write is printed
        q = self.questions()["Q1"]
        self.assertEqual((q["state"], q["evidence"]["iterations"]), ("under_test", ["it1"]))
        self.assertIn("refreshed viz/out/STATUS.md", out)

    def test_a_question_that_is_already_under_test_or_closed_keeps_its_state_and_free_text_writes_nothing(self):
        self.iteration("a", question="Q2")
        self.build()
        self.close()
        q = self.questions()["Q2"]
        self.assertEqual((q["state"], q["evidence"]["iterations"]), ("under_test", ["a"]))  # the evidence only
        self.iteration("b", question="Q3")
        self.build()
        self.close()
        q = self.questions()["Q3"]
        self.assertEqual((q["state"], q["evidence"]["iterations"]), ("answered", ["b"]))  # a closed question is not reopened
        before = io.read_yaml(self.root / "viz" / "ledger" / "questions.yaml")
        write_file(self.root / "cfg" / "c.yaml", "c: c\n")
        code, out, err = self.viz("iter", "open", "h", "--id", "c", "--config", "cfg/c.yaml", "--question", "is the noise understood at all?")  # free text
        self.assertEqual(code, 0, err)
        self.assertNotIn("question ", out.split("refreshed")[0])
        self.assertEqual(io.read_yaml(self.root / "viz" / "ledger" / "questions.yaml"), before)

    def test_section_1_names_the_open_iterations_question_and_the_others_also_under_test(self):
        write_file(self.root / "cfg" / "it1.yaml", "c: it1\n")
        self.assertEqual(self.viz("iter", "open", "h1", "--id", "it1", "--config", "cfg/it1.yaml", "--question", "Q1")[0], 0)
        s = self.top()
        self.assertIn("- **Question under test:** Q1 (under_test) — is the noise understood", s)
        self.assertIn("- **Also under test:** Q2 (under_test) — does the model describe the first bins", s)
        self.assertIn("- **Newest build of it1:** none yet: the iteration has not been built", s)
        self.assertEqual(self.build()[0], 0)
        self.assertIn("- **Newest build of it1:** exit 0 (no check failed, no value unknown)", self.top())

    def test_a_question_given_as_text_is_the_question_under_test_and_no_question_means_none_named(self):
        write_file(self.root / "cfg" / "it1.yaml", "c: it1\n")
        self.assertEqual(self.viz("iter", "open", "h1", "--id", "it1", "--config", "cfg/it1.yaml", "--question", "is the noise understood at all?")[0], 0)
        self.assertIn("- **Question under test:** is the noise understood at all? (named by the open iteration; not in the questions ledger)", self.top())
        self.assertIn("- **Also under test:** Q2", self.top())
        self.build()
        self.close()
        self.iteration("it2")
        self.assertIn("- **Question under test:** none named by the open iteration", self.top())

    def test_the_build_in_words(self):
        card = {"header": {"iteration": "it1", "built_at": "t"}, "checks": [], "parameters": [{"id": "a", "verdict": "as_expected"}]}
        self.assertEqual(status.build_text(status._build_state(card, "it1")), "exit 0 (no check failed, no value unknown)")
        card["checks"] = [{"severity": "warn", "check": "empty_bins", "where": "w", "what": "x"}]
        self.assertEqual(status.build_text(status._build_state(card, "it1")), "exit 0 (no check failed, no value unknown): 1 warning")
        card["parameters"] = [{"id": "a", "verdict": "unknown"}, {"id": "b", "verdict": "unknown"}]
        card["checks"] = []
        self.assertEqual(status.build_text(status._build_state(card, "it1")), "exit 2 (some values are unknown): 2 values unknown (a, b)")
        card["checks"] = [{"severity": "fail", "check": "non_finite", "where": "parameter a", "what": "x"}]
        self.assertEqual(status.build_text(status._build_state(card, "it1")), "exit 3 (a check failed): non_finite on parameter a; 2 values unknown (a, b)")
        self.assertIsNone(status._build_state(card, "it2"))  # another iteration's build says nothing about this one

    def test_the_next_decisions_are_every_blocker_the_user_owns_whatever_its_kind_in_the_boards_order(self):
        self.assertEqual(self.viz("block", "add", "approve the compute", "--kind", "approval_compute", "--owner", "user", "--since", "2026-11-09")[0], 0)
        self.assertEqual(self.viz("block", "add", "check the fit by hand", "--kind", "technical", "--owner", "user", "--since", "2026-11-10")[0], 0)
        self.assertEqual(self.viz("block", "add", "a download returns 403", "--kind", "external_access", "--owner", "external", "--since", "2026-11-01")[0], 0)
        self.assertEqual(self.viz("block", "add", "decide the binning", "--kind", "user_decision", "--owner", "user", "--since", "2026-11-10")[0], 0)
        s = self.top()
        ids = re.findall(r"^\s+\d\. \*\*(B\d)\*\*", s, flags=re.M)
        self.assertEqual(ids, ["B1", "B4", "B2"])  # the oldest first, ties by kind; B3 is not the user's
        self.assertEqual(json.loads((self.root / "viz" / "out" / "status.json").read_text())["where"]["decisions_for_user"][0]["kind"], "approval_compute")


class FreshReaderTests(PageCase):
    def test_what_cannot_be_judged_now_lists_the_unknown_values_with_their_reason_code(self):
        write_file(self.root / "m.json", '{"a": {"value": NaN, "unc": 0.1}, "b": {"value": 5.0, "unc": 0.1}}')
        self.iteration("it1")
        self.build()
        page = (self.root / "viz" / "out" / "STATUS.md").read_text(encoding="utf-8")
        self.assertIn("**Cannot be judged now:**\n\n- `a` — unknown (extract_failed)", page)
        self.assertIn("- **Newest build of it1:** exit 3 (a check failed): non_finite on parameter a; 1 value unknown (a)", page)
        self.close(failing=True)
        self.iteration("it2", a=5.0, b=5.0)
        self.build()
        self.assertIn("**Cannot be judged now:** none", (self.root / "viz" / "out" / "STATUS.md").read_text(encoding="utf-8"))

    def test_compute_is_given_per_step_where_a_step_is_over_its_approval_next_to_the_total(self):
        write_file(self.root / "viz" / "ledger" / "steps.yaml",
                   "- {id: s1, title: a, status: closed, compute_s: {approved: 600, used: 300}}\n- {id: s2, title: b, status: closed, compute_s: {approved: 600, used: 900}}\n"
                   "- {id: s3, title: c, status: closed, compute_s: {approved: 100, used: 250}}\n- {id: s4, title: d, status: open, compute_s: {used: 50}}\n")
        self.iteration("it1")
        self.build()
        page = (self.root / "viz" / "out" / "status.json").read_text()
        j = json.loads(page)["progress"]["compute"]
        self.assertEqual((j["used_s"], j["approved_s"], j["over_s"]), (1500.0, 1300.0, 450.0))
        self.assertEqual([(o["step"], o["used_s"], o["approved_s"], o["over_s"]) for o in j["overruns"]], [("s2", 900.0, 600.0, 300.0), ("s3", 250.0, 100.0, 150.0)])
        md = (self.root / "viz" / "out" / "STATUS.md").read_text(encoding="utf-8")
        self.assertIn("**Compute:** 1500 s used of 1300 s approved in all; over its approval: s2: 900 s of 600 s, 300 s over; s3: 250 s of 100 s, 150 s over; **downloads** recorded: 0 B", md)


class ProbesInThePageTests(ProbeCase):
    """The probes run since the previous status: id, values, and the knob values marked outside."""

    def page(self):
        return (self.root / "viz" / "out" / "STATUS.md").read_text(encoding="utf-8")

    def test_a_probe_run_appears_in_section_3_until_the_next_build_has_seen_it(self):
        self.assertEqual(self.viz("probe", "run", "a_scan", "--yes")[0], 0)  # the command refreshes the page (C21)
        self.assertIn("- **Probe a_scan:** 5 values of x (1, 2, 3, 4, 6), outside at 6", self.page())
        write_file(self.root / "cfg" / "it1.yaml", "c: it1\n")
        self.assertEqual(self.viz("iter", "open", "h", "--id", "it1", "--config", "cfg/it1.yaml")[0], 0)
        self.assertEqual(self.viz("build", "--no-figures")[0], 0)  # the previous status (none) has not seen the probe: the build lists it
        self.assertIn("- **Probe a_scan:** 5 values of x (1, 2, 3, 4, 6), outside at 6", self.page())
        self.assertEqual(self.viz("build", "--no-figures")[0], 0)  # now the previous status has seen it
        self.assertIn("- **Probes run:** none", self.page())

    def test_a_probe_that_has_not_run_says_none_and_a_failed_value_is_named(self):
        self.assertEqual(self.viz("status")[0], 0)
        self.assertIn("- **Probes run:** none", self.page())
        write_file(self.root / "viz" / "probes.yaml", self.root.joinpath("viz", "probes.yaml").read_text().replace("[1, 2, 3, 4, 6]", "[1, bad, 3]"))
        code, out, err = self.viz("probe", "run", "a_scan", "--yes")
        self.assertEqual(code, 2)
        self.assertIn("1 failed (bad)", self.page())


# --------------------------------------------------------------------------------------------------------------
# C16, C17 — one decision, one row; the step board shows every blocker

class PlanPointTests(PageCase):
    def setUp(self):
        super().setUp()
        self.make(project_yaml="plan_doc: docs/open-points.md\n")
        write_file(self.root / "docs" / "open-points.md", "# Open points\n\n- **U2** approve the compute for step s5: on the user's yes.\n- **U7** another decision.\n")

    def test_a_declared_blocker_that_tracks_a_plan_point_keeps_the_build_from_raising_a_second_row(self):
        code, out, err = self.viz("block", "add", "approve the compute for step s5", "--kind", "user_decision", "--owner", "user", "--blocks", "steps=s5", "--plan-point", "U2")
        self.assertEqual(code, 0, err)
        self.assertIn("tracks plan point U2: the build raises none of its own", out)
        self.iteration("it1")
        self.build()
        self.assertEqual(sorted(self.ledger()), ["B1", "auto-open-point-U7"])  # none for U2
        page = self.page()
        self.assertIn("| B1 | approve the compute for step s5 | steps: s5; plan point U2 | user_decision | user |", page)
        self.assertEqual(page.count("approve the compute for step s5"), 2)  # the decision list and the board: once each
        self.assertIn("— blocks steps: s5 — plan point U2", page)

    def test_resolving_the_declared_blocker_by_hand_does_not_bring_the_automatic_one_back(self):
        self.assertEqual(self.viz("block", "add", "approve", "--kind", "user_decision", "--owner", "user", "--plan-point", "U2")[0], 0)
        self.iteration("it1")
        self.build()
        self.assertEqual(self.viz("block", "resolve", "B1", "the user said yes")[0], 0)
        self.build()
        self.assertEqual(sorted(self.ledger()), ["B1", "auto-open-point-U7"])  # the point is still open in the document: the decision was taken

    def test_an_automatic_blocker_raised_before_the_declared_one_is_resolved_with_the_reason(self):
        self.iteration("it1")
        self.build()
        self.assertIn("auto-open-point-U2", self.ledger())
        self.assertEqual(self.viz("block", "add", "approve", "--kind", "user_decision", "--owner", "user", "--plan-point", "U2")[0], 0)
        self.build()
        rec = self.ledger()["auto-open-point-U2"]
        self.assertEqual(rec["resolution"], "tracked by B1 (plan point U2)")
        self.assertEqual(sorted(k for k, r in self.ledger().items() if r["resolved"] is None), ["B1", "auto-open-point-U7"])

    def test_a_plan_point_must_look_like_a_point(self):
        code, out, err = self.viz("block", "add", "x", "--kind", "other", "--owner", "user", "--plan-point", "two words")
        self.assertEqual(code, 1)
        self.assertIn("--plan-point names a point of the plan document", err)


class StepBoardTests(Case):
    def test_the_step_board_shows_under_a_step_every_open_blocker_that_names_it_manual_ones_included(self):
        write_file(self.root / "viz" / "ledger" / "steps.yaml", "- {id: s4, title: waits, status: blocked}\n- {id: s5, title: running, status: open}\n- {id: s6, title: later, status: planned}\n")
        self.assertEqual(self.viz("block", "add", "approve the compute for step s5", "--kind", "user_decision", "--owner", "user", "--blocks", "steps=s5")[0], 0)
        self.assertEqual(self.viz("block", "add", "an old one", "--kind", "other", "--owner", "agent", "--blocks", "steps=s6")[0], 0)
        self.assertEqual(self.viz("block", "resolve", "B2", "done")[0], 0)  # resolved: no longer under s6
        self.iteration("it1")
        self.assertEqual(self.viz("build")[0], 0)
        with open(self.root / "viz" / "out" / "process" / "F4-board.csv", newline="", encoding="utf-8") as fh:
            rows = {r["id"]: r for r in csv.DictReader(fh)}
        self.assertEqual(rows["s5"]["blocked_by"], "B1: approve the compute for step s5 (user_decision, user)")  # an open step, with its blocker
        self.assertEqual(rows["s4"]["blocked_by"], "technical, owner agent (auto-step-s4-blocked)")
        self.assertEqual(rows["s6"]["blocked_by"], "")


# --------------------------------------------------------------------------------------------------------------
# C18 — a failed iteration may be closed, but never silently

class FailedCloseTests(Case):
    def failing_build(self):
        write_file(self.root / "m.json", '{"a": {"value": NaN, "unc": 0.1}, "b": {"value": 5.0, "unc": 0.1}}')
        self.iteration("it1")
        self.assertEqual(self.build()[0], 3)

    def test_closing_an_iteration_whose_newest_build_failed_a_check_is_refused_without_the_flag(self):
        self.failing_build()
        code, out, err = self.viz("iter", "close", "--reason", "r")
        self.assertEqual(code, 1)
        self.assertIn("the newest build of 'it1' failed a check (non_finite on parameter a)", err)
        self.assertIn("--with-failing-checks", err)
        self.assertIsNone(iterations.load_iterations(self.project)[0]["closed"])  # still open

    def test_with_the_flag_the_close_record_the_scorecard_and_the_page_say_so(self):
        self.failing_build()
        code, out, err = self.viz("iter", "close", "--reason", "the product was corrupted; kept as a record", "--with-failing-checks")
        self.assertEqual(code, 0, err)
        self.assertIn("closed with failing checks: non_finite on parameter a", out)
        rec = iterations.load_iterations(self.project)[0]
        self.assertEqual(rec["failing_checks"], [{"check": "non_finite", "where": "parameter a"}])
        d = self.root / "viz" / "out"
        for md in (d / "SCORECARD.md", d / "scorecards" / "it1.md"):
            self.assertIn("- **closed with failing checks:** non_finite on parameter a", md.read_text(encoding="utf-8"))
        for js in (d / "scorecard.json", d / "scorecards" / "it1.json"):
            self.assertEqual(json.loads(js.read_text())["header"]["closed_with_failing_checks"], [{"check": "non_finite", "where": "parameter a"}])
        page = (d / "STATUS.md").read_text(encoding="utf-8")
        self.assertIn("**Last closed iteration:** it1 — ", page)
        self.assertIn("**closed with failing checks:** non_finite on parameter a", page)

    def test_the_newest_build_rules_and_a_clean_iteration_closes_as_before(self):
        self.failing_build()
        write_file(self.root / "m.json", mj(a=5.0, b=5.0))
        self.assertEqual(self.build()[0], 0)  # rebuilt clean
        self.assertEqual(self.viz("iter", "close", "--reason", "r")[0], 0)
        self.assertEqual(iterations.load_iterations(self.project)[0].get("failing_checks"), [])
        self.assertNotIn("closed_with_failing_checks", json.loads((self.root / "viz" / "out" / "scorecard.json").read_text())["header"])


# --------------------------------------------------------------------------------------------------------------
# C19 — the F3 card cites the probe record by a digest without times

class ProbeCardDigestTests(ProbeCase):
    def test_two_runs_with_the_same_values_give_the_same_card_whatever_the_clock_and_the_durations(self):
        cards = []
        for now in ("2026-11-11T09:00:00", "2026-11-12T17:45:10"):
            with mock.patch.dict(os.environ, {"VIZ_NOW": now}):
                self.assertEqual(self.viz("probe", "run", "a_scan", "--yes")[0], 0)
            cards.append(json.loads((self.root / "viz" / "out" / "probes" / "a_scan" / "F3-a_scan.json").read_text(encoding="utf-8")))
        runs = self.runs()
        self.assertEqual(len(runs), 2)
        self.assertNotEqual(str(runs[0]["run_at"]), str(runs[1]["run_at"]))
        self.assertEqual(cards[0], cards[1])
        entry, = [i for i in cards[0]["inputs"] if i["path"].endswith("probes/a_scan.yaml")]
        self.assertEqual(set(entry), {"path", "values_sha256"})
        self.assertEqual(entry["values_sha256"], probes.record_digest(runs[0]))
        self.assertEqual(probes.record_digest(runs[0]), probes.record_digest(runs[1]))

    def test_the_digest_leaves_out_when_it_ran_and_how_long_each_value_took_and_nothing_else(self):
        self.assertEqual(self.viz("probe", "run", "a_scan", "--yes")[0], 0)
        rec = json.loads(json.dumps(self.runs()[0], default=str))
        first = probes.record_digest(rec)
        later = json.loads(json.dumps(rec))
        later["run_at"] = "2030-01-01T00:00:00"
        for v in later["values"]:
            v["seconds"] = 123.45
        self.assertEqual(probes.record_digest(later), first)  # times only
        other = json.loads(json.dumps(rec))
        other["values"][0]["params"]["a"]["value"] += 1.0
        self.assertNotEqual(probes.record_digest(other), first)
        again = json.loads(json.dumps(rec))
        again["runner"] += " --extra"
        self.assertNotEqual(probes.record_digest(again), first)


# --------------------------------------------------------------------------------------------------------------
# C20 — seeded titles: the heading in full, never inside a parenthesis, never the same for two records

class SeedTitleTests(TempCase):
    HEAD = "Third pass: check the table of records against the published values and fix the units in all of the records"

    def proposal(self, rows):
        table = "\n".join(f"| {sid} | {text} | done |" for sid, text in rows)
        doc = self.tmp / "demo" / "plan" / "PLAN.md"
        write_file(doc, f"# PLAN\n\n## Execution order\n\n| Step | What | Done when |\n|---|---|---|\n{table}\n")
        return seed.seed_proposal(doc)

    def test_records_that_would_share_a_title_are_extended_until_they_differ(self):
        prop = self.proposal([("1", self.HEAD + ", first pass, with the old table"), ("2", self.HEAD + ", second pass, with the new table"),
                              ("3", self.HEAD + ", third pass, with the new units")])
        titles = {r["id"]: r["title"] for r in prop["steps"]}
        self.assertEqual(len(set(titles.values())), 3)
        self.assertTrue(all(t.startswith("Third pass: check the table of records") for t in titles.values()))
        self.assertIn("first pass", titles["1"])
        self.assertIn("second pass", titles["2"])
        self.assertTrue(all(len(t) <= 145 for t in titles.values()), titles)  # extended one word boundary at a time, from the full heading

    def test_two_records_whose_headings_are_the_same_in_full_get_their_id(self):
        prop = self.proposal([("1", self.HEAD + ", exactly this"), ("2", self.HEAD + ", exactly this")])
        titles = {r["id"]: r["title"] for r in prop["steps"]}
        self.assertEqual(len(set(titles.values())), 2)
        self.assertTrue(titles["1"].endswith("[1]") and titles["2"].endswith("[2]"), titles)

    def test_no_title_is_longer_than_a_hundred_characters_unless_it_had_to_be_extended_and_none_ends_in_a_parenthesis(self):
        prop = self.proposal([("1", "Read the batch (4096 records, 1.5 GB, a first pass over every file, one file per job, then the rest) and then the check"),
                              ("2", "A short one")])
        titles = {r["id"]: r["title"] for r in prop["steps"]}
        self.assertEqual(titles["1"], "Read the batch (4096 records, 1.5 GB, a first pass over every file, one file per job, then the rest)…")  # R8.5: the parenthesis closes before the cut
        prop = self.proposal([("1", "Read the batch (4096 records, 1.5 GB, a first pass over every file, one file per job, then the rest of the files in the folder, in order) and then the check")])
        self.assertEqual({r["id"]: r["title"] for r in prop["steps"]}["1"], "Read the batch…")  # the cut inside an open parenthesis keeps its test
        self.assertEqual(titles["2"], "A short one")


# --------------------------------------------------------------------------------------------------------------
# C22, C23 — one diverging map; the versions

class StyleAndVersionTests(TempCase):
    def test_one_diverging_map_and_red_is_reserved_for_verdicts(self):
        self.assertEqual((style.DIVERGING, style.RESIDUAL_MAP, style.SEQUENTIAL), ("PuOr", "PuOr", "viridis"))
        found = [str(p.relative_to(REPO)) for p in sorted((REPO / "vizkit").rglob("*.py")) if re.search(r"RdBu|coolwarm|seismic|bwr|RdYlBu|\"RdGy", p.read_text(encoding="utf-8"))]
        self.assertEqual(found, [])  # no other diverging map anywhere in the tool

    def test_the_correlation_matrix_and_the_signed_panels_use_the_diverging_map(self):
        for name in ("f1_overlay.py", "f0_stages.py"):
            text = (REPO / "vizkit" / "figures" / name).read_text(encoding="utf-8")
            self.assertIn("style.DIVERGING", text, name)

    def test_the_tools_version_is_at_least_0_3_0_and_viz_prints_it(self):
        self.assertGreaterEqual(tuple(int(x) for x in __version__.split(".")), (0, 4, 0))  # C23/C24: 0.3.0 at step 4-0, 0.4.0 at 5-0, then the step's number at each step's last commit
        code, out, err = call_main("--version")
        self.assertEqual((code, out), (0, f"{__version__}\n"))


class ReproduceVersionTests(Case):
    def test_reproduce_says_when_the_snapshot_was_written_by_another_version(self):
        self.iteration("it1")
        self.build()
        self.close()
        code, out, err = self.viz("iter", "reproduce", "it1")
        self.assertNotIn("written by vizkit", out)  # the same version: nothing to say
        snap = self.root / "viz" / "out" / "snapshots" / "it1.json"
        data = json.loads(snap.read_text(encoding="utf-8"))
        os.chmod(snap, 0o644)
        data["tools_version"] = "0.1.0"
        snap.write_text(json.dumps(data, sort_keys=True, indent=1), encoding="utf-8")
        recs = iterations.load_iterations(self.project)
        recs[0]["snapshot_sha256"] = io.sha256_file(snap)
        iterations.save_iterations(self.project, recs)
        code, out, err = self.viz("iter", "reproduce", "it1")
        self.assertEqual(out.splitlines()[0], f"note: the snapshot of it1 was written by vizkit 0.1.0; this is vizkit {__version__}: "
                                              "a difference below may come from the tool, not from the products")


if __name__ == "__main__":
    unittest.main()
