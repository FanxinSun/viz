"""Step 3-0: the items carried from steps 1 and 2 (C5 to C10).

C5 predictions, C6 the time-free snapshot digest, C7 colours, C8 history at close, C9 watch and unknown against the eye,
C10 residuals in the F1R cards.
"""

import json
import os
import re
import unittest
from unittest import mock

from common import TempCase, call_main, load_all, make_project, write_file

from test_scorecard import PROV, p
from test_scorecard_reading import Mini, mj
from vizkit import iterations
from vizkit import predictions as predictions_mod
from vizkit.errors import Refused
from vizkit.figures import FigureSpec
from vizkit.figures.context import build_context
from vizkit.figures.render import render_figures
from vizkit.forms.base import Change


def change(significant, direction=None):
    return Change(significant=significant, statistic=4.0, stat_kind="z", direction=direction, detail="test")


# ----------------------------------------------------------------------------------------------------------------------
# C5

class ParseAndValidateTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(predictions_mod.parse("a:higher, b:lower,c:closer,d:unchanged"),
                         {"a": "higher", "b": "lower", "c": "closer", "d": "unchanged"})
        self.assertEqual(predictions_mod.parse(None), {})
        self.assertEqual(predictions_mod.parse(""), {})

    def test_malformed_and_duplicate_items_are_refused(self):
        for bad in ("a", "a:", ":higher", "a:b:c", "a:higher,a:lower"):
            with self.assertRaises(Refused, msg=bad):
                predictions_mod.parse(bad)

    def test_validate_wants_a_target_a_known_kind_and_a_scalar_for_higher_and_lower(self):
        class Param:
            def __init__(self, form_name):
                self.form_name = form_name

        class Watch:
            by_id = {"s": Param("scalar"), "c": Param("curve")}

        self.assertEqual(predictions_mod.validate({"s": "higher", "c": "closer"}, ["c", "s"], Watch), {"c": "closer", "s": "higher"})
        with self.assertRaisesRegex(Refused, "needs 'c' among the targets"):
            predictions_mod.validate({"c": "closer"}, ["s"], Watch)
        with self.assertRaisesRegex(Refused, "the kind must be one of"):
            predictions_mod.validate({"s": "up"}, ["s"], Watch)
        with self.assertRaisesRegex(Refused, "higher and lower are for scalars; 'c' is a curve"):
            predictions_mod.validate({"c": "lower"}, ["c"], Watch)
        for kind in ("closer", "farther", "unchanged", "any"):
            self.assertEqual(predictions_mod.validate({"c": kind}, ["c"], Watch), {"c": kind})


class OutcomeRuleTests(unittest.TestCase):
    """Each rule of 3-0, with the case it names and the case next to it."""

    def label(self, kind, ch, d_now=None, d_prev=None):
        return predictions_mod.outcome(kind, ch, d_now, d_prev)[0]

    def test_higher_and_lower(self):
        self.assertEqual(self.label("higher", change(True, +1)), "as predicted")
        self.assertEqual(self.label("higher", change(True, -1)), "against prediction")
        self.assertEqual(self.label("higher", change(False, +1)), "not significant")
        self.assertEqual(self.label("lower", change(True, -1)), "as predicted")
        self.assertEqual(self.label("lower", change(True, +1)), "against prediction")
        self.assertEqual(self.label("lower", change(False, -1)), "not significant")

    def test_closer_and_farther_use_the_distance(self):
        self.assertEqual(self.label("closer", change(True), 0.5, 2.0), "as predicted")
        self.assertEqual(self.label("closer", change(True), 2.0, 0.5), "against prediction")
        self.assertEqual(self.label("closer", change(False), 0.5, 2.0), "not significant")
        self.assertEqual(self.label("farther", change(True), 2.0, 0.5), "as predicted")
        self.assertEqual(self.label("farther", change(True), 0.5, 2.0), "against prediction")
        self.assertEqual(self.label("farther", change(False), 2.0, 0.5), "not significant")
        self.assertEqual(self.label("closer", change(True), 1.0, float("inf")), "as predicted")  # infinitely far before

    def test_unchanged_and_any(self):
        self.assertEqual(self.label("unchanged", change(False)), "as predicted")
        self.assertEqual(self.label("unchanged", change(True, +1)), "against prediction")
        self.assertEqual(self.label("any", change(True, -1)), "as predicted")
        self.assertEqual(self.label("any", change(False)), "not significant")

    def test_no_prediction(self):
        self.assertEqual(predictions_mod.outcome(None, change(True, +1), 1.0, 2.0), ("no prediction", None))

    def test_where_nothing_could_be_tested_the_label_is_not_judged_with_its_reason(self):
        label, note = predictions_mod.outcome("higher", None, None, None)
        self.assertEqual(label, "not judged")
        self.assertIn("no change was computed", note)
        self.assertEqual(self.label("unchanged", None), "not judged")
        self.assertEqual(self.label("any", None), "not judged")
        label, note = predictions_mod.outcome("closer", change(True), None, 1.0)
        self.assertEqual((label, "distance" in note), ("not judged", True))
        label, note = predictions_mod.outcome("closer", change(True), 1.0, 1.0)
        self.assertEqual((label, "did not move" in note), ("not judged", True))
        self.assertEqual(self.label("higher", change(True, 0)), "not judged")  # a significant change without a sign


