# ADOPTING: designing a project's own `viz/` folder, with the user, case by case

For an agent (or the user) who is about to bring the instrument panel into a project. **The order of work is `KICKOFF.md`'s, and the eleven items
below are its eleven steps, in the same order and with the same numbers.** Each rule is stated once, in the item where it is used. The agents' operating
manual, once the folder exists, is `HOWTO-agents.md`.

viz is for any project that produces something worth following: a physics analysis, a piece of software, a data pipeline, an experiment. Where an example says
"article" or "detector", read the project's own kind of source and of product.

**The standing rules.**
- **A project's viz is the work of a viz session of its own.** The user starts it in the project for that purpose, or the session that keeps the kit hands it a job on the user's word. It is never a session that plans, manages or executes the project's work, it takes no orders from such a session, and it asks its own user directly, in its own session.
- **viz stays out of the project's plan and records.** No step of viz enters the project's canonical plan (its `PLAN.md` and its sub-plans), and the viz session never writes them, nor the project's progress log or reading order. viz's order of work is `KICKOFF.md`; its states are in `viz/ledger/`.
- **`viz/` is its own git repository** (item 2). The viz session commits there, and the project's sessions never commit it.
- The kit lives in `~/AI-management/viz` and serves any project; **each adopting project keeps its own `viz/` folder, a git repository of its own in the project's folder**, designed for
  that project. No folder is stamped from a template.
- The viz session writes only in `viz/`; it changes no other file of the project.
- Nothing under a forbidden root is ever an input: a forbidden root is a private folder that must never feed a project, set for the machine (`viz doctor` lists
  them). Nothing is contacted outside the machine, and nothing is published.
- Commits and pushes follow the project's own rules; where the project has none, ask the user before the first push.
- **The user decides the proposals of viz, through the decisions of the brief** (`viz/brief.yaml`, item 7); the general decision that confirms the questions also
  confirms which quantities answer them. Agents propose, with sources; nothing is defaulted.

**The example** in each item is the synthetic project, `~/AI-management/viz/examples/synthetic/`: a toy pipeline with nineteen parameters and six iterations,
driven by `tests/synth_driver.py`. It is a test bed, not a model of an adoption: its sources, its `approved_by` and its open points belong to the test bed, and a
real project's session writes its own. Copy it to `/tmp` to try a command; never run one in the synthetic example inside the repository.

## 1. Set up

- **How.** `viz` is on the `PATH` once `~/AI-management/viz/install-viz.sh` has run on the machine (`~/AI-management/viz/bin/viz` always works); `viz doctor`
  checks the machine and says what is missing. Every command takes `--project DIR`; without it the tool walks up
  from the current directory to the first one that holds `viz/watch.yaml`. `viz --help` lists the commands. The kickoff is given to the project's viz session (the standing rules), which works in the project's folder and runs the build there. **The build runs where the products are**: on that machine, Python 3.13 or later with numpy, scipy, matplotlib,
  PyYAML, jinja2 and jsonschema, and xelatex for `viz pdf` and `viz brief build`. The build runs `git` in the project's own work
  tree, for the code digest. It only reads: every command uses `--no-optional-locks` and works on a throw-away copy of the index, so `.git/index` is left as it
  was found. Pages are offline (relative links only), so a folder can be opened from `file://` and moved as a whole. `viz` runs isolated (`/usr/bin/python3 -I`, or the interpreter that `VIZ_PYTHON` names; it refuses a Python older than 3.13): no current folder and no `PYTHON*` variable reach its imports, so a project whose rules ask that downloaded files be read only by isolated Python may let viz read them. A library that only a `PYTHON*` variable made importable (PyROOT, for example) is named in `sys_path` of the machine's `config.yaml`; `viz doctor` prints where that file is.
- **Example.** The bed is built in a copy under `/tmp` (`tests/synth_driver.py` builds one); its probe runner in `viz/probes.yaml` is the absolute
  `/usr/bin/python3`, as in `bin/viz`, and is edited on another machine.

## 2. The folder

