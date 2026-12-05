"""``viz primer`` (steps 6-0-3 and 6-0-4): the inventory, the draft, the checks, the figure kinds, the build. Every check has a negative case. The tests work on
copies of the synthetic project (its toy primer is the sample); nothing is written in the repository."""

from __future__ import annotations

import copy
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from common import SYNTHETIC, TempCase, call_main, forbid
from vizkit import primer
from vizkit.project import Project


def text_of(pdf: Path) -> str:
    return subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True, check=True).stdout


class ToyCase(TempCase):
    """A copy of the synthetic project in ``self.root`` with its sample primer, and helpers to change its spec."""

    def setUp(self):
        super().setUp()
        self.root = self.tmp / "proj"
        shutil.copytree(SYNTHETIC, self.root, ignore=shutil.ignore_patterns("__pycache__", "work", "out"))
        shutil.copy(Path(__file__).resolve().parent / "fixtures" / "primer.yaml", self.root / "viz" / "primer.yaml")  # step 6-0-5 moved the sample primer spec here (the commands are retired; the library stays tested)
        self.env = mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-11T09:00:00"})
        self.env.start()
        self.addCleanup(self.env.stop)

    @property
    def project(self):
        return Project(self.root).load()

    def spec(self) -> dict:
        return yaml.safe_load((self.root / "viz" / "primer.yaml").read_text(encoding="utf-8"))

    def write_spec(self, spec: dict) -> None:
        (self.root / "viz" / "primer.yaml").write_text(yaml.safe_dump(spec, sort_keys=False, allow_unicode=True), encoding="utf-8")

    def fig(self, spec: dict, fid: str) -> dict:
        return next(f for _, f in primer.figures_of(spec) if f["id"] == fid)

    def static(self, spec: dict, sealed=None) -> list:
        from vizkit.products import ProductSet, load_products

        project = self.project
        ps = ProductSet.for_project(project, load_products(project))
        return primer.static_problems(project, spec, sealed if sealed is not None else sorted(ps.sealed()), ps)

    def add_sealed_product(self):
        """A product sealed until step s6 (planned in the ledger), so that its seal is in force."""
        with (self.root / "viz" / "products.yaml").open("a", encoding="utf-8") as fh:
            fh.write("- id: hidden_counts\n  stage: measurement\n  produced_by: measure\n  role: product\n  path: hidden_counts.csv\n  format: csv\n  sealed:\n    until_step: s6\n")


