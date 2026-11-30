"""Step 3-4: the status page `STATUS.md` / `status.json` and `viz status` (plan section 6A).

The fixture is the project of the blind-sheet tests (scalars a and b, a watch-only w, and a curve c with a coherent residual) with
steps, questions and blockers added; the clock is frozen (``VIZ_NOW``) so that ages are exact.
"""

import json
import os
import re
import unittest
from unittest import mock

from common import TempCase, call_main, load_all, make_project, write_file

from test_blind import PRODUCTS, WATCH, curve_csv, mj
from vizkit import blockers, io, status

NOW = "2026-11-11T09:00:00"
TITLES = ["Where we are", "What still disagrees", "What progressed", "What is blocked", "The instrument panel"]
#: what a ledger command says it refreshed once a build has written the pages (before the first build it says STATUS.md and status.json only)
PAGES_REFRESHED = "status.json, status.html, index.html, INDEX.md and index.json"

STEPS = """\
- {id: s0, title: first step, status: closed, opened: 2026-10-20, closed: 2026-10-22, passes: 1}
- {id: s1, title: second step, status: closed, opened: 2026-10-23, closed: 2026-10-30, passes: 2, compute_s: {approved: 600, used: 300}}
- {id: s2, title: third step, status: closed, opened: 2026-10-31, closed: 2026-11-04, passes: 1, compute_s: {approved: 600, used: 900}, products_written: [raw]}
- {id: s3, title: checked and sent back, status: sent_back, opened: 2026-11-05}
- {id: s4, title: waits for an approval, status: blocked, notes: ['kind=approval_compute owner=user']}
- {id: s5, title: running now, status: open, opened: 2026-11-09}
- {id: s6, title: later, status: planned}
"""
QUESTIONS = """\
- {id: Q1, question: does it work at all, state: answered, evidence: {iterations: [it1]}}
- id: Q2
  question: does the new curve model describe the first bins
  state: under_test
  evidence: {iterations: [it2], params: [c]}
- {id: Q3, question: is the noise understood, state: open}
"""


class StatusCase(TempCase):
    def setUp(self):
        super().setUp()
        self.env = mock.patch.dict(os.environ, {"VIZ_NOW": NOW})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.root = make_project(self.tmp, "proj", watch=WATCH, products=PRODUCTS, files={
            "m.json": mj(a=5.0, b=5.0, w=1.0), "c.csv": curve_csv([11, 11, 11, 11, 9, 9, 9, 9]), "r.csv": curve_csv([10] * 8), "raw.csv": "x\n1\n2\n3\n"})
        self.project, self.products, self.watch = load_all(self.root)

    def viz(self, *args):
        return call_main("--project", str(self.root), *args)

    def build(self, figures=False):
        """`viz build`; it draws no figure unless asked (the status page does not depend on them, except for the link to the panel)."""
        return self.viz("build", *(() if figures else ("--no-figures",)))

    def ledgers(self, steps=STEPS, questions=QUESTIONS):
        write_file(self.root / "viz" / "ledger" / "steps.yaml", steps)
        write_file(self.root / "viz" / "ledger" / "questions.yaml", questions)

    def blocker(self, what, kind, owner, since, blocks=None):
        args = ["block", "add", what, "--kind", kind, "--owner", owner, "--since", since]
        if blocks:
            args += ["--blocks", blocks]
        self.assertEqual(self.viz(*args)[0], 0)

    def iteration(self, iid, a=5.0, b=5.0, *, close=False, flags=()):
        write_file(self.root / "m.json", mj(a=a, b=b, w=1.0))
        write_file(self.root / "cfg" / f"{iid}.yaml", f"c: {iid}\n")
        self.assertEqual(self.viz("iter", "open", f"hypothesis of {iid}", "--id", iid, "--config", f"cfg/{iid}.yaml", *flags)[0], 0)
        code, out, err = self.build()
        self.assertEqual(code, 0, out + err)
        if close:
            self.assertEqual(self.viz("iter", "close", "--reason", f"reason of {iid}")[0], 0)

    def md(self):
        return (self.root / "viz" / "out" / "STATUS.md").read_text(encoding="utf-8")

    def js(self):
        return json.loads((self.root / "viz" / "out" / "status.json").read_text(encoding="utf-8"))

    @staticmethod
    def sections(md):
        parts = re.split(r"^## ", md, flags=re.M)[1:]
        return {p.split("\n", 1)[0]: p.split("\n", 1)[1] for p in parts}


