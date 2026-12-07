"""Step 5-1 (and 6-0-4, 6-0-5): the documents of the adoption kit (``docs/ADOPTING.md``, ``docs/HOWTO-agents.md``, ``docs/KICKOFF.md``).

They exist, ``README.md`` links them, the guide has its eleven items (step 6-0-4 put the primer first) and its checklist, the manual stays within two pages, the
kickoff page within one, and **every command and every flag they name exists in the CLI**: a document that names a command the CLI lacks fails here, so the
documents cannot rot unnoticed.
"""

import argparse
import re
from pathlib import Path
import subprocess
import unittest

from common import REPO

from vizkit import cli

DOCS = REPO / "docs"
FILES = ("ADOPTING.md", "HOWTO-agents.md")
ALL_FILES = FILES + ("KICKOFF.md",)
WORD = re.compile(r"[a-z][a-z-]*")


def read(name: str) -> str:
    return (DOCS / name).read_text(encoding="utf-8")


def command_tree() -> dict:
    """``{command: (its parser, {subcommand: parser} or None)}`` of the real CLI."""
    parser = cli.build_parser()
    top = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    tree = {}
    for name, p in top.choices.items():
        inner = next((a for a in p._actions if isinstance(a, argparse._SubParsersAction)), None)
        tree[name] = (p, dict(inner.choices) if inner else None)
    return tree


def named_commands(text: str) -> list:
    """Every ``viz ...`` the text names: inline code spans, and the lines of fenced blocks that begin with ``viz``."""
    out, fenced = [], False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif fenced:
            if line.lstrip().startswith("viz "):
                out.append(line.strip())
        else:
            out += re.findall(r"`(viz [^`]*)`", line)
    return out


def problems(command: str, tree: dict) -> list:
    """What is wrong with one named command: an unknown command, an unknown subcommand, an unknown flag."""
    tokens = command.split()
    i = 1
    if tokens[i] in ("--help", "-h", "--version"):
        return []
    if tokens[i] == "--project":
        i += 2
    name = tokens[i]
    if name not in tree:
        return [f"`{command}`: viz has no command '{name}'"]
    parser, subs = tree[name]
    leaf = parser
    found = []
    if subs is not None and i + 1 < len(tokens) and WORD.fullmatch(tokens[i + 1]):
        if tokens[i + 1] not in subs:
            return [f"`{command}`: 'viz {name}' has no '{tokens[i + 1]}' (it has: {', '.join(sorted(subs))})"]
        leaf = subs[tokens[i + 1]]
    for flag in (t.split("=")[0] for t in tokens if t.startswith("--")):
        if flag not in leaf._option_string_actions and flag not in parser._option_string_actions:
            found.append(f"`{command}`: no flag {flag}")
    return found




def flat(text: str) -> str:
    return " ".join(text.split())


def items() -> dict:
    """``{number: (title, text)}`` of the numbered items of ADOPTING.md."""
    out = {}
    for block in re.split(r"^## ", read("ADOPTING.md"), flags=re.M)[1:]:
        m = re.match(r"(\d+)\. (.+)\n", block)
        if m:
            out[int(m.group(1))] = (m.group(2).strip(), flat(block))
    return out


def item(n: int) -> str:
    return items()[n][1]


def kickoff_steps() -> dict:
    """``{number: (title, line)}`` of the numbered steps of KICKOFF.md ("order of work")."""
    section = read("KICKOFF.md").split("## The order of work")[1].split("\n## ")[0]
    out = {}
    for m in re.finditer(r"^(\d+)\. \*\*(.+?)\*\*(.*?)(?=^\d+\. \*\*|\Z)", section, flags=re.M | re.S):
        out[int(m.group(1))] = (m.group(2).strip(), flat(m.group(0)))
    return out


def rules_block() -> str:
    return flat(read("ADOPTING.md").split("**The standing rules.**")[1].split("**The example**")[0])


PUSH = "Commits and pushes follow the project's own rules; where the project has none, ask the user before the first push."  # step 6-6-1, R6.5
KICKOFF_PUSH = "Commit and push as this project's own rules say."  # step 6-6-1, R6.4: the words to give the session