class ChecksTests(ToyCase):
    def test_the_sample_spec_has_no_problem_and_its_lengths_are_within_limits(self):
        self.assertEqual(self.static(self.spec()), [])
        counts = primer.line_counts(self.spec())
        self.assertEqual(len(counts), 4 + 7)
        self.assertEqual(primer.length_problems(counts), [])
        self.assertEqual(primer.problems(self.project), [])

    def test_the_primer_is_refused_until_the_products_and_their_seals_are_declared_R3_1(self):
        from vizkit.errors import Refused

        self.assertEqual(primer.problems(self.project), [])  # the sample declares products
        (self.root / "viz" / "products.yaml").write_text("[]\n", encoding="utf-8")
        expected = ["no product is declared in viz/products.yaml: declare the products and their seals first (docs/ADOPTING.md, item 4)"]
        self.assertEqual(primer.problems(self.project), expected)
        self.assertEqual(primer.problems(self.project, measure=False), expected)
        with self.assertRaises(Refused) as cm:
            primer.build(self.project, self.tmp / "out")
        self.assertIn("declare the products and their seals first", str(cm.exception))
        self.assertFalse((self.tmp / "out").exists())  # nothing built
        # with a product declared again, the same spec is accepted (so the guard is the only thing that refused it)
        (self.root / "viz" / "products.yaml").write_text("- id: raw\n  stage: raw\n  produced_by: s0\n  role: input\n  path: raw_events.csv\n  format: csv\n", encoding="utf-8")
        self.assertEqual(primer.problems(self.project, measure=False), [])

    def test_a_project_with_no_collected_references_draws_a_primer_from_its_questions_and_ledger_fix_7(self):
        """Step 6-0-4-4 fix 7: a primer with no `sources`, made only of `tree` and `road` figures, passes the check and builds; a figure that cuts from a source still needs one."""
        spec = self.spec()
        del spec["sources"]
        spec["pages"][0]["figures"] = [{"id": "q", "kind": "tree", "root": "does the change help?", "branches": [{"if": "yes", "then": "keep it."}, {"if": "no", "then": "undo it."}],
                                        "caption": "The first question and its two answers.", "source": "the project's question list"}]
        spec["pages"][1]["figures"] = [{"id": "q2", "kind": "tree", "root": "measure it", "branches": [{"if": "inside", "then": "fine."}, {"if": "outside", "then": "look."}],
                                        "caption": "How it is read.", "source": "the project's question list"}]
        spec["pages"][2]["figures"] = [{"id": "q3", "kind": "tree", "root": "decide", "branches": [{"if": "better", "then": "adopt."}, {"if": "not", "then": "keep."}],
                                        "caption": "The decision.", "source": "the project's question list"}]
        self.write_spec(spec)
        self.assertNotIn("sources", self.spec())
        self.assertEqual(primer.problems(self.project), [])
        res = primer.build(self.project, self.tmp / "out")
        self.assertEqual(res["pages"], 4)
        # the negative case: a crop with no sources is still refused
        bad = self.spec()
        bad["pages"][0]["figures"] = [{"id": "c", "kind": "crop", "from": "nowhere", "page": 1, "box_pt": [10, 10, 100, 100], "caption": "c", "source": "s"}]
        self.write_spec(bad)
        self.assertTrue(any("'nowhere' is not an entry of sources" in p for p in primer.problems(self.project, measure=False)))

    def test_a_todo_left_in_the_spec_fails_the_check_and_is_named(self):
        spec = self.spec()
        spec["pages"][1]["lead"] = "TODO"
        self.fig(spec, "events_per_period")["caption"] = "What it shows, TODO later"
        self.assertEqual(sorted(self.static(spec)), ["pages[1].figures[0].caption: TODO is still there", "pages[1].lead: TODO is still there"])
        self.assertEqual(self.static(self.spec()), [])  # the same spec without a TODO passes

    def test_parts_in_order_and_at_most_three_figures_each(self):
        spec = self.spec()
        spec["pages"][0], spec["pages"][1] = spec["pages"][1], spec["pages"][0]
        self.assertTrue(any("not ['about', 'target', 'purpose', 'goal']" in p for p in self.static(spec)))
        spec = self.spec()
        spec["pages"].pop()
        self.assertTrue(any("not ['about'" in p for p in self.static(spec)))
        spec = self.spec()
        spec["pages"][0]["figures"].append(copy.deepcopy(spec["pages"][0]["figures"][0]) | {"id": "again"})
        self.assertTrue(any("4 figures" in p for p in self.static(spec)))
        spec = self.spec()
        spec["pages"][0]["figures"] = []
        self.assertTrue(any("0 figures" in p for p in self.static(spec)))

    def test_caption_source_and_from(self):
        spec = self.spec()
        self.fig(spec, "stations")["caption"] = " "
        self.assertIn("figure stations: no caption", self.static(spec))
        spec = self.spec()
        del self.fig(spec, "stations")["source"]
        self.assertIn("figure stations: no source", self.static(spec))
        spec = self.spec()
        self.fig(spec, "spectrum_cut")["from"] = "nowhere"
        self.assertTrue(any("'nowhere' is not an entry of sources" in p for p in self.static(spec)))
        spec = self.spec()
        self.fig(spec, "stations")["kind"] = "pie"
        self.assertTrue(any("unknown kind pie" in p for p in self.static(spec)))
        spec = self.spec()
        self.fig(spec, "stations")["id"] = "efficiency"
        self.assertTrue(any("appears twice" in p for p in self.static(spec)))

    def test_bar_series_one_value_per_group_annotate_and_totals(self):
        spec = self.spec()
        self.fig(spec, "efficiency")["series"][0]["values"] = [0.78]
        self.assertTrue(any("has 1 values for 3 groups" in p for p in self.static(spec)))
        spec = self.spec()
        self.fig(spec, "efficiency")["annotate"] = ["+1"]
        self.assertTrue(any("annotate has 1 texts for 3 groups" in p for p in self.static(spec)))
        spec = self.spec()
        self.fig(spec, "efficiency")["totals"] = {"LEP": 1}
        self.assertTrue(any("totals key 'LEP' matches no series" in p for p in self.static(spec)))
        spec = self.spec()
        self.fig(spec, "efficiency")["series"][1]["values"] = [0.76, None, 0.82]  # a gap is allowed
        self.assertEqual(self.static(spec), [])

    def test_a_sealed_product_is_never_named(self):
        self.add_sealed_product()
        spec = self.spec()
        self.fig(spec, "efficiency")["caption"] += " See hidden_counts."
        self.assertTrue(any("names the sealed product hidden_counts" in p for p in self.static(spec)))
        spec = self.spec()
        self.fig(spec, "efficiency")["id"] = "hidden_counts"
        self.assertTrue(any("sealed product hidden_counts" in p for p in self.static(spec)))
        self.assertEqual(self.static(self.spec()), [])  # the seal is in force and the sample names nothing of it
        spec = self.spec()
        spec["sources"]["toy_note"]["pdf"] = "work/hidden_counts.csv"  # a sealed product's own file as a source (products are under work/)
        self.assertTrue(any("is a file of the sealed product hidden_counts" in p for p in self.static(spec)))

    def test_nothing_under_a_forbidden_root_is_an_input(self):
        spec = self.spec()
        spec["sources"]["toy_note"]["pdf"] = str(forbid(self) / "x.pdf")
        self.assertTrue(any("vizkit-forbidden-" in p for p in self.static(spec)))

    def test_crop_pdf_box_and_labels(self):
        spec = self.spec()
        spec["sources"]["toy_note"]["pdf"] = "refs/missing.pdf"
        self.assertTrue(any("the PDF is missing" in p for p in self.static(spec)))
        spec = self.spec()
        self.fig(spec, "spectrum_cut")["box_pt"] = [45, 110, 9999, 416]
        self.assertTrue(any("is not on the page" in p for p in self.static(spec)))
        spec = self.spec()
        self.fig(spec, "spectrum_cut")["box_pt"] = [45, 110]
        self.assertTrue(any("box_pt must be" in p for p in self.static(spec)))
        spec = self.spec()
        del self.fig(spec, "spectrum_cut")["axes"]
        self.assertTrue(any("has no axes" in p for p in self.static(spec)))
        spec = self.spec()
        self.fig(spec, "spectrum_cut")["labels"] = [{"text": "x"}]
        self.assertTrue(any("neither at nor at_frac" in p for p in self.static(spec)))
        spec = self.spec()
        self.fig(spec, "spectrum_cut")["labels"] = [{"text": "x", "at_frac": {"x": 0.5, "y": 0.5}}]  # a place without axes is allowed
        del self.fig(spec, "spectrum_cut")["axes"]
        self.assertEqual(self.static(spec), [])

    def test_a_long_lead_and_a_long_caption_are_refused_as_typeset(self):
        spec = self.spec()
        spec["pages"][0]["lead"] = "word " * 400
        self.fig(spec, "stations")["caption"] = "caption " * 200
        probs = primer.length_problems(primer.line_counts(spec))
        self.assertTrue(any(p.startswith("lead:about") and "at most 5" in p for p in probs))
        self.assertTrue(any(p.startswith("caption:stations") and "at most 4" in p for p in probs))