class OrderAndContentTests(StatusCase):
    def build_two(self):
        self.ledgers()
        self.blocker("approve the compute for step s5", "user_decision", "user", "2026-11-08", "steps=s5")
        self.blocker("choose the executor", "user_decision", "user", "2026-11-02")
        self.blocker("a download returns HTTP 403", "external_access", "external", "2026-11-01")
        self.iteration("it1", close=True)
        self.iteration("it2", a=11.0, flags=("--targets", "a", "--question", "Q2", "--predict", "a:lower"))

    def test_the_five_sections_are_in_the_fixed_order_with_their_titles(self):
        self.build_two()
        md = self.md()
        titles = re.findall(r"^## (\d)\. (.+)$", md, flags=re.M)
        self.assertEqual(titles, [(str(i), t) for i, t in enumerate(TITLES, start=1)])
        self.assertTrue(md.startswith("# STATUS — proj — built 2026-11-11T09:00:00"))
        self.assertEqual(sorted(k for k in self.js() if k in dict(status.SECTIONS)), sorted(k for k, _ in status.SECTIONS))  # json: the five sections as keys (canonical JSON sorts keys)
        self.assertEqual([t for _, t in status.SECTIONS], TITLES)

    def test_where_we_are(self):
        self.build_two()
        s = self.sections(self.md())["1. Where we are"]
        self.assertIn("- **Current step:** s5 — running now (open, since 2026-11-09)", s)
        self.assertRegex(s, r"- \*\*Open iteration:\*\* it2 — hypothesis of it2; targets: a: unexpected — ")
        self.assertIn("- **Question under test:** Q2 (under_test) — does the new curve model describe the first bins", s)  # the open iteration's own (C14)
        self.assertNotIn("Also under test", s)  # no other question is under test
        self.assertIn("- **Newest build of it2:** exit 0 (no check failed, no value unknown)", s)
        self.assertRegex(s, r"- \*\*Last closed iteration:\*\* it1 — .*as_expected=\d.*; reason: reason of it1")
        decisions = re.findall(r"^\s+(\d)\. \*\*([\w-]+)\*\* \(([a-z_]+), the user, (\d+) days?(?:, ([^)]*))?\)", s, flags=re.M)
        # every blocker the user owns, of any kind, in the board's order: the oldest first (B2 9 days, B1 3 days), then those of age 0 by kind:
        # the decision the build raised for `a` (unexpected, no on_unexpected) before the approval s4 waits for, whose age has no date (first seen)
        self.assertEqual(decisions, [("1", "B2", "user_decision", "9", ""), ("2", "B1", "user_decision", "3", ""),
                                     ("3", "auto-unexpected-a-it2", "user_decision", "0", ""), ("4", "auto-step-s4-blocked", "approval_compute", "0", "first seen")])

    def test_what_still_disagrees(self):
        self.build_two()
        self.assertEqual(self.viz("eye", "b", "worse", "--by", "user (test)")[0], 0)
        self.assertEqual(self.build()[0], 0)
        s = self.sections(self.md())["2. What still disagrees"]
        self.assertIn("| Observable | χ²/ndf | Change | Largest pull | Pattern or noise | Largest region share |", s)  # the residual list is a table on every surface
        self.assertRegex(s, r"\| `c` \| 0\.5 \| \+0 since it1 \| \+0\.71 at bin 0 \[0, 1\) \| \*\*pattern\*\* \(runs-test p = ")
        self.assertIn("**pattern**", s)  # the curve's residuals run one way: structure, not noise
        self.assertRegex(s, r"- `a` — unexpected \(left_expectation\) since it2, d = ")
        self.assertIn("- `b` at it2 — eye worse, computed as_expected (user (test)); blocker auto-eye-b-it2 is open", s)
        self.assertIn("- **Q2** (under_test) — does the new curve model describe the first bins — evidence: params: c; iterations: it2", s)
        self.assertIn("- **Q3** (open) — is the noise understood — evidence: none yet", s)
        self.assertNotIn("Q1", s)  # answered: not open
        j = self.js()["disagree"]
        self.assertEqual([x["id"] for x in j["parameters"]], ["a"])
        self.assertEqual([x["param"] for x in j["eye_disagreements"]], ["b"])
        self.assertEqual(j["residuals"][0]["label"], "pattern")

    def test_the_eye_disagreements_are_live_so_the_page_shows_one_recorded_after_the_build(self):
        self.build_two()
        code, out, err = self.viz("eye", "b", "worse", "--by", "user (test)")  # no build after it
        self.assertEqual(code, 0, err)
        self.assertIn(f"refreshed viz/out/STATUS.md, {PAGES_REFRESHED} (a ledger changed)", out)  # C21: the command refreshed the page, and the pages made from it
        self.assertIn("- `b` at it2 — eye worse, computed as_expected (user (test))", self.md())  # live: no blocker yet, the next build raises it
        code, out, err = self.viz("status")
        self.assertFalse(out.startswith("note:"), out[:120])  # and the page is not stale

    def test_an_open_eye_disagreement_stays_on_the_page_of_a_later_iteration_until_it_is_resolved(self):
        self.build_two()
        self.assertEqual(self.viz("eye", "b", "worse", "--by", "user (test)")[0], 0)
        self.assertEqual(self.build()[0], 0)  # raises auto-eye-b-it2
        self.assertEqual(self.viz("iter", "close", "--reason", "r")[0], 0)
        self.iteration("it3", flags=("--question", "Q3"))
        s = self.sections(self.md())["2. What still disagrees"]
        self.assertIn("- `b` at it2 — eye worse, computed as_expected; blocker auto-eye-b-it2 is open (no longer seen since it3)", s)  # of any iteration (C15)
        self.assertEqual(self.viz("block", "resolve", "auto-eye-b-it2", "looked again: the eye was misled")[0], 0)
        self.assertNotIn("auto-eye-b-it2", self.sections(self.md())["2. What still disagrees"])

    def test_what_is_blocked_in_the_blocker_boards_order_with_ages(self):
        self.build_two()
        rows = [[c.strip() for c in l.strip("|").split(" | ")] for l in self.sections(self.md())["4. What is blocked"].splitlines() if l.startswith("| ") and not l.startswith("| Blocker")]
        got = [(r[0], r[3], r[4], r[5]) for r in rows]
        self.assertEqual(got, [("B2", "user_decision", "user", "9"),                         # the user's first, the oldest first
                               ("B1", "user_decision", "user", "3"),
                               ("auto-unexpected-a-it2", "user_decision", "user", "0"),       # the two of age 0: by kind, user_decision before approval_compute
                               ("auto-step-s4-blocked", "approval_compute", "user", "0 (first seen)"),  # (the steps ledger of this fixture has no status_since)
                               ("B3", "external_access", "external", "10"),                   # then the others, the oldest first
                               ("auto-step-s3-sent_back", "technical", "agent", "0 (first seen)")])

    def test_the_panel_section_links_the_image_and_counts_the_verdicts(self):
        self.build_two()
        s = self.sections(self.md())["5. The instrument panel"]
        self.assertIn("has not been drawn yet", s)  # the builds above drew no figure: the page says so instead of linking a missing image
        self.assertEqual(self.build(figures=True)[0], 0)
        s = self.sections(self.md())["5. The instrument panel"]
        self.assertIn("![instrument panel](figures/F2-panel.png)", s)
        self.assertTrue((self.root / "viz" / "out" / "figures" / "F2-panel.png").is_file())
        self.assertRegex(s, r"Verdicts at it2: unexpected 1 · worse 0 · improved 0 · as_expected \d · unchanged 0 · watch 1 · unknown 0")


