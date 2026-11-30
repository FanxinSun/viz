"""Step 5-0: the items carried from step 4 (C24 to C30).

C26 (an id is never broken inside a word in the PDF) is tested with the PDF in test_pdf.py and, on the demo's own PDF, in
test_synthetic.py (``StepFourPdf``); C27 and C30 are also tested on the synthetic project in test_synthetic.py (``StepFive``). Here:
the version (C24), what accepting a seeded proposal stamps (C25), the plan document behind the ledger (C27), git without writes (C28),
the three wordings of the fresh reader (C29) and the step an iteration names (C30), each on a small project.
"""

import json
import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import yaml

from common import call_main, make_project, write_file

from test_blockers import NOW, OPEN_POINTS, Case, mj
from test_seed import make_tree
from vizkit import __version__, blockers, io, seed, steps


class VersionTests(unittest.TestCase):
    def test_the_tools_version_is_the_minor_version_of_the_last_closed_step_C24(self):
        major, minor = (int(x) for x in __version__.split(".")[:2])
        self.assertEqual(major, 0)
        self.assertGreaterEqual(minor, 5)  # 0.4.0 in 5-0 (the tools as step 4 closed them); 0.5.0 in the last commit of step 5 with code in it


class PageCase(Case):
    def page(self):
        return (self.root / "viz" / "out" / "STATUS.md").read_text(encoding="utf-8")


# --------------------------------------------------------------------------------------------------------------
# C25 — status_since comes from a dated cue or from a command

class AcceptStampTests(PageCase):
    def seeded(self):
        """A scratch plan with two sent-back steps: step 3 with a dated cue ("not accepted on 2026-10-11") and step 4 with none (the reviewer
        of the proposal says it was sent back, with no date). Seeded, reviewed, accepted."""
        doc = make_tree(self.tmp)
        proposal = seed.seed_proposal(doc, self.tmp / "demo" / "PROGRESS.md")
        by = {r["id"]: r for r in proposal["steps"]}
        self.assertEqual((by["3"]["status"], by["3"]["status_since"]), ("sent_back", "2026-10-11"))  # the dated one
        self.assertEqual((by["4"]["status"], by["4"].get("status_since")), ("planned", None))
        by["4"]["status"] = "sent_back"  # the review: an undated sentence says step 4 was sent back
        path = self.tmp / "proposal.yaml"
        io.write_yaml(path, proposal)
        code, out, err = self.viz("ledger", "accept", str(path))
        self.assertEqual(code, 0, err)

    def test_accepting_stamps_no_status_since_on_a_record_that_has_no_dated_cue_C25(self):
        self.seeded()
        got = {r["id"]: r["status_since"] for r in steps.load_steps(self.project)}
        self.assertEqual(str(got["3"]), "2026-10-11")  # a dated cue keeps its date
        self.assertIsNone(got["4"])  # none for the undated one: accepting is not a change of status
        self.assertTrue(all(v is None or str(v) >= "2026-10-01" for v in got.values()))
        self.assertNotIn(NOW[:10], {str(v) for v in got.values()})  # and nothing carries the day of the acceptance

    def test_the_blocker_of_the_undated_step_counts_from_first_seen_and_the_dated_one_from_its_date_C25(self):
        self.seeded()
        self.iteration("it1")
        self.assertEqual(self.build()[0], 0)
        ledger = self.ledger()
        dated, undated = ledger["auto-step-3-sent_back"], ledger["auto-step-4-sent_back"]
        self.assertEqual((dated["since"], dated["since_basis"], blockers.age_days(dated)), ("2026-10-11", "from 3's status_since", 31))
        self.assertEqual((undated["since"], undated["since_basis"], blockers.age_days(undated)), (NOW[:10], "first seen", 0))
        page = self.page()
        self.assertIn("| auto-step-3-sent_back |", page)
        self.assertRegex(page, r"\| auto-step-3-sent_back \|[^\n]*\| 31 \(from 3's status_since\) \|")
        self.assertRegex(page, r"\| auto-step-4-sent_back \|[^\n]*\| 0 \(first seen\) \|")

    def test_the_commands_that_change_a_status_still_stamp_the_day_of_the_command_C25(self):
        write_file(self.root / "viz" / "ledger" / "steps.yaml", "- {id: s1, title: one, status: planned}\n")
        with mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-14T09:00:00"}):
            for args in (("ledger", "open", "s2", "--title", "two"), ("ledger", "set", "s1", "status=blocked")):
                self.assertEqual(self.viz(*args)[0], 0, args)
            self.assertEqual(self.viz("ledger", "close", "s2")[0], 0)
        got = {r["id"]: str(r["status_since"]) for r in steps.load_steps(self.project)}
        self.assertEqual(got, {"s1": "2026-11-14", "s2": "2026-11-14"})


