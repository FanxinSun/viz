"""Step 2-0: the four items carried from step 1.

C1 (the digest leaves products out) is tested in test_project.py. Here: C2 gaps in a still-outside run, C3 the three
added legend lines, C4 the `d` column, the labelled details and the range beside each sparkline.
"""

import json
import re
import unittest

from test_scorecard import PROV, p
from test_scorecard_reading import Mini, attention_lines, mj, table
from vizkit import scorecard
from vizkit.text import sparkline

F = p("f", how_file="f.json")


def fj(v):
    return None if v is None else json.dumps({"f": {"value": v, "unc": 0.1}})


class GapTests(Mini):
    """C2: an iteration where the parameter was unknown, or had a value but no distance, is named as a gap and does not
    break a run outside the expectation."""

    def run_f(self, values):
        """Run f (band [0, 10]) through the values (None = f.json missing); return the rows of every iteration."""
        self.make(F)
        rows, cards = [], []
        for i, v in enumerate(values, start=1):
            _, card, md = self.iteration(f"it{i}", {"f.json": fj(v)})
            rows.append(self.rows(card)["f"])
            cards.append((card, md))
        return rows, cards

    def test_an_unknown_iteration_inside_the_run_is_a_named_gap(self):
        rows, cards = self.run_f([20.0, 20.0, None, 20.0, 20.0])
        self.assertEqual([r["outside_since"] for r in rows], [None, "it1", None, "it1", "it1"])
        self.assertEqual([r["outside_gaps"] for r in rows], [[], [], [], ["it3"], ["it3"]])
        self.assertEqual(rows[3]["attention"], "still_outside")
        line = attention_lines(cards[3][1])["f"]
        self.assertIn("outside its expectation since it1 (it3 not judged), d = 2.", line)

    def test_two_gaps_are_listed_in_chronological_order(self):
        rows, cards = self.run_f([20.0, None, None, 20.0])
        self.assertEqual(rows[3]["outside_gaps"], ["it2", "it3"])
        self.assertIn("since it1 (it2, it3 not judged)", attention_lines(cards[3][1])["f"])

    def test_gaps_before_the_first_outside_iteration_are_not_part_of_the_run(self):
        rows, _ = self.run_f([None, 20.0, 20.0])
        self.assertEqual(rows[2]["outside_since"], "it2")
        self.assertEqual(rows[2]["outside_gaps"], [])  # it1 came before the run began

    def test_a_within_iteration_still_ends_the_run_and_forgets_the_gap_beyond_it(self):
        # outside, within, unknown, outside, outside: the run is it4..it5; the gap it3 lies beyond the within it2
        rows, _ = self.run_f([20.0, 5.0, None, 20.0, 20.0])
        self.assertEqual((rows[4]["outside_since"], rows[4]["outside_gaps"]), ("it4", []))

    def test_a_value_without_a_distance_is_a_gap_too(self):
        # the reference file is missing at it2: the value is stored but the expectation cannot be evaluated (no distance)
        watch = ("- id: r\n  name: r\n  form: scalar\n  how: {reader: json, source: m.json, value: r.value, unc: r.unc}\n"
                 f"  expectation: {{kind: reference, ref: {{reader: json, source: ref.json, value: v}}, tolerance: {{abs: 1.0}}, {PROV}}}\n"
                 "  significance: {nsigma: 3}\n")
        self.make(watch)
        ref = json.dumps({"v": 0.0})
        out = []
        for i, with_ref in enumerate([True, False, True, True], start=1):
            _, card, md = self.iteration(f"it{i}", {"m.json": mj(r=5.0), "ref.json": ref if with_ref else None})
            out.append((self.rows(card)["r"], md))
        self.assertEqual((out[1][0]["verdict"], out[1][0]["reason"], out[1][0]["within"], out[1][0]["d"]), ("unknown", "expectation_failed", None, None))
        self.assertTrue(out[1][0]["value" if "value" in out[1][0] else "now"])  # a value was stored
        self.assertEqual((out[3][0]["outside_since"], out[3][0]["outside_gaps"]), ("it1", ["it2"]))
        self.assertIn("outside its expectation since it1 (it2 not judged)", attention_lines(out[3][1])["r"])

    def test_the_row_of_another_attention_class_that_is_also_outside_gets_the_gap_sentence_too(self):
        # f is unchanged and outside since it1 (it2 unknown); an eye verdict that disagrees makes it a `disagreement` row,
        # which is also still outside: its line carries the sentence "Outside its expectation since …" as well
        self.make(F)
        self.iteration("it1", {"f.json": fj(20.0)})
        self.iteration("it2", {"f.json": None})
        _, card, md = self.iteration("it3", {"f.json": fj(20.0)}, eye_after=[("f", "as_expected", "user (test)")])
        row = self.rows(card)["f"]
        self.assertEqual((row["verdict"], row["attention"], row["still_outside"]), ("unchanged", "disagreement", True))
        self.assertEqual((row["outside_since"], row["outside_gaps"]), ("it1", ["it2"]))
        self.assertIn("Outside its expectation since it1 (it2 not judged), d = 2.", attention_lines(md)["f"])

    def test_the_markdown_without_a_gap_is_unchanged(self):
        rows, cards = self.run_f([20.0, 20.0, 20.0])
        line = attention_lines(cards[2][1])["f"]
        self.assertRegex(line, r"outside its expectation since it1, d = 2\.")
        self.assertNotIn("not judged", line)
        self.assertEqual(rows[2]["outside_gaps"], [])

    def test_the_gap_fields_exist_on_every_row(self):
        self.make(p("b") + F)
        _, card, _ = self.iteration("it1", {"m.json": mj(b=5.0), "f.json": fj(5.0)})
        for row in card["parameters"]:
            self.assertEqual((row["outside_since"], row["outside_gaps"]), (None, []))

    def test_since_text(self):
        self.assertEqual(scorecard.since_text({"outside_since": "it1", "outside_gaps": []}), "since it1")
        self.assertEqual(scorecard.since_text({"outside_since": "it1", "outside_gaps": ["it3"]}), "since it1 (it3 not judged)")
        self.assertEqual(scorecard.since_text({"outside_since": "a", "outside_gaps": ["b", "c"]}), "since a (b, c not judged)")


