# Visual Craft: the Reader, Layout, Typography, Colour, and QA

This guide sets the standard for every figure built with `viz` (built-in views, and project-local views in `viz/local/` or `viz/figures.yaml`), and for any figure a session draws, or orders from another session, for a reader: a report, a slide, a message. Sections 1, 5, 6, 10 and 11 come from reviews of delivered figure sets against the corrections their owner had to make; each rule names the fault it prevents.

## 1. The reader first: a brief before the first line of plot code

A figure made for a reader starts from a brief of six lines. Write it before any plotting. When another session draws the figures, the brief is the head of the order: it orders what the reader must get, and leaves the panels to be judged against it.

| Line | What it says | The fault it prevents |
|---|---|---|
| **Reader** | who reads the set, what they already know, what they will do with it | figures drawn for their author |
| **Point** | for each figure, one sentence: what this figure shows this reader | a correct figure with nothing to say |
| **Hidden** | what this reader must not learn, each with its reason | a leak |
| **Must show** | what must still be said once the hidden things are gone | a figure hidden into emptiness |
| **Reference** | the reader's own document: its step numbers, names, symbols and units are the ones drawn | numbering and names the reader cannot look up |
| **Cases of interest** | the run, sample or unit the set is about | the case that caused the report looks like every other |

- **Test the point.** If the sentence describes something the reader could have done alone, the figure shows no value: say what is new or hard in the work, in words this reader is allowed to see.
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
      - {id: F5-correlation, point: "the two channels agree over the whole range in all twenty samples"}
      - {id: F5-timing, point: "the time goes into the two holds, and sample 5 took no longer"}
      - {id: local-workflow, point: "which steps of the procedure changed, and what the new ones compute",
         no_focus: "a workflow, not a plot of samples"}
