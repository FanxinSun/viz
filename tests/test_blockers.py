"""Step 3-3: the questions and blockers ledgers, and the automatic blockers raised and resolved by every build."""

import json
import os
import unittest
from unittest import mock

from common import TempCase, call_main, load_all, make_project, write_file

from test_scorecard import PRODUCTS, PROV, p
from vizkit import blockers, io, ledgers, questions
from vizkit.errors import Refused, ValidationError

NOW = "2026-11-11T09:00:00"

OPEN_POINTS = """\
# Open points

- **U1** Folder name. *Closed:* the user said so.
- **U2** approve the compute for step s5: on the user's yes.
- **U3** An old question. *Retired* with the publication matters.
- **U4** A long one that goes on
  over two lines and says nothing yet,
  until here: *Closed* by the user.
- **U5** Another long one that goes on
  over two lines and is still open.
- Not an open point: just a bullet.

## Later heading

- **U6** after a heading, still an open point.
"""


def mj(**vals):
    return json.dumps({k: {"value": v, "unc": 0.1} for k, v in vals.items()})


class Case(TempCase):
    WATCH = p("a") + p("b")

    def setUp(self):
        super().setUp()
        self.env = mock.patch.dict(os.environ, {"VIZ_NOW": NOW})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.make()

    def make(self, watch=None, project_yaml=None, files=None):
        self.root = make_project(self.tmp, "proj", watch=watch or self.WATCH, products=PRODUCTS, project_yaml=project_yaml,
                                 files={"m.json": mj(a=5.0, b=5.0), **(files or {})})
        self.project, self.products, self.watch = load_all(self.root)

    def viz(self, *args):
        return call_main("--project", str(self.root), *args)

    def ledger(self):
        return {b["id"]: b for b in blockers.load_blockers(load_all(self.root)[0])}

    def iteration(self, iid, with_targets=None, question=None, **values):
        if values:
            write_file(self.root / "m.json", mj(**values))
        write_file(self.root / "cfg" / f"{iid}.yaml", f"c: {iid}\n")
        flags = (("--targets", with_targets) if with_targets else ()) + (("--question", question) if question else ())
        self.assertEqual(self.viz("iter", "open", f"h {iid}", "--id", iid, "--config", f"cfg/{iid}.yaml", *flags)[0], 0)

    def build(self, *flags):
        return self.viz("build", "--no-figures", *flags)

    def close(self, failing=False):
        self.assertEqual(self.viz("iter", "close", "--reason", "r", *(("--with-failing-checks",) if failing else ()))[0], 0)


