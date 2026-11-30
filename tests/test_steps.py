"""Step 3-2: the steps ledger (no ordering, sorted writing, the commands), the `proc.*` process parameters and the F4 figures."""

import json
import os
import unittest
from unittest import mock

from common import TempCase, call_main, load_all, make_project, write_file

from test_scorecard import PRODUCTS, PROV, p
from vizkit import build, iterations, io, ledgers, steps
from vizkit.cards import validate_card
from vizkit.errors import Refused, ValidationError

NOW = "2026-11-11T09:00:00"

STEPS_YAML = """\
- id: s0
  title: the first step
  status: closed
  opened: 2026-10-20T09:00:00
  closed: 2026-10-22T09:00:00
  passes: 1
- id: s1
  title: the second step
  status: closed
  opened: 2026-10-23T09:00:00
  closed: 2026-10-30T09:00:00
  passes: 2
  compute_s: {approved: 600, used: 300}
- id: s2
  title: the third step
  status: closed
  opened: 2026-10-31T09:00:00
  closed: 2026-11-04T09:00:00
  passes: 1
  compute_s: {approved: 600, used: 900}
- id: s3
  title: sent back
  status: sent_back
  opened: 2026-11-05T09:00:00
  passes: 1
- id: s4
  title: waits for an approval
  status: blocked
  notes:
  - kind=approval_compute owner=user
- id: s4.1
  title: a sub-step
  parent: s4
  status: planned
- id: s5
  title: running now
  status: open
  opened: 2026-11-09T09:00:00
- id: s6
  title: later
  status: planned
"""


class StepsCase(TempCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"VIZ_NOW": NOW})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.root = make_project(self.tmp, "proj", watch=p("a"), products=PRODUCTS, files={"m.json": json.dumps({"a": {"value": 1.0, "unc": 0.1}})})
        self.project, self.products, self.watch = load_all(self.root)

    def viz(self, *args):
        return call_main("--project", str(self.root), *args)

    def write_steps(self, text=STEPS_YAML):
        write_file(self.root / "viz" / "ledger" / "steps.yaml", text)

    def on_disk(self):
        return io.read_yaml(self.root / "viz" / "ledger" / "steps.yaml")  # vizkit's loader keeps a timestamp a string


class NoOrderingTests(StepsCase):
    FORBIDDEN = ["order", "sequence", "seq", "next", "previous_step", "after", "before", "then", "priority", "rank", "position", "step_number"]

    def test_every_forbidden_key_is_rejected_on_a_record(self):
        for key in self.FORBIDDEN:
            self.write_steps(f"- id: s0\n  title: t\n  status: closed\n  {key}: 3\n")
            with self.assertRaises(ValidationError, msg=key) as cm:
                steps.load_steps(self.project)
            text = str(cm.exception)
            self.assertIn(f"the key '{key}' is an ordering", text)
            self.assertNotIn("machine rule", text)  # step 6-6-3 R8.2: no private rule is named in a message
            self.assertIn("a ledger records states and carries no ordering", text)
            self.assertIn("item 's0'", text)

    def test_the_key_is_rejected_wherever_it_is_nested_and_whatever_its_case(self):
        self.write_steps("- id: s0\n  title: t\n  status: closed\n  compute_s: {approved: 1, Next: s1}\n")
        with self.assertRaisesRegex(ValidationError, "the key 'Next' is an ordering"):
            steps.load_steps(self.project)
        self.write_steps("order: [s0, s1]\nsteps:\n- {id: s0, title: t, status: closed}\n")  # a mapping with an order list at the top
        with self.assertRaisesRegex(ValidationError, "the key 'order' is an ordering"):
            steps.load_steps(self.project)
        self.write_steps("- id: s0\n  title: t\n  status: closed\n  decisions:\n  - {before: s1}\n")
        with self.assertRaisesRegex(ValidationError, "the key 'before' is an ordering"):
            steps.load_steps(self.project)

    def test_words_inside_text_are_not_keys(self):
        self.write_steps("- id: s0\n  title: the next order of business, after the rank and the priority\n  status: closed\n  notes: [position=3, then next]\n")
        self.assertEqual(steps.load_steps(self.project)[0]["id"], "s0")

    def test_the_set_command_refuses_an_ordering_key_with_the_rule(self):
        self.write_steps()
        code, out, err = self.viz("ledger", "set", "s0", "priority=1")
        self.assertEqual(code, 1)
        self.assertIn("the key 'priority' is an ordering", err)
        self.assertEqual(self.on_disk()[0], io.load_yaml_text(STEPS_YAML)[0])  # nothing changed

    def test_the_other_ledgers_reject_the_same_keys(self):
        write_file(self.root / "viz" / "ledger" / "questions.yaml", "- id: Q1\n  question: q\n  state: open\n  rank: 1\n")
        with self.assertRaisesRegex(ValidationError, "the key 'rank' is an ordering"):
            from vizkit import questions

            questions.load_questions(self.project)
        write_file(self.root / "viz" / "ledger" / "blockers.yaml", "- id: B1\n  what: w\n  kind: other\n  owner: user\n  since: x\n  after: B0\n")
        with self.assertRaisesRegex(ValidationError, "the key 'after' is an ordering"):
            from vizkit import blockers

            blockers.load_blockers(self.project)