```

## 2. Story-first multi-panel decomposition

- **One question per panel.** Split multi-aspect findings into complementary panels instead of crowding one axis:
  - **Pattern A (`diagnostic_triptych`):** *A. Overview correlation* (full range, parity, OLS fit, pooled stats) -> *B. Zoomed focal window* (threshold lines, haloed event markers, mechanism callout) -> *C. Bias or residual vs coordinate* (zero line, regime shading).
  - **Pattern B (`timeline_summary`):** *A (and B). Synchronized timeline(s)* (continuous trace + optional twin y-axis + pastel phase windows + staggered event badges) -> *Per-run stacked breakdown* -> *Before/after grouped benchmark*, lettered on in reading order.
- **Letter the panels.** Prefix panel headers with `A.`, `B.`, `C.`, `D.` in bold (`10.5–11 pt`), in reading order (the rows from the top, each row from the left), the same way in every figure of a set (`craft.panel_prefix(i)`). **Never name a panel by its position** (`Top`, `Bottom-Left`): a reader cites "Fig. 2 C", and a position changes with the layout.
- **Takeaway suptitle.** Put the quantitative verdict or scope in the bold figure `suptitle` (`12.5 pt`) so a reader gets the headline before scanning the axes.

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
- **The colour of the case of interest is the case's alone** (section 6): in a set that declares a case, no series, limit line or bar takes that colour or one too close to tell apart, the palette's red included.

## 6. The case of interest

The run, sample or unit that the set is about is marked **in every figure that shows the population, in one visual language**: the colour, marker and tint of `style.FOCUS`, a bold tick label, a legend entry, and one callout that says in the reader's words what is special about it (what happened physically, never an internal flag or variable name).

- `craft.focus_points`, `craft.focus_line`, `craft.focus_tick`, `craft.focus_band` and `craft.focus_handle` draw it and tag it, so that `viz set-check` finds a figure that forgot it. The composite views take it as an option (`focus: {case: "sample 5", series: [...]}` in `diagnostic_triptych`, `focus: {case: "sample 5", categories: [...]}` in `timeline_summary`); a case that the data does not hold is refused.
- The legend entry of the case carries the case's name, as the set declares it.
- A figure of the set that cannot show the case (a workflow, a schematic) says why in the set's declaration (`no_focus`).

## 7. In-canvas text richness and zero hallucination

- **Show the key numbers on the canvas:**
  - Correlation/summary panels: rounded `craft.stat_box` with `n`, `r`, `R²`, fit equation, and mean bias.
  - Bar charts: direct `value` + `(% / ×)` labels above each bar via `craft.label_bars`.
  - Event timelines: vertical arrows + framed badges via `craft.event_badge` and `craft.stagger_event_positions`.
- **Never hand-type estimated numbers.** Every number in a title, legend range, stat box, or callout MUST be formatted dynamically from the exact computed arrays and match the companion `.csv` / `.json` card.
- **The words on the canvas are the reader's.** No internal identifier, flag name, file name or working title of the project: say what the thing is.

## 8. Composable helpers and declarative views

- Import `from vizkit.figures import craft` in any `viz/local/` view for `make_canvas`, `panel_title`, `panel_prefix`, `stat_box`, `callout`, `event_badge`, `stagger_event_positions`, `halo_scatter`, `phase_band`, `label_bars`, `styled_legend`, `twin_axis`, `ensure_headroom`, the `focus_*` helpers, `step_box`, `change_legend`, and `check_layout`.
- For standard multi-panel engineering summaries, declare `view: diagnostic_triptych` or `view: timeline_summary` directly in `viz/figures.yaml` under `extra:`.
- A script that draws with matplotlib alone, outside a `viz/` folder, runs the same checks on its figures before it saves them. With the kit's folder on `PYTHONPATH` (numpy and matplotlib are all the import needs): `from vizkit.figures import craft, setcheck`, then `craft.check_layout(fig)` for each figure and `setcheck.check_set({"fig1": fig1, "fig2": fig2}, focus=["sample 5"], hidden=[...], must_show=[...])` for the set; print each finding with `setcheck.line(f)`, and save nothing while one is a `FAIL` or a `WARN`.

## 9. Mandatory visual QA loop

Before declaring any figure ready:
1. Run `viz build` to render the `.png`, `.pdf`, `.csv`, and `.json` card.
2. Run `viz layout-check` to catch bounding-box overlaps, legend collisions, clipping, crowded ticks, panels named by position, and one label drawn in two colours.
3. For a set made for a reader, run `viz set-check`: the letters of the panels, the mark of each case of interest in every figure and its colour kept for it, one colour per thing across the figures, the hidden terms and the terms that must show. Exit 0 means that no check failed or warned; 1 that one did. A hidden term is searched in what a figure draws and in what it reads (its options, columns, inputs and card), so name the column that holds a hidden quantity too.
4. **Open the rendered `.png` and `.csv` directly** and inspect typography, headroom, legend placement, callout arrows, and number agreement.
5. **Look at the figures of a set side by side,** in the order of the document: the same case marked the same way, the same panel letters, the same colour for the same thing, no large blank band.
6. **The reader test.** Give a fresh reader (a fresh session, or a workflow agent at a lower effort; never the owner) only the figures and the **Reader** line. Ask what each figure shows, and what else it can tell from them. The first answer is compared with the figure's **Point**, the second with **Hidden**.
7. Fix any collision or cramping (adjust `ylim` headroom, move `stat_box` opposite the legend, stagger event badges, or add `bbox_to_anchor`), then rebuild and re-open the image to confirm.

## 10. When the owner corrects a figure

Each correction that reaches the owner costs a round. A fault that sat in the first version of every figure, found one figure at a time, costs one round each.

- **A correction is a class.** Quote it, name its kind (a panel naming, a missing mark, an emphasis without a rule, a leak), and look for every other instance of that kind in every figure of the set. Fix them all in the same round, and say which you found.
- **Take it as narrowly as it was said.** "Do not show X" removes X. It does not remove what is near X: see section 1.
- **Check the whole set again,** not only the corrected figure: the checks of section 9, and the side-by-side look.
- **When the owner's eye caught what no check saw,** add the check (a term in the set's `hidden` or `must_show`, a case in `focus`, or a computed check).

## 11. Handing the figures over

- Give the figures as files, each with its full path, ready to paste, and the document that embeds them. A figure's number follows the order in which the document shows it.
- The session sends nothing to the reader. The owner does.