# --------------------------------------------------------------------------------------------------------------
# C27 — the plan document behind the ledger

class PlanBehindTests(PageCase):
    LINE = "**The plan document is behind the ledger:** it still lists U2 as open; B2 was resolved on 2026-11-11."

    def setUp(self):
        super().setUp()
        self.make(project_yaml="plan_doc: docs/open-points.md\n")
        write_file(self.root / "docs" / "open-points.md", OPEN_POINTS)
        self.assertEqual(self.viz("block", "add", "approve the compute for step s5", "--kind", "user_decision", "--owner", "user", "--plan-point", "U2", "--id", "B2")[0], 0)
        self.iteration("it1")
        self.assertEqual(self.build()[0], 0)

    def test_there_is_no_line_while_the_blocker_is_open(self):
        self.assertNotIn("behind the ledger", self.page())
        self.assertEqual(self.json()["blocked"]["plan_behind"], [])

    def test_a_resolved_blocker_whose_point_the_document_still_lists_open_says_so_under_the_board_C27(self):
        code, out, err = self.viz("block", "resolve", "B2", "approved by the user")
        self.assertEqual(code, 0, err)
        page = self.page()
        self.assertIn(self.LINE, page)
        board = page.split("## 4. What is blocked")[1].split("\n## ")[0]
        self.assertLess(board.index("| Blocker |"), board.index(self.LINE))  # under the board
        self.assertLess(board.index(self.LINE), board.index("**Resolved since the previous status:**"))
        self.assertEqual(self.json()["blocked"]["plan_behind"], [{"point": "U2", "blocker": "B2", "resolved": "2026-11-11"}])
        html = (self.root / "viz" / "out" / "status.html").read_text(encoding="utf-8")
        self.assertIn("The plan document is behind the ledger:", html)  # the two forms say the same

    def test_it_raises_no_blocker_and_changes_no_exit_code_C27(self):
        before = self.viz("check")[0]
        self.assertEqual(self.viz("block", "resolve", "B2", "approved by the user")[0], 0)
        self.assertEqual(self.build()[0], 0)
        self.assertEqual(self.viz("check")[0], before)
        self.assertNotIn("auto-open-point-U2", self.ledger())  # B2 tracked it, open or resolved (C16)
        self.assertIn(self.LINE, self.page())  # and a build keeps saying so, as long as the document lags

    def test_it_goes_away_when_the_document_closes_or_retires_the_point_C27(self):
        self.assertEqual(self.viz("block", "resolve", "B2", "approved by the user")[0], 0)
        self.assertIn(self.LINE, self.page())
        doc = self.root / "docs" / "open-points.md"
        doc.write_text(doc.read_text(encoding="utf-8").replace("on the user's yes.", "on the user's yes. *Closed:* approved."), encoding="utf-8")
        self.assertEqual(self.viz("status")[0], 0)
        self.assertNotIn("behind the ledger", self.page())

    def json(self):
        return json.loads((self.root / "viz" / "out" / "status.json").read_text(encoding="utf-8"))


# --------------------------------------------------------------------------------------------------------------
# C28 — git without optional locks: a build never writes the project's index

def git(root: Path, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, env=env, check=True)