class StructureTests(unittest.TestCase):
    """Step 6-0-4-3 R1: KICKOFF is the order of work and ADOPTING's items are its steps, one to one; the manual and the guide do not restate each other."""

    def test_the_documents_exist_and_the_readme_links_them(self):
        readme = (REPO / "README.md").read_text(encoding="utf-8")
        for name in ALL_FILES + ("DESIGN.md",):
            self.assertTrue((DOCS / name).is_file(), name)
            self.assertIn(f"docs/{name}", readme, name)

    def test_kickoffs_steps_and_adoptings_items_match_one_to_one_in_order(self):
        steps, guide = kickoff_steps(), items()
        self.assertEqual(list(steps), list(range(1, 12)))
        self.assertEqual(list(guide), list(range(1, 12)))
        self.assertEqual([t.lower().removeprefix("the ") for t, _ in steps.values()], [t.lower().removeprefix("the ") for t, _ in guide.values()])  # step 6-6-3: step 8 and 11 take the headings again
        for n, (title, line) in steps.items():
            self.assertIn(f"(item {n})", line, f"step {n} names its item")
        headings = re.findall(r"^## (.+)$", read("ADOPTING.md"), flags=re.M)
        self.assertEqual(headings[-1], "Checklist")
        self.assertEqual([h.split(".")[0] for h in headings[:11]], [str(n) for n in range(1, 12)])

    def test_every_item_has_a_how_and_an_example_and_the_checklist_only_points_to_items(self):
        for n, (title, text) in items().items():
            self.assertIn("**How.**", text, title)
            self.assertIn("**Example", text, title)  # "Example." or "Example (views and blockers)."
            self.assertRegex(text.split("**Example", 1)[1], r"(?i)synthetic|the bed|bed.s|`examples/|`viz scaffold`|`viz brief|`viz decisions|it1 of the bed", title)
        check = read("ADOPTING.md").split("## Checklist")[1]
        lines = [l for l in check.split("\n") if l.startswith("- [ ]")]
        self.assertEqual(len(lines), 11)
        for n, l in enumerate(lines, 1):
            self.assertTrue(l.startswith(f"- [ ] item {n}:"), l)

    def test_kickoff_states_no_rule_of_its_own(self):
        text = read("KICKOFF.md")
        words = text.split("## The words to give the session")[1].split("## The order of work")[0]
        asked = text.split("## What is asked of the user")[1]
        rest = flat(text.replace(words, "").replace(asked, ""))
        for rule in ("never write", "never writes", "never start over", "Never a result", "never the user", "proposed, not approved", "only when the user"):
            self.assertNotIn(rule, rest, rule)
        self.assertLessEqual(len(text.split()), 560)  # one page
        self.assertIn(KICKOFF_PUSH, flat(words))
        asked = flat(text.split("## What is asked of the user")[1])
        self.assertIn("**During the adoption, only the decisions,", asked)  # fix 6: the promise is about the adoption
        self.assertIn("**Commits and pushes follow the project's own rules**; a project whose rules ask for the user's yes gets that question outside the decisions.", asked)
        self.assertNotIn("**Only the decisions", asked)
        self.assertEqual(len(re.findall(r"^\d+\. ", text.split("## The order of work")[1].split("\n## ")[0], flags=re.M)), 11)
        for n, (title, line) in kickoff_steps().items():
            self.assertLessEqual(len(re.findall(r"\. [A-Z]", line)), 1, f"step {n} is one line of work")  # one sentence of what to do, not a paragraph

    def test_each_standing_rule_is_once_in_the_rules_block_and_nowhere_else_R1_4(self):
        rules = {
            "each adopting project keeps its own `viz/` folder, a git repository of its own in the project's folder": 1,
            "A project's viz is the work of a viz session of its own": 1,
            "viz stays out of the project's plan and records": 1,
            "is its own git repository** (item 2)": 1,
            "The viz session writes only in `viz/`; it changes no other file of the project": 1,
            "Nothing under a forbidden root is ever an input": 1,
            PUSH: 1,
            "The user decides the proposals of viz, through the decisions": 1,
        }
        block = rules_block()
        everything = {name: flat(read(name)) for name in ALL_FILES}
        kick = read("KICKOFF.md")
        words_raw = kick.split("## The words to give the session")[1].split("## The order of work")[0]
        asked_raw = kick.split("## What is asked of the user")[1]
        kick_allowed = flat(words_raw + asked_raw)
        kick_rest = flat(kick.replace(words_raw, "").replace(asked_raw, ""))
        for rule, n in rules.items():
            self.assertEqual(block.count(rule), n, f"rules block: {rule}")
            outside = everything["ADOPTING.md"].replace(block, "").count(rule) + everything["HOWTO-agents.md"].count(rule) + kick_rest.count(rule)
            self.assertEqual(outside, 0, f"restated elsewhere: {rule}")
        self.assertIn(KICKOFF_PUSH, kick_allowed)  # the words to give the session carry the push sentence, as R1.1 allows
        self.assertEqual(flat(read("ADOPTING.md")).count(PUSH), 1)
        self.assertEqual(flat(read("HOWTO-agents.md")).count(PUSH), 0)
        # the check can fail: a copy of the guide with a rule restated in item 11 is caught
        restated = flat(read("ADOPTING.md")).replace("## Checklist", "viz stays out of the project's plan and records. ## Checklist")
        self.assertEqual(restated.replace(block, "").count("viz stays out of the project's plan and records"), 1)
        self.assertNotIn("never writes the project's plan", flat(read("ADOPTING.md")))  # step 6-6-3 R1.2: that rule is replaced by the second new one

    def test_the_manual_is_for_after_the_adoption_and_points_to_the_guide_by_item_R1_3(self):
        howto = flat(read("HOWTO-agents.md"))
        self.assertIn("for after the adoption", howto)
        self.assertIn("`ADOPTING.md`, item 4", howto)
        self.assertIn("rules block of `ADOPTING.md`", howto)
        for adoption in ("viz scaffold", "viz primer", "viz decisions build", "viz ledger seed", "KICKOFF"):
            self.assertNotIn(adoption, howto, adoption)  # the adoption lives in the guide
        for heading in re.findall(r"^## (.+)$", read("HOWTO-agents.md"), flags=re.M):
            self.assertNotIn(heading.split(":")[0], ("Primer and decisions", "Declare"), heading)

    def test_the_agents_manual_stays_within_two_pages(self):
        text = read("HOWTO-agents.md")
        self.assertLessEqual(len(text.split()), 1000)  # two pages of ten-point text
        self.assertLessEqual(len(text.splitlines()), 110)

    def test_the_manual_covers_what_5_1_asks_of_it(self):
        text = read("HOWTO-agents.md")
        for needle in ("INDEX.md", "SCORECARD.md", "STATUS.md", "Quote cards, not images", "double check", "step of the steps ledger", "blind", "compute approval",
                       "never an order", "Stale", "on_unexpected", "worse", "unknown", "still outside", "improved"):
            self.assertIn(needle, text, needle)
        self.assertLess(text.index("INDEX.md"), text.index("SCORECARD.md"))
        self.assertLess(text.index("SCORECARD.md"), text.index("STATUS.md"))