REFERENCE = f"{{kind: reference, ref: 5, tolerance: {{abs: 2}}, {PROV}}}"


class ScorecardOutcomeTests(Mini):
    def project_with_five_scalars(self):
        self.make(p("up") + p("down") + p("flat") + p("near", exp=REFERENCE) + p("far", exp=REFERENCE) + p("other"))
        self.iteration("it1", {"m.json": mj(up=5.0, down=5.0, flat=5.0, near=8.0, far=5.0, other=5.0)})

    def test_the_header_shows_each_target_with_its_verdict_and_its_outcome(self):
        self.project_with_five_scalars()
        # it2: up rises, down rises (against its prediction), flat is flat, near moves toward 5, far moves away, other has no prediction
        _, card, md = self.iteration("it2", {"m.json": mj(up=6.0, down=6.0, flat=5.0, near=6.0, far=8.0, other=5.0)},
                                      targets=["up", "down", "flat", "near", "far", "other"],
                                      predictions={"up": "higher", "down": "lower", "flat": "unchanged", "near": "closer", "far": "farther"})
        out = {t["param"]: t for t in card["header"]["targets_outcome"]}
        self.assertEqual({k: (v["prediction"], v["outcome"]) for k, v in out.items()},
                         {"up": ("higher", "as predicted"), "down": ("lower", "against prediction"), "flat": ("unchanged", "as predicted"),
                          "near": ("closer", "as predicted"), "far": ("farther", "as predicted"), "other": (None, "no prediction")})
        line = next(l for l in md.splitlines() if l.startswith("- **targets:**"))
        self.assertIn("up: ", line)
        self.assertIn("— as predicted [higher]", line)
        self.assertIn("down: worse — against prediction [lower]", line)  # the verdict is the engine's, the outcome is the prediction's
        self.assertIn("other: ", line)
        self.assertIn("— no prediction", line)
        self.assertNotIn("[None]", line)
        self.assertTrue(any(l.startswith("- **Targets' outcome:**") for l in card["legend"]))
        self.assertTrue(any(l.startswith("- **Targets' outcome:**") for l in md.splitlines()))

    def test_a_not_significant_change_is_said_so(self):
        self.project_with_five_scalars()
        _, card, md = self.iteration("it2", {"m.json": mj(up=5.0, down=5.0, flat=5.0, near=8.0, far=5.0, other=5.0)},
                                      targets=["up", "near"], predictions={"up": "higher", "near": "closer"})
        self.assertEqual([(t["param"], t["outcome"]) for t in card["header"]["targets_outcome"]], [("up", "not significant"), ("near", "not significant")])

    def test_the_first_iteration_has_no_change_and_is_not_judged(self):
        self.make(p("up"))
        _, card, _ = self.iteration("it1", {"m.json": mj(up=5.0)}, targets=["up"], predictions={"up": "higher"}, close=False)
        t = card["header"]["targets_outcome"][0]
        self.assertEqual((t["outcome"], "no change was computed" in t["note"]), ("not judged", True))

    def test_a_prediction_never_changes_a_verdict(self):
        data = {"m.json": mj(up=6.0, down=6.0, flat=5.0, near=6.0, far=8.0, other=5.0)}
        targets = ["up", "down", "flat", "near", "far"]
        self.project_with_five_scalars()
        _, plain, _ = self.iteration("it2", data, targets=targets)
        self.make(p("up") + p("down") + p("flat") + p("near", exp=REFERENCE) + p("far", exp=REFERENCE) + p("other"), name="mini2")
        self.iteration("it1", {"m.json": mj(up=5.0, down=5.0, flat=5.0, near=8.0, far=5.0, other=5.0)})
        _, predicted, _ = self.iteration("it2", data, targets=targets, predictions={"up": "lower", "down": "higher", "flat": "any"})
        self.assertEqual([(r["id"], r["verdict"], r["reason"]) for r in plain["parameters"]],
                         [(r["id"], r["verdict"], r["reason"]) for r in predicted["parameters"]])

    def test_without_predictions_the_line_and_the_legend_are_as_before(self):
        self.project_with_five_scalars()
        _, card, md = self.iteration("it2", {"m.json": mj(up=6.0, down=5.0, flat=5.0, near=8.0, far=5.0, other=5.0)}, targets=["up", "down"])
        line = next(l for l in md.splitlines() if l.startswith("- **targets:**"))
        self.assertRegex(line, r"^- \*\*targets:\*\* up: \w+, down: \w+$")
        self.assertFalse(any(l.startswith("- **Targets' outcome:**") for l in card["legend"]))
        self.assertEqual([t["outcome"] for t in card["header"]["targets_outcome"]], ["no prediction", "no prediction"])

    def test_the_ledger_stores_predictions_only_when_there_are_some(self):
        self.project_with_five_scalars()
        records = iterations.load_iterations(self.project)
        self.assertNotIn("predictions", self.project.iterations_path.read_text())
        self.assertEqual(records[0]["predictions"], {})
        self.iteration("it2", {"m.json": mj(up=6.0, down=5.0, flat=5.0, near=8.0, far=5.0, other=5.0)}, targets=["up"], predictions={"up": "higher"})
        self.assertEqual(iterations.load_iterations(self.project)[1]["predictions"], {"up": "higher"})
        self.assertIn("predictions:\n    up: higher", self.project.iterations_path.read_text())