class ProgressSinceTests(StatusCase):
    def test_the_first_status_says_everything_is_new_and_the_next_only_what_changed(self):
        self.ledgers()
        self.iteration("it1", close=True)
        s1 = self.sections(self.md())["3. What progressed"]
        self.assertIn("(none: this is the first, so everything is new)", s1)
        self.assertIn("- **Steps closed:** s0 (first step), s1 (second step), s2 (third step)", s1)
        self.assertIn("- **Steps opened:** s5 (running now)", s1)
        self.assertIn("- **Steps sent back:** s3 (checked and sent back)", s1)
        self.assertIn("- **Steps blocked:** s4 (waits for an approval)", s1)
        self.assertIn("- **Data products the steps wrote:** s2: raw", s1)
        # the ledgers move: s5 closes, s6 opens, s3 is back in hand; an iteration runs; a blocker is resolved
        self.assertEqual(self.viz("ledger", "close", "s5", "--compute-used", "100", "--passes", "1")[0], 0)
        self.assertEqual(self.viz("ledger", "open", "s6")[0], 0)
        self.assertEqual(self.viz("ledger", "set", "s3", "status=closed")[0], 0)
        self.assertEqual(self.viz("ledger", "set", "s4", "status=sent_back")[0], 0)
        self.iteration("it2", a=6.0)
        s2 = self.sections(self.md())["3. What progressed"]
        self.assertIn("Since the previous status (the build of it1, 2026-11-11T09:00:00)", s2)  # named by its iteration and its time (C15)
        self.assertIn("- **Steps closed:** s3 (checked and sent back), s5 (running now)", s2)
        self.assertIn("- **Steps opened:** s6 (later)", s2)
        self.assertIn("- **Steps sent back:** s4 (waits for an approval)", s2)
        self.assertNotIn("Steps blocked", s2)
        self.assertRegex(s2, r"- \*\*Iteration it2\*\* \(open\): hypothesis of it2 — ")
        self.assertNotIn("Iteration it1", s2)  # it1 was in the previous status
        self.assertIn("- **Compute:** 1300 s used of 1200 s approved in all; over its approval: s2: 900 s of 600 s, 300 s over; **downloads** recorded: 0 B", s2)

    def test_viz_status_keeps_the_baseline_of_the_page_it_rebuilds(self):
        self.ledgers()
        self.iteration("it1", close=True)  # the page of the build is the first (everything new); closing it1 made the page stale

        def printed():
            out = self.viz("status")[1]
            return out.split("\n\n", 1)[1] if out.startswith("note:") else out

        first = printed()
        self.assertIn("(none: this is the first, so everything is new)", first)  # the baseline of the page it replaced was none
        self.assertEqual(printed(), first)  # printing it again changes nothing
        self.assertIsNone(self.js()["previous_record"])
        self.iteration("it2", a=6.0)  # the next build reads against what the build of it1 saw
        self.assertEqual(self.js()["previous_record"], "2026-11-11T09-00-00")
        self.assertEqual(self.viz("ledger", "close", "s5", "--passes", "1")[0], 0)
        page = printed()
        self.assertIn("Since the previous status (the build of it1, 2026-11-11T09:00:00)", page)
        self.assertIn("- **Steps closed:** s5 (running now)", page)  # since that baseline, not since the build
        self.assertIn("- **Iteration it2** (open)", page)  # what the build showed stays on the page
        self.assertEqual(printed(), page)
        self.assertEqual(self.js()["previous_record"], "2026-11-11T09-00-00")
        self.assertEqual(len(list((self.root / "viz" / "out" / "status-history").glob("*.json"))), 2)  # viz status keeps no record

    def test_compute_inputs_and_the_burnup_numbers(self):
        self.ledgers()
        self.iteration("it1", close=True)
        self.assertEqual(self.viz("status")[0], 0)  # the page built at `viz build` showed it1 open; closing made it stale
        s = self.sections(self.md())["3. What progressed"]
        self.assertIn("- **Compute:** 1200 s used of 1200 s approved in all; over its approval: s2: 900 s of 600 s, 300 s over; **downloads** recorded: 0 B", s)
        self.assertIn("- **Inputs:** 1 of 1 declared present", s)
        self.assertRegex(s, r"- \*\*The whole project:\*\* 3 of 7 steps closed \(1 open, 1 blocked, 1 sent back, 1 planned\), 4 passes, 1 iterations closed; questions: open 1, under_test 1, answered 1; blockers: \d+ open, 0 resolved")
        (self.root / "raw.csv").unlink()
        self.assertEqual(self.viz("status")[0], 0)
        self.assertIn("- **Inputs:** 0 of 1 declared present (missing: raw)", self.sections(self.md())["3. What progressed"])

    def test_the_blockers_resolved_since_the_previous_status_are_listed_with_their_resolutions(self):
        self.ledgers()
        self.blocker("approve the compute", "user_decision", "user", "2026-11-08")
        self.iteration("it1", close=True)
        self.assertIn("**Resolved since the previous status:** none", self.md())
        self.assertEqual(self.viz("block", "resolve", "B1", "the user said yes")[0], 0)
        self.assertEqual(self.viz("ledger", "set", "s4", "status=planned")[0], 0)  # the automatic one for s4 goes with its cause
        self.iteration("it2")
        s = self.sections(self.md())["4. What is blocked"]
        self.assertIn("- **B1** (user_decision, user), resolved 2026-11-11: approve the compute — the user said yes", s)
        self.assertIn("auto-step-s4-blocked** (approval_compute, user), resolved 2026-11-11: step s4 is blocked: waits for an approval — cause disappeared at it2", s)
        self.assertEqual(self.build()[0], 0)  # and the next status no longer lists them
        self.assertIn("**Resolved since the previous status:** none", self.md())