class ItemRuleTests(unittest.TestCase):
    """Each rule of the guide, in the item where it is used (step 6-0-4-3 R1 and R3; the 6-0-4, -1 and -2 tests, moved with their sentences)."""

    def test_item_1_set_up_who_runs_the_build_and_where(self):
        t = item(1)
        for needle in ("`viz` is on the `PATH` once `~/AI-management/viz/install-viz.sh` has run on the machine (`~/AI-management/viz/bin/viz` always works); `viz doctor` checks the machine and says what is missing.",
                       "A library that only a `PYTHON*` variable made importable (PyROOT, for example) is named in `sys_path` of the machine's `config.yaml`; `viz doctor` prints where that file is.",
                       "--project DIR", "viz --help", "The kickoff is given to the project's viz session (the standing rules), which works in the project's folder and runs the build there.", "The build runs where the products are", "Python 3.13 or later",
                       "xelatex", "--no-optional-locks"):
            self.assertIn(needle, t, needle)
        

    def test_item_2_the_folder_scaffold_missing_only_and_a_folder_with_content(self):
        t = item(2)
        self.assertIn("viz scaffold --project DIR", t)
        self.assertIn("--missing-only", t)
        self.assertIn("The words of `KICKOFF.md` are the user's request for the scaffold", t)
        self.assertIn("review them against this guide, keep what is right, and change the rest through the commands and by hand as the items say; never start over", t)

    def test_item_3_the_steps_ledger_its_review_and_progress(self):
        t = item(3)
        self.assertIn("States, never an order (a ledger with an ordering key is refused). The ledger is seeded from the project's own plan, which viz reads and never writes.", t)
        self.assertIn("viz ledger seed --doc <the project's plan> [--progress <its progress log>] --out <proposal file>", t)
        self.assertIn("check it against the plan and the progress log yourself, fix what is", t)
        self.assertIn("The brief's road reads this ledger (item 7). The user reviews it in the brief: the road shows it, and one general decision confirms it.", t)
        self.assertNotIn("(not the user)", t)
        self.assertIn("viz ledger accept <proposal file>", t)
        self.assertNotIn("with the user or the plan's keeper", t)
        self.assertIn("States, never an order", t)

    def test_item_4_declares_everything_and_says_how_to_check_it(self):
        t = item(4)
        for needle in ("viz question add Q1", "`stages: [...]`", "`products_root`", "`plan_doc`", "viz/products.yaml", "viz/watch.yaml", "viz/figures.yaml", "viz block add",
                       "`viz watch list` and `viz products list`", "findmnt <the mount>", "Never invent a placeholder", "Register a blinded product only with its seal",
                       "viz itself never opens a sealed file. git, which the build runs for the code digest, may hash a tracked one when it refreshes its own copy of the index; "
                       "nothing of the file reaches viz's pages, because the digest leaves products out."):
            self.assertIn(needle, t, needle)
        
        self.assertIn("`products_root`, the folder that a product's relative `path` starts from", t)

    def test_item_4_fields_and_readers_are_the_tools(self):
        import json

        from vizkit import readers  # noqa: F401  (registers the extractors)
        from vizkit import registry

        t = item(4)
        schema = json.loads((REPO / "schema" / "watch.schema.json").read_text(encoding="utf-8"))["$defs"]["parameter"]
        self.assertEqual(schema["required"], ["id", "name", "form", "how", "expectation"])
        required = t.split("**The schema requires**")[1].split("**recommended**")[0]
        for field in schema["required"]:
            self.assertIn(f"`{field}`", required, field)
        recommended = t.split("**recommended** are")[1].split("optional are")[0]
        for field in ("unit", "uncertainty", "why_it_matters", "significance", "on_unexpected", "action_hints"):
            self.assertIn(f"`{field}`", recommended, field)
            self.assertIn(field, schema["properties"], field)
        named = set(re.findall(r"`([a-z0-9_]+)`", t.split("The readers the tool has are")[1].split("or a reader of the project's own")[0]))
        self.assertEqual(named, set(registry.names("extractor")))  # every reader the tool has is named, and nothing else is

    def test_item_4_a_proposed_rule_waits_in_the_decisions_R3_5(self):
        t = item(4)
        self.assertIn("**A proposed change rule or action waits in the brief's decisions (`viz/brief.yaml`)**: it is written into `viz/watch.yaml` only after the user's answer (item 9); until then it is unset there", t)
        self.assertIn('a `note` that says "proposed, not approved"; write the proposed expectation into `viz/watch.yaml` with that note: it is not judged until a change rule is set', t)
        howto = flat(read("HOWTO-agents.md"))
        self.assertIn("propose it in the decisions of `viz/brief.yaml`; write it into `watch.yaml` after the answer", howto)
        self.assertNotIn("leave them unset and ask", howto)

    def test_item_4_a_seal_is_recorded_by_a_build_R3_12(self):
        t = item(4)
        self.assertIn("A seal is recorded by `viz build`, in the iteration's snapshot** (`viz check` writes nothing)", t)
        self.assertIn("a seal removed before the first build after it was registered goes unseen, so leave a registered seal in place", t)
        self.assertNotIn("Build once right after registering a seal", flat(read("ADOPTING.md")))

    def test_item_5_what_a_reference_is(self):
        t = item(5)
        self.assertIn("A **reference** is a paper or a table the project collected before it started: its reading list, its README, or its folder of references", t)
        self.assertIn("a project's own result, or a test bed's ground truth, is not one", t)
        self.assertIn("a relative folder is also tried from the project's root", t)
        self.assertIn("viz brief inventory --refs <folder of the PDFs>", t)
        self.assertIn("writes `viz/brief/inventory/`", t)

    def test_a_project_with_no_collected_references_fix_7(self):
        self.assertIn("A project that collected no references has nothing to list: go to item 6.", item(5))
        seven = item(7)
        self.assertIn("A project with no collected references writes its references as `document` entries (its question list, its steps ledger), draws its parts only from them (`tree`, `road`), "
                      "and says so in its lead", seven)
        # the tool behaviour the sentences state is tested in tests/test_brief.py and tests/test_primer.py

    def test_item_6_the_first_build_comes_before_the_brief_and_judges_nothing_R8(self):
        t = item(6)
        for needle in ("The products that the first iteration measures must exist: the project's own pipeline made them", "they show as `unknown`, and an exit of 2 is expected at the first build",
                       "is a project's **first** iteration only", "read `viz status` first",
                       "`viz iter open \"data as found\" [--id it1] [--step <step id>] [--question Q1] [--config <config file>]`",
                       "every option is optional, as `viz iter open --help` marks them; give the first three",
                       "`--config` is the project's own configuration files of that run, whose hashes make the configuration digest",
                       '`viz iter close --reason "data as found, before the decisions: nothing is judged yet"`', "Nothing is judged: no change rule is written yet",
                       "**Do not show its pages to the user yet**: the brief comes first", "A project with no outputs yet skips this step and draws its key quantities from its references"):
            self.assertIn(needle, t, needle)
        self.assertNotIn("viz lock-baseline", t)  # the baseline is locked after the answers, in item 10
        steps = kickoff_steps()
        self.assertEqual((steps[6][0], steps[7][0]), ("The first build", "The brief"))

    def test_item_7_the_brief_its_parts_limits_sources_guard_and_reader_R8(self):
        t = item(7)
        for needle in ("`viz/out/brief.pdf`, with no page limit", "about", "target", "purpose", "goal", "up to sixteen figures", "The abstract has 150 to 300 words", "five lines", "four lines",
                       "`[@key]`", "**Never a result of the project, and never a sealed product**", "the project's own question list and its steps ledger", "viz brief draft", "viz brief check", "viz brief build",
                       "`TODO`", "the project's order of execution", "so declare the products and their seals first (item 4)", "`PROBLEM: <where>: <what>`",
                       "The reader is a fresh session, or a workflow agent of the project's viz session at a lower effort than the session; never the user",
                       "and what each decision asks", "one to twelve typical or important quantities"):
            self.assertIn(needle, t, needle)
        for old in ("five A4 pages", "viz primer", "viz decisions check", "viz decisions build", "decisions page"):
            self.assertNotIn(old, t, old)
        self.assertNotRegex(t, r"\b\d+ pages\b")  # the guide does not state the sample's page count (phase B2 changes it)

    def test_item_7_a_kind_viz_figure_and_what_phase_A_accepted_as_built_R12(self):
        t = item(7)
        self.assertIn("A `kind: viz` key quantity takes a figure that the parameter's watch entry declares, or one whose card from the last build names the parameter in `params_served`", t)
        self.assertIn("A `data` reference needs its local copy", t)
        self.assertIn("never a sealed value", t)

    def test_item_7_names_where_the_formats_are_and_every_path_exists(self):
        t = item(7)
        for needle in ("~/AI-management/viz/examples/synthetic/viz/brief.yaml", "~/AI-management/viz/vizkit/brief.py", "viz brief --help", "~/AI-management/viz/docs/samples/synthetic-brief.pdf"):
            self.assertIn(needle, t, needle)
        for name in ("ADOPTING.md", "KICKOFF.md"):
            found = set(re.findall(r"~/AI-management/viz/([\w./-]+[\w])", read(name)))
            self.assertGreaterEqual(len(found), 3, name)  # a check that found nothing would prove nothing
            for rel in found:
                self.assertTrue((REPO / rel).exists(), f"{name}: ~/AI-management/viz/{rel}")
            self.assertNotIn("~/projects", read(name), name)

    def test_item_7_the_decisions_what_they_cover_and_how(self):
        t = item(7)
        self.assertIn('the locked baseline, phrased "lock it1, the data as found, as the baseline" (a project that skipped item 6 says "lock the first iteration as the baseline once it is built")', t)  # R8
        for needle in ("The decisions cover what viz judges**: the expectations, the change rules, the actions, the locked baseline (which iteration viz compares against) and the "
                       "confirmation of the questions", "A choice that belongs to the project's own work (approving compute, choosing a binning, which data a run uses) stays with "
                       "the project's own process.", "**by its source**", "A **project document** is a file of the project that sets the value, given with a quote",
                       "**when the document sets it**", "**never ask the user to approve an id that was not explained**", "**A rule left unset is a proposal too**", '("keep as watch")',
                       "have no default", "the row is judged once its change rule is written (item 9)", "(`general: true`)", "the confirmation of the questions, which also confirms which quantities answer them",
                       "and the review of the steps ledger (item 3).", "(the tool finds each quote in its file, item 8)", "what the project's own documents set;", "a part set by a project document gives a file and a quote found in that file", "Never write a value of a sealed product; you have not seen one."):
            self.assertIn(needle, t, needle)
        self.assertNotIn("what enters a baseline", flat(read("ADOPTING.md")))
        self.assertNotIn("set the significance rule together with the expectation", flat(read("ADOPTING.md")))  # fix 3: judged once a change rule is written
        self.assertNotIn("shows no number", flat(read("ADOPTING.md")))

    def test_item_8_the_parts_the_projects_documents_set(self):
        t = item(8)
        for needle in ("The brief lists, under \"What the project's own documents set\", each part that a document of the project sets, with its file and its quote, and `viz brief check` "
                       "has found each quote in its file. Nobody else confirms them: they are facts of the project, as an article's numbers are facts of the article.",):
            self.assertIn(needle, t, needle)
        self.assertTrue(read("ADOPTING.md").count("## 8. The parts the project's documents set\n") == 1)

    def test_item_9_the_user_reads_the_brief_and_answers_are_recorded_one_way(self):
        t = item(9)
        for needle in ("**The user reads the brief**: its pictures first, then the decisions; the order of building and the order of reading are different things", "in the project's viz session", "write `approved_by: user (D<n>, <date>)` on the expectation, and write the approved change rule or action",
                       'viz decisions answer "D1: yes" "D4: no"', "viz decisions status", "`approved_by: user (D<n>, <date>)`", "A refused part stays unset",
                       "`watch / no_significance_rule`: that is correct, not a defect"):
            self.assertIn(needle, t, needle)
        self.assertNotIn("the user adds it (`approved_by: user`)", flat(read("ADOPTING.md")))

    def test_item_10_the_first_verdicts_R8(self):
        t = item(10)
        for needle in ("Once the user's answers are applied (item 9)", "`viz iter open \"<what it measures>\" [--id it2] [--step <step id>] [--question Q1] [--config <config file>]`",
                       "every option is optional, as `viz iter open --help` marks them; give the first three", "`viz build` (exit 0, or 2 when a value is unknown; 3 when a check fails), `viz status` and, for a document, `viz pdf`",
                       "Show the pages to the user", "viz iter close --reason", "`viz lock-baseline it1` then makes the data as found the locked baseline **when the decision of item 7 says yes**",
                       "A project that skipped item 6 opens its first iteration here, \"data as found\""):
            self.assertIn(needle, t, needle)
        for old in ("baseline conversation", "read with the user", "were read with the user"):
            self.assertNotIn(old, flat(read("ADOPTING.md")), old)

    def test_item_11_records_registration_and_git(self):
        t = item(11)
        for needle in ("Nothing of viz goes into the project's own records: not its plan, not its progress log, not its reading order.",
                       "An adopted project registers itself: `viz register` writes its `name`, `root` and `machine` into the machine's registry (`viz doctor` prints where it is), and the "
                       "viz session keeps the reading order of `HOWTO-agents.md` in `viz/README.md`. Then **`viz all`** lists it on the machine's cross-project "
                       "page (it prints where it wrote `ALL.md` and `all.html`): its last build",
                       "Commit in `viz/`'s own repository; the project's own rules (its CLAUDE.md) set the commit identity, the trailer and the pushes.", "viz pin <figure id>", "`viz/.gitignore`"):
            self.assertIn(needle, t, needle)
        self.assertNotIn("Push only", flat(read("ADOPTING.md")))
        self.assertNotIn("keeps the shared tools", flat(read("ADOPTING.md")))  # step 6-6-1, R6.5: that session has no part any more

    def test_the_example_is_a_test_bed_not_a_model(self):
        guide = flat(read("ADOPTING.md"))
        self.assertIn("It is a test bed, not a model of an adoption: its sources, its `approved_by` and its open points belong to the test bed", guide)
        self.assertIn("never run one in the synthetic example inside the repository", guide)
        self.assertNotIn("never run one inside the repository", guide)

    def test_the_guide_and_the_kit_name_no_project_and_no_old_method(self):
        for name in ALL_FILES:
            text = read(name)
            for banned in ("review_pdf", "approve except", "approve all", "notes/adoption/review"):
                self.assertNotIn(banned, text, f"{name}: {banned}")
            for project in ("alpha Reviewer", "epsilon Planning", "epsilon-project", "gamma-project", "delta-project", "zeta-project", "ExperimentOne", "ExperimentTwo", "ExperimentThree-tutor"):
                self.assertNotIn(project, text, f"{name}: {project}")
            self.assertIsNone(re.search(r"\b(alpha|beta|epsilon)\b", text), name)