class PredictThroughTheCommandLineTests(TempCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-10T09:00:00"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.root = make_project(self.tmp, watch=p("a") + p("b", form="scalar"), products="- {id: m, stage: s, role: product, path: m.json, format: json}\n",
                                 files={"m.json": mj(a=5.0, b=5.0)})

    def viz(self, *args):
        return call_main("--project", str(self.root), *args)

    def test_predict_is_stored_and_a_prediction_without_a_target_is_refused(self):
        code, out, err = self.viz("iter", "open", "h", "--id", "it1", "--targets", "a,b", "--predict", "a:higher,b:unchanged")
        self.assertEqual(code, 0, err)
        project, _, _ = load_all(self.root)
        self.assertEqual(iterations.load_iterations(project)[0]["predictions"], {"a": "higher", "b": "unchanged"})
        code, out, err = self.viz("iter", "close", "--reason", "x")
        self.assertEqual(code, 1)  # not built
        self.assertEqual(self.viz("build")[0], 0)
        self.assertEqual(self.viz("iter", "close", "--reason", "x")[0], 0)
        code, out, err = self.viz("iter", "open", "h2", "--id", "it2", "--targets", "a", "--predict", "b:higher")
        self.assertEqual(code, 1)
        self.assertIn("needs 'b' among the targets", err)
        code, out, err = self.viz("iter", "open", "h2", "--id", "it2", "--targets", "a", "--predict", "a:sideways")
        self.assertEqual(code, 1)
        self.assertIn("the kind must be one of", err)
        code, out, err = self.viz("iter", "open", "h2", "--id", "it2", "--targets", "a", "--predict", "a")
        self.assertEqual(code, 1)
        self.assertIn("write it as parameter:kind", err)