class ParseTests(unittest.TestCase):
    def test_blocks(self):
        self.assertEqual(blockers.parse_blocks("steps=s4,s5,params=a,b,questions=Q1"), {"steps": ["s4", "s5"], "params": ["a", "b"], "questions": ["Q1"]})
        self.assertEqual(blockers.parse_blocks(None), {})
        for bad in ("things=x", "s4,s5"):
            with self.assertRaises(Refused, msg=bad):
                blockers.parse_blocks(bad)

    def test_next_id(self):
        self.assertEqual(blockers.next_id([]), "B1")
        self.assertEqual(blockers.next_id([{"id": "B1"}, {"id": "auto-x"}, {"id": "B7"}, {"id": "B7x"}]), "B8")

    def test_open_points_are_the_items_not_marked_closed_or_retired(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory(prefix="vizkit-op-") as tmp:
            doc = Path(tmp) / "docs" / "open-points.md"
            write_file(doc, OPEN_POINTS)
            found = blockers.open_points(doc)
        self.assertEqual([(f["id"], f["line"]) for f in found], [("U2", 4), ("U5", 9), ("U6", 15)])
        self.assertEqual(found[0]["text"], "approve the compute for step s5: on the user's yes.")
        self.assertEqual(found[1]["text"], "Another long one that goes on over two lines and is still open.")  # the continuation line is part of the item


class ManualTests(Case):
    def test_add_list_resolve_and_the_ages(self):
        code, out, err = self.viz("block", "add", "a download returns HTTP 403", "--kind", "external_access", "--owner", "external", "--since", "2026-11-01")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("added blocker B1 (external_access, owner external, since 2026-11-01)", out)
        code, out, err = self.viz("block", "add", "approve the compute for step s5", "--kind", "user_decision", "--owner", "user", "--since", "2026-11-08",
                                  "--blocks", "steps=s5,params=a", "--unblocks-by", "the user's yes")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.viz("block", "add", "today's", "--kind", "other", "--owner", "agent")[0], 0)  # since: today (VIZ_NOW)
        ledger = self.ledger()
        self.assertEqual(sorted(ledger), ["B1", "B2", "B3"])
        self.assertEqual((ledger["B2"]["blocks"], ledger["B2"]["unblocks_by"], ledger["B2"]["auto"]), ({"steps": ["s5"], "questions": [], "params": ["a"]}, "the user's yes", False))
        self.assertEqual(ledger["B3"]["since"], "2026-11-11")
        self.assertEqual([blockers.age_days(ledger[i]) for i in ("B1", "B2", "B3")], [10, 3, 0])
        out = self.viz("block", "list")[1].splitlines()
        self.assertEqual([l.split()[0] for l in out[1:]], ["B2", "B1", "B3"])  # the user's first, then the oldest
        self.assertIn("3 d", out[1])
        self.assertEqual(self.viz("block", "resolve", "B1", "the portal came back")[0], 0)
        self.assertEqual(ledger_ids(self.viz("block", "list")[1]), ["B2", "B3"])  # a resolved one is not on the board
        self.assertIn("B1", self.viz("block", "list", "--all")[1])
        rec = self.ledger()["B1"]
        self.assertEqual((rec["resolved"], rec["resolution"]), ("2026-11-11", "the portal came back"))

    def test_refusals(self):
        self.assertEqual(self.viz("block", "add", "x", "--kind", "user_decision", "--owner", "user", "--id", "B1")[0], 0)
        for args, needle in ((("add", "x", "--kind", "nonsense", "--owner", "user"), "kind must be one of"),
                             (("add", "x", "--kind", "other", "--owner", "boss"), "owner must be one of"),
                             (("add", "x", "--kind", "other", "--owner", "user", "--id", "B1"), "exists already"),
                             (("add", "x", "--kind", "other", "--owner", "user", "--since", "yesterday"), "must be a date"),
                             (("add", "  ", "--kind", "other", "--owner", "user"), "needs a description"),
                             (("resolve", "B9", "x"), "no blocker 'B9'"), (("resolve", "B1", " "), "needs its resolution")):
            code, out, err = self.viz("block", *args)
            self.assertEqual(code, 1, args)
            self.assertIn(needle, err, args)
        self.assertEqual(self.viz("block", "resolve", "B1", "done")[0], 0)
        self.assertIn("was resolved on 2026-11-11: done", self.viz("block", "resolve", "B1", "again")[2])

    def test_the_age_follows_the_clock(self):
        self.assertEqual(self.viz("block", "add", "x", "--kind", "other", "--owner", "user", "--since", "2026-11-01")[0], 0)
        rec = self.ledger()["B1"]
        for now, age in (("2026-11-01T00:00:00", 0), ("2026-11-02T23:59:59", 1), ("2026-11-11T09:00:00", 10), ("2026-10-01T00:00:00", 0)):  # never negative
            with mock.patch.dict(os.environ, {"VIZ_NOW": now}):
                self.assertEqual(blockers.age_days(rec), age, now)


def ledger_ids(listing: str):
    return [l.split()[0] for l in listing.splitlines()[1:]]


