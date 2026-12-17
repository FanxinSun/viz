# viz — the plan

viz is a kit that lets any agent visualize the project it works in. This file is its one plan: one execution order,
and each delegated step gets its files under `plan/subplan_<n>/` (the Project Planning Rule of the AI-management
repository, of which viz is a submodule).

## 0. Purpose

A project produces things worth following: numbers, curves, tables, logs, a plan with steps. viz makes them visible
for two readers at once.
- **The user** sees what the project is, where it stands, what disagrees with its expectation, what is blocked, and
  the few decisions that only the user can take, in plain words.
- **The agents** get numbers and verdicts they can act on: each quantity against its expectation and against the
  previous run, with the reason for every verdict.

The plots are the instrument of the work, not its decoration: a change in the work is judged by what the quantities
it was meant to move did, and by what else moved.

## 1. How the kit is used

- **Any agent, in any project, as the project's viz session.** A session that its user starts for viz runs
  `viz guide`, reads the files it lists, and follows the order of work of `docs/KICKOFF.md` in the project's folder.
  It works apart from the project's own sessions and plan: viz never enters the project's plan or records, and the
  project's `viz/` folder is a git repository of its own. Nothing of a project is kept here.
- **The instructions say each rule once:** `docs/KICKOFF.md` is the order of work, `docs/ADOPTING.md` has one item
  per step, and `docs/HOWTO-agents.md` is the manual for after the adoption.
- **The tool enforces what the instructions require.** A `viz ... check` refuses what is missing or wrong, and says
  what to fix.

## 2. Standing rules for work on the kit

1. **The kit names no project, no private folder and no machine.** `tests/test_generality.py` checks the files.
   On a machine that has private patterns (`private-patterns.txt` in the machine's viz configuration folder), the
   hooks of `tools/install-git-hooks.sh` check every commit message and every pushed change.
2. **An adopted project keeps working across versions.** A command keeps its name, its options and its exit codes,
   and the format of a project's `viz/` files only grows.
3. **A claim carries its check.** The suite is `python3 -B -m unittest discover -s tests`; a sample in
   `docs/samples/` is rebuilt byte for byte by a test.
4. **Every push needs the owner's yes.**
5. **The owner's feedback on a format** (a page, a brief, a figure) is taken as a step of its own.

## 3. Where it stands

- **0.8.0: the first public version.** The kit was developed privately from 2026-11-07 for a group of research
  projects, and made general on 2026-11-30 at its owner's word: "viz/ now is changed for any projects, not only for
  paper publishing projects", and "a random ai agent first read all instructions in viz/, then he can generate
  visualization based on the instructions and the project he's in". The same day the owner set how it is used: a
  project's viz is managed by a separate session, never mixed into the project's own plan, and never managed by the
  sessions that plan or run the project's work.
- The records of that development are private. Tags such as `(C37)`, `D13` or `step 5-3` in comments and test names
  point to them, and need no reading.
- **What exists:** the `viz` command (`viz --help`), the instructions (`viz guide`), the machine's checks and
  registry (`viz doctor`, `viz register`, `viz all`), the synthetic example with its sample brief, the test suite,
  the installer and the skill for agy, Codex and Claude Code.

## 4. Execution order

1. **A second example that is not physics.** A toy software project with its sample brief, and a reference type
   `external` for a source that is neither an article nor a file of the project: a specification, a standard, a web
   page. It proves that the kit and its instructions fit a project of another kind.
2. **`viz next`.** It reads the state of a project's `viz/` folder and prints the next step of KICKOFF with its exact
   commands, so that an agent cannot take the steps out of order.
3. **Other systems.** macOS and Linux distributions other than Debian's family:
   - the fonts that figures and PDFs use;
   - the interpreter (`VIZ_PYTHON` when the system's `python3` is older than 3.13);
   - `viz doctor`'s advice on each.
4. **The fresh-agent test.** An agent that has only the instructions adopts viz in the software example, through the
   brief and the first verdicts. What it could not do from the instructions is fixed in the instructions or in the
   tool.
5. **Operation.** One page over every registered project of a machine (`viz all`) on a schedule, and a review after
   three months of use: did every regression that an eye found become a computed check?

## 5. Record

- 2026-11-30: made general (any project, any agent), set apart from the projects it serves (a viz session of its
  own, `viz/` its own repository), and published as 0.8.0.
- 2026-12-06: upgraded visual craft across the kit — cross-platform TeX Gyre Heros font discovery, 3-tier bold house
  typography and layered pastel/accent palette (`vizkit/style.py`), reusable composition toolkit and deterministic
  bounding-box layout QA linter (`vizkit/figures/craft.py`, `viz layout-check`), upgraded built-in views (`F0`–`F4`,
  `primer`, `brief`), domain-agnostic `diagnostic_triptych` and `timeline_summary` composite views (`F5`), and the
  visual craft playbook (`docs/DESIGN.md`).
- 2026-12-08: figures made for a reader, at the owner's request to compare what a team of agents had handed over as a set
  of report figures with what the owner had to correct in it, round after round, and to improve the kit by the result
  (standing rule 5). What the comparison gave is in `docs/DESIGN.md`: the reader's brief (section 1), one meaning per
  colour and one rule per emphasis (5), the case of interest (6), the reader test (9), corrections (10) and the handing
  over (11). In the tool: the composite views letter their panels (they had named them by position, as the guide did)
  and take the case of interest as an option; `craft` gained `panel_prefix`, the `focus_*` helpers, `step_box` and
  `change_legend`; `vizkit/figures/setcheck.py` holds the checks, which a script outside a `viz/` folder can call with
  numpy and matplotlib alone; `viz/figures.yaml` gained `sets`, and `viz set-check` checks a declared set;
  `viz layout-check` also reads each figure's conventions. A view that draws a workflow in two versions from a
  declaration was left out: one project needed it once (ADOPTING, item 4, "what a second project needs").
- 2026-12-17. Reviewed how feedback changed exploratory figures into tests of specific questions.
  `docs/DESIGN.md` sections 1–2 and 9–10 now distinguish initial inspection, coverage, local fit quality
  and matched method comparisons. The skill and scaffold point to these rules. The opt-in
  `setcheck.check_traces` checks tagged measurements against source arrays and an optional interval.
  Tests in `tests/test_setcheck.py` include an early stop and a line crossing an unsampled interval.
  The reader still judges the feature, controls and sampling requirements.
