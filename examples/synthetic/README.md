# The synthetic project: the test bed of the viz tools

A toy pipeline with planted cases. It is **not a template** for any real project (each adopter designs its own `viz/`
folder, case by case); it exists so that the loop can be tested against a known answer: nineteen parameters, six
iterations, and a 114-cell ground truth in `expected_verdicts.yaml` (the sixteen parameters and 80 cells of step 1, the
three parameters and 15 cells that step 2 added for the figures, the residuals and the blind sheets, and the 19 cells of
the sixth iteration that step 3 added), plus a probe, a status page and three ledgers that ship with the example.

```
generate.py           the pipeline: one config in (optionally with --set key=value overrides), the data products of one iteration out (deterministic)
configs/it1..it6.yaml the knobs of each iteration (it5.yaml is byte-identical to it4.yaml; it6.yaml is it5.yaml plus the line nan_noise: true)
refs/                 the references: spectrum band, fit reference, reference pT sample, the model reference (generate.py --write-refs)
viz/                  the project's instrument panel: project.yaml (with the stages of the flow and the plan document), watch.yaml,
                      products.yaml, probes.yaml (step 3), local/idset.py
viz/brief.yaml        the sample brief (step 6-0-5): `viz brief build` makes viz/out/brief.pdf, built into docs/samples/synthetic-brief.pdf after a first iteration ("data as found", step s2)
viz/ledger/           steps.yaml, questions.yaml, blockers.yaml: the three ledgers the example ships with (step 3); a run adds the others
docs/open-points.md   the project's list of open points (project.yaml: plan_doc); U2, U4 and U5 are open
docs/toy-reference.pdf the toy reference note (two pages: Fig. 1 and 2, Tables I to III), written by make_toy_reference.py; the brief cuts and reads it
docs/hepdata/         the toy note's three tables and three spectra as HEPData-style CSV files (make_toy_reference.py); the brief's `points` figures read them
expected_verdicts.yaml  the ground truth: verdict / reason code per parameter per iteration; the residual labels,
                        the marks of the figure cards and the Attention lists of step 2; the blocker board at it6 and the probe's shape (step 3)
```

## Running it by hand (in a copy; the commands write to `work/`, `viz/ledger/` and `viz/out/`, and a build adds blockers to `viz/ledger/blockers.yaml`)

```bash
cp -r examples/synthetic /tmp/synth && cd /tmp/synth
V=/path/to/viz/bin/viz
export VIZ_NOW=2026-11-11T09:00:00    # the frozen clock: the shipped blockers are then exactly 10 and 3 days old
python3 generate.py --config configs/it1.yaml --out work
$V iter open "first measurement" --id it1 --config configs/it1.yaml
$V build                         # exit 0; read viz/out/INDEX.md (what needs attention), then SCORECARD.md (each verdict and the action), then STATUS.md (the state, for the user)
$V iter close --reason "baseline"
# it2 (targets calib_offset,cost_per_event): after the first build record two eye verdicts, build again
$V eye noise_level worse --by "user (synthetic)"
$V eye calib_offset improved --by "agent (synthetic)"
# ... it3 exits 2 (aux.json is missing), it5 and it6 need SYNTH_HIDDEN_STATE=1 when their products are generated
# it6 (generated from configs/it6.yaml) exits 3: noise_level is NaN. Leave it open, then scan the selection cut:
$V probe run cut_scan --yes      # five runs of generate.py at cut = 0.5, 0.8, 1.0, 1.2, 1.5; writes viz/ledger/probes/cut_scan.yaml
                                 # and viz/out/probes/cut_scan/F3-cut_scan.*; `viz probe show cut_scan` prints the table
$V status                        # the status page, viz/out/STATUS.md (every `viz build` writes it too)
$V pdf                           # viz/out/snapshot.pdf with xelatex: the status page, the scorecard, the panel and the figures (step 4)
```