class WriterAndValidatorTests(StepsCase):
    def test_records_are_always_written_sorted_by_id(self):
        for sid in ("s9", "s1", "s5", "s10"):
            self.assertEqual(self.viz("ledger", "open", sid, "--title", sid)[0], 0)
        self.assertEqual([r["id"] for r in self.on_disk()], ["s1", "s10", "s5", "s9"])  # a plain sort of the ids; the position means nothing
        self.assertEqual(self.viz("ledger", "set", "s9", "status=closed")[0], 0)
        self.assertEqual([r["id"] for r in self.on_disk()], ["s1", "s10", "s5", "s9"])
        # a file written in another order is read as it is and rewritten sorted by the next command
        self.write_steps("- {id: b, title: b, status: planned}\n- {id: a, title: a, status: planned}\n")
        self.assertEqual(self.viz("ledger", "note", "b", "x")[0], 0)
        self.assertEqual([r["id"] for r in self.on_disk()], ["a", "b"])

    def test_the_schema_parent_and_duplicates(self):
        cases = {
            "field 'status'": "- {id: s0, title: t, status: done}\n",
            "duplicate step id": "- {id: s0, title: t, status: closed}\n- {id: s0, title: u, status: open}\n",
            "there is no step 'ghost'": "- {id: s0, title: t, status: closed, parent: ghost}\n",
            "cycle": "- {id: a, title: t, status: closed, parent: b}\n- {id: b, title: t, status: closed, parent: a}\n",
            "field 'passes'": "- {id: s0, title: t, status: closed, passes: -1}\n",
            "title": "- {id: s0, status: closed}\n",
        }
        for needle, text in cases.items():
            self.write_steps(text)
            with self.assertRaises(ValidationError, msg=needle) as cm:
                steps.load_steps(self.project)
            self.assertIn(needle, str(cm.exception))

    def test_an_absent_ledger_has_no_steps(self):
        self.assertEqual(steps.load_steps(self.project), [])
        self.assertEqual(self.viz("ledger", "list")[1].strip(), "the steps ledger is empty")


