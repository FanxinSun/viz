# Visual Craft for Analysis and Reporting

Use this guide from the first exploratory plot through the final report, including figures you ask another
session to draw, inside or outside a project's `viz/` folder. A plot can settle a question, reveal a better
one, or show that the available observations cannot decide it.

## 1. The reader first: a brief before the first line of plot code

A figure made for a reader starts from a brief of six lines. Write it before any plotting. When another session draws the figures, the brief is the head of the order: it orders what the reader must get, and leaves the panels to be judged against it.

| Line | What it says | The fault it prevents |
|---|---|---|
| **Reader** | who reads the set, what they already know, what they will do with it | figures drawn for their author |
| **Point** | one sentence per figure about the question it must settle and what would change the next action | a correct figure with nothing to say |
| **Hidden** | what this reader must not learn, each with its reason | a leak |
| **Must show** | what must still be said once the hidden things are gone | a figure hidden into emptiness |
| **Reference** | the reader's own document: its step numbers, names, symbols and units are the ones drawn | numbering and names the reader cannot look up |
| **Cases of interest** | the unit to compare, its controls and which cases can answer this question | averaging away the difference or selecting only successes |

- **Test the point.** Finish “I will compare ___ against ___ over ___. If I see ___ I will ___.
  If ___ is missing I cannot tell.” Use the request and the sources to fill the brief yourself. For discovery,
  keep the question open. Once checked, write the answer and its limits in the caption or accompanying text.
  Cut any panel or annotation that neither answers the question nor helps the reader check the evidence.
- **A hide-rule binds the quantity, not only the words.** A difference, a ratio or an overlay of A against B tells the reader that B exists, whatever the labels say. Ask of every panel: what can this reader infer from the picture that no word on it says? A scan for forbidden words cannot answer that.
- **A hide-rule is narrow.** It removes what was named, and nothing near it. Write **Must show** in the same breath as **Hidden**, and check after the removal that it is still on the figure.
- **Use the reader's reference as it is.** Never renumber, rename or regroup the steps of the reader's own document; where the work added a step, mark it as added, with the document's numbering around it intact.

In a project that has a `viz/` folder the brief is declared, and the tool checks what it can see (`viz set-check`):

```yaml
# viz/figures.yaml
sets:
  - id: field-report
    reader: the laboratory that wrote the test procedure; knows its steps, has not seen our recordings
    reference: the test procedure, revision C (its step numbers and signal names)
    focus:
      - {case: "sample 5", why: "the one sample of twenty whose second reading fell outside the limit"}
    hidden:
      - {term: "estimator B", why: "our own method; this reader gets the results of theirs only"}
      - {term: est_b, why: "the column that holds it: a panel computed from it would show it"}
    must_show:
      - {term: "from the recorded trace", why: "it is what makes the result more than a recalculation"}
    figures:
      - {id: F5-correlation, point: "Does disagreement persist across the measured range or only near the upper limit?"}
      - {id: F5-timing, point: "Which hold, if either, accounts for any extra time in sample 5?"}
      - {id: local-workflow, point: "which steps of the procedure changed, and what the new ones compute",
         no_focus: "a workflow, not a plot of samples"}
```

## 2. Choose the view by the question

### From observation to a decision

Use the row that answers the current question. These are separate jobs. A request for one view does not
require a deck. When a first look reveals several problems, follow the reader's priority one at a time.

| Question | What to draw | What to check before interpreting it |
|---|---|---|
| What changed? | Put comparable conditions on the same axes for each matched unit. Start with the measured runs alone. | Preserve order, repetitions, gaps and actual endpoints. Averages, smoothing, fits and score boxes can hide a short-lived change. |
| Where and when? | Pair a full view with an enlarged, marked region on the same page. Add a matched control when it can separate explanations. | Use the same coordinate, units and case colours. For pauses, reversals or repeated positions, show acquisition order or time against verified events. Sorting by position can erase the event. |
| Where did the evidence go? | Compare the recording, export, selected input and samples actually used or weighted. | Trace the same case through the producer. Compare counts, distinct positions, gaps and endpoints. A shorter table alone cannot establish that a feature was discarded. |
| Does the model capture it? | Now overlay the prediction on the measurements, mark relevant boundaries and expose the local discrepancy. | Check the feature the reader cares about, such as onset, height or slope in the specified interval. A clean exit, nonzero parameters or a good overall score can coincide with a local miss. |
| Which change helps? | Put the current method and alternatives side by side for the same run. Repeat on comparable runs, including failures. | Hold the underlying observations, axes, target and evaluation interval fixed. Name what changed in each method and what it cost elsewhere. |