class RoadTests(ToyCase):
    def steps(self, records):
        (self.root / "viz" / "ledger" / "steps.yaml").write_text(yaml.safe_dump(records, sort_keys=False), encoding="utf-8")

    def road(self, **over):
        spec = self.spec()
        f = self.fig(spec, "road")
        f.update(over)
        return spec, f

    def test_states_come_from_the_ledger_and_the_order_from_the_spec_R2(self):
        self.steps([{"id": "10", "title": "t", "status": "planned"}, {"id": "2a", "title": "t", "status": "blocked"}, {"id": "2", "title": "t", "status": "closed"},
                    {"id": "3", "title": "t", "status": "retired"}, {"id": "2b", "title": "t", "status": "sent_back", "parent": "2"},
                    {"id": "4", "title": "t", "status": "open"}, {"id": "5", "title": "t", "status": "running"}])
        names = {"4": "x", "2": "x", "10": "x", "2a": "x", "5": "x"}  # an order of execution that is not the order of the ids
        spec, f = self.road(names=names, decisions={}, sealed=[])
        steps = primer.road_steps(self.project, f)
        self.assertEqual([(s["n"], s["state"]) for s in steps], [("4", "now"), ("2", "done"), ("10", "not started"), ("2a", "now"), ("5", "now")])
        self.assertNotIn("3", [s["n"] for s in steps])  # retired: left out
        self.assertNotIn("2b", [s["n"] for s in steps])  # a sub-step is not a road step
        # the same names in the natural order give the natural order, with the same states
        spec, f = self.road(names={k: "x" for k in ("2", "2a", "4", "5", "10")}, decisions={}, sealed=[])
        again = primer.road_steps(self.project, f)
        self.assertEqual([s["n"] for s in again], ["2", "2a", "4", "5", "10"])
        self.assertEqual({s["n"]: s["state"] for s in again}, {s["n"]: s["state"] for s in steps})

    def test_a_spec_that_lists_s3_before_s2_draws_s3_first_with_the_ledgers_states_R2(self):
        spec, f = self.road()
        listed = {k: f["names"][k] for k in ("s0", "s1", "s3", "s2", "s4", "s5", "s6")}
        f["names"] = listed
        steps = primer.road_steps(self.project, f)
        self.assertEqual([s["n"] for s in steps], ["s0", "s1", "s3", "s2", "s4", "s5", "s6"])
        states = {s["n"]: s["state"] for s in steps}
        self.assertEqual((states["s3"], states["s2"], states["s4"], states["s6"]), ("now", "done", "now", "not started"))  # sent_back, closed, blocked, planned
        self.assertEqual(self.static(spec), [])
        out = self.tmp / "out"
        self.write_spec(spec)
        primer.build(self.project, out)
        t = text_of(out / "primer" / "road.pdf")
        self.assertLess(t.index(f["names"]["s3"]), t.index(f["names"]["s2"]))
        self.assertIn("as the spec lists the steps", (out / "primer.tex").read_text(encoding="utf-8"))

    def test_a_ledger_step_the_spec_does_not_name_comes_last_and_is_refused(self):
        spec, f = self.road()
        del f["names"]["s1"]
        steps = primer.road_steps(self.project, f)
        self.assertEqual(steps[-1]["n"], "s1")
        self.assertEqual(steps[-1]["name"], "")
        self.assertTrue(any("step s1 has no plain name" in p for p in self.static(spec)))

    def test_a_name_for_a_retired_step_or_a_sub_step_is_refused(self):
        self.steps([{"id": "a", "title": "t", "status": "closed"}, {"id": "b", "title": "t", "status": "retired"}, {"id": "a1", "title": "t", "status": "open", "parent": "a"}])
        spec, f = self.road(names={"a": "x", "b": "x", "a1": "x"}, decisions={}, sealed=[], note_at=None)
        probs = self.static(spec)
        self.assertTrue(any("names 'b', which is a sub-step or a retired step" in p for p in probs))
        self.assertTrue(any("names 'a1', which is a sub-step or a retired step" in p for p in probs))
        spec, f = self.road(names={"a": "x"}, decisions={}, sealed=[], note_at=None)
        self.assertEqual(self.static(spec), [])

    def test_a_sealed_step_is_drawn_sealed_whatever_its_state(self):
        spec, f = self.road(sealed=["s6"])
        steps = primer.road_steps(self.project, f)
        self.assertTrue(next(s for s in steps if s["n"] == "s6")["sealed"])
        self.assertFalse(next(s for s in steps if s["n"] == "s0")["sealed"])

    def test_a_step_without_a_plain_name_or_a_name_for_no_step_is_refused(self):
        spec, f = self.road()
        del f["names"]["s2"]
        self.assertTrue(any("step s2 has no plain name" in p for p in self.static(spec)))
        spec, f = self.road()
        f["names"]["nope"] = "x"
        self.assertTrue(any("names 'nope', which is not a step of the steps ledger" in p for p in self.static(spec)))
        spec, f = self.road(sealed=["nope"])
        self.assertTrue(any("sealed names 'nope'" in p for p in self.static(spec)))
        spec, f = self.road(note_at="nope")
        self.assertTrue(any("note_at 'nope' is not a step of the road" in p for p in self.static(spec)))
        spec, f = self.road()
        self.assertEqual(self.static(spec), [])

    def test_an_explicit_list_needs_a_known_state_and_an_empty_ledger_is_no_road(self):
        spec, f = self.road(steps=[{"n": "1", "name": "first", "state": "finished"}], note_at=None)
        self.assertTrue(any("state 'finished' is none of" in p for p in self.static(spec)))
        spec, f = self.road(steps=[{"n": "1", "name": "first", "state": "done"}], note_at=None)
        self.assertEqual(self.static(spec), [])
        spec, f = self.road()
        self.steps([])
        self.assertTrue(any("the road has no steps" in p for p in self.static(spec)))

    def test_the_build_reads_the_ledger_each_time(self):
        out = self.tmp / "out"
        primer.build(self.project, out)
        before = text_of(out / "primer" / "road.pdf")
        records = yaml.safe_load((self.root / "viz" / "ledger" / "steps.yaml").read_text(encoding="utf-8"))
        for r in records:
            r["status"] = "closed"
        self.steps(records)
        primer.build(self.project, out)
        after = text_of(out / "primer" / "road.pdf")
        self.assertIn("not started", before)
        self.assertGreater(after.count("done"), before.count("done"))  # the closed steps now say done
        self.assertEqual(after.count("not started"), 1)  # only the legend still has the words