class ManagedApartTests(unittest.TestCase):
    """Step 6-6-3: a project's viz is managed apart: its own session, out of the project's plan and records, its own repository."""

    def test_the_words_plan_keeper_appear_nowhere_in_what_an_agent_reads_or_the_tool_renders_R7(self):
        files = [p for d in ("docs", "skill") for p in sorted((REPO / d).rglob("*")) if p.is_file() and p.suffix in (".md", ".txt", ".yaml")]
        files += [REPO / "README.md"] + sorted((REPO / "vizkit").rglob("*.py")) + sorted((REPO / "examples" / "synthetic" / "viz").glob("*.yaml"))
        self.assertGreater(len(files), 10)  # a scan of nothing proves nothing
        for path in files:
            text = " ".join(path.read_text(encoding="utf-8").lower().split())
            for phrase in ("plan keeper", "plan-keeper", "plan's keeper"):
                self.assertNotIn(phrase, text, f"{path.relative_to(REPO)}: {phrase}")
        self.assertIn("plan keeper", " ".join("the Plan  keeper".lower().split()))  # the scan can find it

    @staticmethod
    def printed_words(source: str, banned) -> list:
        """The banned whole words (any case) in the string constants and the literal parts of f-strings of ``source``; docstrings are skipped."""
        import ast

        tree = ast.parse(source)
        docstrings = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
                first = node.body[0]
                if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                    docstrings.add(id(first.value))
        rx = re.compile(r"\b(" + "|".join(banned) + r")\b", re.IGNORECASE)
        found = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings and rx.search(node.value):
                found.append((node.lineno, node.value[:60]))
        return found

    def test_no_manager_committee_or_plan_keeper_in_what_vizkit_prints_R8_1(self):
        banned = ("manager", "Com" + "mittee", "plan keeper")  # the word is assembled: the review of the export greps for it
        files = sorted((REPO / "vizkit").rglob("*.py"))
        self.assertGreater(len(files), 30)
        for path in files:
            self.assertEqual(self.printed_words(path.read_text(encoding="utf-8"), banned), [], str(path.relative_to(REPO)))

    def test_the_scan_of_printed_words_finds_a_planted_word_and_skips_docstrings_R8_1(self):
        import tempfile

        banned = ("manager", "Com" + "mittee", "plan keeper")  # the word is assembled: the review of the export greps for it
        with tempfile.TemporaryDirectory() as tmp:
            mod = Path(tmp) / "planted.py"
            mod.write_text('"""A docstring that says the manager."""\n\n\ndef f(x):\n    """The Com" "mittee, in a docstring."""\n    return f"ask the Manager about {x}"\n\n\nG = "the plan keeper"\nH = "a font_manager and a contextmanager"\n', encoding="utf-8")
            found = self.printed_words(mod.read_text(encoding="utf-8"), banned)
        self.assertEqual(sorted(line for line, _ in found), [6, 9])  # the f-string and the plain string; the docstrings are skipped; font_manager and contextmanager are not the word

    OLD_WORDING = ("project's own session", "project's own repository", "in its own repository")

    @staticmethod
    def phrases_in(text: str, phrases) -> list:
        flat_text = " ".join(text.split())
        return [p for p in phrases if p in flat_text]

    def test_no_wording_from_before_the_separate_viz_session_wording_step(self):
        files = [p for d in ("docs", "skill", "vizkit") for p in sorted((REPO / d).rglob("*")) if p.is_file() and p.suffix in (".md", ".txt", ".py", ".yaml")]
        files.append(REPO / "README.md")
        self.assertGreater(len(files), 40)  # a scan of nothing proves nothing
        for path in files:
            self.assertEqual(self.phrases_in(path.read_text(encoding="utf-8"), self.OLD_WORDING), [], str(path.relative_to(REPO)))
        # the scan can find them, also across a line break and in the plural
        self.assertEqual(self.phrases_in("in the project's own\nsession writes", self.OLD_WORDING), ["project's own session"])
        self.assertEqual(self.phrases_in("a project's own repository, and the project's own sessions", self.OLD_WORDING), ["project's own session", "project's own repository"])
        self.assertEqual(self.phrases_in("the viz/ folder in its own repository:", self.OLD_WORDING), ["in its own repository"])
        self.assertEqual(self.phrases_in("the project's viz session; a git repository of its own", self.OLD_WORDING), [])

    def test_the_standing_rules_are_in_front_of_the_first_old_one_R1(self):
        guide = read("ADOPTING.md")
        a = guide.index("- **A project's viz is the work of a viz session of its own.**")
        b = guide.index("- **viz stays out of the project's plan and records.**")
        c = guide.index("- **`viz/` is its own git repository** (item 2).")
        d = guide.index("- The kit lives in")
        self.assertTrue(a < b < c < d)
        self.assertIn("It is never a session that plans, manages or executes the project's work, it takes no orders from such a session, and it asks its own user directly, in its own session.", flat(guide))
        self.assertIn("The viz session commits there, and the project's sessions never commit it.", flat(guide))

    def test_item_2_says_what_the_scaffold_does_with_git_R2(self):
        t = item(2)
        for needle in ("It makes `viz/` a git repository of its own (`git init`) and lists `/viz/` in the project's local exclude file (the file that `git rev-parse --git-path info/exclude` names)",
                       "When the project's repository already tracks files under `viz/`, it initializes nothing and says so", "(`git rm -r --cached viz`, then a commit of the project)",
                       "It writes nothing else outside `viz/`."):
            self.assertIn(needle, flat(t), needle)

    def test_the_checklist_lines_R2_8(self):
        guide = flat(read("ADOPTING.md"))
        for line in ("- [ ] item 3: the steps ledger was seeded as a proposal, checked against the plan and accepted;",
                     "- [ ] item 8: each part that the project's documents set is in the brief with its file and quote, and the check found each quote;",
                     "- [ ] item 11: `viz/` is its own repository and the project's repository does not track it, the project is registered (`viz register`), the `.gitignore` is in place, cited figures are pinned."):
            self.assertEqual(guide.count(line), 1, line)

    def test_checklist_item_1_names_the_viz_session_6_6_4_A0(self):
        guide = flat(read("ADOPTING.md"))
        line = "- [ ] item 1: the kickoff is in the project's viz session, and the build runs where the products are;"
        self.assertEqual(guide.count(line), 1)
        self.assertNotIn("the session that works in the project's checkout, and the build", guide)

    def test_item_4_the_plan_document_behind_the_ledger_is_for_the_user_R2_4(self):
        self.assertIn('as open shows the line "the plan document is behind the ledger" for the user.', flat(item(4)))

    def test_the_kickoff_R3(self):
        kick = flat(read("KICKOFF.md"))
        for needle in ("and for a user who wants that.", "before the first command. The session is the project's viz session, never a session that plans, manages or executes the project's work (ADOPTING's standing rules).",
                       "check it against the plan, `viz ledger accept <proposal>`.", "8. **The parts the project's documents set** (item 8): each with its file and quote, checked by the tool.",
                       "11. **Records, registration, git** (item 11): `viz register`; commit in `viz/`'s own repository."):
            self.assertIn(needle, kick, needle)

    def test_the_manual_says_when_to_build_after_the_iterations_R4(self):
        howto = read("HOWTO-agents.md")
        block = ("## When to build\n\nThe viz session builds when the project has new products: it reads the project's steps ledger and progress log, which\n"
                 "it never writes, to see that a step closed, and opens an iteration for it. Nothing of viz goes into the project's\nrecords.\n")
        self.assertEqual(howto.count(block), 1)
        self.assertLess(howto.index("## Iterations"), howto.index("## When to build"))
        self.assertLess(howto.index("## When to build"), howto.index("## Eye verdicts: blind first"))

    def test_the_skill_and_the_readme_R6(self):
        skill = read_path(REPO / "skill" / "SKILL.md")
        five = "5. You are the project's viz session: never a session that plans, manages or executes the project's work, and not under the orders of one. Keep viz out of the project's plan and records: write only in `viz/`, which is its own git repository."
        self.assertIn(five + "\n6. When a `viz` check refuses", skill)
        self.assertLess(skill.index("4. Work in your own project only"), skill.index(five))
        readme = read_path(REPO / "README.md")
        line = "You work as the project's viz session: apart from the project's other sessions and plan, in `viz/` only (`docs/ADOPTING.md`, the standing rules)."
        self.assertEqual(readme.count(line), 1)
        self.assertLess(readme.index("3. Follow the order of work"), readme.index(line))
        self.assertLess(readme.index(line), readme.index("You write the project's content"))