`tests/synth_driver.py` plays exactly these steps (with `VIZ_NOW` frozen), and `tests/test_synthetic.py` checks every cell. After the first build
the figures are in `viz/out/figures/` (five files each: `.png`, `.pdf`, `.csv`, `.json`, `.txt`, and the page `.html` of step 4); `$V blind` writes the
eye sheet of the open iteration (or of a closed one, by id) into `viz/out/blind/<iteration>/`, with no verdict in it.

## What the pipeline does

`raw_events.csv` (5000 events, the inputs as acquired, constant) -> a selection removes the lowest-pT events and
writes its bookkeeping to `cutflow.json` -> the passing events are the `skim.csv` -> measurements: `scalars.json`,
`spectrum.csv` (ten bins), `fit.json` (parameters and their correlation matrix), `aux.json`, `runs.json`,
`pt_sample.npz` (2000 values), `probe.json`; and (step 2) `model_pattern.csv` and `model_noise.csv`, twenty bins on
[0, 20) that do not depend on the iteration, both compared with the one reference `refs/model_ref.csv`.

The products belong to the stages `raw` -> `selection` -> `measurement` -> `fit` (`viz/project.yaml`): `raw_events.csv`
and `skim.csv` declare `count: rows` (their row count is the event count of the stage) and `cutflow.json` declares
`removed: data.removed`, so that the flow figure `F0-flow` can show the bars, the events a cut removed, and, at it3, the
120 events that no cut accounts for.

`SYNTH_HIDDEN_STATE=1` is a hidden input that is in neither the config nor the code nor the inputs. It changes **only**
`probe.json`, the product that `repro_probe` reads.

## The nineteen parameters and what is planted in each

| parameter | form / expectation / significance | planted behaviour |
|---|---|---|
| `calib_offset` | scalar, reference 0 +-1 abs, 3 sigma | d ~ 0.9 at it1, ~ 0.1 from it2: **a true improvement** |
| `sel_eff` | scalar, reference 0.80 +-0.05 abs, 3 sigma | 0.80 at it1-it2, 0.77 from it3 (d ~ 0.6, still within): **a regression** |
| `peak_width` | scalar, band [9, 11], 3 sigma | 10.0 then ~ 10.6 from it2 although it2 did not target it: **a side effect** |
| `noise_level` | scalar, band [4, 6], 3 sigma | jitter below 0.5 sigma: **within-tolerance noise**; at it2 the eye says worse: **an eye-computation disagreement** |
| `cost_per_event` | scalar, direction lower, rel 0.05 | 2.0 at it1, 1.5 from it2: improved with no absolute target |
| `raw_events` | scalar from a product's row count, watch | **watch-only**, constant |
| `mean_pt` | scalar, band [0.5, 1.5], **no** significance rule | within its band but **no change verdict** can be computed |
| `bkg_ratio` | scalar, band [0, 0.1], 3 sigma | 0.30 throughout: outside from the first value on |
| `spectrum` | curve, 10 bins, band per bin from `refs/`, 3 sigma | from it4, **bin 7 leaves its band**, the other bins unchanged |
| `fit_corr` | matrix 3x3, bound \|rho\| <= 0.9 off the diagonal | rho12 = 0.5 until it3, 0.95 from it4: **an element crosses its bound** |
| `fit_params` | vector 3, reference from `refs/`, chi2/ndf < 2 | constant, within |
| `pt_sample` | sample of 2000, shape vs `refs/pt_reference.csv`, KS | identical every iteration (shape test p ≈ 0.24) |
| `events_lost` | scalar by expression: raw - removed - skim, stage consistency | 0 except it3: **a stage silently drops 120 events** |
| `aux_ratio` | scalar, band [0.9, 1.1], 3 sigma | 1.0, but **its product is missing** at it3 |
| `flagged_runs` | **project-local form** `idset`, **project-local kind** `subset_of` | {104} until it3, {104, 107} from it4 |
| `repro_probe` | scalar, band [2.5, 3.5], 3 sigma | 3.0, but 3.2 under `SYNTH_HIDDEN_STATE=1`: **non-reproducibility** at it5 |
| `model_pattern` | curve, 20 bins, reference `refs/model_ref.csv`, chi2/ndf < 2, residuals block | the reference times (1 + s (x - 10)), s = -0.01: chi2/ndf = 1.15 is within tolerance (d = 0.57) although the residuals are positive below x = 10 and negative above: **a coherent residual** (two runs, runs-test p = 4.7e-5), the residual label is `pattern` |
| `model_noise` | curve, the same reference and tolerance, residuals block | the reference plus Gaussian noise of its combined uncertainty (fixed seed): chi2/ndf = 0.94 (d = 0.47), runs-test p = 0.73: **statistical noise**, the residual label is `noise` |
| `res.model_pattern.runs_p` | scalar, the promoted residual statistic (`reader: residual`), bound p >= 0.01, abs 0.05 | outside from the first value on, unchanged: a residual statistic is a parameter like any other (and `viz iter reproduce` reproduces it) |