class InventoryTests(ToyCase):
    def test_inventory_lists_pdfs_captions_and_hepdata_and_only_reads(self):
        refs, hep = self.root / "docs", self.tmp / "hep"
        hep.mkdir()
        (hep / "t1.json").write_text('{"name": "Table 1", "description": "a toy table"}', encoding="utf-8")
        (hep / "t2.csv").write_text("a,b\n1,2\n", encoding="utf-8")
        before = sorted((p.name, p.stat().st_mtime_ns, p.stat().st_size) for p in refs.iterdir())
        res = primer.inventory(self.project, refs, hep)
        self.assertEqual((res["pdfs"], res["read"], res["captions"], res["hepdata"], res["problems"]), (1, 1, 5, 2, []))  # step 6-0-5 grew the toy note to two pages: five captions (it was three)
        self.assertEqual(before, sorted((p.name, p.stat().st_mtime_ns, p.stat().st_size) for p in refs.iterdir()))  # the references were only read
        d = self.root / "viz" / "primer" / "inventory"
        files = (d / "synthetic-files.tsv").read_text(encoding="utf-8").split("\n")
        self.assertTrue(files[1].startswith("toy-reference.pdf\t") and len(files[1].split("\t")[1]) == 64 and files[1].split("\t")[2] == "2")  # two pages since step 6-0-5 (it was one)
        caps = (d / "synthetic-captions.tsv").read_text(encoding="utf-8")
        self.assertIn("\t1\tfigure\t1\t", caps)
        self.assertIn("\t1\ttable\tI\t", caps)
        self.assertIn("\t1\ttable\tII\t", caps)
        hepdata = (d / "synthetic-hepdata.tsv").read_text(encoding="utf-8")
        self.assertIn("t1.json\t", hepdata)
        self.assertIn("Table 1", hepdata)

    def test_an_unreadable_pdf_is_a_problem_and_never_hidden(self):
        refs = self.tmp / "badrefs"
        refs.mkdir()
        (refs / "broken.pdf").write_bytes(b"not a pdf")
        res = primer.inventory(self.project, refs)
        self.assertEqual((res["pdfs"], res["read"]), (1, 0))
        self.assertEqual(len(res["problems"]), 1)
        self.assertTrue(res["problems"][0].startswith("broken.pdf\t"))
        self.assertIn("broken.pdf", (self.root / "viz" / "primer" / "inventory" / "synthetic-problems.txt").read_text(encoding="utf-8"))

    def test_a_relative_folder_is_also_tried_from_the_projects_root_R5(self):
        from vizkit.errors import Refused

        cwd = os.getcwd()
        os.chdir(self.tmp)  # not the project, and it has no docs/
        try:
            self.assertFalse((self.tmp / "docs").exists())
            res = primer.inventory(self.project, "docs")  # a relative folder, tried from the current directory, then from the project's root
            self.assertEqual((res["pdfs"], res["read"], res["captions"]), (1, 1, 5))  # five captions since step 6-0-5 (it was three)
            self.assertTrue((self.root / "viz" / "primer" / "inventory" / "synthetic-files.tsv").is_file())
            (self.tmp / "hep").mkdir()
            (self.tmp / "hep" / "a.json").write_text('{"name": "n"}', encoding="utf-8")
            res = primer.inventory(self.project, "docs", "hep")  # --hepdata relative to the current directory wins when it exists there
            self.assertEqual((res["pdfs"], res["hepdata"]), (1, 1))
            (self.root / "hep2").mkdir()
            (self.root / "hep2" / "b.json").write_text('{"name": "n"}', encoding="utf-8")
            res = primer.inventory(self.project, "docs", "hep2")  # and from the project's root when it does not
            self.assertEqual(res["hepdata"], 1)
            # neither exists: the error names both paths
            with self.assertRaises(Refused) as cm0:
                primer.inventory(self.project, "nowhere")
            self.assertIn(str(self.tmp / "nowhere"), str(cm0.exception))
            self.assertIn(str(self.root / "nowhere"), str(cm0.exception))
            with self.assertRaises(Refused) as cm:
                primer.inventory(self.project, str(self.tmp / "absent"))
            self.assertEqual(str(cm.exception).count(str(self.tmp / "absent")), 1)  # an absolute path is named once
        finally:
            os.chdir(cwd)

    def test_missing_folders_and_forbidden_roots_are_refused(self):
        from vizkit.errors import Refused, VizError

        with self.assertRaises(Refused):
            primer.inventory(self.project, self.tmp / "nope")
        with self.assertRaises(Refused):
            primer.inventory(self.project, self.root / "docs", self.tmp / "nope")
        with self.assertRaises(VizError):
            primer.inventory(self.project, forbid(self))