class LegendLinesTests(Mini):
    """C3: three lines added to the legend."""

    def test_the_three_added_lines_are_there_and_the_legend_is_still_short(self):
        self.make(p("a"))
        _, card, md = self.iteration("it1", {"m.json": mj(a=5.0)})
        block = md.split("## How to read this scorecard")[1]
        self.assertLessEqual(len([l for l in block.splitlines() if l.strip()]), 15)
        self.assertEqual(len(card["legend"]), 13)  # eight of step 1, the three of 2-0, the checks line of 2-6 and the residuals line of 2-2
        text = "\n".join(card["legend"])
        # numbering from 0
        self.assertRegex(text, r"numbered from 0")
        self.assertIn("`bin 7` is the eighth bin", text)
        # unchanged can still be outside
        self.assertIn("`unchanged` is not always fine:** it can still be outside its expectation", text)
        self.assertIn('"still outside" under Attention', text)
        # unexpected without targets
        self.assertIn("`unexpected` without targets:** it can arise when the iteration declared no targets", text)
        for reason in ("a result that did not reproduce", "a first value outside its expectation", "a parameter that left its expectation"):
            self.assertIn(reason, card["legend"][10])

    def test_the_new_legend_lines_come_at_the_end_after_the_old_ones(self):
        self.assertTrue(scorecard.LEGEND[8].startswith("- **Numbering:**"))
        self.assertTrue(scorecard.LEGEND[9].startswith("- **`unchanged` is not always fine:**"))
        self.assertTrue(scorecard.LEGEND[10].startswith("- **`unexpected` without targets:**"))
        self.assertTrue(scorecard.LEGEND[11].startswith("- **Checks**"))  # added with the checks block (2-6)
        self.assertTrue(scorecard.LEGEND[12].startswith("- **Residuals**"))  # added with the residuals section (2-2)

    def test_the_d_and_trend_lines_explain_the_new_cells(self):
        text = "\n".join(scorecard.LEGEND)
        self.assertIn("The `d` column shows two decimals, `inf`, or nothing", text)
        self.assertIn("The bracket after it gives the range of the plotted quantity", text)