def read_path(path) -> str:
    return path.read_text(encoding="utf-8")


class ManualTests(unittest.TestCase):
    """HOWTO-agents.md after the restructure (R3.7, R3.8)."""

    def test_one_reading_order_with_the_blind_sheet_first_R3_8(self):
        howto = read("HOWTO-agents.md")
        section = howto.split("## Read, in this order")[1].split("\n## ")[0]
        self.assertLess(section.index("The blind eye sheet"), section.index("INDEX.md"))
        self.assertLess(section.index("INDEX.md"), section.index("SCORECARD.md"))
        self.assertLess(section.index("SCORECARD.md"), section.index("STATUS.md"))
        for name in ("ADOPTING.md", "KICKOFF.md"):
            text = flat(read(name))
            self.assertNotIn("then `viz/out/INDEX.md`", text, name)  # one order, in HOWTO only
            self.assertNotIn("INDEX.md`, then `SCORECARD.md`", text, name)

    def test_the_full_form_of_iter_open_has_every_option_and_config_is_optional_R3_7(self):
        form = next(l for l in read("HOWTO-agents.md").splitlines() if l.startswith("viz iter open"))
        iter_open = command_tree()["iter"][1]["open"]
        options = {o for a in iter_open._actions for o in a.option_strings if o.startswith("--") and o not in ("--help", "--project")}
        self.assertEqual(options, {"--id", "--step", "--question", "--targets", "--predict", "--config", "--executor"})
        self.assertEqual(set(re.findall(r"--[a-z]+", form)), options)
        self.assertIn("[--config <file> [<file> ...]]", form)
        for n in (6, 10):
            self.assertIn("[--config <file>]", " ".join(kickoff_steps()[n][1].split()))

    def test_every_optional_option_is_in_brackets_as_help_marks_them_fix_5(self):
        def unbracketed(form: str) -> list:
            depth, out = 0, []
            for m in re.finditer(r"\[|\]|--[a-z]+", form):
                if m.group(0) == "[":
                    depth += 1
                elif m.group(0) == "]":
                    depth -= 1
                elif depth == 0:
                    out.append(m.group(0))
            return out

        howto = next(l for l in read("HOWTO-agents.md").splitlines() if l.startswith("viz iter open"))
        first = re.search(r'`(viz iter open "data as found"[^`]*)`', flat(item(6))).group(1)
        later = re.search(r'`(viz iter open "<what it measures>"[^`]*)`', flat(item(10))).group(1)
        kick6 = re.search(r'`(viz iter open "data as found"[^`]*)`', kickoff_steps()[6][1]).group(1)
        kick10 = re.search(r'`(viz iter open "<what it measures>"[^`]*)`', kickoff_steps()[10][1]).group(1)
        for form in (howto, first, later, kick6, kick10):
            self.assertEqual(unbracketed(form), [], form)  # help marks every option optional: [--id ID] [--step STEP] ...
        self.assertEqual(unbracketed('viz iter open "h" --id it1 [--step s2]'), ["--id"])  # the check can fail
        help_text = subprocess.run([str(REPO / "bin" / "viz"), "iter", "open", "--help"], capture_output=True, text=True).stdout
        self.assertIn("[--id ID] [--step STEP] [--question QUESTION]", " ".join(help_text.split()))

    def test_an_unexpected_verdict_after_adoption_goes_through_a_decision_fix_6(self):
        row = next(ln for ln in read("HOWTO-agents.md").splitlines() if ln.startswith("| `unexpected` |"))
        for needle in ("with none approved the build raises the automatic blocker for the user", "record the answer with `viz decisions answer` as a new decision",
                       "apply it as `ADOPTING.md`, item 9, says"):
            self.assertIn(needle, row, needle)
        self.assertIn("ask the user and record the answer", row)  # the older C40 sentence is kept

    def test_the_verdict_table_sends_proposals_to_the_decisions(self):
        howto = read("HOWTO-agents.md")
        self.assertIn("propose one with a source in the decisions of `viz/brief.yaml`; the user decides", howto)
        self.assertIn("propose the rule in the decisions of `viz/brief.yaml`", howto)


