"""Tests for upgraded house style, cross-platform TeX Gyre Heros discovery, visual craft helpers, and layout QA linter."""

from __future__ import annotations

import shutil
import unittest
from pathlib import Path

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from vizkit import style
from vizkit.figures import craft


class StyleUpgradeTests(unittest.TestCase):
    def test_layered_palette_tokens_and_rc_defaults(self):
        self.assertEqual(len(style.PASTEL_BANDS), 6)
        self.assertEqual(style.EXCLUDED_TINT, "#ffe8e8")
        self.assertEqual(style.NEUTRAL_TINT, "#f0f0f0")
        self.assertEqual(style.TAIL_TINT, "#c8e6c9")
        for key in ("crimson", "emerald", "purple", "teal", "amber", "gold", "charcoal"):
            self.assertIn(key, style.ACCENTS)
        for kind in ("info", "insight", "positive", "warning", "critical", "badge"):
            self.assertEqual(set(style.CALLOUT_STYLES[kind]), {"facecolor", "edgecolor", "textcolor", "arrowcolor"})

        rc = style.rc()
        self.assertEqual(rc["axes.titleweight"], "bold")
        self.assertEqual(rc["figure.titleweight"], "bold")
        self.assertEqual(rc["grid.linestyle"], ":")
        self.assertTrue(rc["legend.frameon"])

    def test_texgyre_discovery_on_this_machine(self):
        dirs = style._texgyre_dirs()
        self.assertGreaterEqual(len(dirs), 2)
        if shutil.which("kpsewhich") or any((d / style.HEROS_FILES[0]).is_file() for d in dirs):
            self.assertEqual(style.font_name(), "TeX Gyre Heros")


class CraftHelpersTests(unittest.TestCase):
    def test_all_canvas_layouts_and_helpers(self):
        for layout, expected_count in (("1x2", 2), ("1x3", 3), ("2x2", 4)):
            fig = Figure(figsize=(10, 4))
            axes = craft.make_canvas(fig, layout, suptitle=f"Layout {layout}")
            self.assertEqual(len(axes), expected_count)

        for layout, expected_keys in (
            ("timeline+2", {"top", "bottom_left", "bottom_right"}),
            ("2timelines+2", {"top", "middle", "bottom_left", "bottom_right"}),
        ):
            fig = Figure(figsize=(12, 8))
            axes_map = craft.make_canvas(fig, layout, suptitle=f"Layout {layout}")
            self.assertEqual(set(axes_map), expected_keys)

    def test_primitives_and_clean_layout(self):
        import matplotlib

        with matplotlib.rc_context(style.rc()):
            fig = Figure(figsize=(10.0, 4.5))
            FigureCanvasAgg(fig)
            ax = fig.add_subplot(1, 1, 1)
            craft.phase_band(ax, 1.0, 4.0, "Phase 1", index=0, sublabel="3.0s", tail_window=(3.5, 4.0))
            ax.plot([0, 1, 2, 3, 4, 5], [10, 12, 15, 14, 18, 20], label="trace")
            craft.halo_scatter(ax, [2.0, 4.0], [15.0, 18.0], label="events")
            craft.stat_box(ax, ["n = 6", "mean = 14.8"], loc="upper left", kind="info")
            craft.callout(ax, "Peak", xy=(5.0, 20.0), xytext=(4.1, 16.0), kind="insight")
            ys = craft.stagger_event_positions([1.5, 1.7, 4.2], base_y=11.0, step_y=2.2, min_dx=0.6)
            self.assertNotEqual(ys[0], ys[1])
            self.assertEqual(ys[0], ys[2])
            craft.event_badge(ax, 1.5, 12.5, "E1", text_y=ys[0])
            ax2 = craft.twin_axis(ax, "secondary (MB)")
            ax2.plot([0, 5], [0.0, 1.0], linestyle="--")
            craft.ensure_headroom(ax, 20.0, factor=1.30)
            craft.panel_title(ax, "Clean Primitives", prefix="A.")
            craft.styled_legend(ax, loc="lower right")
            self.assertEqual(craft.check_layout(fig), [])

    def test_label_bars_adds_headroom_and_sublabels(self):
        fig = Figure(figsize=(6.0, 4.0))
        FigureCanvasAgg(fig)
        ax = fig.add_subplot(1, 1, 1)
        ax.bar([0, 1], [100.0, 50.0])
        craft.label_bars(ax, [0, 1], [100.0, 50.0], sublabels=["(100%)", "(50%)"], headroom=1.28)
        self.assertGreaterEqual(ax.get_ylim()[1], 127.0)
        texts = [t.get_text() for t in ax.texts]
        self.assertIn("100\n(100%)", texts)
        self.assertIn("50\n(50%)", texts)


class LayoutCheckFailureTests(unittest.TestCase):
    """E8: check_layout must fail when real layout collisions exist."""

    def test_detects_text_overlap(self):
        fig = Figure(figsize=(6.0, 4.0))
        FigureCanvasAgg(fig)
        ax = fig.add_subplot(1, 1, 1)
        ax.text(0.5, 0.5, "First colliding label", transform=ax.transAxes, ha="center", va="center")
        ax.text(0.5, 0.5, "Second colliding label", transform=ax.transAxes, ha="center", va="center")
        issues = craft.check_layout(fig)
        self.assertTrue(any(i["kind"] == "text_overlap" for i in issues), issues)

    def test_detects_legend_overlap(self):
        fig = Figure(figsize=(6.0, 4.0))
        FigureCanvasAgg(fig)
        ax = fig.add_subplot(1, 1, 1)
        ax.plot([0, 1], [0, 1], label="very long legend series entry")
        ax.legend(loc="upper left")
        craft.stat_box(ax, ["stat line 1", "stat line 2"], loc="upper left")
        issues = craft.check_layout(fig)
        self.assertTrue(any(i["kind"] == "legend_overlap" for i in issues), issues)

    def test_detects_clipped_text_outside_figure(self):
        fig = Figure(figsize=(4.0, 3.0))
        FigureCanvasAgg(fig)
        ax = fig.add_subplot(1, 1, 1)
        ax.text(1.08, 0.5, "Way outside right edge of figure", transform=ax.transAxes, clip_on=False)
        issues = craft.check_layout(fig)
        self.assertTrue(any(i["kind"] == "clipped_outside_figure" for i in issues), issues)

    def test_detects_crowded_tick_labels(self):
        fig = Figure(figsize=(3.5, 3.0))
        FigureCanvasAgg(fig)
        ax = fig.add_subplot(1, 1, 1)
        ax.plot(range(10), range(10))
        ax.set_xticks(range(10), [f"very_long_tick_label_{i}" for i in range(10)])
        issues = craft.check_layout(fig)
        self.assertTrue(any(i["kind"] == "tick_overlap" for i in issues), issues)


if __name__ == "__main__":
    unittest.main()