- **How.** `viz scaffold --project DIR` lays down the empty `viz/` folder when the project has none (it refuses a folder that exists); `viz scaffold --project DIR
  --missing-only` adds just the files that are missing to a `viz/` folder that exists. The words of `KICKOFF.md` are the user's request for the scaffold. It makes `viz/` a git repository of its own (`git init`) and lists `/viz/` in the project's local exclude file (the file that `git rev-parse --git-path info/exclude` names), which is not part of the project's history, so that the project's repository never sees `viz/`. When the project's repository already tracks files under `viz/`, it initializes nothing and says so: the user, or a session of the project at the user's word, untracks `viz/` once (`git rm -r --cached viz`, then a commit of the project), and `viz scaffold --missing-only` then finishes. It writes nothing else outside `viz/`. If `viz/` already holds ledgers, products or a
  watch list, review them against this guide, keep what is right, and change the rest through the commands and by hand as the items say; never start over.
- **Example.** `viz scaffold` of an empty folder writes `viz/README.md`, `.gitignore`, `figures.yaml`, `products.yaml`, `watch.yaml`, `project.yaml`,
  `series.yaml`, `probes.yaml`, `ledger/` and `local/`; on the synthetic project, `--missing-only` adds only what is missing and changes no existing file.

## 3. The steps ledger

States, never an order (a ledger with an ordering key is refused). The ledger is seeded from the project's own plan, which viz reads and never writes.
- **How.** The steps ledger is seeded from the project's plan as a proposal, then reviewed, then accepted:
  `viz ledger seed --doc <the project's plan> [--progress <its progress log>] --out <proposal file>` (give `--progress` when the project has a progress log)
  writes **only the proposal** (read-only on the two documents), with the cue each status came from; check it against the plan and the progress log yourself, fix what is
  wrong, then `viz ledger accept <proposal file>`. A step that has no dated cue gets no `status_since`: its blocker then counts from the day it is first seen.
  Later `viz ledger open`, `close`, `set` and `note` record the real changes. The brief's road reads this ledger (item 7). The user reviews it in the brief: the road shows it, and one general decision confirms it.
- **Example.** `examples/synthetic/viz/ledger/steps.yaml` ships seven steps in five states (`closed`, `sent_back`, `blocked`, `open`, `planned`).

## 4. Declare

Everything viz follows is declared here, by the commands where there is one and by hand otherwise, and checked with `viz watch list` and `viz products list`.

**The questions.** What is this project trying to find out? Everything else hangs on the answer: a parameter exists to answer a question, and every iteration
tests one.
- **How.** Read the project's plan and notes for the questions it states (and the hypotheses it holds) and write them into `viz/ledger/questions.yaml` with
  `viz question add Q1 "<the question>"`. A question is `open`, `under_test` (an open iteration was opened for it), `supported`, `refuted`, `answered` or
  `parked`; evidence is attached with `viz question evidence Q1 --param <id> --iteration <id>`. Aim for two to six questions, not thirty. The user's confirmation
  of the list is a decision (item 7).

**The project's file.** In `viz/project.yaml`: `stages: [...]`, the ordered stages of the data flow; `products_root`, the folder that a product's relative `path`
starts from (default `.`, the project root; the synthetic project says `work`); and `plan_doc`, the project's own plan document. `plan_doc` is read, never
written: its open points (`- **U<n>** ...` not marked Closed or Retired) become blockers for the user, and a resolved blocker whose point the document still lists
as open shows the line "the plan document is behind the ledger" for the user.

**The products, at every stage.** The data layer covers the inputs as acquired and **every product the steps write**, with the checks that each stage passed on
what it received (events in minus events cut equals events out).
- **How.** Walk the project's records (progress log, data inventories, step reports) and register every dataset in `viz/products.yaml`: `id`, `stage`,
  `produced_by` (the step), `role` (`input` or `product`), `path` (a file or a glob), `format`, `count`, and the `expected` properties (`exists`, `rows`,
  `columns`, sums); for an input also `consumed_by` (the steps that need it). `viz products list` shows what exists: `yes`, `no`, `not produced yet` (the
  product of a step that is not closed, or of no step), or `sealed until <step>`.