## The six iterations

| id | hypothesis | targets | notes |
|---|---|---|---|
| it1 | first measurement | none | |
| it2 | improve the calibration and the cost | calib_offset, cost_per_event | eye verdicts after the first build; build again; baseline locked after the close |
| it3 | tighten the selection | sel_eff | the dropped-events bug is on; `aux.json` is not written; the build exits 2 |
| it4 | fix the dropped events, new spectrum and fit model, add run 107 | spectrum, fit_corr, events_lost, flagged_runs | |
| it5 | re-run it4 for reproducibility | none | config identical to it4; `SYNTH_HIDDEN_STATE=1` |
| it6 | a corrupted noise product | none | it5's config plus `nan_noise: true`, `SYNTH_HIDDEN_STATE=1`; `noise_level` is NaN, so the check `non_finite` fails and the build exits 3; it6 is left open |

## What step 2 reads out of the bed

* **Figures.** Every build writes the figures of the inventory: `F2-panel` and one `F2-<parameter>` per parameter, an
  `F1-<parameter>` for the curve, vector, matrix and sample parameters that have a reference or a previous value,
  `F1R-model_pattern`, `F1R-model_noise` with `F1R-map` and `F1R-trend`, one `F0-<product>` per product, and `F0-flow`.
* **Marks.** At it4 and it5 `F1-spectrum` marks bin 7 and `F1-fit_corr` marks element [0,1]; at it3 `F0-flow` marks the
  stage `selection` as having lost 120 events; nothing else is marked.
* **Residuals.** The two model curves have the same reference, the same tolerance and a chi2/ndf that is within it; only
  the residual analysis tells them apart: `model_pattern` is `pattern`, `model_noise` is `noise`.
* **Blind sheets.** `viz blind` at it3 and at it4 writes the figures without any computed verdict and an eye sheet
  (`eye-sheet.pdf`, `eye-sheet.md`) whose words stay clear of the verdict vocabulary.

## What step 3 reads out of the bed

* **The sixth iteration, it6.** `generate.py` writes NaN as the noise level when the config says `nan_noise: true`. The build of it6 exits 3
  (a check failed), `noise_level` is `unknown / extract_failed`, `repro_probe` is `as_expected / within_no_change` (the config differs from
  it5's, so the hidden state of it5 is not flagged again), and no row is `unexpected`. The 19 cells are in `expected_verdicts.yaml`.
* **The probe `cut_scan`** (`viz/probes.yaml`, `viz probe run cut_scan --yes`). The knob `cut` of `generate.py` (default 1.0; `--set cut=1.2`)
  tightens the selection: the efficiency is `selection_efficiency - 0.07 (cut - 1)`, so with the config of it4 `sel_eff` is 0.806, 0.785, 0.771,
  0.757 and 0.736 at `cut` = 0.5, 0.8, 1.0, 1.2 and 1.5, against the expectation 0.80 ± 0.05: d = 0.12, 0.30, 0.58, 0.86 and 1.28. It is strictly
  decreasing, inside at 0.5, 0.8 and 1.0, and outside at 1.5. **The value 1.2 is the executor's choice and it is inside** (d = 0.86, the same
  margin as the other planted values that stay within: d <= 0.9), so that exactly one knob value, 1.5, is outside and the F3 card marks it.
  `events_lost` is 0 at every value, because the cutflow accounts for every event the cut removes. The runner is run without a shell and its
  interpreter is the absolute `/usr/bin/python3` (as in `bin/viz`): edit `viz/probes.yaml` on another machine.