**Check coverage before judging a method.** Set the required region and sampling needs from the question
or an independent reference, before looking at the model's answer. Inspect the actual measurements there.
Separate a recording that stopped early, samples removed downstream, an observed region without the feature,
and a feature the model missed. Each calls for a different next step. A line drawn across a gap supplies no
observations. Show extrapolation distinctly if it is needed.

Keep short or incomplete runs in the coverage view. State how many cases qualify for a comparison out of
all recorded, by group, and why any were left out. Select on observable coverage, never on whether the
method succeeded. Keep covered cases without the feature as controls for false detections. If another
version supplies the needed range, label it and compare methods *within* that case. Changing both version
and method cannot isolate either effect.

**Name the source and the intervention.** Say which stage “raw” means. Distinguish a change to input
selection from a change to the estimator, and an output produced directly from one assembled afterwards.
For a window, give the coordinate and bounds. A percentage of elapsed time, distance or rows can select
different samples. For a join, say which parts came from which inputs, where they meet and where either
part extends beyond its fitting range. Keep the requested model and success criterion fixed. Label a
different target as a separate experiment.

**Worked example (synthetic).** Does a forecast miss the demand surge after closing? A first plot of
observed demand by store shows one counter stopped at closing. Check its recording before blaming the
export. Keep that store on the coverage page and mark the late interval unknown. For stores observed
through the interval, put the existing forecast beside one trained on a shorter history. Overlay both
on the same measured days, with a close-up around closing. Check peak time and height and whether either
method invents a surge on quiet days. A better daily average alone leaves the question open.

### Compose only the panels that help

- **One question per panel.** Split multi-aspect findings into complementary panels instead of crowding one axis:
  - **Pattern A (`diagnostic_triptych`):** *A. Overview correlation* (full range, parity, OLS fit, pooled stats) -> *B. Zoomed focal window* (threshold lines, haloed event markers, mechanism callout) -> *C. Bias or residual vs coordinate* (zero line, regime shading).
  - **Pattern B (`timeline_summary`):** *A (and B). Synchronized timeline(s)* (continuous trace + optional twin y-axis + pastel phase windows + staggered event badges) -> *Per-run stacked breakdown* -> *Before/after grouped benchmark*, lettered on in reading order.
- **Letter the panels.** Prefix panel headers with `A.`, `B.`, `C.`, `D.` in bold (`10.5–11 pt`), in reading order (the rows from the top, each row from the left), the same way in every figure of a set (`craft.panel_prefix(i)`). **Never name a panel by its position** (`Top`, `Bottom-Left`): a reader cites "Fig. 2 C", and a position changes with the layout.
- **Headline.** For exploration, put the scope or question in the bold figure `suptitle` (`12.5 pt`).
  For a checked result, give the finding within that scope. Leave speculative explanations off the axes.

## 3. Typography and headroom

- **3-tier hierarchy** (configured in `vizkit.style.rc()`):
  1. Figure suptitle: `12.5 pt` bold.
  2. Panel titles: `11 pt` bold (`axes.titleweight: bold`), with explicit axis labels (`9.8 pt`) carrying units in parentheses.
  3. Ticks (`8.5 pt`), framed legends (`8.0–8.2 pt`), and callout/stat boxes (`7.5–8.2 pt`).
- **Generous vertical headroom.** Leave `22%–32%` headroom above the tallest bar, phase band, or curve (`craft.ensure_headroom(ax, factor=1.26)`) so bar labels, phase headers, and legends never crowd data or spines.

## 4. Three-layer colour grammar

1. **Layer 0 — Pastel context bands (`zorder=0`):** Use `style.PASTEL_BANDS`, `style.NEUTRAL_TINT`, `style.EXCLUDED_TINT`, and `style.TAIL_TINT` (low chroma, `alpha=0.55–0.70`) to mark phases, regimes, or excluded zones without competing with data.
2. **Layer 1 — Crisp data series (`zorder=2–4`):** Use `style.PETROFF6` for categorical groups and vary linestyle (`-`, `--`, `-.`, `:`) for a second categorical dimension over a recessive dotted grid (`:`). Never use `style.STATUS` colours for non-verdict categories.
3. **Layer 2 — High-contrast focal accents (`zorder=5–8`):** Use `style.ACCENTS` (`crimson`, `emerald`, `purple`, `teal`, `amber`), white-haloed markers (`craft.halo_scatter`) over dense lines, framed semi-opaque legends (`craft.styled_legend`), and semantic-tinted callouts (`craft.callout`, `craft.stat_box`).