- **Bulk data stays where it is.** Absolute paths on another drive are fine; the build reads them and never copies them. **Check that the drive is mounted and
  readable before relying on it** (on WSL, `findmnt <the mount>` lists it, and `test -d <the folder>` must succeed too: a dead mount can still be listed while
  nothing can be read). **A registered product that cannot be read raises an automatic blocker** (`auto-product-<id>-missing`, kind `data_not_available`):
  "cannot be read" means no file, an empty glob, a dead mount or no read permission, decided by `stat` and `os.access` without opening the file. An input has
  the user as owner and blocks the steps its `consumed_by` names; the product of a *closed* step has the agent as owner (it was made and is now lost). It clears
  itself when the path can be read again. A product of a step that is not closed has simply not been produced yet: the Data table says so and no blocker is
  raised. The parameters that read a product that is not there are `unknown`. Never invent a placeholder.
- **Blinded products are sealed.** A product an analysis must not look at before a step (a signal region before its unblinding, a hold-out before the fit is
  chosen) carries `sealed: {until_step: <step id>}`; the step must be in the steps ledger. Until that step is **closed in the ledger** viz never opens the file:
  no read, hash, row count, figure or eye sheet, only `stat`. A parameter that reads it is `watch / sealed`, the status page lists it under "Sealed until
  <step>", and `viz show`, `viz why`, `viz pin` and its F0 figure say so. When the step closes, the next build opens it like any other product. **A seal is
  recorded by `viz build`, in the iteration's snapshot** (`viz check` writes nothing): a seal removed before the first build after it was registered goes
  unseen, so leave a registered seal in place; once a build has recorded it, removing it while its step is open raises `auto-sealed-<id>-opened-early` for the
  user, which asks for a decision and stays open until someone resolves it. Register a blinded product only with its seal; a product that must stay out of viz
  altogether is simply not registered. viz itself never opens a sealed file. git, which the build runs for the code digest, may hash a tracked one when it
  refreshes its own copy of the index; nothing of the file reaches viz's pages, because the digest leaves products out.

