# Visual Craft: Layout, Typography, Layered Colour, and QA

This guide sets the visual standard for every figure built with `viz` — both built-in views and project-local views in `viz/local/` or `viz/figures.yaml`.

## 1. Story-first multi-panel decomposition

- **One question per panel.** Split multi-aspect findings into complementary panels instead of crowding one axis:
  - **Pattern A (`diagnostic_triptych`):** *A. Overview correlation* (full range, parity, OLS fit, pooled stats) -> *B. Zoomed focal window* (threshold lines, haloed event markers, mechanism callout) -> *C. Bias or residual vs coordinate* (zero line, regime shading).
  - **Pattern B (`timeline_summary`):** *Top/Middle. Synchronized timeline(s)* (continuous trace + optional twin y-axis + pastel phase windows + staggered event badges) -> *Bottom-Left. Per-run stacked breakdown* -> *Bottom-Right. Before/after grouped benchmark*.
- **Structured panel titles.** Prefix panel headers with `A.`, `B.`, `C.` or `Top.`, `Middle.`, `Bottom-Left.`, `Bottom-Right.` in bold (`10.5–11 pt`).
- **Takeaway suptitle.** Put the quantitative verdict or scope in the bold figure `suptitle` (`12.5 pt`) so a reader gets the headline before scanning the axes.

## 2. Typography and headroom

- **3-tier hierarchy** (configured in `vizkit.style.rc()`):
  1. Figure suptitle: `12.5 pt` bold.
  2. Panel titles: `11 pt` bold (`axes.titleweight: bold`), with explicit axis labels (`9.8 pt`) carrying units in parentheses.
  3. Ticks (`8.5 pt`), framed legends (`8.0–8.2 pt`), and callout/stat boxes (`7.5–8.2 pt`).
- **Generous vertical headroom.** Leave `22%–32%` headroom above the tallest bar, phase band, or curve (`craft.ensure_headroom(ax, factor=1.26)`) so bar labels, phase headers, and legends never crowd data or spines.

## 3. Three-layer colour grammar

1. **Layer 0 — Pastel context bands (`zorder=0`):** Use `style.PASTEL_BANDS`, `style.NEUTRAL_TINT`, `style.EXCLUDED_TINT`, and `style.TAIL_TINT` (low chroma, `alpha=0.55–0.70`) to mark phases, regimes, or excluded zones without competing with data.
2. **Layer 1 — Crisp data series (`zorder=2–4`):** Use `style.PETROFF6` for categorical groups and vary linestyle (`-`, `--`, `-.`, `:`) for a second categorical dimension over a recessive dotted grid (`:`). Never use `style.STATUS` colours for non-verdict categories.
3. **Layer 2 — High-contrast focal accents (`zorder=5–8`):** Use `style.ACCENTS` (`crimson`, `emerald`, `purple`, `teal`, `amber`), white-haloed markers (`craft.halo_scatter`) over dense lines, framed semi-opaque legends (`craft.styled_legend`), and semantic-tinted callouts (`craft.callout`, `craft.stat_box`).

## 4. In-canvas text richness and zero hallucination

- **Show the key numbers on the canvas:**
  - Correlation/summary panels: rounded `craft.stat_box` with `n`, `r`, `R²`, fit equation, and mean bias.
  - Bar charts: direct `value` + `(% / ×)` labels above each bar via `craft.label_bars`.
  - Event timelines: vertical arrows + framed badges via `craft.event_badge` and `craft.stagger_event_positions`.
- **Never hand-type estimated numbers.** Every number in a title, legend range, stat box, or callout MUST be formatted dynamically from the exact computed arrays and match the companion `.csv` / `.json` card.

## 5. Composable helpers and declarative views

- Import `from vizkit.figures import craft` in any `viz/local/` view for `make_canvas`, `panel_title`, `stat_box`, `callout`, `event_badge`, `stagger_event_positions`, `halo_scatter`, `phase_band`, `label_bars`, `styled_legend`, `twin_axis`, `ensure_headroom`, and `check_layout`.
- For standard multi-panel engineering summaries, declare `view: diagnostic_triptych` or `view: timeline_summary` directly in `viz/figures.yaml` under `extra:`.

## 6. Mandatory 2-pass visual QA loop

Before declaring any figure ready:
1. Run `viz build` to render the `.png`, `.pdf`, `.csv`, and `.json` card.
2. Run `viz layout-check` to catch bounding-box overlaps, legend collisions, clipping, or crowded ticks programmatically.
3. **Open the rendered `.png` and `.csv` directly** and inspect typography, headroom, legend placement, callout arrows, and number agreement.
4. Fix any collision or cramping (adjust `ylim` headroom, move `stat_box` opposite the legend, stagger event badges, or add `bbox_to_anchor`), then rebuild and re-open the image to confirm.