class CommandTests(StepsCase):
    def test_open_close_set_note_list(self):
        code, out, err = self.viz("ledger", "open", "s1", "--title", "first", "--executor", "agent X", "--compute-approved", "600")
        self.assertEqual((code, out.splitlines()[0]), (0, "opened step s1: first"))
        self.assertEqual(out.splitlines()[1], "refreshed viz/out/STATUS.md and status.json (a ledger changed)")  # C21
        rec = self.on_disk()[0]
        self.assertEqual((rec["status"], rec["opened"], rec["executor"], rec["compute_s"]), ("open", NOW, "agent X", {"approved": 600.0}))
        self.assertEqual(str(rec["status_since"]), NOW[:10])  # every change of status is dated (C13)
        self.assertEqual(self.viz("ledger", "open", "s1.1", "--title", "its child", "--parent", "s1")[0], 0)
        self.assertEqual(self.viz("ledger", "set", "s1", "status=blocked", "passes=2", "products_written=skim,cutflow", "compute_s.used=100")[0], 0)
        self.assertEqual(self.viz("ledger", "note", "s1", "kind=approval_compute owner=user")[0], 0)
        code, out, err = self.viz("ledger", "close", "s1.1", "--compute-used", "300", "--passes", "1")
        self.assertEqual((code, out.splitlines()[0]), (0, "closed step s1.1: its child"))
        records = {r["id"]: r for r in self.on_disk()}
        self.assertEqual((records["s1"]["status"], records["s1"]["passes"], records["s1"]["products_written"], records["s1"]["notes"]),
                         ("blocked", 2, ["skim", "cutflow"], ["kind=approval_compute owner=user"]))
        self.assertEqual(records["s1"]["compute_s"], {"approved": 600.0, "used": 100.0})
        self.assertEqual((records["s1.1"]["status"], records["s1.1"]["closed"], records["s1.1"]["parent"], records["s1.1"]["compute_s"]),
                         ("closed", NOW, "s1", {"used": 300.0}))
        code, out, err = self.viz("ledger", "list")
        lines = out.splitlines()
        self.assertEqual(lines[0].split(), ["id", "title", "parent", "status", "opened", "closed", "passes", "compute"])
        self.assertTrue(lines[1].startswith("s1 ") and "blocked" in lines[1] and "100 of 600 s" in lines[1])
        self.assertTrue(lines[2].startswith("s1.1") and "300 of ? s" in lines[2])

    def test_opening_a_planned_step_starts_it_and_the_other_states_are_refused(self):
        self.write_steps()
        code, out, err = self.viz("ledger", "open", "s6")  # planned: it starts now
        self.assertEqual(code, 0, err)
        rec = {r["id"]: r for r in self.on_disk()}["s6"]
        self.assertEqual((rec["status"], rec["opened"], rec["title"]), ("open", NOW, "later"))
        for sid, status in (("s0", "closed"), ("s5", "open"), ("s3", "sent_back")):
            code, out, err = self.viz("ledger", "open", sid)
            self.assertEqual(code, 1, sid)
            self.assertIn(f"step '{sid}' is {status}, not planned", err)

    def test_refusals(self):
        self.write_steps()
        for args, needle in ((("close", "s7"), "no step 's7'"), (("close", "s6"), "is planned"), (("close", "s0"), "is closed"),
                             (("set", "s0", "status=done"), "status must be one of"), (("set", "s0", "colour=red"), "cannot set 'colour'"),
                             (("set", "s0", "passes=-2"), "non-negative integer"), (("set", "s0", "parent=ghost"), "no step 'ghost'"),
                             (("set", "s0", "parent=s0"), "its own parent"), (("set", "s0", "nonsense"), "write key=value"),
                             (("open", "bad id"), "invalid step id"), (("open", "x1", "--parent", "ghost"), "no step 'ghost'"),
                             (("note", "s0", "  "), "needs text"), (("set", "s0", "title="), "needs a title")):
            code, out, err = self.viz("ledger", *args)
            self.assertEqual(code, 1, args)
            self.assertIn(needle, err, args)
        self.assertEqual(self.on_disk(), io.load_yaml_text(STEPS_YAML))

    def test_a_parent_cycle_made_by_set_is_refused_and_the_file_stays_readable(self):
        self.write_steps("- {id: a, title: a, status: planned}\n- {id: b, title: b, status: planned, parent: a}\n")
        code, out, err = self.viz("ledger", "set", "a", "parent=b")
        self.assertEqual(code, 1)
        self.assertIn("cycle", err)

    def test_the_tree_puts_parents_before_children_and_siblings_by_id(self):
        self.write_steps()
        layout = [(r["id"], depth) for r, depth in steps.tree(steps.load_steps(self.project))]
        self.assertEqual(layout, [("s0", 0), ("s1", 0), ("s2", 0), ("s3", 0), ("s4", 0), ("s4.1", 1), ("s5", 0), ("s6", 0)])

    def test_the_tokens_of_a_note_are_the_newest_ones(self):
        rec = {"notes": ["kind=technical", "something else", "owner=user kind=approval_compute"]}
        self.assertEqual(steps.note_tokens(rec), {"kind": "approval_compute", "owner": "user"})
        self.assertEqual(steps.note_tokens({"notes": ["no tokens here"]}), {})