class BoardOrderTests(unittest.TestCase):
    def rec(self, bid, kind, owner, since, resolved=None):
        return blockers.normalise({"id": bid, "what": bid, "kind": kind, "owner": owner, "since": since, "resolved": resolved})

    def test_the_users_first_then_the_oldest_then_kind_then_id(self):
        import datetime

        today = datetime.date(2026, 11, 11)
        records = [
            self.rec("e", "technical", "agent", "2026-11-11"), self.rec("d", "external_access", "external", "2026-11-01"),
            self.rec("c", "approval_compute", "user", "2026-11-11"), self.rec("b", "user_decision", "user", "2026-11-11"),
            self.rec("a", "user_decision", "user", "2026-11-08"), self.rec("f", "technical", "agent", "2026-11-11"),
            self.rec("g", "other", "agent", "2026-11-11"), self.rec("h", "waiting_on_session", "agent", "2026-11-11"),
            self.rec("i", "user_decision", "user", "2026-11-01", resolved="2026-11-02"),
        ]
        self.assertEqual([r["id"] for r in blockers.board(records, today)], ["a", "b", "c", "d", "h", "e", "f", "g"])
        # same age, same owner: by kind in the stated order: user_decision (b) before approval_compute (c); waiting_on_session before technical

    def test_the_resolved_since(self):
        records = [self.rec("a", "other", "user", "2026-11-01", resolved="2026-11-05"), self.rec("b", "other", "user", "2026-11-01", resolved="2026-11-10"),
                   self.rec("c", "other", "user", "2026-11-01")]
        self.assertEqual([r["id"] for r in blockers.resolved_since(records, "2026-11-06")], ["b"])
        self.assertEqual([r["id"] for r in blockers.resolved_since(records, None)], ["a", "b"])


