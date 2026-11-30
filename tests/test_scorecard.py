import json
import os
import re
import unittest
from unittest import mock

from common import TempCase, call_main, load_all, make_project, write_file

from vizkit import build, eye, io, iterations, scorecard
from vizkit.errors import Refused
from vizkit.text import sparkline

PRODUCTS = """
- {id: m, stage: measure, role: product, path: m.json, format: json}
- {id: fjson, stage: measure, role: product, path: f.json, format: json}
"""

PROV = "source: test, set_on: '2026-11-10'"


def p(pid, how_file="m.json", form="scalar", exp=None, sig="{nsigma: 3}", extra=""):
    exp = exp or f"{{kind: band, lo: 0, hi: 10, {PROV}}}"
    return (f"- id: {pid}\n  name: parameter {pid}\n  form: {form}\n"
            f"  how: {{reader: json, source: {how_file}, value: {pid}.value, unc: {pid}.unc}}\n"
            f"  expectation: {exp}\n" + (f"  significance: {sig}\n" if sig else "") + extra)


WATCH = (
    p("a", extra="  action_hints: [nothing to do]\n")
    + p("b", extra="  action_hints: [look at the new outlier]\n  on_unexpected: re-run the seed first; then show the user\n")
    + p("c", exp=f"{{kind: direction, better: lower, {PROV}}}", sig="{rel: 0.05}", extra="  action_hints: [keep the faster build]\n")
    + p("d", exp=f"{{kind: reference, ref: 5.0, tolerance: {{abs: 2.0}}, {PROV}}}", extra="  action_hints: [revert the cut]\n")
    + p("e", exp="{kind: watch}", sig=None)
    + p("f", how_file="f.json", extra="  action_hints: [restore f.json]\n")
    + p("g")
    + p("h")
)

#: iteration -> (m.json values, f.json value or None for missing)
VALUES = {
    "it1": ({"a": 5.0, "b": 5.0, "c": 2.0, "d": 5.0, "e": 1.0, "g": 5.0, "h": 5.0}, 1.0),
    "it2": ({"a": 5.0, "b": 11.0, "c": 1.5, "d": 6.0, "e": 2.0, "g": 5.0, "h": 5.0}, None),
    "it3": ({"a": 5.0, "b": 11.0, "c": 1.5, "d": 6.0, "e": 3.0, "g": 5.0, "h": 5.0}, 3.0),
}