class LabelledDetailsTests(Mini):
    """C4: the detail is split into labelled parts so that the change cannot be read as a statement about the expectation."""

    def test_both_parts_are_labelled_expectation_first(self):
        self.make(p("a"))
        self.iteration("it1", {"m.json": mj(a=5.0)})
        _, card, md = self.iteration("it2", {"m.json": mj(a=5.0)})
        row = self.rows(card)["a"]
        self.assertTrue(row["detail"].startswith("expectation: "))
        self.assertIn("; change: ", row["detail"])
        self.assertEqual(row["detail"], f"expectation: {row['expectation_detail']}; change: {row['change_detail']}")
        self.assertIn("inside [0, 10]", row["expectation_detail"])
        self.assertIn("z = 0", row["change_detail"])
        self.assertNotIn("expectation:", row["change_detail"])

    def test_the_first_iteration_has_an_expectation_part_only(self):
        self.make(p("a"))
        _, card, _ = self.iteration("it1", {"m.json": mj(a=5.0)})
        row = self.rows(card)["a"]
        self.assertEqual(row["change_detail"], "")
        self.assertTrue(row["detail"].startswith("expectation: ") and "change:" not in row["detail"])

    def test_a_parameter_with_no_expectation_and_a_change_still_gets_both_labels(self):
        self.make(p("w", exp="{kind: watch}"))
        self.iteration("it1", {"m.json": mj(w=1.0)})
        _, card, _ = self.iteration("it2", {"m.json": mj(w=2.0)})
        row = self.rows(card)["w"]
        self.assertEqual(row["expectation_detail"], "no expectation yet; the trend is shown")
        self.assertIn("change: ", row["detail"])

    def test_an_extraction_failure_is_the_bare_error_and_has_no_parts(self):
        self.make(F)
        self.iteration("it1", {"f.json": fj(5.0)})
        _, card, _ = self.iteration("it2", {"f.json": None})
        row = self.rows(card)["f"]
        self.assertEqual((row["verdict"], row["expectation_detail"], row["change_detail"]), ("unknown", "", ""))
        self.assertNotIn("expectation:", row["detail"])
        self.assertNotIn("change:", row["detail"])

    def test_the_comparison_failure_belongs_to_the_change_part(self):
        # a stored value of another form: the comparison with the previous iteration fails (1b)
        self.make(p("a"))
        self.iteration("it1", {"m.json": mj(a=5.0)})
        # the same id read as a vector now: edit the watch file and reload
        from common import load_all, write_file

        write_file(self.root / "viz" / "watch.yaml",
                   "- id: a\n  name: a\n  form: vector\n  how: {reader: json, source: m.json, value: a.value, unc: a.unc}\n"
                   f"  expectation: {{kind: band, lo: 0, hi: 10, {PROV}}}\n  significance: {{nsigma: 3}}\n")
        self.project, self.products, self.watch = load_all(self.root)
        write_file(self.root / "m.json", json.dumps({"a": {"value": [1.0, 2.0], "unc": [0.1, 0.1]}}))
        _, card, _ = self.iteration("it2", {})
        row = self.rows(card)["a"]
        self.assertEqual(row["reason"], "compare_failed")
        self.assertIn("cannot be read as a vector", row["change_detail"])
        self.assertTrue(row["detail"].startswith("expectation: "))
        self.assertIn("; change: the value of iteration 'it1' cannot be read as a vector", row["detail"])

    def test_the_scorecard_line_shows_the_labels(self):
        self.make(p("a"))
        self.iteration("it1", {"m.json": mj(a=5.0)})
        _, card, md = self.iteration("it2", {"m.json": mj(a=11.0)})
        self.assertIn("Detail: expectation: ", attention_lines(md)["a"])
        self.assertIn("; change: ", attention_lines(md)["a"])