class DraftTests(ToyCase):
    def test_draft_writes_a_skeleton_with_the_road_and_the_check_lists_every_todo(self):
        (self.root / "viz" / "primer.yaml").unlink()
        primer.inventory(self.project, self.root / "docs")
        path = primer.draft(self.project)
        spec = yaml.safe_load(path.read_text(encoding="utf-8"))
        self.assertEqual([p["id"] for p in spec["pages"]], list(primer.PARTS))
        self.assertEqual(spec["sources"]["toy_reference"]["pdf"], "docs/toy-reference.pdf")  # from the inventory
        road = self.fig(spec, "road")
        self.assertEqual(road["steps"], "ledger")
        self.assertEqual(sorted(road["names"]), ["s0", "s1", "s2", "s3", "s4", "s5", "s6"])  # the steps of the ledger, none invented
        self.assertEqual(list(road["names"]), ["s0", "s1", "s2", "s3", "s4", "s5", "s6"])  # the natural order of the ids, to be changed to the order of execution
        self.assertIn("# in the project's order of execution; change the order if it differs\n    names:", path.read_text(encoding="utf-8"))
        probs = primer.problems(self.project, spec, measure=False)
        self.assertTrue(probs and all(p.endswith("TODO is still there") for p in probs))
        self.assertIn("pages[0].heading: TODO is still there", probs)

    def test_draft_never_overwrites(self):
        from vizkit.errors import Refused

        before = (self.root / "viz" / "primer.yaml").read_text(encoding="utf-8")
        with self.assertRaises(Refused) as cm:
            primer.draft(self.project)
        self.assertIn("never overwrites", str(cm.exception))
        self.assertEqual(before, (self.root / "viz" / "primer.yaml").read_text(encoding="utf-8"))