class HistoryTests(StatusCase):
    def test_every_build_keeps_what_it_saw_and_viz_status_keeps_nothing(self):
        self.ledgers()
        self.iteration("it1")
        d = self.root / "viz" / "out" / "status-history"
        files = sorted(f.name for f in d.glob("*.json"))
        self.assertEqual(files, ["2026-11-11T09-00-00.json"])
        saved = json.loads((d / files[0]).read_text(encoding="utf-8"))
        self.assertEqual((saved["built_at"], saved["iteration"], saved["steps"]["s4"], saved["questions"]["Q2"]), (NOW, "it1", "blocked", "under_test"))
        self.assertEqual(self.build()[0], 0)  # the same second again: -2
        self.assertEqual(sorted(f.name for f in d.glob("*.json")), ["2026-11-11T09-00-00-2.json", "2026-11-11T09-00-00.json"])
        self.assertEqual(self.viz("status")[0], 0)
        self.assertEqual(len(list(d.glob("*.json"))), 2)  # viz status writes the page, not a history record
        with mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-12T09:00:00"}):
            self.assertEqual(self.build()[0], 0)
        self.assertEqual(len(list(d.glob("*.json"))), 3)
        self.assertEqual([p.stem for p in status.history_files(self.project)], ["2026-11-11T09-00-00", "2026-11-11T09-00-00-2", "2026-11-12T09-00-00"])  # in the order they were made