class ProcessParameterTests(StepsCase):
    STATS = {"steps_total": 8, "steps_closed": 3, "steps_open": 1, "steps_blocked": 1, "steps_sent_back": 1, "passes_total": 5,
             "compute_used_s": 1200, "compute_over_approved_s": 300, "blockers_open": 2, "blockers_open_user": 1, "questions_open": 2}

    def setUp(self):
        super().setUp()
        self.write_steps()
        write_file(self.root / "viz" / "ledger" / "blockers.yaml",
                   "- {id: B1, what: a, kind: user_decision, owner: user, since: 2026-11-08}\n"
                   "- {id: B2, what: b, kind: technical, owner: agent, since: 2026-11-08}\n"
                   "- {id: B3, what: c, kind: other, owner: user, since: 2026-11-01, resolved: 2026-11-02, resolution: done}\n")
        write_file(self.root / "viz" / "ledger" / "questions.yaml",
                   "- {id: Q1, question: a, state: open}\n- {id: Q2, question: b, state: under_test}\n- {id: Q3, question: c, state: answered}\n")

    def watch_with(self, *stats, extra=""):
        entries = "".join(f"- id: proc.{s}\n  name: process {s}\n  form: scalar\n  how: {{reader: process}}\n  expectation: {{kind: watch}}\n" + extra for s in stats)
        write_file(self.root / "viz" / "watch.yaml", entries)
        write_file(self.root / "viz" / "products.yaml", "")
        self.project, self.products, self.watch = load_all(self.root)

    def test_every_statistic_reads_the_ledgers(self):
        self.assertEqual(list(steps.STAT_NAMES), list(self.STATS))
        self.watch_with(*self.STATS)
        write_file(self.root / "cfg" / "it1.yaml", "c: 1\n")
        iterations.open_iteration(self.project, "h", iid="it1", watch=self.watch, config_files=["cfg/it1.yaml"])
        res = build.run_build(self.project, self.products, self.watch)
        got = {r.param.id[len("proc."):]: r.value["value"] for r in res.results}
        self.assertEqual(got, {k: float(v) for k, v in self.STATS.items()})
        self.assertEqual({r.decision.verdict for r in res.results}, {"watch"})

    def test_a_retired_step_is_not_counted_in_the_total(self):
        records = steps.load_steps(self.project)
        records[7]["status"] = "retired"
        self.assertEqual(steps.process_stats(records, [], [])["steps_total"], 7.0)

    def test_an_absent_ledger_counts_zero(self):
        (self.root / "viz" / "ledger" / "steps.yaml").unlink()
        self.watch_with("steps_total", "blockers_open")
        write_file(self.root / "cfg" / "it1.yaml", "c: 1\n")
        iterations.open_iteration(self.project, "h", iid="it1", watch=self.watch, config_files=["cfg/it1.yaml"])
        res = build.run_build(self.project, self.products, self.watch)
        self.assertEqual([r.value["value"] for r in res.results], [0.0, 2.0])

    def test_the_declaration_is_checked(self):
        write_file(self.root / "viz" / "products.yaml", "")
        for text, needle in (("- {id: proc.steps_total, name: n, form: scalar, how: {reader: process, stat: nonsense}, expectation: {kind: watch}}\n", "no process statistic 'nonsense'"),
                             ("- {id: progress, name: n, form: scalar, how: {reader: process}, expectation: {kind: watch}}\n", "named by the id"),
                             ("- {id: proc.steps_total, name: n, form: curve, how: {reader: process}, expectation: {kind: watch}}\n", "gives scalar"),
                             ("- {id: proc.steps_total, name: n, form: scalar, how: {reader: process, source: x}, expectation: {kind: watch}}\n", "unknown field")):
            write_file(self.root / "viz" / "watch.yaml", text)
            with self.assertRaises(ValidationError, msg=needle) as cm:
                load_all(self.root)
            self.assertIn(needle, str(cm.exception))
        write_file(self.root / "viz" / "watch.yaml", "- {id: anything, name: n, form: scalar, how: {reader: process, stat: steps_closed}, expectation: {kind: watch}}\n")
        self.assertEqual(load_all(self.root)[2].by_id["anything"].how["stat"], "steps_closed")  # how.stat names it when the id does not

    def test_a_change_of_the_ledgers_is_never_a_result_that_did_not_reproduce(self):
        """No config, code or input changed between the iterations, yet the statistic moved: the ledgers are the input."""
        self.watch_with("steps_closed", extra="  significance: {abs: 0.5}\n")
        entry = "- id: proc.steps_closed\n  name: n\n  form: scalar\n  how: {reader: process}\n  expectation: {kind: band, lo: 0, hi: 20, " + PROV + "}\n  significance: {abs: 0.5}\n"
        write_file(self.root / "viz" / "watch.yaml", entry)
        self.project, self.products, self.watch = load_all(self.root)
        write_file(self.root / "cfg" / "c.yaml", "c: 1\n")
        for iid in ("it1", "it2"):
            iterations.open_iteration(self.project, "h", iid=iid, watch=self.watch, config_files=["cfg/c.yaml"])  # the same config
            if iid == "it2":
                self.assertEqual(self.viz("ledger", "set", "s5", "status=closed")[0], 0)  # the ledger moved
            res = build.run_build(self.project, self.products, self.watch)
            iterations.close_iteration(self.project, "r")
        r = res.results[0]
        self.assertEqual(r.value["value"], 4.0)
        self.assertEqual((r.change.significant, r.decision.reason), (True, "closer"))  # judged like any parameter: it is not non_reproducible
        records = iterations.load_iterations(self.project)
        out = iterations.reproduce(self.project, self.watch, self.products, records[0])
        self.assertEqual([(pid, ok) for pid, ok, _ in out], [("proc.steps_closed", True)])
        self.assertIn("not re-derived", out[0][2])