class KindsTests(TempCase):
    """Each figure kind renders to a PDF whose text shows the spec's words and numbers."""

    def draw(self, fn, *args):
        out = self.tmp / "fig.pdf"
        fn(*args, out)
        self.assertTrue(out.is_file() and out.stat().st_size > 500)
        return text_of(out)

    def test_ring(self):
        f = {"detectors": ["AA", "BB", "CC", "DD"], "marks": {"AA": "found here", "BB": "tested here"}}
        t = self.draw(primer.draw_ring, f, 86, 85)
        for w in ("AA", "BB", "CC", "DD", "found here", "tested here"):
            self.assertIn(w, t)
        # Five subsystems in both ring and barrel layouts render every subsystem without silent drop
        f5 = {"detectors": ["Beam", "VXD", "CDC", "CRID", "LAC"], "marks": {"Beam": "axis", "LAC": "calorimeter"}}
        for mode in ("ring", "barrel"):
            t5 = self.draw(primer.draw_ring, {**f5, "layout": mode}, 86, 75)
            for w in ("Beam", "VXD", "CDC", "CRID", "LAC", "axis", "calorimeter"):
                self.assertIn(w, t5, (mode, w))

    def test_bars_values_gap_annotation_and_totals(self):
        f = {"ylabel": "events", "groups": ["g1", "g2", "g3"], "series": [{"name": "one", "values": [1.5, 20, 33]}, {"name": "two", "values": [2.5, None, 44]}],
             "annotate": ["+1", "+2", "+3"], "totals": {"one": 54.5}}
        t = self.draw(primer.draw_bars, f, 120, 60)
        for w in ("1.5", "20", "33", "2.5", "44", "+1", "+3", "total 54.5", "g2", "events"):
            self.assertIn(w, t)
        self.assertNotIn("None", t)

    def test_ruler(self):
        f = {"axis": "sig", "range": [0, 6], "lines": [{"at": 3, "text": "first line"}, {"at": 5, "text": "second line"}],
             "spans": [{"from": 4.7, "to": 5.5, "text": "span one"}, {"from": 3.1, "to": 4.0, "text": "span two"}]}
        t = self.draw(primer.draw_ruler, f, 86, 80)
        for w in ("first line", "second line", "span one", "4.7 to 5.5", "span two", "sig"):
            self.assertIn(w, t)

    def test_tree(self):
        f = {"root": "open it once", "branches": [{"if": "yes", "then": "do this"}, {"if": "no", "then": "do that"}]}
        t = self.draw(primer.draw_tree, f, 178, 42)
        for w in ("open it once", "if yes", "then do this", "if no", "then do that"):
            self.assertIn(w, t)

    def test_road_states_carry_words_not_colour_alone(self):
        f = {"as_of": "2026-11-24", "note_now": "waiting", "note_always": "D2 runs along"}
        steps = [{"n": "0", "name": "first", "state": "done", "sealed": False, "decisions": ["D2"]},
                 {"n": "1", "name": "second", "state": "now", "sealed": False, "decisions": []},
                 {"n": "2", "name": "third", "state": "not started", "sealed": True, "decisions": ["D7"]},
                 {"n": "3", "name": "fourth", "state": "not started", "sealed": False, "decisions": []}]
        t = self.draw(primer.draw_road, f, steps, 178, 100)
        for w in ("first", "second", "third", "fourth", "D2", "D7", "done", "now", "not started", "sealed", "waiting", "as of 2026-11-24", "D2 runs along"):
            self.assertIn(w, t)

    def test_road_note_is_under_one_step_only(self):
        f = {"as_of": "x", "note_now": "waiting for a ruling", "note_always": "a"}
        steps = [{"n": str(i), "name": f"step {i}", "state": "now", "sealed": False, "decisions": []} for i in range(3)]
        self.assertEqual(self.draw(primer.draw_road, f, steps, 178, 100).count("waiting for a ruling"), 1)
        f["note_at"] = "2"
        self.assertEqual(self.draw(primer.draw_road, f, steps, 178, 100).count("waiting for a ruling"), 1)