class StalenessTests(StatusCase):
    """A page is stale only after a change made outside viz (C21): every viz command that writes a ledger refreshes it. The changes
    here are made with the library, as an editor of the files would."""

    def test_a_fresh_page_is_not_stale_and_each_kind_of_change_made_outside_viz_makes_it_stale(self):
        from vizkit import blockers, steps

        self.ledgers()
        self.iteration("it1")
        self.assertEqual(status.staleness(self.project, self.products), [])
        blockers.add_blocker(self.project, "x", kind="other", owner="user")
        self.assertEqual(status.staleness(self.project, self.products), ["the blockers ledger changed"])
        self.assertEqual(self.build()[0], 0)
        self.assertEqual(status.staleness(self.project, self.products), [])
        write_file(self.root / "raw.csv", "x\n9\n")
        self.assertEqual(status.staleness(self.project, self.products), ["product raw changed"])
        self.assertEqual(self.build()[0], 0)
        steps.add_note(self.project, "s5", "a note")
        self.assertEqual(status.staleness(self.project, self.products), ["the steps ledger changed"])
        self.assertEqual(self.viz("status")[0], 0)  # rebuilt: fresh
        self.assertEqual(status.staleness(self.project, self.products), [])
        path = self.root / "viz" / "ledger" / "iterations.yaml"
        path.write_text(path.read_text(encoding="utf-8").replace("hypothesis of it1", "an edited hypothesis"), encoding="utf-8")
        self.assertEqual(status.staleness(self.project, self.products), ["the iterations ledger changed"])
        self.assertEqual(self.viz("status")[0], 0)
        self.assertEqual(status.staleness(self.project, self.products), [])

    def test_every_viz_command_that_writes_a_ledger_refreshes_the_page_and_says_so(self):
        self.ledgers()
        self.iteration("it1")
        line = f"refreshed viz/out/STATUS.md, {PAGES_REFRESHED} (a ledger changed)"  # a build has written the pages, so they follow
        for args in (("ledger", "note", "s5", "n"), ("ledger", "set", "s6", "status=planned"), ("ledger", "open", "s6"), ("ledger", "close", "s5"),
                     ("question", "add", "Q9", "a new question"), ("question", "set-state", "Q9", "parked"), ("question", "evidence", "Q9", "--param", "a"),
                     ("block", "add", "x", "--kind", "other", "--owner", "user"), ("block", "resolve", "B1", "done"), ("eye", "a", "as_expected", "--by", "user (test)"),
                     ("iter", "close", "--reason", "r"), ("lock-baseline", "it1")):
            code, out, err = self.viz(*args)
            self.assertEqual(code, 0, (args, err))
            self.assertEqual(out.strip().splitlines()[-1], line, args)  # one line, the last
            self.assertEqual(status.staleness(self.project, self.products), [], args)  # and the page is fresh
        self.iteration("it2")  # iter open also writes the iteration ledger (and the question's state)
        self.assertEqual(status.staleness(self.project, self.products), [])
        self.assertEqual(self.md(), (self.root / "viz" / "out" / "STATUS.md").read_text(encoding="utf-8"))

    def test_the_refresh_keeps_the_baseline_and_the_history_and_draws_no_figure(self):
        self.ledgers()
        self.iteration("it1")
        d = self.root / "viz" / "out"
        before = sorted(p.name for p in (d / "status-history").glob("*.json")), (d / "figures").exists()
        self.assertEqual(self.viz("ledger", "note", "s5", "n")[0], 0)
        self.assertEqual((sorted(p.name for p in (d / "status-history").glob("*.json")), (d / "figures").exists()), before)  # nothing kept, nothing drawn

    def test_viz_status_says_so_and_rebuilds_and_viz_check_warns(self):
        from vizkit import steps

        self.ledgers()
        self.iteration("it1")
        steps.set_fields(self.project, "s6", {"status": "blocked"})  # made outside viz
        code, out, err = self.viz("check")
        self.assertIn("warn  status_stale  viz/out/STATUS.md: STATUS.md is stale: the steps ledger changed (viz status rebuilds it)", out)
        self.assertEqual(code, 0)  # a warning does not fail the check
        code, out, err = self.viz("status")
        self.assertEqual(code, 0, err)
        self.assertTrue(out.startswith("note: STATUS.md is stale (the steps ledger changed): rebuilt from the ledgers and the latest snapshot\n"))
        self.assertIn("# STATUS — proj — built", out)
        self.assertEqual(out.split("\n\n", 1)[1].rstrip("\n"), self.md().rstrip("\n"))  # what it prints is the file it wrote
        code, out, err = self.viz("status")
        self.assertFalse(out.startswith("note:"))  # fresh now
        code, out, err = self.viz("check")
        self.assertNotIn("status_stale", out)

    def test_no_page_yet_is_not_stale(self):
        self.assertEqual(status.staleness(self.project, self.products), [])