# ----------------------------------------------------------------------------------------------------------------------
# C6

class SnapshotDigestTests(Mini):
    def test_the_digest_leaves_out_every_time_field_at_any_depth_and_itself(self):
        data = {"iteration": "it1", "built_at": "T1", "opened": "T3", "parameters": {"a": {"eye": [{"verdict": "x", "at": "T2"}], "value": 1}}}
        same = {**data, "built_at": "other", "opened": "o", "closed": "c", "values_sha256": "f" * 64,
                "parameters": {"a": {"eye": [{"verdict": "x", "at": "another"}], "value": 1}}}
        self.assertEqual(iterations.values_digest(data), iterations.values_digest(same))
        self.assertNotEqual(iterations.values_digest(data), iterations.values_digest({**data, "iteration": "it2"}))
        self.assertNotEqual(iterations.values_digest(data), iterations.values_digest({**data, "parameters": {"a": {"eye": [{"verdict": "y", "at": "T2"}], "value": 1}}}))
        self.assertNotEqual(iterations.values_digest(data), iterations.values_digest({**data, "parameters": {"a": {"eye": [{"verdict": "x", "at": "T2"}], "value": 2}}}))

    def test_a_snapshot_stores_the_digest_of_its_own_content(self):
        self.make(p("a"))
        self.iteration("it1", {"m.json": mj(a=5.0)}, close=False)
        path = iterations.snapshot_path(self.project, "it1")
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertRegex(data["values_sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(data["values_sha256"], iterations.values_digest(data))
        self.assertEqual(iterations.snapshot_values_sha256(path), data["values_sha256"])
        self.assertIsNone(iterations.snapshot_values_sha256(path.with_name("nothing.json")))
        record = iterations.find_record(iterations.load_iterations(self.project), "it1")
        self.assertEqual(iterations.Snapshot(self.project, record, data).values_sha256, data["values_sha256"])
        del data["values_sha256"]  # a snapshot of an earlier build has none: it is computed
        self.assertEqual(iterations.Snapshot(self.project, record, data).values_sha256, iterations.values_digest(data))

    def test_the_snapshot_records_the_hash_of_every_product(self):
        self.make(p("a"), files={"extra.json": "{}"})
        self.iteration("it1", {"m.json": mj(a=5.0)}, close=False)
        data = json.loads(iterations.snapshot_path(self.project, "it1").read_text(encoding="utf-8"))
        self.assertEqual(sorted(data["product_hashes"]), ["fjson", "m"])
        self.assertEqual(data["product_hashes"]["m"], __import__("hashlib").sha256((self.root / "m.json").read_bytes()).hexdigest())
        self.assertIsNone(data["product_hashes"]["fjson"])  # f.json is declared but not there


class IndependentRunTests(Mini):
    """Two runs of the same project in different directories, on different days, give the same trend cards (C6)."""

    def run_project(self, parent, now):
        """The project is called `proj` in both runs (its name is part of a snapshot); only the directory above it differs."""
        from test_scorecard import PRODUCTS

        with mock.patch.dict(os.environ, {"VIZ_NOW": now}):
            self.root = make_project(self.tmp / parent, "proj", watch=p("a") + p("b"), products=PRODUCTS, files={"m.json": mj(a=5.0, b=5.0)})
            self.project, self.products, self.watch = load_all(self.root)
            self.iteration("it1", {"m.json": mj(a=5.0, b=5.0)})
            res, _, _ = self.iteration("it2", {"m.json": mj(a=5.5, b=5.0)}, close=False)
            ctx = build_context(res.gathered, res.record, blind=False, results=res.results, code_digest=res.code_digest)
            out = self.root / "viz" / "out" / "figures"
            specs = [FigureSpec("F2-a", "F2", "f2_trend", ["a"]), FigureSpec("F2-panel", "F2", "f2_panel", ["a", "b"], overview=True)]
            render_figures(ctx, specs, out)
            files = {n: (out / n).read_bytes() for n in sorted(x.name for x in out.iterdir())}
            return files, json.loads(iterations.snapshot_path(self.project, "it1").read_text(encoding="utf-8")), self.root

    def test_the_cards_of_two_independent_runs_are_byte_identical(self):
        first, snap1, root1 = self.run_project("run_a", "2026-11-10T09:00:00")
        second, snap2, root2 = self.run_project("run_b", "2027-03-04T05:06:07")
        self.assertNotEqual(root1, root2)
        self.assertNotEqual(snap1["built_at"], snap2["built_at"])  # the snapshots differ in their time (so the test is not vacuous) ...
        self.assertEqual(snap1["values_sha256"], snap2["values_sha256"])  # ... and not in their values
        self.assertEqual(sorted(first), sorted(second))
        self.assertEqual([n for n in first if first[n] != second[n]], [])
        card = json.loads(first["F2-a.json"])
        self.assertEqual([i for i in card["inputs"] if "values_sha256" in i], [{"path": "viz/out/snapshots/it1.json", "values_sha256": snap1["values_sha256"]}])


# ----------------------------------------------------------------------------------------------------------------------
# C9

class WatchAndUnknownAreNotComparableTests(Mini):
    """A computed verdict of `watch` or `unknown` makes no judgement the eye could disagree with."""

    def build_it2(self):
        self.make(p("w", exp="{kind: watch}", sig=None) + p("k", how_file="k.json") + p("g"))
        self.iteration("it1", {"m.json": mj(w=1.0, g=5.0), "k.json": json.dumps({"k": {"value": 5.0, "unc": 0.1}})})
        return self.iteration("it2", {"m.json": mj(w=2.0, g=5.0), "k.json": None}, close=False,
                              eye_after=[("w", "worse", "user (test)"), ("k", "as_expected", "user (test)"), ("g", "as_expected", "user (test)")])

    def test_no_disagreement_no_attention_for_it_and_no_ring(self):
        res, card, md = self.build_it2()
        rows = self.rows(card)
        self.assertEqual([(i, rows[i]["verdict"]) for i in "wkg"], [("w", "watch"), ("k", "unknown"), ("g", "as_expected")])
        self.assertEqual([rows[i]["disagreement"] for i in "wkg"], [False, False, False])
        self.assertEqual(card["header"]["disagreements"], 0)
        self.assertEqual(card["attention"], ["k"])  # k is listed because it is unknown, not because the eye disagreed
        self.assertNotIn("Eye disagrees", md)
        ctx = build_context(res.gathered, res.record, blind=False, results=res.results, code_digest=res.code_digest)
        specs = [FigureSpec(f"F2-{i}", "F2", "f2_trend", [i]) for i in "wg"] + [FigureSpec("F2-panel", "F2", "f2_panel", ["w", "k", "g"], overview=True)]
        report = render_figures(ctx, specs, self.root / "viz" / "out" / "figures")
        cards = {c["id"]: c for c in report.cards}
        for fid in ("F2-w", "F2-g", "F2-panel"):
            self.assertFalse([m for m in cards[fid]["marked"] if m["label"] == "eye disagrees"], fid)  # no ring on a watch or an agreeing row
        panel = (self.root / "viz" / "out" / "figures" / "F2-panel.csv").read_text(encoding="utf-8")
        self.assertNotIn("eye disagrees", panel)

    def test_the_eye_report_labels_them_and_agrees_over_comparable_rows_only(self):
        from vizkit import eye

        self.build_it2()
        data = eye.report_data(self.project, self.watch)
        rows = {r["param"]: r for r in data["rows"]}
        self.assertEqual({k: (v["comparable"], v["agree"]) for k, v in rows.items()}, {"w": (False, None), "k": (False, None), "g": (True, True)})
        self.assertEqual(data["observers"], {"user (test)": {"agree": 1, "total": 1, "not_compared": 2}})
        text = eye.report_text(data)
        self.assertEqual(text.count("not comparable (no computed judgement)"), 2)
        self.assertIn("  user (test): 1 of 1 agree (100%); 2 on rows with no computed judgement not compared", text)
        self.assertIn("  none\n", text)  # and so no disagreement


# ----------------------------------------------------------------------------------------------------------------------
# C8

class CloseKeepsHistoryTests(TempCase):
    """`viz iter close` checks the products, keeps the figures and the blind sheet (C8)."""

    PRODUCTS = "- {id: m, stage: measure, role: product, path: m.json, format: json}\n"

    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-10T09:00:00"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.make()

    def make(self, project_yaml=None):
        self.root = make_project(self.tmp, "proj", watch=p("a") + p("b"), products=self.PRODUCTS, project_yaml=project_yaml,
                                 files={"m.json": mj(a=5.0, b=5.0)})
        self.project, self.products, self.watch = load_all(self.root)

    def viz(self, *args):
        return call_main("--project", str(self.root), *args)

    def open_and_build(self, iid, a=5.0, *flags):
        write_file(self.root / "m.json", mj(a=a, b=5.0))
        self.assertEqual(self.viz("iter", "open", f"h {iid}", "--id", iid)[0], 0)
        self.assertEqual(self.viz("build", *flags)[0], 0)

    def live(self):
        d = self.project.figures_dir
        return {f.name: f.read_bytes() for f in sorted(d.iterdir())}

    def test_a_close_keeps_the_figures_and_the_blind_sheet(self):
        self.open_and_build("it1")
        live = self.live()
        code, out, err = self.viz("iter", "close", "--reason", "done")
        self.assertEqual((code, err), (0, ""))
        kept = self.project.history_dir / "it1" / "figures"
        names = sorted(f.name for f in kept.iterdir())
        ids = sorted({n.rsplit(".", 1)[0] for n in live})
        self.assertEqual(names, sorted(f"{i}.{e}" for i in ids for e in ("png", "csv", "json", "txt")))  # no pdf unless the project asks
        for name in names:
            self.assertEqual((kept / name).read_bytes(), live[name], name)  # a faithful copy
        self.assertIn(f"kept {len(ids)} figures (", out)
        sheet = self.project.blind_dir / "it1"
        self.assertTrue((sheet / "eye-sheet.md").is_file() and (sheet / "eye-sheet.pdf").is_file())
        self.assertEqual(sorted(f.stem for f in sheet.glob("*.json")), ids)
        self.assertIn("kept the blind sheet of it1", out)

    def test_the_next_build_replaces_the_live_figures_but_not_the_kept_ones(self):
        self.open_and_build("it1")
        self.assertEqual(self.viz("iter", "close", "--reason", "done")[0], 0)
        kept = {f.name: f.read_bytes() for f in (self.project.history_dir / "it1" / "figures").iterdir()}
        self.open_and_build("it2", a=7.0)
        self.assertNotEqual(self.live()["F2-a.csv"], kept["F2-a.csv"])  # the live figure is it2's now ...
        self.assertEqual({f.name: f.read_bytes() for f in (self.project.history_dir / "it1" / "figures").iterdir()}, kept)  # ... it1's is kept
        self.assertEqual(json.loads(kept["F2-a.json"])["iteration"], "it1")

    def test_history_formats_decide_what_is_kept(self):
        self.make(project_yaml="history_formats: [png, csv, json, txt, pdf]\n")
        self.open_and_build("it1")
        self.assertEqual(self.viz("iter", "close", "--reason", "done")[0], 0)
        kept = sorted(f.suffix for f in (self.project.history_dir / "it1" / "figures").iterdir())
        self.assertEqual(sorted(set(kept)), [".csv", ".json", ".pdf", ".png", ".txt"])
        self.make(project_yaml="history_formats: [png]\n")
        self.open_and_build("it2")
        self.assertEqual(self.viz("iter", "close", "--reason", "done")[0], 0)
        self.assertEqual({f.suffix for f in (self.project.history_dir / "it2" / "figures").iterdir()}, {".png"})

    def test_a_close_is_refused_when_the_products_changed_since_the_build(self):
        self.open_and_build("it1")
        write_file(self.root / "m.json", mj(a=9.0, b=5.0))
        code, out, err = self.viz("iter", "close", "--reason", "done")
        self.assertEqual(code, 1)
        self.assertIn("products changed since the build; build again", err)
        self.assertIn("changed: m", err)
        record = iterations.load_iterations(self.project)[0]
        self.assertIsNone(record["closed"])  # still open
        self.assertFalse(self.project.history_dir.exists() or (self.project.blind_dir / "it1").exists())
        self.assertEqual(self.viz("build")[0], 0)  # build again, as the message says ...
        self.assertEqual(self.viz("iter", "close", "--reason", "done")[0], 0)  # ... and it closes

    def test_the_check_reads_the_hashes_in_the_snapshot_and_falls_back_to_the_inputs_for_an_older_one(self):
        from vizkit import history

        self.open_and_build("it1")
        data = json.loads(iterations.snapshot_path(self.project, "it1").read_text(encoding="utf-8"))
        self.assertEqual(history.changed_products(self.project, self.products, data), [])
        write_file(self.root / "m.json", mj(a=9.0, b=5.0))
        self.assertEqual(history.changed_products(self.project, self.products, data), ["m"])
        older = {k: v for k, v in data.items() if k != "product_hashes"}  # a snapshot of a build before step 3: only the inputs are recorded
        self.assertEqual(history.changed_products(self.project, self.products, older), [])  # m is not an input: nothing to compare

    def test_viz_blind_serves_the_kept_sheet_whatever_the_products_are_now(self):
        self.open_and_build("it1")
        self.assertEqual(self.viz("iter", "close", "--reason", "done")[0], 0)
        sheet = self.project.blind_dir / "it1"
        before = {f.name: f.read_bytes() for f in sheet.iterdir()}
        write_file(self.root / "m.json", mj(a=9.0, b=5.0))  # the products moved on
        code, out, err = self.viz("blind", "--iteration", "it1")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("blind sheet of iteration it1:", out)
        self.assertIn("(kept when the iteration closed)", out)
        self.assertIn("viz/out/blind/it1/", out)
        self.assertEqual({f.name: f.read_bytes() for f in sheet.iterdir()}, before)

    def test_a_close_after_a_build_without_figures_keeps_nothing_and_says_so(self):
        self.open_and_build("it1", 5.0, "--no-figures")
        code, out, err = self.viz("iter", "close", "--reason", "done")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("note: no blind sheet was written for 'it1': no figure of it was drawn", out)
        self.assertIn("note: no figure of iteration 'it1' is in", out)
        self.assertFalse(self.project.history_dir.exists())
        self.assertFalse((self.project.blind_dir / "it1").exists())
        self.assertEqual(self.viz("blind", "--iteration", "it1")[0], 0)  # the older route still works: made now, from the unchanged products
        self.assertTrue((self.project.blind_dir / "it1" / "eye-sheet.md").is_file())

    def test_figures_of_another_iteration_are_not_kept_as_this_ones(self):
        self.open_and_build("it1")
        self.assertEqual(self.viz("iter", "close", "--reason", "done")[0], 0)
        self.open_and_build("it2", 5.0, "--no-figures")  # the figures directory still holds it1's
        self.assertEqual(self.viz("iter", "close", "--reason", "done")[0], 0)
        self.assertFalse((self.project.history_dir / "it2").exists())


if __name__ == "__main__":
    unittest.main()