class CropTests(ToyCase):
    """The crop and the place of the labels, against the synthetic reference page whose plot frame is at a known place."""

    PLOT = (0.15, 0.52, 0.70, 0.30)  # make_toy_reference.py

    def frame_want(self, box):
        k = primer.CROP_DPI / 72.0
        left, bottom, width, height = self.PLOT
        return (((left * 612) - box[0]) * k, ((left + width) * 612 - box[0]) * k, ((1 - bottom - height) * 792 - box[1]) * k, ((1 - bottom) * 792 - box[1]) * k)

    def test_frame_is_found_and_labels_land_on_the_plots_own_axes(self):
        spec = self.spec()
        f = self.fig(spec, "spectrum_cut")
        arr, frame = primer.render_crop(self.project, spec, f, self.tmp)
        want = self.frame_want(f["box_pt"])
        for got, w in zip(frame, want):
            self.assertAlmostEqual(got, w, delta=3.0)
        x, y = primer.label_position(frame, {"x": 5, "y": 50}, f["axes"])  # the middle of both axes
        self.assertAlmostEqual(x, (want[0] + want[1]) / 2, delta=3.0)
        self.assertAlmostEqual(y, (want[2] + want[3]) / 2, delta=3.0)

    def test_the_caption_is_outside_the_box_and_the_crop_draws(self):
        spec = self.spec()
        f = self.fig(spec, "spectrum_cut")
        out = self.tmp / "fig.pdf"
        primer.draw_crop(self.project, spec, f, 86, out, self.tmp)
        self.assertTrue(out.stat().st_size > 1000)
        arr, _ = primer.render_crop(self.project, spec, f, self.tmp)
        self.assertEqual(int((arr[-8:].mean(axis=2) < 128).sum()), 0)  # the last rows of the crop are blank: the caption below the plot is not in it
        low = copy.deepcopy(f)
        low["box_pt"] = [45, 110, 545, 440]
        arr2, _ = primer.render_crop(self.project, spec, low, self.tmp)
        self.assertGreater(int((arr2[-100:].mean(axis=2) < 128).sum()), 0)  # a box that reaches the caption's line does take it in (so the check can fail)

    def test_no_frame_is_an_error(self):
        import numpy as np

        from vizkit.errors import Refused

        with self.assertRaises(Refused):
            primer.find_frame(np.zeros((50, 50), dtype=bool))

    def test_a_label_off_the_axes_range_lands_outside_the_frame(self):
        x, y = primer.label_position((100.0, 200.0, 50.0, 150.0), {"x": 130, "y": 130}, {"x": [0, 120], "y": [0, 120]})
        self.assertTrue(x > 200.0 and y < 50.0)