class AutomaticTests(Case):
    def test_a_failing_check_raises_a_technical_blocker_for_the_agent_and_resolves_when_it_passes(self):
        write_file(self.root / "m.json", '{"a": {"value": NaN, "unc": 0.1}, "b": {"value": 5.0, "unc": 0.1}}')
        self.iteration("it1")
        code, out, err = self.build()
        self.assertEqual(code, 3)
        self.assertIn("blockers: 1 raised, 0 resolved", out)
        (bid, rec), = self.ledger().items()
        self.assertEqual(bid, "auto-check-non_finite-parameter-a")
        self.assertEqual((rec["kind"], rec["owner"], rec["auto"], rec["since"], rec["resolved"]), ("technical", "agent", True, "2026-11-11", None))
        self.assertEqual(rec["blocks"]["params"], ["a"])
        self.assertIn("a check fails (non_finite): parameter a", rec["what"])
        self.assertEqual(rec["source"], "check non_finite at it1")
        self.assertEqual(self.viz("iter", "close", "--reason", "r")[0], 1)  # C18: a failed iteration is not closed silently
        self.close(failing=True)
        self.iteration("it2", a=5.0, b=5.0)
        code, out, err = self.build()
        self.assertEqual(code, 0, err)
        self.assertIn("blockers: 0 raised, 1 resolved", out)
        rec = self.ledger()[bid]
        self.assertEqual((rec["resolved"], rec["resolution"], rec["since"]), ("2026-11-11", "cause disappeared at it2", "2026-11-11"))  # the record is kept

    def test_a_step_that_is_blocked_or_sent_back_raises_a_blocker_that_resolves_when_it_leaves_that_state(self):
        write_file(self.root / "viz" / "ledger" / "steps.yaml",
                   "- {id: s3, title: checked, status: sent_back}\n- id: s4\n  title: waits\n  status: blocked\n  notes: [kind=approval_compute owner=user]\n"
                   "- {id: s5, title: fine, status: open}\n")
        self.iteration("it1")
        self.build()
        got = {k: (r["kind"], r["owner"], r["blocks"]["steps"], r["auto"]) for k, r in self.ledger().items()}
        self.assertEqual(got, {"auto-step-s3-sent_back": ("technical", "agent", ["s3"], True), "auto-step-s4-blocked": ("approval_compute", "user", ["s4"], True)})
        self.assertEqual(self.ledger()["auto-step-s4-blocked"]["what"], "step s4 is blocked: waits")
        self.assertEqual(self.ledger()["auto-step-s3-sent_back"]["source"], "the steps ledger: step s3 is sent_back")
        self.assertEqual(self.viz("ledger", "set", "s4", "status=closed")[0], 0)
        self.assertEqual(self.viz("ledger", "set", "s3", "status=blocked")[0], 0)  # another state of the same step: another blocker
        code, out, err = self.build()
        self.assertIn("blockers: 1 raised, 2 resolved", out)
        ledger = self.ledger()
        self.assertEqual({k: r["resolved"] is None for k, r in ledger.items()}, {"auto-step-s3-sent_back": False, "auto-step-s4-blocked": False, "auto-step-s3-blocked": True})
        self.assertEqual(ledger["auto-step-s3-sent_back"]["resolution"], "cause disappeared at it1")
        self.assertEqual(ledger["auto-step-s3-blocked"]["kind"], "technical")  # no kind= in its notes

    def test_a_step_blocked_again_is_a_new_record(self):
        write_file(self.root / "viz" / "ledger" / "steps.yaml", "- {id: s4, title: waits, status: blocked}\n")
        self.iteration("it1")
        self.build()
        self.assertEqual(self.viz("ledger", "set", "s4", "status=open")[0], 0)
        self.build()
        self.assertEqual(self.ledger()["auto-step-s4-blocked"]["resolution"], "cause disappeared at it1")
        self.assertEqual(self.viz("ledger", "set", "s4", "status=blocked")[0], 0)
        code, out, err = self.build()
        self.assertIn("blockers: 1 raised, 0 resolved", out)
        ledger = self.ledger()
        self.assertEqual(sorted(ledger), ["auto-step-s4-blocked", "auto-step-s4-blocked~2"])
        self.assertIsNone(ledger["auto-step-s4-blocked~2"]["resolved"])
        self.build()  # nothing new
        self.assertEqual(sorted(self.ledger()), ["auto-step-s4-blocked", "auto-step-s4-blocked~2"])

    def test_an_unexpected_verdict_without_on_unexpected_asks_the_user_and_stays_asked_until_someone_resolves_it(self):
        self.iteration("it1", a=5.0, b=5.0)
        self.build()
        self.assertEqual(self.ledger(), {})
        self.close()
        self.iteration("it2", a=11.0, b=5.0)  # a leaves its band with no target: unexpected
        self.build()
        (bid, rec), = self.ledger().items()
        self.assertEqual(bid, "auto-unexpected-a-it2")  # the id carries the iteration where it was raised (C12)
        self.assertEqual((rec["kind"], rec["owner"], rec["blocks"]["params"], rec["since"], rec["since_basis"], rec["note"]), ("user_decision", "user", ["a"], "2026-11-11", None, None))
        self.assertIn("decide what this unexpected result triggers: a (left_expectation)", rec["what"])
        self.assertEqual(rec["cause"], {"family": "unexpected", "key": "a", "iteration": "it2", "reason": "left_expectation"})
        self.close()
        self.iteration("it3")  # a stays outside: unchanged, no longer unexpected
        code, out, err = self.build()
        self.assertNotIn("resolved", out)  # a decision asked is not withdrawn by the build
        rec = self.ledger()[bid]
        self.assertEqual((rec["resolved"], rec["note"]), (None, "no longer seen since it3"))  # open, with the note the board shows
        self.close()
        self.iteration("it4", a=5.0)  # a is back inside its band
        self.build()
        self.assertEqual((self.ledger()[bid]["resolved"], self.ledger()[bid]["note"]), (None, "no longer seen since it3"))  # the first note stays
        self.assertEqual(self.viz("block", "resolve", bid, "decided: keep the band, re-run the seed")[0], 0)
        self.assertEqual(self.ledger()[bid]["resolution"], "decided: keep the band, re-run the seed")

    def test_a_parameter_that_turns_unexpected_again_while_its_blocker_is_open_raises_no_second_one(self):
        self.iteration("it1", a=5.0, b=5.0)
        self.build()
        self.close()
        self.iteration("it2", with_targets="b", a=6.0, b=5.0)  # a moves, and only b was targeted: a side effect, unexpected
        self.build()
        self.close()
        self.iteration("it3", with_targets="b", a=6.0, b=5.0)  # unchanged: the cause is gone
        self.build()
        self.assertEqual(self.ledger()["auto-unexpected-a-it2"]["note"], "no longer seen since it3")
        self.close()
        self.iteration("it4", with_targets="b", a=7.0, b=5.0)  # moves again, untargeted: unexpected again
        code, out, err = self.build()
        self.assertEqual(sorted(self.ledger()), ["auto-unexpected-a-it2"])  # no second blocker
        self.assertNotIn("raised", out)
        self.assertIsNone(self.ledger()["auto-unexpected-a-it2"]["note"])  # and the note "no longer seen since" is gone: the cause is back

    def test_an_unexpected_verdict_whose_parameter_says_what_it_triggers_raises_nothing(self):
        self.make(watch=p("a", extra="  on_unexpected: re-run the seed first\n") + p("b"))
        self.iteration("it1", a=5.0, b=5.0)
        self.build()
        self.close()
        self.iteration("it2", a=11.0, b=5.0)
        self.build()
        self.assertEqual(self.ledger(), {})

    def test_a_blocker_resolved_by_hand_stays_resolved_while_its_cause_lasts_and_a_new_occurrence_raises_a_new_one(self):
        self.iteration("it1", a=5.0, b=5.0)
        self.build()
        self.close()
        self.iteration("it2", with_targets="b", a=6.0, b=5.0)
        self.build()
        self.assertEqual(self.viz("block", "resolve", "auto-unexpected-a-it2", "decided: re-run the seed, then show the user")[0], 0)
        code, out, err = self.build()  # the cause is still there, at the same iteration: it has been decided
        self.assertNotIn("raised", out)
        self.assertEqual(list(self.ledger()), ["auto-unexpected-a-it2"])
        self.assertEqual(self.ledger()["auto-unexpected-a-it2"]["resolution"], "decided: re-run the seed, then show the user")
        self.close()
        self.iteration("it3", with_targets="b", a=6.0, b=5.0)  # unchanged
        self.build()
        self.close()
        self.iteration("it4", with_targets="b", a=7.0, b=5.0)  # unexpected again: after a resolution by hand, a new occurrence raises a new blocker
        code, out, err = self.build()
        self.assertIn("blockers: 1 raised, 0 resolved", out)
        ledger = self.ledger()
        self.assertEqual(sorted(ledger), ["auto-unexpected-a-it2", "auto-unexpected-a-it4"])
        self.assertIsNotNone(ledger["auto-unexpected-a-it2"]["resolved"])
        self.assertIsNone(ledger["auto-unexpected-a-it4"]["resolved"])

    def test_an_eye_computation_disagreement_asks_the_agent_to_look_again_and_stays_asked_until_someone_resolves_it(self):
        self.iteration("it1", a=5.0, b=5.0)
        self.build()
        self.close()
        self.iteration("it2", a=5.0, b=5.0)
        self.build()
        self.assertEqual(self.viz("eye", "b", "worse", "--by", "user (test)")[0], 0)
        code, out, err = self.build()
        self.assertIn("blockers: 1 raised", out)
        (bid, rec), = self.ledger().items()
        self.assertEqual(bid, "auto-eye-b-it2")
        self.assertEqual((rec["kind"], rec["owner"], rec["blocks"]["params"]), ("technical", "agent", ["b"]))
        self.assertIn("look again: for b the eye said worse at it2 and the computation as_expected", rec["what"])
        self.assertEqual(rec["cause"], {"family": "eye", "key": "b@it2", "param": "b", "iteration": "it2", "eye": ["worse"], "computed": "as_expected"})
        self.assertEqual(rec["since"], "2026-11-11")  # the date of the eye record
        self.close()
        self.iteration("it3")
        code, out, err = self.build()
        self.assertNotIn("resolved", out)
        rec = self.ledger()[bid]
        self.assertEqual((rec["resolved"], rec["note"]), (None, "no longer seen since it3"))  # C12: stays open
        self.assertEqual(self.viz("block", "resolve", bid, "looked again: the eye was misled by the log axis")[0], 0)
        self.assertIsNotNone(self.ledger()[bid]["resolved"])

    def test_a_watch_only_parameter_cannot_disagree_with_the_eye_so_it_raises_nothing(self):
        self.make(watch=p("a") + p("w", exp="{kind: watch}", sig=None))
        self.iteration("it1", a=5.0, w=1.0)
        self.build()
        self.assertEqual(self.viz("eye", "w", "worse", "--by", "user (test)")[0], 0)
        self.build()
        self.assertEqual(self.ledger(), {})  # C9: watch is not comparable with an eye verdict

    def test_an_open_point_of_the_plan_document_needs_the_user_until_its_line_says_closed(self):
        write_file(self.root / "docs" / "open-points.md", OPEN_POINTS)
        self.make(project_yaml="plan_doc: docs/open-points.md\n")
        write_file(self.root / "docs" / "open-points.md", OPEN_POINTS)
        self.iteration("it1")
        code, out, err = self.build()
        self.assertEqual(code, 0, err)
        self.assertIn("blockers: 3 raised, 0 resolved", out)
        ledger = self.ledger()
        self.assertEqual(sorted(ledger), ["auto-open-point-U2", "auto-open-point-U5", "auto-open-point-U6"])
        rec = ledger["auto-open-point-U2"]
        self.assertEqual((rec["kind"], rec["owner"], rec["since"], rec["source"]), ("user_decision", "user", "2026-11-11", "docs/open-points.md:4"))
        self.assertIn("open point U2: approve the compute for step s5: on the user's yes.", rec["what"])
        text = (self.root / "docs" / "open-points.md").read_text().replace("- **U2** approve the compute for step s5: on the user's yes.",
                                                                           "- **U2** approve the compute for step s5: *Closed:* the user said yes.")
        write_file(self.root / "docs" / "open-points.md", text)
        self.close()
        self.iteration("it2")
        code, out, err = self.build()
        self.assertIn("blockers: 0 raised, 1 resolved", out)
        self.assertEqual(self.ledger()["auto-open-point-U2"]["resolution"], "cause disappeared at it2")
        self.assertEqual(sorted(k for k, r in self.ledger().items() if r["resolved"] is None), ["auto-open-point-U5", "auto-open-point-U6"])

    def test_a_plan_document_that_is_not_there_refuses_the_build_before_it_does_anything(self):
        self.make(project_yaml="plan_doc: docs/none.md\n")
        self.iteration("it1")
        code, out, err = self.build()
        self.assertEqual(code, 1)
        self.assertIn("plan_doc names docs/none.md, which is not a file", err)
        self.assertFalse((self.root / "viz" / "out" / "SCORECARD.md").exists())
        self.assertEqual(self.ledger(), {})

    def test_the_since_of_an_automatic_blocker_is_the_day_it_first_appeared_and_is_kept(self):
        write_file(self.root / "viz" / "ledger" / "steps.yaml", "- {id: s4, title: waits, status: blocked}\n")
        with mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-01T10:00:00"}):
            self.iteration("it1")
            self.build()
        with mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-09T10:00:00"}):
            self.build()  # a later build of the same iteration: the cause is the same one
            rec = self.ledger()["auto-step-s4-blocked"]
            self.assertEqual((rec["since"], blockers.age_days(rec)), ("2026-11-01", 8))

    def test_manual_blockers_are_never_touched_by_a_build(self):
        self.assertEqual(self.viz("block", "add", "waiting for the portal", "--kind", "external_access", "--owner", "external", "--since", "2026-11-01")[0], 0)
        before = self.ledger()["B1"]
        write_file(self.root / "viz" / "ledger" / "steps.yaml", "- {id: s4, title: waits, status: blocked}\n")
        self.iteration("it1")
        self.build()
        self.assertEqual(self.ledger()["B1"], before)
        self.assertEqual(sorted(self.ledger()), ["B1", "auto-step-s4-blocked"])

    def test_the_ledger_stays_valid_and_sorted(self):
        write_file(self.root / "viz" / "ledger" / "steps.yaml", "- {id: s9, title: z, status: blocked}\n- {id: s1, title: a, status: sent_back}\n")
        self.iteration("it1")
        self.build()
        ids = [r["id"] for r in io.read_yaml(self.root / "viz" / "ledger" / "blockers.yaml")]
        self.assertEqual(ids, sorted(ids))
        self.assertEqual(len(blockers.load_blockers(self.project)), 2)

    def test_the_board_figure_lists_the_open_blockers_and_marks_the_users(self):
        write_file(self.root / "viz" / "ledger" / "steps.yaml", "- {id: s4, title: waits, status: blocked, notes: [kind=user_decision owner=user]}\n- {id: s3, title: x, status: sent_back}\n")
        self.assertEqual(self.viz("block", "add", "a download returns HTTP 403", "--kind", "external_access", "--owner", "external", "--since", "2026-11-01")[0], 0)
        self.iteration("it1")
        code, out, err = self.viz("build")
        self.assertEqual(code, 0, err)
        d = self.root / "viz" / "out" / "process"
        card = json.loads((d / "F4-blockers.json").read_text(encoding="utf-8"))
        self.assertEqual([(m["element"], m["label"]) for m in card["marked"]], [("auto-step-s4-blocked", "needs the user")])
        import csv

        with open(d / "F4-blockers.csv", newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual([r["id"] for r in rows], ["auto-step-s4-blocked", "B1", "auto-step-s3-sent_back"])  # the user's, then the older external one, then the agent's
        self.assertEqual([r["age_days"] for r in rows], ["0", "10", "0"])


class QuestionTests(Case):
    def test_states_closing_and_evidence(self):
        code, out, err = self.viz("question", "add", "Q1", "does the new model describe bin 7?")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("added question Q1 (open)", out)
        self.assertEqual(self.viz("question", "set-state", "Q1", "under_test", "--note", "testing in it4")[0], 0)
        rec = {r["id"]: r for r in questions.load_questions(self.project)}["Q1"]
        self.assertEqual((rec["state"], rec["closed"], rec["note"], rec["opened"]), ("under_test", None, "testing in it4", NOW))
        self.assertEqual(self.viz("question", "evidence", "Q1", "--iteration", "it4", "--param", "spectrum", "--figure", "F1-spectrum")[0], 0)
        self.assertEqual(self.viz("question", "evidence", "Q1", "--iteration", "it4", "--iteration", "it5")[0], 0)  # it4 is not repeated
        rec = questions.load_questions(self.project)[0]
        self.assertEqual(rec["evidence"], {"params": ["spectrum"], "iterations": ["it4", "it5"], "figures": ["F1-spectrum"]})
        for state in ("supported", "refuted", "answered"):
            self.assertEqual(self.viz("question", "set-state", "Q1", state)[0], 0)
            self.assertEqual(questions.load_questions(self.project)[0]["closed"], NOW, state)
        for state in ("parked", "open", "under_test"):
            self.assertEqual(self.viz("question", "set-state", "Q1", state)[0], 0)
            self.assertIsNone(questions.load_questions(self.project)[0]["closed"], state)
        listing = self.viz("question", "list")[1].splitlines()
        self.assertEqual(listing[0].split(), ["id", "state", "question", "evidence", "opened", "closed"])
        self.assertIn("1 params, 2 iterations, 1 figures", listing[1])

    def test_refusals(self):
        self.assertEqual(self.viz("question", "add", "Q1", "text")[0], 0)
        for args, needle in ((("add", "Q1", "again"), "exists already"), (("add", "bad id", "t"), "invalid question id"), (("add", "Q2", " "), "needs its text"),
                             (("add", "Q2", "t", "--state", "maybe"), "state must be one of"), (("set-state", "Q9", "open"), "no question 'Q9'"),
                             (("set-state", "Q1", "done"), "state must be one of"), (("evidence", "Q1"), "give some evidence")):
            code, out, err = self.viz("question", *args)
            self.assertEqual(code, 1, args)
            self.assertIn(needle, err, args)

    def test_an_iteration_names_its_question_by_id_or_by_text(self):
        write_file(self.root / "cfg" / "c.yaml", "c: 1\n")
        # no ledger yet: a word is kept as it is (the question may live in another document)
        self.assertEqual(self.viz("iter", "open", "h", "--id", "it1", "--question", "Q7", "--config", "cfg/c.yaml")[0], 0)
        self.assertEqual(self.viz("build", "--no-figures")[0], 0)
        self.close()
        self.assertEqual(self.viz("question", "add", "Q1", "the question")[0], 0)
        code, out, err = self.viz("iter", "open", "h", "--id", "it2", "--question", "Q9", "--config", "cfg/c.yaml")
        self.assertEqual(code, 1)
        self.assertIn("no question 'Q9' in the questions ledger (known: Q1)", err)
        self.assertEqual(self.viz("iter", "open", "h", "--id", "it2", "--question", "does the toy pipeline behave?", "--config", "cfg/c.yaml")[0], 0)  # text is free
        self.assertEqual(self.build()[0], 0)
        self.close()
        self.assertEqual(self.viz("iter", "open", "h", "--id", "it3", "--question", "Q1", "--config", "cfg/c.yaml")[0], 0)
        self.assertEqual({r["id"]: r["question"] for r in iterations_of(self.project)}, {"it1": "Q7", "it2": "does the toy pipeline behave?", "it3": "Q1"})


def iterations_of(project):
    from vizkit import iterations

    return iterations.load_iterations(project)


if __name__ == "__main__":
    unittest.main()