class F4Tests(StepsCase):
    def build_it1(self):
        self.write_steps()
        write_file(self.root / "cfg" / "it1.yaml", "c: 1\n")
        self.assertEqual(self.viz("iter", "open", "h", "--id", "it1", "--config", "cfg/it1.yaml")[0], 0)
        return self.viz("build")

    def cards(self):
        d = self.root / "viz" / "out" / "process"
        return {c["id"]: c for c in (json.loads(f.read_text(encoding="utf-8")) for f in sorted(d.glob("*.json")))}, d

    def test_a_build_draws_the_process_figures_beside_and_not_among_the_iteration_figures(self):
        code, out, err = self.build_it1()
        self.assertEqual(code, 0, err)
        cards, d = self.cards()
        self.assertEqual(sorted(cards), ["F4-blockers", "F4-board", "F4-burnup", "F4-compute", "F4-passes"])  # s3 and s4 gave the build two blockers
        for fid, card in cards.items():
            validate_card(card)
            self.assertEqual((card["family"], card["iteration"], card["verdicts"]), ("F4", None, {}), fid)
            want = {"F4-blockers": ["viz/ledger/blockers.yaml"], "F4-board": ["viz/ledger/blockers.yaml", "viz/ledger/steps.yaml"]}.get(fid, ["viz/ledger/steps.yaml"])
            self.assertEqual([i["path"] for i in card["inputs"]], want, fid)
            for ext in ("png", "pdf", "csv", "json", "txt"):
                self.assertTrue((d / f"{fid}.{ext}").is_file(), (fid, ext))
        self.assertIn("drew 5 process figures in viz/out/process/", out)
        figures = {f.stem for f in (self.root / "viz" / "out" / "figures").glob("*.json")}
        self.assertFalse([f for f in figures if f.startswith("F4-")])  # the iteration's inventory is untouched
        scorecard = json.loads((self.root / "viz" / "out" / "scorecard.json").read_text(encoding="utf-8"))
        self.assertFalse([f for f in scorecard["header"]["figures"]["rendered"] if f.startswith("F4-")])

    def test_the_board_lists_the_tree_marks_the_blocked_and_sent_back_steps_and_names_what_blocks_them(self):
        self.build_it1()
        card = self.cards()[0]["F4-board"]
        rows = list(csv_rows(self.cards()[1] / "F4-board.csv"))
        self.assertEqual([r["id"] for r in rows], ["s0", "s1", "s2", "s3", "s4", "s4.1", "s5", "s6"])
        self.assertEqual({r["id"]: r["depth"] for r in rows}["s4.1"], "1")
        marked = {m["element"]: m for m in card["marked"]}
        self.assertEqual(sorted(marked), ["s3", "s4"])
        self.assertEqual(marked["s4"]["label"], "blocked")
        self.assertEqual(marked["s4"]["reason"], "approval_compute, owner user (auto-step-s4-blocked)")  # the build's blocker for it, with the note's kind and owner
        self.assertEqual(marked["s3"]["label"], "sent back")
        self.assertEqual(marked["s3"]["reason"], "technical, owner agent (auto-step-s3-sent_back)")

    def test_the_burnup_counts_known_and_closed_steps_by_date(self):
        self.build_it1()
        rows = list(csv_rows(self.cards()[1] / "F4-burnup.csv"))
        by = {r["date"]: (int(r["steps_known"]), int(r["steps_closed"])) for r in rows}
        self.assertEqual(by["2026-10-20"], (1, 0))
        self.assertEqual(by["2026-10-22"], (1, 1))
        self.assertEqual(by["2026-11-09"], (5, 3))  # s0 s1 s2 s3 s5 are known (they have a date); s4, s4.1 and s6 have none
        self.assertEqual({r["steps_total_now"] for r in rows}, {"8"})

    def test_passes_and_compute_with_the_overrun_marked(self):
        self.build_it1()
        cards, d = self.cards()
        passes = {r["step"]: r["passes"] for r in csv_rows(d / "F4-passes.csv")}
        self.assertEqual(passes, {"s0": "1", "s1": "2", "s2": "1", "s3": "1"})
        self.assertEqual([(m["element"], m["label"]) for m in cards["F4-passes"]["marked"]], [("s1", "more than one pass")])
        compute = {r["step"]: (r["approved_s"], r["used_s"], r["over_s"]) for r in csv_rows(d / "F4-compute.csv")}
        self.assertEqual(compute, {"s1": ("600", "300", "0"), "s2": ("600", "900", "300")})
        self.assertEqual(cards["F4-compute"]["marked"], [{"element": "s2", "label": "over budget", "reason": "used 900 s of 600 s approved: 300 s over"}])

    def test_the_figures_serve_the_process_parameters_the_watch_list_declares(self):
        write_file(self.root / "viz" / "watch.yaml",
                   p("a") + "".join(f"- id: proc.{s}\n  name: n\n  form: scalar\n  how: {{reader: process}}\n  expectation: {{kind: watch}}\n" for s in ("passes_total", "steps_closed", "compute_used_s")))
        self.project, self.products, self.watch = load_all(self.root)
        self.build_it1()
        cards = self.cards()[0]
        self.assertEqual(cards["F4-passes"]["params_served"], ["proc.passes_total"])
        self.assertEqual(cards["F4-compute"]["params_served"], ["proc.compute_used_s"])
        self.assertEqual(cards["F4-burnup"]["params_served"], ["proc.steps_closed"])
        self.assertEqual(cards["F4-board"]["params_served"], ["proc.steps_closed"])

    def test_show_finds_them(self):
        self.build_it1()
        code, out, err = self.viz("show", "F4-board")
        self.assertEqual(code, 0, err)
        self.assertIn("F4-board  [F4]", out)
        self.assertIn("s4 — blocked: approval_compute, owner user (auto-step-s4-blocked)", out)
        self.assertIn("viz/out/process/F4-board.png", out)
        self.assertEqual(self.viz("show", "F4-nothing")[0], 1)

    def test_no_steps_no_process_figures_and_no_directory(self):
        write_file(self.root / "cfg" / "it1.yaml", "c: 1\n")
        self.assertEqual(self.viz("iter", "open", "h", "--id", "it1", "--config", "cfg/it1.yaml")[0], 0)
        code, out, err = self.viz("build")
        self.assertEqual(code, 0, err)
        self.assertFalse((self.root / "viz" / "out" / "process").exists())
        self.assertNotIn("process figure", out)

    def test_passes_and_compute_are_left_out_when_nobody_recorded_them(self):
        self.write_steps("- {id: a, title: a, status: closed, opened: 2026-11-01, closed: 2026-11-02}\n")
        write_file(self.root / "cfg" / "it1.yaml", "c: 1\n")
        self.assertEqual(self.viz("iter", "open", "h", "--id", "it1", "--config", "cfg/it1.yaml")[0], 0)
        self.assertEqual(self.viz("build")[0], 0)
        self.assertEqual(sorted(self.cards()[0]), ["F4-board", "F4-burnup"])

    def test_a_ledger_without_a_date_has_an_honest_burnup(self):
        self.write_steps("- {id: a, title: a, status: planned}\n")
        write_file(self.root / "cfg" / "it1.yaml", "c: 1\n")
        self.assertEqual(self.viz("iter", "open", "h", "--id", "it1", "--config", "cfg/it1.yaml")[0], 0)
        self.assertEqual(self.viz("build")[0], 0)
        card = self.cards()[0]["F4-burnup"]
        self.assertEqual(card["notes"], ["no step has a date"])


def csv_rows(path):
    import csv

    with open(path, newline="", encoding="utf-8") as fh:
        yield from csv.DictReader(fh)


if __name__ == "__main__":
    unittest.main()