* **The three ledgers and the plan document.** `viz/ledger/steps.yaml` (s0 closed; s1 closed, two passes, 300 of 600 s; s2 closed, 900 of 600 s,
  an overrun; s3 sent back; s4 blocked, note `kind=approval_compute owner=user`; s5 open; s6 planned; every step but s6 carries `status_since`,
  the date of its last change of status: its closed date for the closed steps, 2026-11-07 for s3, 2026-11-06 for s4, its opened date for s5),
  `questions.yaml` (Q1 answered with evidence it2; Q2 under test with evidence it4 and `spectrum`; Q3 open until it6 is opened for it) and
  `blockers.yaml` (B1 "a download returns HTTP 403", external, since 10 days before `VIZ_NOW`; B2 "approve the compute for step s5", user
  decision, since 3 days before `VIZ_NOW`, blocks step s5 and tracks the plan point U2), and `docs/open-points.md` (U1 closed, U2 open, U3
  retired, U4 open and dated 2026-11-04, U5 open with no date). The dates are absolute and the ages exact only under `VIZ_NOW=2026-11-11T09:00:00`.
* **it6 is opened for the question Q3**, which moves from open to under test with it6 in its evidence; Q2 stays under test.
* **The blocker board at it6** (`STATUS.md` and `status.json`; in `expected_verdicts.yaml`; the manager's board of sub-plan 4-0), in board order:
  1. U4 (the open point, user decision, 7 days: dated in the plan document); 2. the blocked step s4 (approval of compute, user, 5 days: from
  s4's `status_since`); 3. B2 (user decision, 3 days; "plan point U2", blocks s5: there is no automatic blocker for U2, B2 tracks it); 4. U5 (0
  days: first seen); 5. to 8. the four decisions asked of the user for unexpected results that have no `on_unexpected` (bkg_ratio and
  res.model_pattern.runs_p at it1, spectrum and fit_corr at it4; 0 days because the whole synthetic run happens on `VIZ_NOW`'s day; each shows
  "no longer seen since it2" or "since it5", because **a decision asked of the user stays open until someone resolves it by hand**, whatever the next
  build says); 9. B1 (external access, external, 10 days); 10. the sent-back step s3 (technical, agent, 4 days: from s3's `status_since`);
  11. the failing check on `noise_level` (technical, agent); 12. the eye's disagreement at it2 (technical, agent; "no longer seen since it3").
  There is no blocker for `peak_width`, `events_lost` or `repro_probe`: they say what an unexpected result triggers (`on_unexpected`).

## What step 4 reads out of the bed

* **The pages.** Every `viz build` writes, beside `STATUS.md`, `SCORECARD.md`, `INDEX.md` and `index.json`, the static pages `status.html`,
  `index.html`, `panel.html`, `changes.html` and one page per figure, next to the figure's files (`figures/<id>.html`, `process/F4-*.html`,
  `probes/<id>/F3-<id>.html`): 4 + 43 + 5 + 1 = 53 pages at it6 after the probe. They are offline (no external resource, relative links only); the
  acceptance test crawls them from `index.html` and from `status.html`. A command that writes a ledger, and `viz status`, rewrite `STATUS.md`,
  `status.json`, `status.html`, `index.html`, `INDEX.md` and `index.json` (and the page of a probe's figure), so `status.html` says what `STATUS.md`
  says after the probe too: the acceptance test compares the two on their text, line by line.
* **`viz pdf` at it6** (it needs xelatex; the tests that read the PDF need pdftotext and are skipped, with the reason, without them): `viz/out/snapshot.pdf`
  holds the status page first, with its five sections in order, then the scorecard, the instrument panel and the figures of the current build; all nineteen
  parameter ids are in its text. The sources (`snapshot.tex`, the figures, the log) stay in `viz/out/snapshot/`. Besides the PDF it writes only the
  `snapshot.pdf` link of `INDEX.md`.
* **The demo copy.** `python3 tests/synth_driver.py <a directory that does not exist yet>` builds the state after it6, the probe and `viz pdf`, through `bin/viz`.

## What step 5 reads out of the bed

* **Step labels (C30).** Each iteration names a step of the bed's own steps ledger: it1, it2 and it3 serve s2, it4 and it5 serve s3, it6 serves s5.
  `viz iter open --step S` is refused, listing the ids the ledger holds, when S is not one of them. (Before step 5 the labels were this repository's
  sub-steps: "3-5" at it6 while the status page said s5.) No number on the status page and no figure depends on the label.
* **The plan document behind the ledger (C27).** Resolve B2 and the status page says, under the board, "The plan document is behind the ledger: it
  still lists U2 as open; B2 was resolved on <date>", because `docs/open-points.md` lists U2 as open until someone closes it there.
* **Wordings (C29).** The causes that a build no longer sees are "no longer seen since <iteration>" (the board in `expected_verdicts.yaml`); the whole
  project line names every state that has steps ("3 of 7 steps closed (1 open, 1 blocked, 1 sent back, 1 planned)"); the unknown `noise_level` carries
  its detail under "Cannot be judged now".

## Margins

A planted significant change exceeds its threshold by at least 2x (for a chi-square rule: the statistic is at least twice
the critical value). A planted non-significant change stays below 0.5x the threshold. A value within its expectation has
d <= 0.9; a value outside has d >= 1.2, with one exception that the amended 1-7 allows: a bounded quantity is exempt where
its range makes the margin impossible. A correlation coefficient cannot exceed 1, so with the bound 0.9 the largest possible
distance is d = 1 + 0.1/0.9 = 1.11, and `fit_corr` (rho12 = 0.95) has d = 1.056. Its violation must instead exceed the bound
by at least 5 sigma: rho12 = 0.95 +- 0.01 against 0.9 is 5 sigma. The pT sample's shape test against its reference gives
p >= 0.05 (p ~ 0.24 here). Step 2 adds: the pattern curve has a runs-test p <= 1e-3 and the noise curve p >= 0.2, both have
chi2/ndf <= 1.6 (d <= 0.8), and `res.model_pattern.runs_p` has d >= 1.2. `tests/test_synthetic_bed.py` checks all of this
numerically, the exception included. Step 3 adds: the cut scan has d <= 0.9 where it is inside (0.5, 0.8, 1.0 and the executor's 1.2) and
d >= 1.2 where it is outside (1.5: d = 1.28).

## What the watch list shows besides the parameters

* **Hints that apply.** An `action_hints` item is a plain string (shown only on rows that are in Attention, e.g. `noise_level`
  at it2) or `{when: [verdicts and/or reason codes], text}` (shown only when the row's verdict or reason code is listed, e.g.
  `aux_ratio`: `when: [extract_failed]`, so it has its hint at it3 and none at it5).
* **A symbol for the elements.** `fit_corr` has `symbol: ρ`, so its detail reads `ρ[0,1] = 0.95 > 0.9 (off-diagonal bound)`;
  a curve names its bins (`bin 7 [7, 8): 76.12 outside [59.1, 72.23]`, bins are numbered from 0).

## Local extensions

`viz/local/idset.py` shows how a project adds what its case needs without touching the shared tools: the form `idset`,
the expectation kind `subset_of` and the reader `idset_json`.