@unittest.skipIf(shutil.which("git") is None, "git is not installed")
class GitWithoutWritesTests(Case):
    def stale_stat(self, root: Path) -> None:
        """The state in which a plain `git diff` rewrites the index: a tracked code file (not a product: those are left out of the digest, so
        git never looks at them) whose mtime moved while its content did not."""
        target = root / "analysis.py"
        st = target.stat()
        os.utime(target, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000_000))

    def make_repo(self, name: str) -> Path:
        root = Path(self.tmp) / name
        shutil.copytree(self.root, root)
        write_file(root / "analysis.py", "print('the code that makes the results')\n")
        git(root, "init", "-q")
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "x")
        return root

    def snapshot(self, root: Path):
        idx = root / ".git" / "index"
        return idx.read_bytes(), idx.stat().st_mtime_ns

    def test_a_plain_git_diff_would_rewrite_the_index_in_the_state_of_this_test(self):
        root = self.make_repo("plain")
        self.stale_stat(root)
        before = self.snapshot(root)
        git(root, "diff", "HEAD", "--binary", "--no-ext-diff", "--no-textconv", "--no-color", "--", ".", ":(exclude)viz/ledger", ":(exclude)viz/out")  # as vizkit runs it, less the flag
        if self.snapshot(root) == before:
            self.skipTest("this git does not refresh the index in git diff: the next test could not fail")
        self.assertNotEqual(self.snapshot(root), before)

    def test_every_git_command_of_vizkit_runs_without_optional_locks_and_diff_works_on_a_copy_of_the_index_C28(self):
        calls = []
        real = subprocess.run

        def spy(cmd, *a, **k):
            if cmd and cmd[0] == "git":
                calls.append((list(cmd), (k.get("env") or {}).get("GIT_INDEX_FILE")))
            return real(cmd, *a, **k)

        root = self.make_repo("spied")
        from vizkit.project import Project

        with mock.patch("vizkit.project.subprocess.run", spy):
            Project(root).load().code_digest()
        self.assertGreaterEqual(len(calls), 4)  # rev-parse, rev-parse, rev-parse --git-path, diff, ls-files
        self.assertTrue(all(cmd[:2] == ["git", "--no-optional-locks"] for cmd, _ in calls), calls)
        worked_on = {cmd[cmd.index("-C") + 2]: idx for cmd, idx in calls}
        for verb in ("diff", "ls-files"):  # `git diff` rewrites the index it works on even with the flag (git 2.53): so it works on a throw-away copy
            self.assertIsNotNone(worked_on[verb], verb)
            self.assertNotIn(str(root), worked_on[verb])
            self.assertFalse(os.path.exists(worked_on[verb]), "the copy is removed afterwards")

    def test_viz_build_leaves_the_git_index_byte_identical_with_the_same_mtime_C28(self):
        root = self.make_repo("built")
        self.stale_stat(root)  # a plain git diff would now rewrite .git/index
        before = self.snapshot(root)
        for args in (("iter", "open", "h1", "--id", "it1"), ("build", "--no-figures")):
            code, out, err = self.run_viz(root, *args)
            self.assertEqual(code, 0, out + err)
        self.assertEqual(self.snapshot(root), before)

    def run_viz(self, root: Path, *args: str):
        from common import call_main

        return call_main("--project", str(root), *args)


# --------------------------------------------------------------------------------------------------------------
# C29 — the three wordings the fresh reader of step 4's STATUS.md asked for