class SparklineRangeTests(Mini):
    """C4: the range of the plotted quantity beside each sparkline, three significant digits."""

    def test_trend_range_text(self):
        t = scorecard.trend_range_text
        self.assertEqual(t(scorecard.trend_range([0.299, 0.3, 0.301], "value")), "[0.299–0.301]")
        self.assertEqual(t(scorecard.trend_range([0.299, 0.299], "value")), "[0.299]")  # constant: one number
        self.assertEqual(t(scorecard.trend_range([None, 2.0, None, 5.0], "value")), "[2–5]")  # unknowns are skipped
        self.assertEqual(t(scorecard.trend_range([0.41, 1.06], "d")), "[d 0.41–1.06]")
        self.assertEqual(t(scorecard.trend_range([0.5, float("inf")], "d")), "[d 0.5–inf]")
        self.assertEqual(t(scorecard.trend_range([-0.5, 0.25], "value")), "[-0.5–0.25]")
        self.assertEqual(t(scorecard.trend_range([1234.5678, 2000.0], "value")), "[1.23e+03–2e+03]")
        self.assertEqual(t(scorecard.trend_range([0.0, 0.0], "value")), "[0]")
        self.assertEqual(t(scorecard.trend_range([None, None], "value")), "")
        self.assertEqual(t(scorecard.trend_range([], "value")), "")
        self.assertIsNone(scorecard.trend_range([None], "value"))

    def test_the_cell_is_the_sparkline_then_its_range(self):
        self.make(p("a") + p("e", exp="{kind: watch}", sig=None))
        for i, (a, e) in enumerate([(0.299, 1.0), (0.3, 2.0), (0.301, 3.0)], start=1):
            _, card, md = self.iteration(f"it{i}", {"m.json": mj(a=a, e=e)})
        row = self.rows(card)["a"]
        self.assertEqual(row["trend_text"], sparkline([0.299, 0.3, 0.301]))
        self.assertEqual(row["trend_range"], {"min": 0.299, "max": 0.301, "quantity": "value"})
        cells = table(md)
        self.assertEqual(cells["a"][8], f"{sparkline([0.299, 0.3, 0.301])} [0.299–0.301]")
        self.assertEqual(cells["e"][8], "▁▅█ [1–3]")

    def test_a_distance_trend_says_so(self):
        # a vector plots its distance d: the bracket carries a `d` marker
        watch = ("- id: v\n  name: v\n  form: vector\n  how: {reader: json, source: m.json, value: v.value, unc: v.unc}\n"
                 f"  expectation: {{kind: band, lo: 0, hi: 10, {PROV}}}\n  significance: {{nsigma: 3}}\n")
        self.make(watch)
        for i, x in enumerate([1.0, 5.0, 8.0], start=1):
            _, card, md = self.iteration(f"it{i}", {"m.json": json.dumps({"v": {"value": [x, x], "unc": [0.1, 0.1]}})})
        row = self.rows(card)["v"]
        self.assertEqual(row["trend_quantity"], "d")
        self.assertEqual(row["trend_range"]["quantity"], "d")
        cell = table(md)["v"][8]
        self.assertRegex(cell, r"^[▁-█·▄]+ \[d [0-9.e+-]+–[0-9.e+-]+\]$")
        self.assertEqual(cell.split(" ", 1)[0], row["trend_text"])

    def test_a_row_with_no_known_value_has_no_range(self):
        self.make(F)
        _, card, md = self.iteration("it1", {"f.json": None})
        row = self.rows(card)["f"]
        self.assertIsNone(row["trend_range"])
        self.assertEqual(table(md)["f"][8], row["trend_text"])  # just the sparkline (a dot)

    def test_the_range_is_in_the_json_and_agrees_with_the_cell(self):
        self.make(p("a"))
        for i, a in enumerate([5.0, 6.0], start=1):
            _, card, md = self.iteration(f"it{i}", {"m.json": mj(a=a)})
        row = self.rows(card)["a"]
        self.assertEqual(scorecard.trend_cell(row), table(md)["a"][8])
        self.assertTrue(re.search(r"\[5–6\]$", table(md)["a"][8]))


if __name__ == "__main__":
    unittest.main()
