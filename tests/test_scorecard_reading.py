"""Step 1-11: the scorecard, from the fresh-session test of the first pass.

Attention with a fifth class ("still outside", with the iteration since which), the nine ranks, conditional hints, the
worst element in the detail, the baseline marker, the header additions, the legend, and the agreement of md and json.
"""

import json
import os
import re
import unittest
from unittest import mock

from common import TempCase, call_main, load_all, make_project, write_file

from rebin_driver import make_rebinning_project, spec_csv
from test_scorecard import PRODUCTS, PROV, ScoreCase, p
from vizkit import build, eye, io, iterations, scorecard
from vizkit.errors import ValidationError


def mj(**vals):
    """The content of m.json: one {value, unc} per parameter."""
    return json.dumps({k: {"value": v, "unc": 0.1} for k, v in vals.items()})


def attention_lines(md):
    block = md.split("## Attention")[1].split("\n## ")[0]
    return {re.match(r"- `([\w.]+)`", l).group(1): l for l in block.splitlines() if l.startswith("- `")}


def table(md):
    out = {}
    for line in md.splitlines():
        if line.startswith("| `"):
            cells = [c.strip() for c in line.strip().strip("|").split(" | ")]
            out[cells[0].strip("`")] = cells
    return out


class Mini(TempCase):
    """A small project built iteration by iteration through the library (no process per command)."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-10T09:00:00"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def make(self, watch, name="mini", files=None):
        self.root = make_project(self.tmp, name, watch=watch, products=PRODUCTS, files=files or {})
        self.project, self.products, self.watch = load_all(self.root)

    def iteration(self, iid, files=None, targets=(), close=True, config=None, eye_after=(), predictions=None):
        for rel, content in (files or {}).items():
            if content is None:
                (self.root / rel).unlink(missing_ok=True)
            else:
                write_file(self.root / rel, content)
        name = config or iid
        write_file(self.root / "cfg" / f"{name}.yaml", f"config: {name}\n")
        iterations.open_iteration(self.project, f"hypothesis {iid}", iid=iid, targets=list(targets), watch=self.watch,
                                  config_files=[f"cfg/{name}.yaml"], predictions=predictions)
        res = build.run_build(self.project, self.products, self.watch)
        for pid, verdict, by in eye_after:
            eye.add_eye(self.project, self.watch, pid, verdict, by)
        if eye_after:
            res = build.run_build(self.project, self.products, self.watch)
        card = scorecard.write_scorecard(res)
        md = (self.project.out_dir / "SCORECARD.md").read_text(encoding="utf-8")
        if close:
            iterations.close_iteration(self.project, "done")
        return res, card, md

    @staticmethod
    def rows(card):
        return {r["id"]: r for r in card["parameters"]}


class StillOutsideTests(Mini):
    """Attention names every row that is `unchanged` while outside its expectation, with the iteration since which."""

    WATCH = p("b") + p("f", how_file="f.json") + p("w", exp="{kind: watch}", sig=None)

    def f_json(self, v):
        return None if v is None else json.dumps({"f": {"value": v, "unc": 0.1}})

    def test_since_is_the_start_of_the_current_unbroken_run_outside(self):
        self.make(self.WATCH)
        b = [5.0, 11.0, 11.0, 5.0, 12.0, 12.0]
        f = [20.0, None, 20.0, 20.0, 20.0, 20.0]  # outside from the first value, unknown at it2, then outside again
        cards = []
        for i in range(6):
            _, card, md = self.iteration(f"it{i + 1}", {"m.json": mj(b=b[i], w=1.0), "f.json": self.f_json(f[i])})
            cards.append((card, md))
        rows = [self.rows(c) for c, _ in cards]
        # b: within, left (unexpected), still outside since it2, within again, outside again (worse), still outside since it5
        self.assertEqual([r["b"]["verdict"] for r in rows], ["as_expected", "unexpected", "unchanged", "improved", "worse", "unchanged"])
        self.assertEqual([(r["b"]["attention"], r["b"]["outside_since"]) for r in rows],
                         [(None, None), ("unexpected", None), ("still_outside", "it2"), (None, None), ("worse", None), ("still_outside", "it5")])
        # f: outside at the first value, unknown at it2, outside again: since step 2-0 (C2) the unknown iteration is a gap
        # inside the run, not its end, so the run is still the one that began at it1
        self.assertEqual([r["f"]["verdict"] for r in rows], ["unexpected", "unknown", "unchanged", "unchanged", "unchanged", "unchanged"])
        self.assertEqual([r["f"]["outside_since"] for r in rows], [None, None, "it1", "it1", "it1", "it1"])
        self.assertEqual([r["f"]["outside_gaps"] for r in rows], [[], [], ["it2"], ["it2"], ["it2"], ["it2"]])
        self.assertEqual(rows[2]["f"]["previous_iteration"], "it1")  # the previous is the last known value
        # the lines of the Attention list say so, in words
        lines = attention_lines(cards[2][1])
        self.assertIn("**still outside** (unchanged, outside_no_change): outside its expectation since it2, d = 1.10.", lines["b"])  # band [0, 10], x = 11
        self.assertIn("outside its expectation since it1 (it2 not judged), d = 2.", lines["f"])  # band [0, 10], x = 20
        self.assertIn("outside its expectation since it5", attention_lines(cards[5][1])["b"])
        self.assertIn("outside its expectation since it1 (it2 not judged)", attention_lines(cards[5][1])["f"])
        # a within or watch row is never still outside
        self.assertFalse(rows[2]["w"]["still_outside"])

    def test_the_class_is_unchanged_with_within_false_only(self):
        self.make(p("n", exp=f"{{kind: direction, better: lower, {PROV}}}", sig="{rel: 0.05}") + p("o") + p("x", exp="{kind: band, lo: 0, hi: 10, source: s, set_on: '2026-11-10'}"))
        self.iteration("it1", {"m.json": mj(n=2.0, o=20.0, x=5.0)})
        _, card, md = self.iteration("it2", {"m.json": mj(n=2.0, o=20.0, x=5.0)})
        rows = self.rows(card)
        self.assertEqual((rows["n"]["verdict"], rows["n"]["within"], rows["n"]["still_outside"]), ("unchanged", None, False))  # no distance: not outside
        self.assertEqual((rows["o"]["verdict"], rows["o"]["within"], rows["o"]["still_outside"], rows["o"]["reason"]), ("unchanged", False, True, "outside_no_change"))
        self.assertFalse(rows["x"]["still_outside"])
        self.assertEqual(card["attention"], ["o"])

    def test_outside_moved_counts_too(self):
        # 7h: a significant change that leaves the distance equal while outside is also unchanged / outside
        self.make(p("o", exp=f"{{kind: stage_consistency, expect: 0, atol: 0, stages: [a, b], {PROV}}}", sig="{abs: 0.5}"))
        self.iteration("it1", {"m.json": mj(o=3.0)})
        _, card, _ = self.iteration("it2", {"m.json": mj(o=7.0)})  # moved, still infinitely far
        row = self.rows(card)["o"]
        self.assertEqual((row["verdict"], row["reason"], row["still_outside"], row["outside_since"]), ("unchanged", "outside_moved", True, "it1"))


class RankOrderTests(Mini):
    """The table is ordered: unexpected, disagreement, worse, unknown, still outside, improved, as_expected, other unchanged, watch."""

    def test_all_nine_ranks_in_one_iteration_and_ties_keep_the_watch_list_order(self):
        ref = f"{{kind: reference, ref: 5, tolerance: {{abs: 2}}, {PROV}}}"
        watch = (p("e", exp="{kind: watch}", sig=None) + p("n", exp=f"{{kind: direction, better: lower, {PROV}}}", sig="{rel: 0.05}")
                 + p("a2") + p("a") + p("i", exp=ref) + p("o") + p("k", how_file="k.json") + p("w", exp=ref) + p("g") + p("u"))
        self.make(watch)
        self.iteration("it1", {"m.json": mj(e=1.0, n=2.0, a2=5.0, a=5.0, i=6.0, o=20.0, w=5.0, g=5.0, u=5.0),
                               "k.json": json.dumps({"k": {"value": 5.0, "unc": 0.1}})})
        _, card, md = self.iteration("it2", {"m.json": mj(e=1.0, n=2.0, a2=5.0, a=5.0, i=5.0, o=20.0, w=6.0, g=5.0, u=11.0), "k.json": None},
                                     eye_after=[("g", "worse", "user (test)")])
        got = [(r["id"], r["verdict"], r["rank"]) for r in card["parameters"]]
        self.assertEqual(got, [
            ("u", "unexpected", 0), ("g", "as_expected", 1), ("w", "worse", 2), ("k", "unknown", 3), ("o", "unchanged", 4),
            ("i", "improved", 5), ("a2", "as_expected", 6), ("a", "as_expected", 6), ("n", "unchanged", 7), ("e", "watch", 8),
        ])
        self.assertEqual([r["attention"] for r in card["parameters"]], ["unexpected", "disagreement", "worse", "unknown", "still_outside", None, None, None, None, None])
        self.assertEqual(card["attention"], ["u", "g", "w", "k", "o"])  # the rows of rank 0 to 4, in table order
        self.assertEqual(list(attention_lines(md)), ["u", "g", "w", "k", "o"])
        self.assertEqual(list(table(md)), [r["id"] for r in card["parameters"]])

    def test_a_disagreement_outranks_worse_and_unknown_but_not_unexpected(self):
        self.make(p("u") + p("w", exp=f"{{kind: reference, ref: 5, tolerance: {{abs: 2}}, {PROV}}}") + p("k", how_file="k.json"))
        files = {"m.json": mj(u=5.0, w=5.0), "k.json": json.dumps({"k": {"value": 5.0, "unc": 0.1}})}
        self.iteration("it1", files)
        _, card, _ = self.iteration("it2", {"m.json": mj(u=11.0, w=6.0), "k.json": None},
                                    eye_after=[("u", "as_expected", "e"), ("w", "improved", "e"), ("k", "as_expected", "e")])
        # w: the disagreement beats worse. k is unknown: no computed judgement, so the eye cannot disagree with it (C9) and it stays unknown
        self.assertEqual([(r["id"], r["rank"]) for r in card["parameters"]], [("u", 0), ("w", 1), ("k", 3)])
        self.assertEqual(card["header"]["disagreements"], 2)  # u (unexpected, but the eye said as_expected) and w; not k

    def test_ranks_are_the_documented_numbers(self):
        self.assertEqual(scorecard.RANKS, {"unexpected": 0, "disagreement": 1, "worse": 2, "unknown": 3, "still_outside": 4,
                                           "improved": 5, "as_expected": 6, "unchanged": 7, "watch": 8})
        self.assertEqual(scorecard.classify("unchanged", False, False), (7, None))
        self.assertEqual(scorecard.classify("unchanged", False, True), (4, "still_outside"))
        self.assertEqual(scorecard.classify("improved", True, False), (1, "disagreement"))


class HintTests(Mini):
    """A plain hint is shown only on rows in Attention; a `when` hint only when the verdict or reason code is listed."""

    def hints(self, *items):
        return "  action_hints:\n" + "".join(f"  - {i}\n" for i in items)

    def test_the_two_kinds_of_hint(self):
        watch = (
            p("hp", extra=self.hints("plain hint")) + p("hq", extra=self.hints("plain hint"))
            + p("hv", extra=self.hints("{when: [unexpected], text: for the verdict}"))
            + p("hw", extra=self.hints("{when: [unexpected], text: for the verdict}"))
            + p("hr", extra=self.hints("{when: [outside_at_first], text: for the reason code}"))
            + p("hs", extra=self.hints("{when: [outside_at_first], text: for the reason code}"))
            + p("hm", extra=self.hints("plain first", "{when: [unexpected], text: second}", "{when: [improved], text: never}"))
            + p("hn", extra=self.hints("{when: [improved, worse], text: elsewhere}"))
            + p("h0")
        )
        self.make(watch)
        _, card, md = self.iteration("it1", {"m.json": mj(hp=5.0, hq=20.0, hv=5.0, hw=20.0, hr=5.0, hs=20.0, hm=20.0, hn=20.0, h0=20.0)})
        rows = self.rows(card)
        # healthy rows: no hint at all, whatever they declare
        for pid in ("hp", "hv", "hr"):
            self.assertEqual((rows[pid]["attention"], rows[pid]["hint"], rows[pid]["hints"]), (None, None, []), pid)
        # rows in Attention: plain hints and the `when` hints that match
        self.assertEqual(rows["hq"]["hint"], "plain hint")
        self.assertEqual(rows["hw"]["hint"], "for the verdict")
        self.assertEqual(rows["hs"]["hint"], "for the reason code")
        self.assertEqual((rows["hm"]["hint"], rows["hm"]["hints"]), ("plain first", ["plain first", "second"]))  # the first applicable one is shown
        # a `when` hint that does not match, and a row with no hints
        self.assertEqual((rows["hn"]["hint"], rows["h0"]["hint"]), (None, None))
        self.assertEqual(rows["hn"]["action_hints"], [{"when": ["improved", "worse"], "text": "elsewhere"}])  # the declaration is kept
        # in the markdown: the Hint cell is empty where nothing applies, the Attention line has the hint
        cells = table(md)
        self.assertEqual({pid: cells[pid][11] for pid in cells}, {
            "hp": "", "hq": "plain hint", "hv": "", "hw": "for the verdict", "hr": "", "hs": "for the reason code", "hm": "plain first", "hn": "", "h0": ""})
        lines = attention_lines(md)
        self.assertIn("Hint: plain hint.", lines["hq"])
        self.assertIn("Hint: plain first.", lines["hm"])
        self.assertNotIn("Hint:", lines["hn"])
        self.assertNotIn("Hint:", lines["h0"])

    def test_a_hint_can_follow_the_row_from_one_iteration_to_the_next(self):
        self.make(p("a", extra=self.hints("{when: [unexpected, worse], text: undo the last change}")))
        _, c1, _ = self.iteration("it1", {"m.json": mj(a=5.0)})
        _, c2, md2 = self.iteration("it2", {"m.json": mj(a=11.0)})
        _, c3, _ = self.iteration("it3", {"m.json": mj(a=11.0)})
        self.assertEqual([self.rows(c)["a"]["hint"] for c in (c1, c2, c3)], [None, "undo the last change", None])  # it3 is merely still outside

    def test_validation_names_file_item_and_field(self):
        def load(extra):
            root = make_project(self.tmp, "v" + str(abs(hash(extra)) % 10**6), watch=p("a", extra=extra), products=PRODUCTS)
            return load_all(root)

        for extra, needle in (
            (self.hints("{when: [unexpectd], text: typo}"), "action_hints"),  # not a verdict or a reason code
            (self.hints("{when: [], text: nothing}"), "action_hints"),
            (self.hints("{when: [unexpected]}"), "action_hints"),  # no text
            (self.hints("{text: no when}"), "action_hints"),
            (self.hints("{when: [unexpected], text: x, also: y}"), "action_hints"),
            (self.hints("42"), "action_hints"),
        ):
            with self.assertRaises(ValidationError, msg=extra) as cm:
                load(extra)
            message = str(cm.exception)
            self.assertIn("watch.yaml", message)
            self.assertIn("item 'a'", message)
            self.assertIn(needle, message)
        with self.assertRaisesRegex(ValidationError, r"unexpectd.*neither verdicts nor reason codes"):
            load(self.hints("{when: [unexpectd], text: typo}"))
        # every verdict and every reason code is accepted
        words = ", ".join(sorted(set(scorecard.COUNT_ORDER) | set(scorecard_codes())))
        load(self.hints("{when: [" + words + "], text: everything}"))


def scorecard_codes():
    from vizkit.verdict import CODES

    return CODES


class WorstElementOnTheScorecard(Mini):
    CURVE = ("- id: spec\n  name: a spectrum\n  form: curve\n  how: {{reader: csv, source: spec.csv, x_lo: lo, x_hi: hi, y: y, unc: u}}\n"
             "  expectation: {{kind: band, lo: {lo}, hi: {hi}, {prov}}}\n  significance: {{nsigma: 3}}\n")
    CORR = ("- id: corr\n  name: correlations\n  form: matrix\n  symbol: ρ\n  how: {{reader: json, source: fit.json, value: corr, unc: corr_unc}}\n"
            "  expectation: {{kind: bound, hi: 0.9, abs: true, elements: offdiag, {prov}}}\n  significance: {{nsigma: 3}}\n")

    def test_a_band_curve_and_a_bound_matrix_name_their_worst_element(self):
        watch = self.CURVE.format(lo=[80.0] * 10, hi=[120.0] * 10, prov=PROV) + self.CORR.format(prov=PROV)
        self.make(watch)
        ys = [100.0] * 10
        ys[3] = 151.9
        csv = "lo,hi,y,u\n" + "\n".join(f"{i},{i + 1},{y},1" for i, y in enumerate(ys)) + "\n"
        fit = json.dumps({"corr": [[1.0, 0.95, 0.2], [0.95, 1.0, -0.3], [0.2, -0.3, 1.0]],
                          "corr_unc": [[0.0, 0.01, 0.01], [0.01, 0.0, 0.01], [0.01, 0.01, 0.0]]})
        _, card, md = self.iteration("it1", {"spec.csv": csv, "fit.json": fit})
        rows = self.rows(card)
        self.assertEqual(rows["spec"]["detail"], "expectation: bin 3 [3, 4): 151.9 outside [80, 120]")
        self.assertEqual(rows["corr"]["detail"], "expectation: ρ[0,1] = 0.95 > 0.9 (off-diagonal bound)")
        lines = attention_lines(md)
        self.assertIn("Detail: expectation: bin 3 [3, 4): 151.9 outside [80, 120].", lines["spec"])
        self.assertIn("Detail: expectation: ρ[0,1] = 0.95 > 0.9 (off-diagonal bound).", lines["corr"])

    def test_without_a_symbol_the_element_is_named_by_its_position(self):
        watch = self.CORR.replace("  symbol: ρ\n", "").format(prov=PROV)
        self.make(watch)
        fit = json.dumps({"corr": [[1.0, 0.1, 0.2], [0.1, 1.0, -0.95], [0.2, -0.95, 1.0]], "corr_unc": [[0.0, 0.01, 0.01], [0.01, 0.0, 0.01], [0.01, 0.01, 0.0]]})
        _, card, _ = self.iteration("it1", {"fit.json": fit})
        self.assertEqual(self.rows(card)["corr"]["detail"], "expectation: element [1,2] = -0.95 (|x| = 0.95) > 0.9 (off-diagonal bound)")


class BaselineMarkerTests(Mini):
    WATCH = (p("same") + p("moved") + p("nosig", sig=None) + p("w", exp="{kind: watch}", sig="{nsigma: 3}") + p("gone", how_file="k.json"))

    def run_iterations(self):
        self.make(self.WATCH)
        k = json.dumps({"gone": {"value": 5.0, "unc": 0.1}})
        self.iteration("it1", {"m.json": mj(same=5.0, moved=5.0, nosig=5.0, w=5.0), "k.json": k})
        _, c2, _ = self.iteration("it2", {"m.json": mj(same=5.0, moved=5.0, nosig=5.0, w=5.0), "k.json": k})
        iterations.lock_baseline(self.project, "it1")
        _, c3, md3 = self.iteration("it3", {"m.json": mj(same=5.05, moved=8.0, nosig=8.0, w=9.0), "k.json": None})
        return c2, c3, md3

    def test_equal_differs_and_no_marker(self):
        c2, c3, md3 = self.run_iterations()
        r2, r3 = self.rows(c2), self.rows(c3)
        # no baseline yet at it2: the cell is a dash, without a marker
        self.assertEqual({r["baseline"] for r in c2["parameters"]}, {"—"})
        self.assertEqual({r["baseline_marker"] for r in c2["parameters"]}, {None})
        # it3, baseline it1
        self.assertEqual(r3["same"]["baseline_marker"], "=")  # 5 against 5.05, 0.35 sigma
        self.assertEqual(r3["moved"]["baseline_marker"], "≠")  # 5 against 8
        self.assertEqual(r3["w"]["baseline_marker"], "≠")  # a watch kind with a significance rule still gets a marker
        self.assertIsNone(r3["nosig"]["baseline_marker"])  # no rule, no marker
        self.assertEqual((r3["nosig"]["baseline"], r3["nosig"]["verdict"]), ("5 ± 0.1", "watch"))
        self.assertIsNone(r3["gone"]["baseline_marker"])  # no value now, no marker; the baseline value is still shown
        self.assertEqual(r3["gone"]["baseline"], "5 ± 0.1")
        cells = table(md3)
        self.assertEqual([cells[pid][3] for pid in ("same", "moved", "nosig", "w", "gone")],
                         ["5 ± 0.1 =", "5 ± 0.1 ≠", "5 ± 0.1", "5 ± 0.1 ≠", "5 ± 0.1"])

    def test_the_marker_is_computed_from_the_two_stored_values(self):
        # the baseline value comes from the baseline's snapshot, whatever happened in between
        self.make(p("a"))
        self.iteration("it1", {"m.json": mj(a=5.0)})
        iterations.lock_baseline(self.project, "it1")
        markers = []
        for i, v in enumerate((9.0, 5.0, 5.01), start=2):
            _, card, _ = self.iteration(f"it{i}", {"m.json": mj(a=v)})
            markers.append(self.rows(card)["a"]["baseline_marker"])
        self.assertEqual(markers, ["≠", "=", "="])

    def test_a_rebinned_curve_has_no_marker_against_the_old_binning(self):
        root = make_rebinning_project(self.tmp)
        run = lambda *a: call_main("--project", str(root), *a)  # noqa: E731
        write_file(root / "spec.csv", spec_csv(10))
        self.assertEqual(run("iter", "open", "ten bins", "--id", "it1")[0], 0)
        self.assertEqual(run("build")[0], 0)
        self.assertEqual(run("iter", "close", "--reason", "r")[0], 0)
        self.assertEqual(run("lock-baseline", "it1")[0], 0)
        write_file(root / "spec.csv", spec_csv(20))
        self.assertEqual(run("iter", "open", "twenty bins", "--id", "it2")[0], 0)
        self.assertEqual(run("build")[0], 2)  # compare_failed
        row = {r["id"]: r for r in json.loads((root / "viz" / "out" / "scorecard.json").read_text())["parameters"]}["spectrum"]
        self.assertEqual((row["baseline"], row["baseline_marker"]), ("curve[10 bins]", None))


class HeaderTests(Mini):
    def test_targets_outcome_and_the_eye_summary(self):
        self.make(p("t1") + p("t2", exp=f"{{kind: reference, ref: 5, tolerance: {{abs: 2}}, {PROV}}}") + p("other"))
        self.iteration("it1", {"m.json": mj(t1=5.0, t2=5.0, other=5.0)})
        res, card, md = self.iteration("it2", {"m.json": mj(t1=5.0, t2=6.0, other=11.0)}, targets=["t2", "t1"], close=False,
                                       eye_after=[("t1", "worse", "user (test)"), ("t2", "improved", "agent (test)"), ("other", "worse", "agent (test)")])
        h = card["header"]
        no_prediction = {"prediction": None, "outcome": "no prediction", "note": None}
        self.assertEqual(h["targets_outcome"], [{"param": "t2", "verdict": "worse", **no_prediction}, {"param": "t1", "verdict": "as_expected", **no_prediction}])
        self.assertIn("- **targets:** t2: worse, t1: as_expected", md)
        self.assertEqual(h["eye_summary"], {"count": 3, "by": [{"name": "user (test)", "count": 1}, {"name": "agent (test)", "count": 2}]})
        self.assertIn("- Eye verdicts recorded for this iteration: 3 (by user (test), agent (test) ×2)", md)
        self.assertEqual(h["disagreements"], 3)  # t1 as_expected vs worse, t2 worse vs improved, other unexpected vs worse

    def test_none_declared_and_none_recorded(self):
        self.make(p("a"))
        _, card, md = self.iteration("it1", {"m.json": mj(a=5.0)})
        self.assertEqual(card["header"]["targets_outcome"], [])
        self.assertIn("- **targets:** none declared: side effects cannot be judged", md)
        self.assertEqual(card["header"]["eye_summary"], {"count": 0, "by": []})
        self.assertIn("- Eye verdicts recorded for this iteration: none recorded", md)

    def test_the_reproducibility_warning(self):
        self.make(p("a"))
        _, c1, md1 = self.iteration("it1", {"m.json": mj(a=5.0)}, config="same")
        self.assertIsNone(c1["header"]["reproducibility_warning"])
        self.assertNotIn("This iteration did not reproduce", md1)
        _, c2, md2 = self.iteration("it2", {"m.json": mj(a=6.0)}, config="same")  # the same config, code and inputs, a different result
        warning = "This iteration did not reproduce it1: treat its values with caution until the cause is found."
        self.assertEqual(c2["header"]["reproducibility_warning"], warning)
        self.assertEqual(self.rows(c2)["a"]["reason"], "non_reproducible")
        self.assertIn("> **Warning:** " + warning, md2)
        self.assertLess(md2.index(warning), md2.index("- **project:**"))  # it is the first thing after the title
        _, c3, md3 = self.iteration("it3", {"m.json": mj(a=6.0)}, config="other")
        self.assertIsNone(c3["header"]["reproducibility_warning"])
        self.assertNotIn("This iteration did not reproduce", md3)

    def test_the_trend_window(self):
        self.make(p("a"))
        cards = []
        for i in range(1, 14):
            _, card, md = self.iteration(f"it{i}", {"m.json": mj(a=5.0 + (i % 3) * 0.01)})
            cards.append((card, md))
        first, md1 = cards[0]
        self.assertEqual(first["header"]["trend_window"], {"first": "it1", "last": "it1", "iterations": ["it1"]})
        self.assertIn("- **trend window:** Trend covers it1 … it1, oldest → newest", md1)
        c3, md3 = cards[2]
        self.assertIn("Trend covers it1 … it3, oldest → newest", md3)
        self.assertEqual(len(self.rows(c3)["a"]["trend"]), 3)
        c13, md13 = cards[12]
        w = c13["header"]["trend_window"]
        self.assertEqual((w["first"], w["last"], len(w["iterations"])), ("it2", "it13", 12))  # at most 12 iterations
        self.assertIn("Trend covers it2 … it13, oldest → newest", md13)
        self.assertEqual(len(self.rows(c13)["a"]["trend"]), 12)
        self.assertEqual(len(self.rows(c13)["a"]["trend_text"]), 12)


class LegendTests(Mini):
    def test_the_legend_is_fixed_short_and_covers_the_notation(self):
        self.make(p("a"))
        _, card, md = self.iteration("it1", {"m.json": mj(a=5.0)})
        section = md.split("## How to read this scorecard")[1]
        lines = ["## How to read this scorecard"] + section.splitlines()
        lines = [l for l in lines if l.strip() or l.startswith("##")]
        self.assertLessEqual(len(lines) - 1, 15)  # at most 15 lines (the heading apart: 8)
        self.assertEqual(card["legend"], scorecard.LEGEND)
        self.assertTrue(md.rstrip().endswith(scorecard.LEGEND[-1]))
        text = "\n".join(scorecard.LEGEND)
        for needle in ("unexpected", "worse", "improved", "as_expected", "unchanged", "watch", "unknown",  # the verdict vocabulary
                       "previous iteration", "Baseline", "reference only", "distance", "change",  # what is compared with what
                       "d ≤ 1", "within ⇔",  # d
                       "band [lo, hi]", "ref", "bound", "is better", "consistent across",  # the Expected notation
                       "nsigma k", "abs a", "rel r", "any_change", "ks|ad",  # the significance notations
                       "`—` = none recorded", "disagreement",  # the Eye column
                       "own minimum and maximum", "`·` = no value", "`▄` = constant", "oldest → newest", "12"):  # the Trend
            self.assertIn(needle, text, needle)

    def test_the_legend_is_the_same_in_every_scorecard(self):
        self.make(p("a"))
        _, c1, md1 = self.iteration("it1", {"m.json": mj(a=5.0)})
        _, c2, md2 = self.iteration("it2", {"m.json": mj(a=11.0)})
        self.assertEqual(md1.split("## How to read this scorecard")[1], md2.split("## How to read this scorecard")[1])
        self.assertEqual(c1["legend"], c2["legend"])


class MarkdownJsonAgreement(ScoreCase):
    """Every addition of 1-11 is in scorecard.json as well, with the same content as the markdown."""

    def test_the_new_fields_agree(self):
        self.build("it1")
        self.build("it2", targets=["b", "c", "d"])
        iterations.lock_baseline(self.project, "it1")
        self.build("it3", targets=["f"], close=False)
        eye.add_eye(self.project, self.watch, "g", "worse", "user (test)")
        res, card = self.rebuild("it3")
        md = self.md()
        js = json.loads((self.project.out_dir / "scorecard.json").read_text(encoding="utf-8"))
        self.assertEqual(js, json.loads(io.dumps_json(card)))
        h = js["header"]
        # header lines
        self.assertIn(f"- **targets:** {', '.join(t['param'] + ': ' + t['verdict'] for t in h['targets_outcome'])}", md)
        who = ", ".join(b["name"] for b in h["eye_summary"]["by"])
        self.assertIn(f"- Eye verdicts recorded for this iteration: {h['eye_summary']['count']} (by {who})", md)
        self.assertIn(f"Trend covers {h['trend_window']['first']} … {h['trend_window']['last']}, oldest → newest", md)
        self.assertEqual(h["reproducibility_warning"], None)
        # attention: classes and since
        lines = attention_lines(md)
        self.assertEqual(list(lines), js["attention"])
        for row in js["parameters"]:
            self.assertEqual(row["attention"] is not None, row["id"] in js["attention"])
            self.assertEqual(row["rank"] <= 4, row["id"] in js["attention"])
            if row["still_outside"]:
                self.assertIn(f"outside its expectation {scorecard.since_text(row)}", lines[row["id"]])
        # table cells: baseline with its marker, hint
        cells = table(md)
        for row in js["parameters"]:
            expected_base = row["baseline"] + (f" {row['baseline_marker']}" if row["baseline_marker"] else "")
            self.assertEqual(cells[row["id"]][3].replace("\\|", "|"), expected_base)
            self.assertEqual(cells[row["id"]][11], row["hint"] or "")
        # the legend
        self.assertEqual(js["legend"], scorecard.LEGEND)
        self.assertIn("## How to read this scorecard\n\n" + "\n".join(scorecard.LEGEND), md)


if __name__ == "__main__":
    unittest.main()