## 5. One meaning per colour, one rule per emphasis

- **A colour means one thing in the whole set, and a legend says what.** The same thing keeps its colour in every panel and every figure. A colour that named one thing in one panel does not name another thing in the next: when the palette runs out, draw the new categories in greys with direct labels.
- **A diagram that compares two versions has two fills and no third:** what is unchanged, and what changed, with a legend of two swatches (`craft.step_box`, `craft.change_legend`). A fill per step, per group or per author hides the one distinction the reader came for.
- **Emphasis follows a rule that fits in one sentence, and the legend states it** ("bold: changed in this version"). It is applied to every member of the class and to nothing else: every changed line of every changed box, and every value computed from a changed one. Emphasis by impression, on the two boxes that felt important, reads as a mistake.
- **Never colour alone.** A marker shape, a line style or a label carries the distinction too.
- **Separate roles even where curves coincide.** For example, keep measured series solid, draw a contrasting
  dashed prediction with gaps that reveal the data, and use fine dotted guides for boundaries. Check the
  densest overlap at reading size. Split panels if the reader still cannot follow both paths.
- **The colour of the case of interest is the case's alone** (section 6): in a set that declares a case, no series, limit line or bar takes that colour or one too close to tell apart, the palette's red included.

## 6. The case of interest

The run, sample or unit that the set is about is marked **in every figure that shows the population, in one visual language**: the colour, marker and tint of `style.FOCUS`, a bold tick label, a legend entry, and one callout that says in the reader's words what is special about it (what happened physically, never an internal flag or variable name).

- `craft.focus_points`, `craft.focus_line`, `craft.focus_tick`, `craft.focus_band` and `craft.focus_handle` draw it and tag it, so that `viz set-check` finds a figure that forgot it. The composite views take it as an option (`focus: {case: "sample 5", series: [...]}` in `diagnostic_triptych`, `focus: {case: "sample 5", categories: [...]}` in `timeline_summary`); a case that the data does not hold is refused.
- The legend entry of the case carries the case's name, as the set declares it.
- A figure of the set that cannot show the case (a workflow, a schematic) says why in the set's declaration (`no_focus`).

## 7. In-canvas text richness and zero hallucination

- **Show only numbers that help answer the question.** Keep a measurements-only view free of model summaries.
  Choose among these devices when relevant.
  - Correlation/summary panels: rounded `craft.stat_box` with `n`, `r`, `R²`, fit equation, and mean bias.
  - Bar charts: direct `value` + `(% / ×)` labels above each bar via `craft.label_bars`.
  - Event timelines: vertical arrows + framed badges via `craft.event_badge` and `craft.stagger_event_positions`.
- **Never hand-type estimated numbers.** Every number in a title, legend range, stat box, or callout MUST be formatted dynamically from the exact computed arrays and match the companion `.csv` / `.json` card.
- **The words on the canvas are the reader's.** Match the source tool's variable names and units when the
  reader compares against it. Give repeats stable short names such as “Run 2” and keep the mapping to source
  IDs in the working record. Use parallel headings for methods and equally styled subtitles for the precise
  change. Remove redundant footers and unexplained verdict labels. Keep essential qualifications.

## 8. Composable helpers and declarative views

- Import `from vizkit.figures import craft` in any `viz/local/` view for `make_canvas`, `panel_title`, `panel_prefix`, `stat_box`, `callout`, `event_badge`, `stagger_event_positions`, `halo_scatter`, `phase_band`, `label_bars`, `styled_legend`, `twin_axis`, `ensure_headroom`, the `focus_*` helpers, `step_box`, `change_legend`, and `check_layout`.
- For standard multi-panel engineering summaries, declare `view: diagnostic_triptych` or `view: timeline_summary` directly in `viz/figures.yaml` under `extra:`.
- A script that draws with matplotlib alone, outside a `viz/` folder, runs the same checks on its figures before it saves them. With the kit's folder on `PYTHONPATH` (numpy and matplotlib are all the import needs): `from vizkit.figures import craft, setcheck`, then `craft.check_layout(fig)` for each figure and `setcheck.check_set({"fig1": fig1, "fig2": fig2}, focus=["sample 5"], hidden=[...], must_show=[...])` for the set; print each finding with `setcheck.line(f)`, and save nothing while one is a `FAIL` or a `WARN`.

