import os
import unittest

from common import call_main

from test_iterations import IterCase
from vizkit import eye, io, iterations
from vizkit.errors import Refused, ValidationError


class EyeLedgerTests(IterCase):
    def add(self, param="s1", verdict="worse", by="user (test)", **kw):
        return eye.add_eye(self.project, self.watch, param, verdict, by, **kw)

    def test_a_record_is_appended_and_validated(self):
        self.open(iid="it1")
        rec = self.add(note="the tail looks off", figure="F1-s1")
        self.assertEqual(rec, {"param": "s1", "iteration": "it1", "verdict": "worse", "by": "user (test)", "seen_computed": False,
                               "figure": "F1-s1", "note": "the tail looks off", "at": "2026-11-10T09:00:00"})
        ledger = io.read_yaml(self.project.eye_path)
        self.assertEqual(ledger, [rec])
        self.assertEqual(list(ledger[0]), list(eye.RECORD_FIELDS))
        self.assertEqual(eye.load_eye(self.project), [rec])  # passes the schema

    def test_records_accumulate_in_order_and_may_repeat(self):
        self.open(iid="it1")
        self.add("s1", "worse")
        self.add("v1", "improved", by="agent (test)", seen_computed=True)
        self.add("s1", "as_expected", by="agent (test)")
        ledger = eye.load_eye(self.project)
        self.assertEqual([(r["param"], r["verdict"]) for r in ledger], [("s1", "worse"), ("v1", "improved"), ("s1", "as_expected")])
        self.assertEqual([r["seen_computed"] for r in ledger], [False, True, False])
        self.assertEqual([r["verdict"] for r in eye.eye_for(ledger, "s1", "it1")], ["worse", "as_expected"])
        self.assertEqual(eye.eye_for(ledger, "s1", "it2"), [])

    def test_the_iteration_defaults_to_the_open_one_else_the_newest_closed(self):
        with self.assertRaisesRegex(Refused, "no iteration yet"):
            self.add()
        self.run_one("it1")
        self.run_one("it2")
        self.assertEqual(self.add()["iteration"], "it2")  # none open: the newest closed
        self.open(iid="it3")
        self.assertEqual(self.add()["iteration"], "it3")  # the open one
        self.assertEqual(self.add(iteration="it1")["iteration"], "it1")  # explicit

    def test_records_may_be_added_after_an_iteration_closed_without_touching_its_snapshot(self):
        self.run_one("it1")
        path = iterations.snapshot_path(self.project, "it1")
        before = io.sha256_file(path)
        self.add(iteration="it1", verdict="unexpected")
        self.assertEqual(io.sha256_file(path), before)
        iterations.load_snapshot(self.project, iterations.find_record(iterations.load_iterations(self.project), "it1"))  # still verifies

    def test_refusals(self):
        self.open(iid="it1")
        with self.assertRaisesRegex(Refused, "no parameter 'ghost'"):
            self.add(param="ghost")
        with self.assertRaisesRegex(Refused, "must be one of as_expected, improved, worse, unexpected, unchanged, watch, unknown"):
            self.add(verdict="fine")
        for bad in ("", "  ", None):
            with self.assertRaisesRegex(Refused, "needs --by"):
                self.add(by=bad)
        with self.assertRaisesRegex(Refused, "no iteration 'zzz'"):
            self.add(iteration="zzz")
        self.assertEqual(eye.load_eye(self.project), [])  # nothing was written

    def test_a_ledger_that_breaks_the_schema_is_refused_when_read(self):
        self.open(iid="it1")
        io.write_yaml(self.project.eye_path, [{"param": "s1", "iteration": "it1", "verdict": "fine", "by": "x", "seen_computed": False,
                                              "figure": None, "note": None, "at": "t"}])
        with self.assertRaisesRegex(ValidationError, "eye.yaml.*field 'verdict'"):
            eye.load_eye(self.project)

    def test_the_computed_verdict_is_never_consulted(self):
        # recording works before any build: the eye verdict does not depend on the computed one
        self.open(iid="it1")
        self.assertFalse(iterations.snapshot_path(self.project, "it1").exists())
        self.add()

    def test_snapshot_form_drops_the_param_and_the_iteration(self):
        self.open(iid="it1")
        rec = self.add()
        self.assertEqual(set(eye.snapshot_form(rec)), {"verdict", "by", "seen_computed", "figure", "note", "at"})


class DisagreementTests(unittest.TestCase):
    def rec(self, verdict):
        return {"verdict": verdict}

    def test_a_disagreement_is_at_least_one_eye_verdict_that_differs(self):
        self.assertTrue(eye.disagrees("as_expected", [self.rec("worse")]))
        self.assertFalse(eye.disagrees("improved", [self.rec("improved")]))
        self.assertTrue(eye.disagrees("improved", [self.rec("improved"), self.rec("worse")]))
        self.assertFalse(eye.disagrees("improved", [self.rec("improved"), self.rec("improved")]))
        self.assertFalse(eye.disagrees("improved", []))

    def test_every_verdict_pair(self):
        for computed in eye.VERDICTS:
            for seen in eye.VERDICTS:
                # watch and unknown make no computed judgement: nothing for the eye to disagree with (C9)
                self.assertEqual(eye.disagrees(computed, [self.rec(seen)]), computed != seen and computed not in ("watch", "unknown"), (computed, seen))

    def test_watch_and_unknown_are_not_comparable(self):
        self.assertEqual([v for v in eye.VERDICTS if not eye.comparable(v)], ["watch", "unknown"])
        self.assertFalse(eye.comparable(None))
        self.assertFalse(eye.disagrees("watch", [self.rec("as_expected"), self.rec("worse")]))
        self.assertFalse(eye.disagrees("unknown", [self.rec("worse")]))
        self.assertTrue(eye.disagrees("unchanged", [self.rec("worse")]))


class EyeCommandTests(IterCase):
    def run_cmd(self, *args):
        return call_main("--project", str(self.root), "eye", *args)

    def test_command(self):
        self.open(iid="it1")
        code, out, err = self.run_cmd("s1", "worse", "--by", "user (test)", "--note", "looks off", "--figure", "F1")
        self.assertEqual((code, out.splitlines()[0], err), (0, "recorded: s1 worse (it1) by user (test)", ""))
        self.assertEqual(out.splitlines()[1:], ["refreshed viz/out/STATUS.md and status.json (a ledger changed)"])  # C21
        code, out, _ = self.run_cmd("v1", "improved", "--by", "agent", "--seen-computed", "--iteration", "it1")
        self.assertEqual(code, 0)
        ledger = eye.load_eye(self.project)
        self.assertEqual([r["seen_computed"] for r in ledger], [False, True])
        self.assertEqual(ledger[0]["figure"], "F1")

    def test_exit_codes(self):
        self.open(iid="it1")
        code, _, err = self.run_cmd("ghost", "worse", "--by", "x")
        self.assertEqual(code, 1)
        self.assertIn("no parameter 'ghost'", err)
        code, _, err = self.run_cmd("s1", "bad", "--by", "x")
        self.assertEqual(code, 1)
        self.assertIn("must be one of", err)
        code, _, err = self.run_cmd("s1", "worse")  # --by is required
        self.assertEqual(code, 1)
        self.assertIn("--by", err)


if __name__ == "__main__":
    unittest.main()