class ScoreCase(TempCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-10T09:00:00"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.root = make_project(self.tmp, watch=WATCH, products=PRODUCTS)
        self.project, self.products, self.watch = load_all(self.root)

    def cfg(self, iid):
        """A config file whose content differs per iteration, so that the context of two iterations is never equal."""
        write_file(self.root / "cfg" / f"{iid}.yaml", f"iteration: {iid}\n")
        return [f"cfg/{iid}.yaml"]

    def set_values(self, iid):
        vals, f = VALUES[iid]
        write_file(self.root / "m.json", json.dumps({k: {"value": v, "unc": 0.1} for k, v in vals.items()}))
        fpath = self.root / "f.json"
        if f is None:
            if fpath.exists():
                fpath.unlink()
        else:
            write_file(fpath, json.dumps({"f": {"value": f, "unc": 0.1}}))

    def build(self, iid, targets=(), hypothesis=None, close=True, reason="done", **kw):
        self.set_values(iid)
        iterations.open_iteration(self.project, hypothesis or f"hypothesis {iid}", iid=iid, targets=list(targets), watch=self.watch,
                                  config_files=self.cfg(iid), **kw)
        return self.rebuild(iid, close=close, reason=reason)

    def rebuild(self, iid, close=False, reason="done"):
        res = build.run_build(self.project, self.products, self.watch)
        card = scorecard.write_scorecard(res)
        if close:
            iterations.close_iteration(self.project, reason)
        return res, card

    def rows(self, card):
        return {r["id"]: r for r in card["parameters"]}

    def md(self):
        return (self.project.out_dir / "SCORECARD.md").read_text(encoding="utf-8")

    def table_rows(self, md):
        out = []
        for line in md.splitlines():
            if line.startswith("| `"):
                out.append([c.strip() for c in line.strip().strip("|").split(" | ")])
        return out


class RankAndAttentionTests(ScoreCase):
    def setUp(self):
        super().setUp()
        self.build("it1")
        self.set_values("it2")
        iterations.open_iteration(self.project, "make b and c and d move", iid="it2", targets=["b", "c", "d"], watch=self.watch,
                                  config_files=self.cfg("it2"))
        self.res1, _ = self.rebuild("it2")
        eye.add_eye(self.project, self.watch, "g", "worse", "user (test)")  # the computed verdict will be as_expected
        eye.add_eye(self.project, self.watch, "c", "improved", "agent (test)")  # agrees with the computed one
        self.res, self.card = self.rebuild("it2")

    def test_verdicts_of_the_planted_cases(self):
        got = {r["id"]: (r["verdict"], r["reason"]) for r in self.card["parameters"]}
        self.assertEqual(got, {
            "a": ("as_expected", "within_no_change"),
            "b": ("unexpected", "left_expectation"),
            "c": ("improved", "better_direction"),
            "d": ("worse", "farther"),
            "e": ("watch", "no_expectation"),
            "f": ("unknown", "extract_failed"),
            "g": ("as_expected", "within_no_change"),
            "h": ("as_expected", "within_no_change"),
        })

    def test_rows_are_ordered_by_rank_and_ties_keep_the_watch_list_order(self):
        order = [(r["id"], r["rank"]) for r in self.card["parameters"]]
        # unexpected 0; the disagreement on g 1; worse 2; unknown 3; improved 5; as_expected 6 (a, h); watch 8
        self.assertEqual(order, [("b", 0), ("g", 1), ("d", 2), ("f", 3), ("c", 5), ("a", 6), ("h", 6), ("e", 8)])

    def test_the_attention_block_has_exactly_unexpected_disagreeing_worse_and_unknown(self):
        self.assertEqual(self.card["attention"], ["b", "g", "d", "f"])
        md = self.md()
        block = md.split("## Attention")[1].split("\n## ")[0]
        lines = [l for l in block.splitlines() if l.startswith("- ")]
        self.assertEqual([re.match(r"- `([\w.]+)`", l).group(1) for l in lines], ["b", "g", "d", "f"])
        # an improved row that the eye agrees with, an as_expected row and a watch row do not appear
        for pid in ("c", "a", "h", "e"):
            self.assertNotIn(f"- `{pid}`", block)

    def test_attention_lines_carry_what_the_next_step_needs(self):
        lines = {re.match(r"- `([\w.]+)`", l).group(1): l for l in self.md().split("## Attention")[1].split("\n## ")[0].splitlines() if l.startswith("- ")}
        b = lines["b"]
        self.assertIn("**unexpected** (left_expectation)", b)
        self.assertIn("changed significantly and left the expectation it had met at every earlier iteration", b)
        self.assertIn("Detail:", b)
        self.assertIn("On unexpected: re-run the seed first; then show the user.", b)
        self.assertIn("Hint: look at the new outlier.", b)
        g = lines["g"]
        self.assertIn("Eye disagrees with the computed `as_expected`", g)
        self.assertIn("`worse` by user (test) (had not seen the computed verdict)", g)
        self.assertNotIn("On unexpected", g)  # only for unexpected rows
        self.assertIn("Hint:", lines["d"])
        self.assertIn("Hint: restore f.json.", lines["f"])
        self.assertIn("expected to exist but is missing", lines["f"])

    def test_an_unexpected_row_without_on_unexpected_says_who_decides(self):
        # make a (no on_unexpected) unexpected: outside the band at first value
        write_file(self.root / "m.json", json.dumps({k: {"value": 99.0, "unc": 0.1} for k in "abcdegh"}))
        iterations.close_iteration(self.project, "x")
        iterations.open_iteration(self.project, "again", iid="it3", watch=self.watch, config_files=self.cfg("it3"))
        write_file(self.root / "f.json", json.dumps({"f": {"value": 1.0, "unc": 0.1}}))
        _, card = self.rebuild("it3")
        line = [l for l in self.md().split("## Attention")[1].split("\n## ")[0].splitlines() if l.startswith("- `a`")]
        self.assertTrue(line)
        self.assertIn("On unexpected: not set for this parameter: the user decides", line[0])

    def test_a_disagreement_on_an_unexpected_row_ranks_0(self):
        eye.add_eye(self.project, self.watch, "b", "as_expected", "user (test)")
        _, card = self.rebuild("it2")
        self.assertEqual(self.rows(card)["b"]["rank"], 0)
        self.assertTrue(self.rows(card)["b"]["disagreement"])
        self.assertEqual(card["header"]["disagreements"], 2)  # b and g

    def test_nothing_needs_attention_message(self):
        root = make_project(self.tmp, "clean", watch=p("a"), products=PRODUCTS, files={"m.json": json.dumps({"a": {"value": 5.0, "unc": 0.1}})})
        project, products, watch = load_all(root)
        iterations.open_iteration(project, "first", iid="it1", watch=watch)
        res = build.run_build(project, products, watch)
        card = scorecard.make_card(res)
        self.assertEqual(card["attention"], [])
        self.assertIn("Nothing needs attention", scorecard.render_markdown(card))


class TableTests(ScoreCase):
    def setUp(self):
        super().setUp()
        self.build("it1")
        self.build("it2", targets=["b", "c", "d"])
        iterations.lock_baseline(self.project, "it1")
        self.build("it3", targets=["f"], close=False)
        self.res, self.card = self.rebuild("it3")
        self.md_text = self.md()
        self.by_id = {row[0].strip("`"): row for row in self.table_rows(self.md_text)}

    def test_header_lines(self):
        h = self.card["header"]
        self.assertEqual((h["iteration"], h["previous_iteration"], h["baseline_iteration"], h["targets"]), ("it3", "it2", "it1", ["f"]))
        text = self.md_text
        for needle in ("- **project:** proj", "- **iteration:** it3", "- **step:** —", "- **question:** —", "- **hypothesis:** hypothesis it3",
                       "- **targets:** f", "- **previous iteration:** it2", "- **locked baseline:** it1", "- **built_at:** 2026-11-10T09:00:00",
                       "- **eye–computation disagreements:** 0"):
            self.assertIn(needle, text)
        counts = h["verdict_counts"]
        self.assertEqual(sum(counts.values()), 8)
        self.assertIn("- **verdicts:** " + " · ".join(f"{k} {counts[k]}" for k in scorecard.COUNT_ORDER), text)

    def test_columns_now_previous_baseline_expected(self):
        self.assertEqual(scorecard.TABLE_HEADER, ["Parameter", "Now", "Previous", "Baseline", "Expected", "d", "Verdict", "Eye", "Trend", "Figures", "Why", "Hint"])
        self.assertIn("| " + " | ".join(scorecard.TABLE_HEADER) + " |", self.md_text)
        row = self.by_id["b"]
        self.assertEqual(row[1:5], ["11 ± 0.1", "11 ± 0.1", "5 ± 0.1 ≠", "band [0, 10]"])  # 11 against the baseline 5: a significant change
        self.assertEqual(self.by_id["c"][4], "lower is better")
        self.assertEqual(self.by_id["d"][4], "ref 5 ±2 abs")
        self.assertEqual(self.by_id["e"][4], "watch")

    def test_the_d_column_has_two_decimals_inf_or_nothing(self):
        self.assertEqual(self.by_id["b"][5], "1.10")  # band [0, 10], x = 11
        self.assertEqual(self.by_id["d"][5], "0.50")  # reference 5 +-2 abs, x = 6
        self.assertEqual(self.by_id["c"][5], "")  # a direction gives no distance
        self.assertEqual(self.by_id["e"][5], "")  # watch gives none
        self.assertEqual(self.by_id["f"][5], "0.40")  # f is back at it3 (band [0, 10], x = 3)
        self.assertEqual(scorecard.d_cell({"d": "inf"}), "inf")
        self.assertEqual(scorecard.d_cell({"d": 0.12345}), "0.12")
        self.assertEqual(scorecard.d_cell({"d": 12.0}), "12.00")
        self.assertEqual(scorecard.d_cell({"d": None}), "")

    def test_previous_names_the_iteration_when_it_is_not_the_last_one(self):
        # f was unknown at it2, so its previous value is the one from it1
        row = self.by_id["f"]
        self.assertEqual(row[1], "3 ± 0.1")
        self.assertEqual(row[2], "1 ± 0.1 (it1)")
        self.assertEqual(row[3], "1 ± 0.1 ≠")

    def test_trend_is_a_sparkline_and_an_unknown_shows_as_a_dot(self):
        self.assertEqual(self.by_id["f"][8], "▁·█ [1–3]")
        self.assertEqual(self.by_id["a"][8], "▄▄▄ [5]")  # constant: one number, not a range
        self.assertEqual(self.by_id["c"][8], "█▁▁ [1.5–2]")
        self.assertEqual(self.by_id["e"][8], "▁▅█ [1–3]")

    def test_eye_column_is_a_dash_when_there_is_none(self):
        self.assertEqual({row[7] for row in self.by_id.values()}, {"—"})
        eye.add_eye(self.project, self.watch, "a", "worse", "user (test)")
        eye.add_eye(self.project, self.watch, "a", "improved", "agent (test)")
        self.rebuild("it3")
        row = {r[0].strip("`"): r for r in self.table_rows(self.md())}["a"]
        self.assertEqual(row[7], "worse, improved")

    def test_the_footer_is_followed_by_the_legend(self):
        footer = "8 parameters. Snapshot: `viz/out/snapshots/it3.json`. Machine-readable: `viz/out/scorecard.json`."
        self.assertIn(footer, self.md_text)
        self.assertTrue(self.md_text.index(footer) < self.md_text.index("## How to read this scorecard"))
        self.assertTrue(self.md_text.rstrip().endswith(scorecard.LEGEND[-1]))


class SparklineTests(unittest.TestCase):
    def test_scaling_unknowns_and_infinity(self):
        self.assertEqual(sparkline([0, 1, 2, 3, 4, 5, 6, 7]), "▁▂▃▄▅▆▇█")
        self.assertEqual(sparkline([1.0, None, 3.0]), "▁·█")
        self.assertEqual(sparkline([None, None]), "··")
        self.assertEqual(sparkline([2, 2, 2]), "▄▄▄")
        self.assertEqual(sparkline([5]), "▄")
        self.assertEqual(sparkline([]), "")
        self.assertEqual(sparkline([0, 0, float("inf"), 0, 0]), "▁▁█▁▁")  # an infinity stands out
        self.assertEqual(sparkline([1, 2, float("inf")]), "▁██")  # finite values are scaled among themselves
        self.assertEqual(sparkline([float("inf"), float("inf")]), "██")
        self.assertEqual(sparkline([-1.0, 0.0, 1.0]), "▁▅█")  # 3.5 rounds to 4


class AgreementTests(ScoreCase):
    def test_json_and_markdown_agree(self):
        self.build("it1")
        self.build("it2", targets=["b", "c", "d"], close=False)
        eye.add_eye(self.project, self.watch, "g", "worse", "user (test)")
        eye.add_eye(self.project, self.watch, "d", "worse", "agent (test)", seen_computed=True)
        _, card = self.rebuild("it2")
        on_disk = json.loads((self.project.out_dir / "scorecard.json").read_text(encoding="utf-8"))
        self.assertEqual(on_disk, json.loads(io.dumps_json(card)))
        rows = self.table_rows(self.md())
        self.assertEqual([r[0].strip("`") for r in rows], [r["id"] for r in on_disk["parameters"]])
        for md_row, js in zip(rows, on_disk["parameters"]):
            self.assertEqual(md_row[1], js["now"])
            self.assertEqual(md_row[2], js["previous"])
            self.assertEqual(md_row[3], js["baseline"] + (f" {js['baseline_marker']}" if js["baseline_marker"] else ""))
            self.assertEqual(md_row[4], js["expected"])
            self.assertEqual(md_row[5], scorecard.d_cell(js))
            self.assertEqual(md_row[6], js["verdict"])
            self.assertEqual(md_row[7], ", ".join(e["verdict"] for e in js["eye"]) or "—")
            self.assertEqual(md_row[8], scorecard.trend_cell(js))
            self.assertTrue(md_row[8].startswith(js["trend_text"]))
            self.assertEqual(md_row[9], ", ".join(js["rendered_figures"]))
            self.assertEqual(md_row[10], js["reason_text"])
            self.assertEqual(md_row[11], js["hint"] or "")
        # the raw fields the markdown does not show
        b = {r["id"]: r for r in on_disk["parameters"]}["b"]
        self.assertEqual((b["reason"], b["within"], b["rank"]), ("left_expectation", False, 0))
        self.assertAlmostEqual(b["d"], 1.1)  # band [0, 10], x = 11: 1 + 1/10
        self.assertEqual(b["change"]["significant"], True)
        self.assertEqual(set(b["change"]), {"significant", "statistic", "stat_kind", "direction"})
        # every attention id is a row
        self.assertTrue(set(on_disk["attention"]) <= {r["id"] for r in on_disk["parameters"]})
        h = on_disk["header"]
        self.assertEqual(h["disagreements"], sum(1 for r in on_disk["parameters"] if r["disagreement"]))
        self.assertEqual(h["verdict_counts"], {v: sum(1 for r in on_disk["parameters"] if r["verdict"] == v) for v in scorecard.COUNT_ORDER})

    def test_infinite_distances_are_the_string_inf(self):
        res = None
        root = make_project(self.tmp, "inf", watch=p("a", exp=f"{{kind: stage_consistency, expect: 0, atol: 0, {PROV}}}", sig="{abs: 0.5}"),
                            products=PRODUCTS, files={"m.json": json.dumps({"a": {"value": 3.0, "unc": 0.0}})})
        project, products, watch = load_all(root)
        iterations.open_iteration(project, "x", iid="it1", watch=watch)
        res = build.run_build(project, products, watch)
        card = scorecard.make_card(res)
        row = card["parameters"][0]
        self.assertEqual(row["d"], "inf")
        self.assertEqual(row["trend"], [3.0])
        self.assertEqual(json.loads(io.dumps_json(card))["parameters"][0]["d"], "inf")


class DeterminismTests(ScoreCase):
    def strip_built_at(self, text):
        return re.sub(r"built_at[^\n]*", "built_at", text)

    def test_two_builds_of_unchanged_inputs_give_byte_identical_scorecards_apart_from_built_at(self):
        self.build("it1")
        self.build("it2", targets=["b"], close=False)
        eye.add_eye(self.project, self.watch, "g", "worse", "user (test)")
        self.rebuild("it2")
        first = {n: (self.project.out_dir / n).read_bytes() for n in ("SCORECARD.md", "scorecard.json", "scorecards/it2.md", "scorecards/it2.json", "snapshots/it2.json")}
        with mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-10T09:30:00"}):
            self.rebuild("it2")
        second = {n: (self.project.out_dir / n).read_bytes() for n in first}
        for name in first:
            self.assertNotEqual(first[name], second[name], f"{name} should carry the new built_at")
            self.assertEqual(self.strip_built_at(first[name].decode()), self.strip_built_at(second[name].decode()), name)
        self.assertEqual(first["SCORECARD.md"], first["scorecards/it2.md"])  # the copy per iteration is the same file

    def test_with_the_clock_frozen_the_whole_output_is_identical(self):
        self.build("it1", close=False)
        a = {n: (self.project.out_dir / n).read_bytes() for n in ("SCORECARD.md", "scorecard.json", "snapshots/it1.json")}
        self.rebuild("it1")
        self.assertEqual(a, {n: (self.project.out_dir / n).read_bytes() for n in a})


class BuildBehaviourTests(ScoreCase):
    def test_exit_codes_and_refusals_on_the_command_line(self):
        run = lambda *a: call_main("--project", str(self.root), *a)  # noqa: E731
        code, _, err = run("build")
        self.assertEqual(code, 1)
        self.assertIn("no iteration is open", err)
        self.set_values("it1")
        self.assertEqual(run("iter", "open", "first measurement", "--id", "it1")[0], 0)
        code, out, err = run("build")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("built it1: 8 parameters", out)
        self.assertTrue((self.project.out_dir / "SCORECARD.md").is_file())
        self.assertEqual(run("iter", "close", "--reason", "fine")[0], 0)
        # a closed iteration is append-only
        code, _, err = run("build", "--iteration", "it1")
        self.assertEqual(code, 1)
        self.assertIn("closed", err)
        # a build with an unknown value exits 2 and can still be closed
        self.set_values("it2")
        self.assertEqual(run("iter", "open", "second", "--id", "it2", "--targets", "b,c,d")[0], 0)
        code, out, _ = run("build")
        self.assertEqual(code, 2)
        self.assertIn("some values are unknown", out)
        self.assertEqual(run("iter", "close", "--reason", "f.json was missing")[0], 0)
        code, _, err = run("build", "--iteration", "nope")
        self.assertEqual(code, 1)

    def test_building_a_different_iteration_than_the_open_one_is_refused(self):
        self.build("it1")
        iterations.open_iteration(self.project, "second", iid="it2", watch=self.watch)
        with self.assertRaisesRegex(Refused, "'it1' is closed"):
            build.run_build(self.project, self.products, self.watch, "it1")
        with self.assertRaisesRegex(Refused, "no iteration 'zzz'"):
            build.run_build(self.project, self.products, self.watch, "zzz")

    def test_a_build_refreshes_digests_inputs_and_the_draft(self):
        write_file(self.root / "raw.csv", "a\n1\n")
        write_file(self.root / "viz" / "products.yaml", PRODUCTS + "- {id: raw, stage: acquisition, role: input, path: raw.csv, format: csv}\n")
        self.project, self.products, self.watch = load_all(self.root)
        self.set_values("it1")
        iterations.open_iteration(self.project, "first", iid="it1", watch=self.watch)
        self.assertEqual(iterations.load_iterations(self.project)[0]["inputs"], {})
        res = build.run_build(self.project, self.products, self.watch)
        rec = iterations.load_iterations(self.project)[0]
        self.assertEqual(rec["inputs"], {"raw": io.sha256_bytes(b"a\n1\n")})
        self.assertEqual(res.snapshot["inputs"], rec["inputs"])
        self.assertEqual(res.snapshot["code_digest"], rec["code_digest"])
        # an input that changes between two builds of the open iteration is picked up
        write_file(self.root / "raw.csv", "a\n2\n")
        build.run_build(self.project, self.products, self.watch)
        self.assertEqual(iterations.load_iterations(self.project)[0]["inputs"], {"raw": io.sha256_bytes(b"a\n2\n")})

    def test_the_snapshot_holds_the_eye_records_present_at_build_time(self):
        self.build("it1", close=False)
        eye.add_eye(self.project, self.watch, "a", "worse", "user (test)", note="odd")
        res, _ = self.rebuild("it1")
        entry = res.snapshot["parameters"]["a"]
        self.assertEqual([(e["verdict"], e["by"], e["note"]) for e in entry["eye"]], [("worse", "user (test)", "odd")])
        self.assertEqual(res.snapshot["parameters"]["b"]["eye"], [])

    def test_late_eye_records_do_not_touch_the_closed_snapshot_but_are_read_live(self):
        self.build("it1")
        before = io.sha256_file(iterations.snapshot_path(self.project, "it1"))
        eye.add_eye(self.project, self.watch, "a", "worse", "user (test)", iteration="it1")
        self.assertEqual(io.sha256_file(iterations.snapshot_path(self.project, "it1")), before)
        code, out, _ = call_main("--project", str(self.root), "why", "a")
        self.assertEqual(code, 0)
        self.assertRegex(out, r"it1\s+5 ± 0\.1\s+yes\s+0\.00\s+as_expected\s+within_first\s+worse \(disagrees\)")

    def test_a_failing_expectation_is_rule_1c_and_the_value_is_kept_as_the_next_previous(self):
        # a band whose edges come from a reader that cannot read: the expectation fails, the value is kept
        bad = p("a", exp=f"{{kind: band, lo: {{reader: csv, source: nope.csv, column: lo, base: project}}, hi: 10, {PROV}}}")
        root = make_project(self.tmp, "bad", watch=bad, products=PRODUCTS, files={"m.json": json.dumps({"a": {"value": 5.0, "unc": 0.1}}),
                                                                                 "cfg/1.yaml": "n: 1\n", "cfg/2.yaml": "n: 2\n"})
        project, products, watch = load_all(root)
        iterations.open_iteration(project, "x", iid="it1", watch=watch, config_files=["cfg/1.yaml"])
        res = build.run_build(project, products, watch)
        r = res.results[0]
        self.assertEqual((r.decision.verdict, r.decision.reason), ("unknown", "expectation_failed"))
        self.assertIn("the expectation of kind 'band' could not be evaluated", r.detail)
        self.assertIsNotNone(r.value)  # the value itself was read fine ...
        self.assertIsNone(r.expect)  # ... but there is no distance
        entry = res.snapshot["parameters"]["a"]
        self.assertEqual((entry["value"]["value"], entry["within"], entry["d"], entry["verdict"], entry["reason"]), (5.0, None, None, "unknown", "expectation_failed"))
        self.assertEqual(res.exit_code, 2)
        # the stored value counts: the next iteration has it1 as its previous, however it is judged
        iterations.close_iteration(project, "expectation file missing")
        write_file(root / "viz" / "watch.yaml", p("a"))  # the reference problem is fixed
        project, products, watch = load_all(root)
        iterations.open_iteration(project, "x2", iid="it2", watch=watch, config_files=["cfg/2.yaml"])
        res2 = build.run_build(project, products, watch)
        r2 = res2.results[0]
        self.assertEqual((r2.decision.reason, r2.previous.id), ("within_no_change", "it1"))
        # it2 has a distance, so the following iteration compares distances as usual (d went 0 -> 0.2: farther)
        iterations.close_iteration(project, "fixed")
        write_file(root / "m.json", json.dumps({"a": {"value": 6.0, "unc": 0.1}}))
        iterations.open_iteration(project, "x3", iid="it3", watch=watch, config_files=["cfg/1.yaml", "cfg/2.yaml"])
        res3 = build.run_build(project, products, watch)
        self.assertEqual((res3.results[0].decision.reason, res3.results[0].previous.id), ("farther", "it2"))
        self.assertNotIn("previous distance is unavailable", res3.results[0].detail)

    def test_a_significant_change_against_a_previous_without_a_distance_is_7g_or_7h_with_a_note(self):
        bad = p("a", exp=f"{{kind: band, lo: {{reader: csv, source: nope.csv, column: lo, base: project}}, hi: 10, {PROV}}}")
        root = make_project(self.tmp, "bad2", watch=bad, products=PRODUCTS, files={"m.json": json.dumps({"a": {"value": 5.0, "unc": 0.1}}),
                                                                                  "cfg/1.yaml": "n: 1\n", "cfg/2.yaml": "n: 2\n"})
        project, products, watch = load_all(root)
        iterations.open_iteration(project, "x", iid="it1", watch=watch, config_files=["cfg/1.yaml"])
        build.run_build(project, products, watch)
        iterations.close_iteration(project, "expectation file missing")
        write_file(root / "viz" / "watch.yaml", p("a"))
        write_file(root / "m.json", json.dumps({"a": {"value": 6.0, "unc": 0.1}}))  # 10 sigma away from it1, still inside [0, 10]
        project, products, watch = load_all(root)
        iterations.open_iteration(project, "x2", iid="it2", watch=watch, config_files=["cfg/2.yaml"])
        r = build.run_build(project, products, watch).results[0]
        self.assertEqual((r.decision.verdict, r.decision.reason, r.decision.prev_distance_missing), ("as_expected", "within_moved", True))
        self.assertIn("the previous distance is unavailable (it1)", r.detail)
        self.assertIn("z = 7.071", r.detail)
        iterations.close_iteration(project, "moved")
        write_file(root / "m.json", json.dumps({"a": {"value": 99.0, "unc": 0.1}}))  # outside the band now
        write_file(root / "cfg/3.yaml", "n: 3\n")
        iterations.open_iteration(project, "x3", iid="it3", watch=watch, config_files=["cfg/3.yaml"])
        r3 = build.run_build(project, products, watch).results[0]
        # 7b needs the expectation met at *every* earlier iteration and an earlier None is never within (it1 had none): 7f
        self.assertEqual((r3.decision.reason, r3.decision.prev_distance_missing), ("farther", False))

    def test_a_comparison_that_raises_is_rule_1b(self):
        one = ("- id: {pid}\n  name: a curve\n  form: curve\n  how: {{reader: csv, source: c.csv, x_lo: lo, x_hi: hi, y: y, unc: u}}\n"
               "  expectation: {exp}\n  significance: {{nsigma: 3}}\n")
        watch = one.format(pid="c", exp=f"{{kind: band, lo: 0, hi: 5, {PROV}}}") + one.format(pid="w", exp="{kind: watch}")
        root = make_project(self.tmp, "curve2", watch=watch, products=PRODUCTS, files={"c.csv": "lo,hi,y,u\n0,1,1,0.1\n1,2,2,0.1\n"})
        project, products, w = load_all(root)
        iterations.open_iteration(project, "first", iid="it1", watch=w)
        build.run_build(project, products, w)
        iterations.close_iteration(project, "r")
        write_file(root / "c.csv", "lo,hi,y,u\n0,1,1,0.1\n1,3,2,0.1\n")
        iterations.open_iteration(project, "rebinned", iid="it2", watch=w)
        res = build.run_build(project, products, w)
        for r in res.results:  # rule 1b comes before 2: even a watch parameter is unknown when its comparison raised
            self.assertEqual((r.decision.verdict, r.decision.reason), ("unknown", "compare_failed"), r.param.id)
            self.assertIn("comparison with iteration 'it1' failed", r.detail)
            self.assertIn("binning differs", r.detail)
            self.assertIsNotNone(r.value)
        self.assertEqual(res.exit_code, 2)
        entry = res.snapshot["parameters"]["c"]
        self.assertEqual((entry["verdict"], entry["reason"], entry["within"]), ("unknown", "compare_failed", True))  # the distance could be computed
        self.assertIsNotNone(entry["value"])
        self.assertIsNone(entry["change"])

    def test_a_stored_value_that_is_not_of_the_current_form_is_rule_1b_not_a_crash(self):
        watch = p("a")
        root = make_project(self.tmp, "formchange", watch=watch, products=PRODUCTS, files={"m.json": json.dumps({"a": {"value": 5.0, "unc": 0.1}})})
        project, products, w = load_all(root)
        iterations.open_iteration(project, "first", iid="it1", watch=w)
        build.run_build(project, products, w)
        iterations.close_iteration(project, "r")
        # the same id becomes a vector in the next iteration
        vec = ("- id: a\n  name: now a vector\n  form: vector\n  how: {reader: json, source: m.json, value: a.vec}\n"
               f"  expectation: {{kind: band, lo: 0, hi: 10, {PROV}}}\n  significance: {{nsigma: 3}}\n")
        write_file(root / "viz" / "watch.yaml", vec)
        write_file(root / "m.json", json.dumps({"a": {"vec": [1.0, 2.0]}}))
        project, products, w = load_all(root)
        iterations.open_iteration(project, "second", iid="it2", watch=w)
        res = build.run_build(project, products, w)
        r = res.results[0]
        self.assertEqual((r.decision.verdict, r.decision.reason), ("unknown", "compare_failed"))
        self.assertIn("cannot be read as a vector", r.detail)
        # everything that shows a stored value copes with a value of another form
        card = scorecard.write_scorecard(res)
        row = card["parameters"][0]
        self.assertEqual((row["now"], row["previous"]), ("vector[2]", "(stored as scalar)"))
        self.assertIn("(stored as scalar)", (project.out_dir / "SCORECARD.md").read_text(encoding="utf-8"))
        iterations.close_iteration(project, "form changed")
        for cmd in (("compare", "it1", "it2"), ("why", "a"), ("iter", "reproduce", "it1")):
            code, out, err = call_main("--project", str(root), *cmd)
            self.assertIn(code, (0, 1), (cmd, err))  # reproduce differs (exit 1); the others work
            self.assertNotIn("Traceback", err)
        code, out, _ = call_main("--project", str(root), "why", "a")
        self.assertEqual(code, 0)
        self.assertIn("(stored as scalar)", out)
        code, out, _ = call_main("--project", str(root), "iter", "reproduce", "it1")
        self.assertEqual(code, 1)
        self.assertIn("a: differs: the stored value is not a vector", out)

    def test_an_altered_sample_sidecar_still_stops_the_build(self):
        import numpy as np
        from vizkit.errors import SidecarError

        watch = ("- id: s\n  name: a sample\n  form: sample\n  how: {reader: npz, source: s.npz, value: v}\n"
                 "  expectation: {kind: watch}\n  significance: {test: ks, nsigma: 3}\n")
        import io as _io

        def npz(values):
            buf = _io.BytesIO()
            np.savez(buf, v=values)
            return buf.getvalue()

        root = make_project(self.tmp, "sidecar", watch=watch, products=PRODUCTS, files={"s.npz": npz(np.arange(50.0))})
        project, products, w = load_all(root)
        iterations.open_iteration(project, "first", iid="it1", watch=w)
        build.run_build(project, products, w)
        iterations.close_iteration(project, "r")
        side = project.snapshots_dir / "it1" / "s.npz"
        os.chmod(side, 0o644)
        side.write_bytes(npz(np.arange(50.0) + 1))
        iterations.open_iteration(project, "second", iid="it2", watch=w)
        with self.assertRaises(SidecarError):
            build.run_build(project, products, w)


class CompareAndWhyTests(ScoreCase):
    def setUp(self):
        super().setUp()
        self.build("it1")
        self.build("it2", targets=["b", "c", "d"])
        self.build("it3", targets=["f"], close=False)
        eye.add_eye(self.project, self.watch, "d", "improved", "user (test)", iteration="it2")

    def run_cmd(self, *args):
        return call_main("--project", str(self.root), *args)

    def test_compare_lists_every_parameter_with_values_change_within_and_d(self):
        code, out, err = self.run_cmd("compare", "it1", "it2")
        self.assertEqual(code, 0, err)
        lines = out.splitlines()
        self.assertIn("compare it1 -> it2", lines[0])
        header = lines[1].split()
        self.assertEqual(header[0], "parameter")
        rows = {l.split()[0]: l for l in lines[2:]}
        self.assertEqual(list(rows), list("abcdefgh"))
        self.assertRegex(rows["b"], r"b\s+5 ± 0\.1\s+11 ± 0\.1\s+z 42\.43\s+yes\s+yes → no\s+0\.00 → 1\.10")
        self.assertRegex(rows["a"], r"a\s+5 ± 0\.1\s+5 ± 0\.1\s+z 0\s+no\s+yes → yes\s+0\.00 → 0\.00")
        self.assertIn("unknown", rows["f"])  # f has no value at it2
        self.assertRegex(rows["e"], r"e\s+1 ± 0\.1\s+2 ± 0\.1\s+—\s+no rule\s+— → —")

    def test_compare_uses_the_stored_snapshots_and_works_on_the_open_iteration(self):
        code, out, _ = self.run_cmd("compare", "it2", "it3")
        self.assertEqual(code, 0)
        self.assertRegex(out, r"f\s+unknown\s+3 ± 0\.1")
        code, _, err = self.run_cmd("compare", "it1", "zzz")
        self.assertEqual(code, 1)
        self.assertIn("no iteration 'zzz'", err)

    def test_compare_of_an_unbuilt_iteration_is_an_error(self):
        iterations.close_iteration(self.project, "r")
        iterations.open_iteration(self.project, "fourth", iid="it4", watch=self.watch)
        code, _, err = self.run_cmd("compare", "it3", "it4")
        self.assertEqual(code, 1)
        self.assertIn("never built", err)

    def test_why(self):
        code, out, err = self.run_cmd("why", "b")
        self.assertEqual(code, 0, err)
        for needle in ("b — parameter b  [scalar]", "DEFINITION", "how: {\"reader\": \"json\"", "EXPECTATION", "\"kind\": \"band\"",
                       "provenance: source: test  set_on: 2026-11-10", "significance: nsigma 3",
                       "on_unexpected: re-run the seed first; then show the user", "- look at the new outlier", "HISTORY", "FIGURES"):
            self.assertIn(needle, out)
        rows = [l for l in out.splitlines() if re.match(r"it\d", l)]
        self.assertEqual(len(rows), 3)
        self.assertRegex(rows[0], r"it1\s+5 ± 0\.1\s+yes\s+0\.00\s+as_expected\s+within_first\s+—")
        self.assertRegex(rows[1], r"it2\s+11 ± 0\.1\s+no\s+1\.10\s+unexpected\s+left_expectation")
        self.assertRegex(rows[2], r"it3 \(open\)\s+11 ± 0\.1")

    def test_why_shows_unknowns_and_live_eye_verdicts(self):
        out = self.run_cmd("why", "f")[1]
        rows = {l.split()[0]: l for l in out.splitlines() if re.match(r"it\d", l)}
        self.assertRegex(rows["it2"], r"it2\s+unknown\s+—\s+—\s+unknown\s+extract_failed")
        out = self.run_cmd("why", "d")[1]
        row = [l for l in out.splitlines() if l.startswith("it2")][0]
        self.assertIn("worse", row)
        self.assertIn("improved (disagrees)", row)

    def test_why_unknown_parameter(self):
        code, _, err = self.run_cmd("why", "zzz")
        self.assertEqual(code, 1)
        self.assertIn("no parameter 'zzz'", err)


if __name__ == "__main__":
    unittest.main()