**The parameters, per question.** A parameter is any quantity whose value the researcher follows, **in whatever form it takes**: a scalar, a vector, a curve or
histogram, a matrix, a sample, a table, a set, a categorical state, or a form the project registers itself.
- **How.** For each question, list what would answer it and write one entry per parameter in `viz/watch.yaml`. **The schema requires** `id`, `name`, `form`,
  `how` (with its `reader`) and `expectation` (with its `kind`); **recommended** are `unit`, `uncertainty` (how it is obtained), `why_it_matters`,
  `significance`, `on_unexpected` and `action_hints` (`when: [verdicts]` and `text`, shown when a row is in Attention); optional are `symbol`, `figures`,
  `view`, `checks` and `residuals`. The readers the tool has are `json`, `csv`, `tsv`, `npz`, `hepdata_json`, `hepdata_csv`, `yoda`, `root`, `hdf5`,
  `pyhf_workspace`, `manifest`, `regex`, `process` for the steps and blockers ledgers, `product` (a registered product), `expr` (an expression over other
  parameters and products) and `residual` (a curve's residual statistics), or a reader of the project's own. A summary of a complex form (a χ², a worst pull)
  may be a parameter of its own: the residual statistics of a curve are promoted to parameters named `res.<param>.<stat>`. **Process parameters**
  (`proc.steps_closed`, `proc.compute_used_s`, ...) read the steps ledger: progress is watched like physics.
- **Expectations.** An expectation says what a parameter should be and how far it may stray, **with provenance**. The kinds are `reference`, `band`,
  `direction`, `watch` (none yet: the first iterations establish one), `relation`, `equality`, `shape`, `null`, `bound`, `ordering`, `closure` and
  `stage_consistency`; a project may add its own. Propose one for each parameter from a named source (the literature, a HEPData table, the plan's target, the
  previous result, the locked baseline) and record `kind`, `source`, `set_by`, `set_on` and a `note` that says "proposed, not approved"; write the proposed expectation into `viz/watch.yaml` with that note: it is not judged until a change rule is
  set. **A proposed change
  rule or action waits in the brief's decisions (`viz/brief.yaml`)**: it is written into `viz/watch.yaml` only after the user's answer (item 9); until then it is unset there.
- **Example.** `calib_offset` (a scalar read from `scalars.json`), `spectrum` (a curve with a band per bin), `fit_corr` (a 3×3 matrix with a bound),
  `pt_sample` (a sample with a shape test), `events_lost` (consistency between stages), `flagged_runs` (a set, with a project-local form); products `raw` (stage
  `raw`, an input of 5000 rows), `cutflow` and `skim` (stage `selection`), `scalars`, `spectrum`, `aux`, `runs` (stage `measurement`), `fit` (stage `fit`).
  See `examples/synthetic/viz/watch.yaml`, `products.yaml` and `project.yaml`.

**The views.** Every figure serves a parameter; none is drawn without one.
- For an exploratory view, write the question, the cases and the observation that would change the next
  step before choosing a view (`DESIGN.md`, sections 1–2). Check coverage and the comparison in section 9.
- **How.** The default inventory covers the usual cases: `F0` per product and the flow of events through the stages, `F1` overlays with the references and the
  previous iteration, `F1R` residuals for the curves that declare them, `F2` trends and the instrument panel, `F3` scans, `F4` progress. Add a view only where
  the case needs one: remove default figures or add your own in `viz/figures.yaml` (`disable`, `extra`), and register a view of the project's own in
  `viz/local/`. What a second project needs moves into the shared tools. Figures that go to a reader outside the project (a report, a slide) are
  declared together as a set (`sets` in `viz/figures.yaml`): the reader, each figure's one point, the cases of interest, what stays hidden and what
  must show. `DESIGN.md`, section 1, says how, and `viz set-check` checks the set.

**The known blockers.** `viz block add` declares what stops the work (`--kind`, `--owner`, `--blocks`, and `--plan-point U<n>` to track a point of `plan_doc`);
`viz block resolve` records what was done. The automatic ones (a failing check, a blocked or sent-back step, an `unexpected` verdict awaiting a decision, an
eye–computation disagreement, an open point of the plan) come by themselves.
- **Example (views and blockers).** The bed draws 43 figures per iteration and needs no view of its own beyond a local form and a local expectation kind
  (`examples/synthetic/viz/local/`); `viz show <figure>` prints a figure's card. `examples/synthetic/viz/ledger/blockers.yaml` holds B1, a 403, and B2, a
  decision that tracks U2.

## 5. Inventory

- **How.** A **reference** is a paper or a table the project collected before it started: its reading list, its README, or its folder of references; a
  project's own result, or a test bed's ground truth, is not one. `viz brief inventory --refs <folder of the PDFs>` (add `--hepdata <folder>` for HEPData
  files; a relative folder is also tried from the project's root) only reads them and writes `viz/brief/inventory/`: every PDF with its sha256 and pages, every
  figure and table caption with its page, and the HEPData files. A project that collected no references has nothing to list: go to item 6.
- **Example.** `viz brief inventory --refs docs` on the synthetic project lists its one toy PDF with five captions.

## 6. The first build

Before the brief, viz builds the project's data as found, so that the brief's key quantities can show what the project already has.
- **How.** The products that the first iteration measures must exist: the project's own pipeline made them. Products of later steps may be "not produced yet";
  they show as `unknown`, and an exit of 2 is expected at the first build. "Data as found" is a project's **first** iteration only: when iterations exist,
  read `viz status` first and open the next with the full form in `HOWTO-agents.md`. Open the first with the step of the steps ledger it serves (the tool
  refuses a step the ledger does not hold): `viz iter open "data as found" [--id it1] [--step <step id>] [--question Q1] [--config <config file>]` (every option is optional, as `viz iter open --help`
  marks them; give the first three); `--config` is the project's own configuration files of that run, whose hashes make the configuration digest. Then `viz build` (exit 0, or 2 when a value is
  unknown; 3 when a check fails), and `viz iter close --reason "data as found, before the decisions: nothing is judged yet"`. Nothing is judged: no change rule is written yet, so most rows say
  `watch` or `unknown`, which is expected, not a finding. **Do not show its pages to the user yet**: the brief comes first (item 9). A project with no outputs yet skips this step and draws its key
  quantities from its references (item 7); it opens its first iteration in item 10.
- **Example.** it1 of the bed ("data as found", step s2) builds with exit 0 and is closed before the brief is written.

## 7. The brief

One document, the project's viz session writes it, because it knows the project: what the project is about, its target, its purpose, its goal, and then the decisions
that only the user can take. The user sees pictures first.
- **What it is.** One PDF, `viz/out/brief.pdf`, with no page limit. The tool fixes its order: the abstract; the four parts, **about** (what the project is),
  **target** (what it aims at, listed as `observables`, each shown in a figure, up to sixteen figures), **purpose** (the question, and what each answer would mean) and **goal** (what
  finishing means, and the road with today's state); then **What you decide**, with the key quantities in pictures before the first decision; what the project's own documents set; the
  references; and an appendix that defines every quantity. The abstract has 150 to 300 words, like a paper's: the question, the data and the method, the target, what the project
  delivers and where it stands. Each part is a heading, a lead of at most five lines and one to three figures (the target up to sixteen), each with a caption of at most four lines and its
  source. A figure is a published figure cut out of a reference PDF (`crop`), or drawn from numbers a reference prints (`bars`, `ruler`, `tree`, `ring`, `points` read from a reference's table, and the `road`,
  which reads the states of its steps from the steps ledger, so that they are never typed; list the steps under `names` in the project's order of execution, which the ledger does not hold and the ids need not follow).
- **References.** Every source is an entry of `references` (an `article`, `data` or `document`) and is cited in the texts as `[@key]`; the tool numbers them in the order of first citation and
  lists them. A `data` reference needs its local copy. Every figure's source cites at least one reference.
- **Sources.** Only the references (item 5), the project's own question list and its steps ledger. **Never a result of the project, and never a sealed product**: a figure whose id or text names a sealed
  product (`viz/products.yaml`) is refused, and so is a brief when no product is declared, so declare the products and their seals first (item 4). A project with no collected references writes its
  references as `document` entries (its question list, its steps ledger), draws its parts only from them (`tree`, `road`), and says so in its lead.
- **The key quantities.** Choose one to twelve typical or important quantities of the watch list, and give each a picture. A `kind: viz` key quantity takes a figure that the parameter's watch
  entry declares, or one whose card from the last build names the parameter in `params_served`: viz's own figure of what the project has measured so far (item 6), never a sealed value. Otherwise it is
  drawn from a reference. Each decision then names its typical quantities, with their figure numbers.
- **Decisions.** The user decides little and only what they were told the meaning of. **The decisions cover what viz judges**: the expectations, the change rules, the actions, the
  locked baseline (which iteration viz compares against) and the confirmation of the questions. A choice that belongs to the project's own work (approving
  compute, choosing a binning, which data a run uses) stays with the project's own process.
  Route every part of every parameter (its expectation, its change rule, its action) **by its source**: an **article** sets it, named by its reference and the place (checked against the
  article at the first build); the **project's own documents** set it (the tool finds each quote in its file, item 8); or it is a **proposal of yours**, which the user
  decides. A **project document** is a file of the project that sets the value, given with a quote. A part is set by a document only **when the document sets
  it**, not when a reason merely cites one. Group the proposals into a few decisions (a handful, not one per parameter), define every id and every word on the
  page, and **never ask the user to approve an id that was not explained**. **A rule left unset is a proposal too**: where you propose to leave a parameter
  `watch`, or without a change rule or an action, that goes into a decision like any other ("keep as watch"). Significance (`nsigma`, `abs`, `rel`, a chi-square
  rule) and what an `unexpected` verdict triggers ("re-run the seed first", "show the user") have no default; the row is judged once its change rule is written (item 9).
- **General decisions** (`general: true`) are about something other than a parameter's parts: the confirmation of the questions, which also confirms which
  quantities answer them; a proposal to keep parameters as `watch`; the locked baseline, phrased "lock it1, the data as found, as the baseline" (a project that skipped item 6 says "lock the first
  iteration as the baseline once it is built"); and the review of the steps ledger (item 3).
- **How.** `viz brief draft` writes a skeleton `viz/brief.yaml` with every word `TODO` and one row for each parameter of the watch list (it never overwrites). Replace every `TODO` with the project's own
  words and numbers, each with its source: a `TODO` left fails `viz brief check`. The check also refuses an abstract of the wrong length, an unknown or an uncited reference, a target observable that no figure shows, a
  figure without a caption or a source, a lead, caption or key-quantity reason longer than allowed (measured as typeset), a bar series with the wrong number of values, a reference or source that is a product's file or lies
  under a forbidden root, a road whose steps are not the ledger's, and a decision with no typical quantity. Every parameter of the watch list is in the brief once and no other; `watch` exactly for the parameters whose
  expectation is `watch`; a part set by a project document gives a file and a quote found in that file; every decision has wording for what it sets; a parameter that reads a sealed product is marked sealed. `viz brief check`
  prints one line `PROBLEM: <where>: <what>` for each; `viz brief build` checks, then writes `viz/out/brief.pdf`, its `.tex` and the figures in `viz/out/brief/`; the status page then links it. The build is deterministic. Never write a value of a
  sealed product; you have not seen one.
- **Where the formats are.** The worked example is `~/AI-management/viz/examples/synthetic/viz/brief.yaml`; the format is defined in the docstring of `~/AI-management/viz/vizkit/brief.py`; `viz brief --help` lists the commands; the sample PDF, for a toy
  project, is `~/AI-management/viz/docs/samples/synthetic-brief.pdf`.
- **The reader test.** Before the brief goes to the user, give a fresh reader, with no other context, only its pages. The reader is
  a fresh session, or a workflow agent of the project's viz session at a lower effort than the session; never the user. It must be able to say what the project
  is about, its target, its purpose, its goal, where it stands, and what each decision asks; whatever it lists as unclear is fixed.
- **Example.** The synthetic project's toy brief, `examples/synthetic/viz/brief.yaml`, built into `docs/samples/synthetic-brief.pdf`: a toy reference note (`examples/synthetic/docs/toy-reference.pdf`) is cut for its Fig. 1 and its tables
  are read as CSV files (`examples/synthetic/docs/hepdata/`), the road is the synthetic steps ledger, and four decisions (D4 is general: the questions) cover nineteen parameters, one whose expectation an article sets, one a
  project document sets, and the rest proposals.

## 8. The parts the project's documents set

- **How.** The brief lists, under "What the project's own documents set", each part that a document of the project sets, with its file and its quote, and `viz brief check` has found each quote in its file. Nobody else confirms them: they are facts of the project, as an article's numbers are facts of the article.
- **Example.** The synthetic brief lists one part (the expectation of `calib_offset`, from `docs/open-points.md`, item U1).

## 9. The user's answers

- **How.** **The user reads the brief**: its pictures first, then the decisions; the order of building and the order of reading are different things. The user answers in the
  project's viz session. Record each answer with `viz decisions answer "D1: yes" "D4: no"` (verbatim and dated, in `viz/ledger/decisions.jsonl`);
  `viz decisions status` lists what is answered. Applying an answer is then your own edit of `viz/watch.yaml`: write `approved_by: user (D<n>, <date>)` on the expectation, and
  write the approved change rule or action, with the answer cited in the note. Every change carries a reason in the `note`; git keeps the old text of `watch.yaml`, and
  each iteration's scorecard keeps the expectation it was judged against. A refused part stays unset. A parameter with no significance rule shows
  `watch / no_significance_rule`: that is correct, not a defect (`HOWTO-agents.md` says what each verdict asks of you).
- **Example.** `viz decisions answer "D1: yes" "D2: no, stop the work instead"` on the synthetic copy records two lines; `viz decisions status` then says
  "2 of 4 answered".

## 10. The first verdicts

- **How.** Once the user's answers are applied (item 9), open the iteration that measures something: `viz iter open "<what it measures>" [--id it2] [--step <step id>] [--question Q1] [--config <config file>]` (every option is optional, as
  `viz iter open --help` marks them; give the first three; name the step of the steps ledger it serves); then `viz build` (exit 0, or 2 when a value is unknown; 3 when a check fails), `viz status` and, for a document, `viz pdf`. Show the pages to
  the user (showing pages is not asking for a decision), and read them yourself in the order of `HOWTO-agents.md`. `viz iter close --reason "<why the verdicts came out so>"` closes it; `viz lock-baseline it1` then makes
  the data as found the locked baseline **when the decision of item 7 says yes**. A project that skipped item 6 opens its first iteration here, "data as found", and its baseline decision then reads as item 7 says.
- **Example.** it2 of the bed improves two targeted parameters and moves a third, a side effect that the scorecard flags.

## 11. Records, registration, git

- **How.** Nothing of viz goes into the project's own records: not its plan, not its progress log, not its reading order.
  An adopted project registers itself: `viz register` writes its `name`, `root` and `machine` into the machine's registry (`viz doctor` prints where it is), and the viz session keeps the reading order of `HOWTO-agents.md` in `viz/README.md`. Then **`viz all`** lists it on the machine's cross-project
  page (it prints where it wrote `ALL.md` and `all.html`): its
  last build (and whether that is stale), the counts of `unexpected`, `worse`, still-outside and eye disagreements, the open blockers by owner, the blocked
  steps and the open questions. It reads two files of each project and nothing else: it builds nothing, runs no git command and writes nothing in a project.
  **Git:** the scaffold's `viz/.gitignore` decides what is committed: the ledgers, the snapshots with their sidecars, `SCORECARD.md`, `scorecard.json`,
  `STATUS.md`, `status.json`, `INDEX.md`, `index.json`, the cards of the latest build (`out/figures/*.json`, `*.csv`, `*.txt`) and what was pinned. Everything
  else under `out/` (images, pages, the PDF, history, blind sheets) is regenerated by `viz build` and `viz pdf`. A figure that a record or a verdict cites is
  **pinned**: `viz pin <figure id>` copies its five data files (png, pdf, csv, json, txt) to `viz/out/pinned/<iteration>/`, from the current build or, with
  `--iteration ID`, from the figures that iteration kept when it closed (`viz pin --list` lists them); it outlives the next build and is committed, and no page
  is copied. Commit in `viz/`'s own repository; the project's own rules (its CLAUDE.md) set the commit identity, the trailer and the pushes.
- **Example.** The bed's README says the reading order under "Running it by hand". The repository's own `.gitignore` keeps the bed's three shipped ledgers
  (`steps.yaml`, `questions.yaml`, `blockers.yaml`) and ignores what a run writes into `viz/ledger/`, `viz/out/` and `work/`.

## Checklist

- [ ] item 1: the kickoff is in the project's viz session, and the build runs where the products are;
- [ ] item 2: the folder exists, or what was there was reviewed and kept where right;
- [ ] item 3: the steps ledger was seeded as a proposal, checked against the plan and accepted;
- [ ] item 4: the questions, `project.yaml`, the products with their seals, the parameters (their required fields; `uncertainty` and `why_it_matters` where they
      apply), the views and the known blockers are declared, and `viz watch list` and `viz products list` pass;
- [ ] item 5: the references were listed;
- [ ] item 6: the first iteration, the data as found, was built (exit 0 or 2) and closed, and its pages were not shown yet;
- [ ] item 7: the brief passes `viz brief check` with no `TODO`, every id on it is defined, a fresh reader understood it, and the user reads it;
- [ ] item 8: each part that the project's documents set is in the brief with its file and quote, and the check found each quote;
- [ ] item 9: the user's answers were recorded with `viz decisions answer` and applied to `viz/watch.yaml`;
- [ ] item 10: the first verdicts were built (exit 0 or 2), shown to the user and closed;
- [ ] item 11: `viz/` is its own repository and the project's repository does not track it, the project is registered (`viz register`), the `.gitignore` is in place, cited figures are pinned.