class JsonAndMarkdownAgreeTests(StatusCase):
    def test_the_same_facts_in_both_forms(self):
        self.ledgers()
        self.blocker("approve the compute for step s5", "user_decision", "user", "2026-11-08", "steps=s5")
        self.blocker("a download returns HTTP 403", "external_access", "external", "2026-11-01")
        self.iteration("it1", close=True)
        self.iteration("it2", a=11.0)
        j, md = self.js(), self.md()
        # the blocker board: the ids in the table, in order, are the ids of the json board, with the same owners and ages
        table = [[c.strip() for c in l.strip("|").split(" | ")] for l in self.sections(md)["4. What is blocked"].splitlines() if l.startswith("| ") and not l.startswith(("| Blocker", "| ---"))]
        self.assertEqual([(r[0], r[4], int(r[5].split()[0])) for r in table], [(x["id"], x["owner"], x["age_days"]) for x in j["blocked"]["board"]])
        self.assertEqual([x["id"] for x in j["blocked"]["board"]][:3], ["B1", "auto-unexpected-a-it2", "auto-step-s4-blocked"])
        # the decisions for the user, in the same order
        decided = re.findall(r"^\s+\d\. \*\*([\w-]+)\*\*", self.sections(md)["1. Where we are"], flags=re.M)
        self.assertEqual(decided, [x["id"] for x in j["where"]["decisions_for_user"]])
        # the steps, the iteration, the verdict counts
        self.assertEqual([x["id"] for x in j["where"]["current_steps"]], ["s5"])
        line = next(l for l in md.splitlines() if l.startswith("Verdicts at it2: "))
        self.assertEqual({k: int(v) for k, v in (c.rsplit(" ", 1) for c in line[len("Verdicts at it2: "):].split(" · "))}, j["panel"]["verdict_counts"])
        self.assertEqual((j["project"], j["built_at"], j["iteration"]), ("proj", NOW, "it2"))
        self.assertTrue(md.startswith(f"# STATUS — {j['project']} — built {j['built_at']}"))
        self.assertEqual(j["basis"]["snapshot"]["iteration"], "it2")
        self.assertEqual(sorted(j["basis"]["ledgers"]), sorted(status.LEDGERS))

    def test_viz_status_right_after_a_build_prints_the_page_the_build_wrote(self):
        self.ledgers()
        self.blocker("approve the compute for step s5", "user_decision", "user", "2026-11-08", "steps=s5")
        self.iteration("it1", close=True)
        self.iteration("it2", a=11.0)
        built = self.md()
        code, out, err = self.viz("status")  # the scorecard is read back from its file (keys sorted): the page must not depend on that order
        self.assertEqual(code, 0, err)
        self.assertFalse(out.startswith("note:"))
        self.assertEqual(out.rstrip("\n"), built.rstrip("\n"))
        self.assertEqual(self.md(), built)
        self.assertIn("Verdicts at it2: unexpected 1 · worse 0 · improved 0 · as_expected 2 · unchanged 0 · watch 1 · unknown 0", built)

    def test_before_any_build_the_page_says_so(self):
        self.ledgers()
        code, out, err = self.viz("status")
        self.assertEqual(code, 0, err)
        self.assertIn("No iteration has been built yet", out)
        self.assertIn("The instrument panel (`figures/F2-panel.png`) has not been drawn yet: run viz build.", out)
        self.assertIn("Verdicts: no build yet", out)
        self.assertTrue((self.root / "viz" / "out" / "STATUS.md").is_file() and (self.root / "viz" / "out" / "status.json").is_file())


if __name__ == "__main__":
    unittest.main()