class WordingTests(PageCase):
    def test_the_whole_project_names_every_state_that_has_steps_so_the_counts_add_up_C29(self):
        write_file(self.root / "viz" / "ledger" / "steps.yaml",
                   "".join(f"- {{id: s{i}, title: t{i}, status: {s}}}\n" for i, s in enumerate(
                       ("closed", "closed", "open", "blocked", "sent_back", "planned", "planned", "retired"))))
        self.iteration("it1")
        self.assertEqual(self.build()[0], 0)
        line = next(l for l in self.page().splitlines() if l.startswith("- **The whole project:**"))
        self.assertIn("2 of 7 steps closed (1 open, 1 blocked, 1 sent back, 2 planned, 1 retired, not counted), ", line)
        m = re.search(r"(\d+) of (\d+) steps closed \(([^)]*)\)", line)
        counted = sum(int(x.split()[0]) for x in m.group(3).split(", ") if re.fullmatch(r"\d+ (?:open|blocked|sent back|planned)", x))
        self.assertEqual(int(m.group(1)) + counted, int(m.group(2)))  # nothing is missing from the sum: the reader's complaint

    def test_a_state_with_no_step_is_not_named_and_a_project_whose_steps_are_all_closed_has_no_brackets_C29(self):
        write_file(self.root / "viz" / "ledger" / "steps.yaml", "- {id: s0, title: a, status: closed}\n- {id: s1, title: b, status: closed}\n")
        self.iteration("it1")
        self.assertEqual(self.build()[0], 0)
        self.assertIn("- **The whole project:** 2 of 2 steps closed, ", self.page())

    def test_the_note_of_a_decision_whose_cause_is_no_longer_seen_says_so_in_those_words_everywhere_C29(self):
        self.iteration("it1", a=5.0, b=5.0)
        self.assertEqual(self.build()[0], 0)
        self.close()
        self.iteration("it2", a=11.0, b=5.0)  # a leaves its band with no target: unexpected, a decision asked of the user
        self.assertEqual(self.build()[0], 0)
        self.close()
        self.iteration("it3")  # a stays outside: unchanged, the cause is not seen any more
        self.assertEqual(self.build()[0], 0)
        rec = self.ledger()["auto-unexpected-a-it2"]
        self.assertIsNone(rec["resolved"])  # the decision stays open (C12)
        self.assertEqual(rec["note"], "no longer seen since it3")
        page = self.page()
        self.assertIn("no longer seen since it3", page.split("## 4. What is blocked")[1])  # the board
        self.assertIn("no longer seen since it3", page.split("## 1. Where we are")[1].split("## 2.")[0])  # the next decisions
        self.assertNotIn("cause gone", page)
        status = json.loads((self.root / "viz" / "out" / "status.json").read_text(encoding="utf-8"))
        self.assertIn("no longer seen since it3", json.dumps(status))  # the JSON
        figure = (self.root / "viz" / "out" / "process" / "F4-board.txt")
        if figure.is_file():
            self.assertNotIn("cause gone", figure.read_text(encoding="utf-8"))
        self.assertNotIn("cause gone", (self.root / "viz" / "ledger" / "blockers.yaml").read_text(encoding="utf-8"))  # the ledger

    def test_each_line_under_cannot_be_judged_carries_the_unknowns_detail_C29(self):
        write_file(self.root / "m.json", '{"a": {"value": NaN, "unc": 0.1}, "b": {"value": 5.0, "unc": 0.1}}')
        write_file(self.root / "cfg" / "it1.yaml", "c: it1\n")
        self.assertEqual(self.viz("iter", "open", "h it1", "--id", "it1", "--config", "cfg/it1.yaml")[0], 0)
        self.assertEqual(self.build()[0], 3)  # a check fails (NaN)
        disagree = self.page().split("## 2. What still disagrees")[1].split("\n## ")[0]
        self.assertIn("- `a` — unknown (extract_failed): NaN or infinite value: 'value' has 1 NaN or infinite entry\n", disagree)
        attention = (self.root / "viz" / "out" / "INDEX.md").read_text(encoding="utf-8").split("## Attention")[1].split("## Checks")[0]
        self.assertIn("Detail: NaN or infinite value: 'value' has 1 NaN or infinite entry.", attention)  # as the Attention block of INDEX.md says it


# --------------------------------------------------------------------------------------------------------------
# C30 — an iteration names a step of the steps ledger