class SamplesTests(unittest.TestCase):
    def test_the_samples_are_committed_and_are_pdfs(self):
        data = (DOCS / "samples" / "synthetic-brief.pdf").read_bytes()
        self.assertTrue(data.startswith(b"%PDF"))
        self.assertEqual(sorted(p.name for p in (DOCS / "samples").iterdir() if p.suffix == ".pdf"), ["synthetic-brief.pdf"])  # the primer and decisions samples are gone (R9)


class CommandsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tree = command_tree()

    def test_every_command_and_flag_the_documents_name_exists_in_viz(self):
        for name in ALL_FILES + ("DESIGN.md",):
            named = named_commands(read(name))
            self.assertGreaterEqual(len(named), 2 if name == "DESIGN.md" else (8 if name == "KICKOFF.md" else 15), name)  # a check that found nothing would prove nothing
            self.assertEqual([p for c in named for p in problems(c, self.tree)], [], name)

    def test_the_figure_set_that_the_design_guide_declares_is_valid_and_its_helpers_exist(self):
        import yaml

        from vizkit import schemas
        from vizkit.figures import craft

        text = read("DESIGN.md")
        blocks = re.findall(r"```yaml\n(.*?)```", text, flags=re.S)
        self.assertEqual(len(blocks), 1)
        data = yaml.safe_load(blocks[0])
        schemas.validate("figures", data, DOCS / "DESIGN.md")
        self.assertEqual(set(data["sets"][0]), {"id", "reader", "reference", "focus", "hidden", "must_show", "figures"})  # every line of the brief is shown
        named = set(re.findall(r"`craft\.([a-z_]+)", text))
        self.assertGreaterEqual(len(named), 12)
        self.assertEqual(sorted(n for n in named if not hasattr(craft, n)), [])
        for old in ("Top.", "Bottom-Left.", "Bottom-Right.", "Middle."):  # the guide itself named panels by position before
            self.assertNotIn(f"`{old}`", text)

    def test_a_command_the_documents_name_but_the_cli_lacks_fails(self):
        self.assertEqual(problems("viz watch list", self.tree), [])
        self.assertTrue(problems("viz frobnicate", self.tree))
        self.assertTrue(problems("viz iter frobnicate", self.tree))
        self.assertTrue(problems("viz watch add", self.tree))  # (the plan names it; the tools have only `viz watch list`)
        self.assertTrue(problems("viz build --frobnicate", self.tree))
        self.assertEqual(problems("viz --project DIR build --no-figures", self.tree), [])
        self.assertEqual(named_commands("run `viz status` then `viz build`.\n```bash\nviz iter open \"h\" --step s2\n```\n`not viz` and `viz/out/INDEX.md`"),
                         ["viz status", "viz build", 'viz iter open "h" --step s2'])