## 9. Mandatory visual QA loop

For a project build run steps 1–3. For a standalone plot use the checks in section 8. In both cases
finish with steps 4–7 and the analysis check.

1. Run `viz build` to render the `.png`, `.pdf`, `.csv`, and `.json` card.
2. Run `viz layout-check` to catch bounding-box overlaps, legend collisions, clipping, crowded ticks, panels named by position, and one label drawn in two colours.
3. For a set made for a reader, run `viz set-check`: the letters of the panels, the mark of each case of interest in every figure and its colour kept for it, one colour per thing across the figures, the hidden terms and the terms that must show. Exit 0 means that no check failed or warned; 1 that one did. A hidden term is searched in what a figure draws and in what it reads (its options, columns, inputs and card), so name the column that holds a hidden quantity too.
4. **Open the actual export at reading size.** Check the focal region, typography, legend and marks.
   Verify the input version and shared cuts. Count total and in-frame observations, account for clipping
   and label units and normalization. Read back companion tables by case and method and match the numbers
   to the plotted values, including any downstream combinations.
5. **Look at the figures of a set side by side,** in the order of the document: the same case marked the same way, the same panel letters, the same colour for the same thing, no large blank band.
6. **The reader test.** Give a fresh reader (a fresh session, or a workflow agent at a lower effort; never the owner) only the figures and the **Reader** line. Ask what each figure shows, and what else it can tell from them. The first answer is compared with the figure's **Point**, the second with **Hidden**.
7. Fix any collision or cramping (adjust `ylim` headroom, move `stat_box` opposite the legend, stagger event badges, or add `bbox_to_anchor`), then rebuild and re-open the image to confirm.

**Analysis check.** Point to the actual samples that support the answer and a case or observation that
could disprove it. If the render cannot distinguish missing evidence from a negative result, revise the
view or narrow the claim. Layout and set checks cannot make this judgment.

For numeric line plots, a local view or standalone script can call `setcheck.check_traces` explicitly.
Take the expected cases and arrays independently from the source in display units. Tag each measured
line once per panel. Leave fits and guides untagged. Use the same reference arrays across method panels.

```python
from matplotlib.figure import Figure
from vizkit.figures import setcheck

recorded = {"east": ([17, 18, 19, 20], [4, 5, 9, 6]), "west": ([17, 18], [6, 7])}
ax = Figure().subplots()
for store, (hour, demand) in recorded.items():
    ax.plot(hour, demand, gid=f"observed:{store}")

assert not setcheck.check_traces(ax, recorded)  # both belong in the overview
issues = setcheck.check_traces(ax, recorded, window=(18, 20))
for issue in issues:
    print(setcheck.line(issue))  # west stopped at closing
```

The helper compares tagged lines with source pairs in order, including repeats. With a window it checks
that each series spans both bounds, has a finite pair inside and frames the required samples. Inspect
internal gaps, sampling density, untagged layers and visibility yourself. `viz set-check` has no independent
source arrays and does not run this helper.

## 10. When the owner corrects a figure

Each correction that reaches the owner costs a round. A fault that sat in the first version of every figure, found one figure at a time, costs one round each.

- **Record the scope first.** Keep the owner's exact wording in the private working record. Identify the
  question, figure, cases and layers it applies to. Preserve approved wording, units and unaffected panels.
  Compare against the previous render. Fix every instance of that class within scope and report what changed.
- **A change of question can reverse a choice.** “Measurements only” governs the discovery view. A later
  fit comparison needs the overlay. Keep both views identifiable. Recheck the cases when the purpose changes.
- **Take it as narrowly as it was said.** "Do not show X" removes X. It does not remove what is near X: see section 1.
- **Check the whole set again,** not only the corrected figure: the checks of section 9, and the side-by-side look.
- **When the owner's eye caught what no check saw,** add the check (a term in the set's `hidden` or `must_show`, a case in `focus`, or a computed check).

## 11. Handing the figures over

- Give the figures as files, each with its full path, ready to paste, and the document that embeds them. A figure's number follows the order in which the document shows it.
- Confirm the intended viewer can display the result. If inline display fails, use an available viewer
  or a verified accessible export. Repeating an invisible link does not deliver a plot.
- The session sends nothing to the reader. The owner does.