class IterationStepTests(Case):
    STEPS = "- {id: s0, title: first, status: closed}\n- {id: s2, title: third, status: open}\n- {id: s3, title: fourth, status: planned}\n"

    def open(self, *flags):
        write_file(self.root / "cfg" / "c.yaml", "c: 1\n")
        return self.viz("iter", "open", "h", "--id", "it1", "--config", "cfg/c.yaml", *flags)

    def test_a_step_that_is_not_in_the_ledger_is_refused_and_the_message_lists_the_ids_it_holds_C30(self):
        write_file(self.root / "viz" / "ledger" / "steps.yaml", self.STEPS)
        code, out, err = self.open("--step", "3-5")
        self.assertEqual(code, 1)
        self.assertIn("'3-5' is not a step of the steps ledger; it holds: s0, s2, s3", err)
        self.assertFalse((self.root / "viz" / "ledger" / "iterations.yaml").exists())  # nothing was opened

    def test_a_step_of_the_ledger_is_accepted_and_recorded_C30(self):
        write_file(self.root / "viz" / "ledger" / "steps.yaml", self.STEPS)
        self.assertEqual(self.open("--step", "s2")[0], 0)
        self.assertEqual(yaml.safe_load((self.root / "viz" / "ledger" / "iterations.yaml").read_text(encoding="utf-8"))[0]["step"], "s2")

    def test_no_step_at_all_is_still_accepted_and_so_is_any_step_where_there_is_no_ledger_C30(self):
        write_file(self.root / "viz" / "ledger" / "steps.yaml", self.STEPS)
        self.assertEqual(self.open()[0], 0)  # no --step: nothing to check
        self.assertEqual(self.viz("build", "--no-figures")[0], 0)
        self.assertEqual(self.viz("iter", "close", "--reason", "r")[0], 0)
        (self.root / "viz" / "ledger" / "steps.yaml").unlink()
        self.assertEqual(self.viz("iter", "open", "h2", "--id", "it2", "--config", "cfg/c.yaml", "--step", "whatever")[0], 0)  # a project with no steps ledger
        self.assertEqual(self.viz("build", "--no-figures")[0], 0)
        self.assertEqual(self.viz("iter", "close", "--reason", "r")[0], 0)
        write_file(self.root / "viz" / "ledger" / "steps.yaml", "[]\n")  # an empty ledger is no ledger either
        self.assertEqual(self.viz("iter", "open", "h3", "--id", "it3", "--config", "cfg/c.yaml", "--step", "x")[0], 0)

    def test_a_long_list_of_ids_is_cut_in_the_message_C30(self):
        write_file(self.root / "viz" / "ledger" / "steps.yaml", "".join(f"- {{id: s{i:02d}, title: t, status: planned}}\n" for i in range(60)))
        code, out, err = self.open("--step", "nope")
        self.assertEqual(code, 1)
        self.assertIn("s00, s01", err)
        self.assertIn("... and 20 more", err)


# --------------------------------------------------------------------------------------------------------------
# found by the rehearsal on a copy of alpha (step 5-4): what a real project's files did to the tools

class RehearsalFindingsTests(PageCase):
    def test_a_yaml_syntax_error_in_a_project_file_is_an_error_that_names_the_file_the_line_and_the_column(self):
        write_file(self.root / "viz" / "products.yaml", "- id: p\n  stage: raw\n  role: input\n  path: x.csv\n  note: a note that says: oops\n")
        code, out, err = self.viz("products", "list")
        self.assertEqual(code, 1)
        self.assertNotIn("Traceback", err)
        self.assertRegex(err, r"viz: error: .*products\.yaml: not valid YAML \(line 5, column \d+\): mapping values are not allowed here")
        from vizkit import io
        from vizkit.errors import ValidationError

        with self.assertRaises(ValidationError):
            io.read_yaml(self.root / "viz" / "products.yaml")
        write_file(self.root / "viz" / "products.yaml", "")  # an empty file is still None
        self.assertIsNone(io.read_yaml(self.root / "viz" / "products.yaml"))

    def test_text_in_a_figure_is_literal_so_a_title_with_dollar_signs_does_not_fail_the_figure(self):
        from vizkit import style

        self.assertIs(style.rc()["text.parse_math"], False)
        title = "Simulation of $e^+e^-\\rightarrow\\textrm{Hadrons}$ and Comparison to ExperimentOne Data"
        data = [{"qid": 1, "count": 1, "hits": [{"recid": "1", "title": title, "collaborations": []}]}]
        root = make_project(self.tmp, "titles", watch="[]\n", products="- {id: titles, stage: raw, role: input, path: t.json, format: json}\n",
                            files={"t.json": json.dumps(data)})
        write_file(root / "cfg" / "c.yaml", "c: 1\n")
        for args in (("iter", "open", "h", "--id", "it1", "--config", "cfg/c.yaml"), ("build",)):
            code, out, err = call_main("--project", str(root), *args)
            self.assertEqual(code, 0, (args, out, err))  # (it exited 3, with a failed figure, before)
        self.assertTrue((root / "viz" / "out" / "figures" / "F0-titles.png").is_file())

    def test_why_a_figure_failed_is_one_line(self):
        from vizkit.figures import render

        self.assertEqual(render._failure_text(ValueError("e^+e^-\n   ^\nParseSyntaxException:  Expected \\text")), "ValueError: e^+e^- ^ ParseSyntaxException: Expected \\text")
        from vizkit.errors import VizError

        self.assertEqual(render._failure_text(VizError("a\nb")), "a b")