class BuildTests(ToyCase):
    def test_build_writes_the_pdf_the_tex_and_the_figures_and_is_byte_identical_twice(self):
        a, b = self.tmp / "a", self.tmp / "b"
        res = primer.build(self.project, a)
        primer.build(self.project, b)
        self.assertEqual((res["figures"], res["pages"]), (7, 4))
        names = sorted(p.relative_to(a).as_posix() for p in a.rglob("*") if p.is_file())
        self.assertEqual(names, sorted(p.relative_to(b).as_posix() for p in b.rglob("*") if p.is_file()))
        self.assertEqual(len([n for n in names if n.startswith("primer/")]), 7)
        for n in names:
            self.assertEqual((a / n).read_bytes(), (b / n).read_bytes(), n)

    def test_every_number_and_word_of_the_spec_is_drawn(self):
        out = self.tmp / "out"
        primer.build(self.project, out)
        spec = self.spec()
        for _, f in primer.figures_of(spec):
            if f["kind"] != "bars":
                continue
            t = text_of(out / "primer" / f"{f['id']}.pdf")
            for s in f["series"]:
                for v in s["values"]:
                    if v is not None:
                        self.assertIn(str(v), t, f"{f['id']}: {v}")
        tex = (out / "primer.tex").read_text(encoding="utf-8")
        for p in spec["pages"]:
            self.assertIn(primer.t(p["heading"]), tex)
            self.assertIn(primer.t(p["lead"]), tex)
        for _, f in primer.figures_of(spec):
            self.assertIn(primer.t(f["caption"]), tex, f["id"])
        words = set(text_of(out / "primer.pdf").replace("’", "'").split())
        for p in spec["pages"]:
            for w in p["lead"].split()[:6]:
                self.assertIn(w.replace("’", "'"), words)

    def test_the_build_refuses_a_problem_and_writes_nothing(self):
        from vizkit.errors import Refused

        spec = self.spec()
        self.fig(spec, "stations")["caption"] = ""
        self.write_spec(spec)
        out = self.tmp / "out"
        with self.assertRaises(Refused) as cm:
            primer.build(self.project, out)
        self.assertIn("figure stations: no caption", str(cm.exception))
        self.assertFalse(out.exists())

    def test_more_than_five_pages_is_refused(self):
        from vizkit.errors import Refused

        res = primer.build(self.project, self.tmp / "out")
        self.assertEqual(res["pages"], 4)
        with mock.patch.object(primer, "MAX_PAGES", 3):
            with self.assertRaises(Refused) as cm:
                primer.build(self.project, self.tmp / "out2")
        self.assertIn("4 pages long (at most 3)", str(cm.exception))

    def test_the_pdf_carries_the_spec_date(self):
        out = self.tmp / "out"
        primer.build(self.project, out)
        self.assertIn("2026-11-24", text_of(out / "primer.pdf"))

    def test_the_status_page_links_the_primer_once_it_exists(self):
        code, out, err = call_main("--project", str(self.root), "status")
        self.assertEqual(code, 0, err)
        self.assertNotIn("To read first", (self.root / "viz" / "out" / "STATUS.md").read_text(encoding="utf-8"))
        primer.build(self.project)  # (the command is retired; the library builds, and a status refresh follows)
        code, out, err = call_main("--project", str(self.root), "status")
        self.assertEqual(code, 0, err)
        status = (self.root / "viz" / "out" / "STATUS.md").read_text(encoding="utf-8")
        self.assertIn("**To read first:** the primer, `viz/out/primer.pdf`", status)
        self.assertTrue((self.root / "viz" / "out" / "primer.pdf").is_file())

    def test_check_and_build_refuse_a_todo_and_write_nothing(self):
        from vizkit.errors import Refused

        self.assertEqual(primer.problems(self.project), [])
        spec = self.spec()
        spec["pages"][2]["lead"] = "TODO"
        self.write_spec(spec)
        self.assertEqual(primer.problems(self.project), ["pages[2].lead: TODO is still there"])
        with self.assertRaises(Refused) as cm:
            primer.build(self.project)
        self.assertIn("TODO is still there", str(cm.exception))
        self.assertFalse((self.root / "viz" / "out" / "primer.pdf").exists())


if __name__ == "__main__":
    unittest.main()
