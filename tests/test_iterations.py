import json
import os
import shutil
import stat
import unittest
from unittest import mock

import numpy as np

from common import TempCase, call_main, load_all, make_project, write_file

from vizkit import io, iterations
from vizkit.errors import Refused, SnapshotAltered, SnapshotError, SnapshotMissing, ValidationError
from vizkit.extract import extract_all
from vizkit.products import ProductSet

PRODUCTS = """
- {id: scalars, stage: measure, role: product, path: scalars.json, format: json}
- {id: vec, stage: measure, role: product, path: vec.csv, format: csv}
- {id: arrays, stage: measure, role: product, path: arrays.npz, format: npz}
- {id: raw, stage: acquisition, role: input, path: raw.csv, format: csv}
"""

WATCH = """
- {id: s1, name: scalar one, form: scalar, how: {reader: json, source: scalars.json, value: s1.value, unc: s1.unc}, expectation: {kind: watch}}
- {id: n_raw, name: raw rows, form: scalar, how: {reader: product, product: raw, field: rows}, expectation: {kind: watch}}
- {id: v1, name: a vector, form: vector, how: {reader: csv, source: vec.csv, column: y, unc: dy}, expectation: {kind: watch}}
- {id: smp, name: a sample, form: sample, how: {reader: npz, source: arrays.npz, value: pt}, expectation: {kind: watch}}
- {id: twice, name: twice s1, form: scalar, how: {reader: expr, expr: "V['s1'] * 2"}, expectation: {kind: watch}}
"""


def npz_bytes(**arrays):
    import io as _io

    buf = _io.BytesIO()
    np.savez(buf, **arrays)
    return buf.getvalue()


def files(s1=1.0, pts=None, vec="y,dy\n1,0.1\n2,0.2\n3,0.3\n"):
    pts = np.arange(10.0) if pts is None else pts
    return {
        "scalars.json": json.dumps({"s1": {"value": s1, "unc": 0.1}}),
        "vec.csv": vec,
        "arrays.npz": npz_bytes(pt=pts),
        "raw.csv": "a\n1\n2\n",
    }


class IterCase(TempCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-10T09:00:00"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.root = make_project(self.tmp, watch=WATCH, products=PRODUCTS, files=files())
        self.reload()

    def reload(self):
        self.project, self.products, self.watch = load_all(self.root)

    # a stand-in for the real build (1-6): every parameter gets its value and a trivial verdict
    def fake_build(self, iid=None, root=None):
        rec = iterations.open_record(iterations.load_iterations(self.project))
        iid = iid or rec["id"]
        ps = ProductSet(self.products, self.project.products_root(root))
        ex = extract_all(self.project, self.watch, ps)
        entries = {}
        for p in self.watch:
            known = p.id in ex.values
            entries[p.id] = dict(form=p.form, value=ex.values.get(p.id), within=None, d=None, verdict="watch" if known else "unknown",
                                 reason="no_expectation" if known else "extract_failed", detail="" if known else ex.errors[p.id],
                                 change=None, prev_iteration=None, eye=[])
        return iterations.write_snapshot(self.project, iid, built_at=io.now_iso(), config_digest=rec["config_digest"],
                                         code_digest=rec["code_digest"], inputs=ps.input_hashes(), entries=entries)

    def open(self, hypothesis="a hypothesis", **kw):
        return iterations.open_iteration(self.project, hypothesis, watch=self.watch, **kw)

    def run_one(self, iid, reason="because", **kw):
        self.open(iid=iid, **kw)
        self.fake_build()
        return iterations.close_iteration(self.project, reason)

    def records(self):
        return {r["id"]: r for r in iterations.load_iterations(self.project)}


class OpenTests(IterCase):
    def test_default_id_is_the_date_and_the_first_free_letter(self):
        a = self.open()
        self.assertEqual(a["id"], "2026-11-10-a")
        self.fake_build()
        iterations.close_iteration(self.project, "r")
        self.assertEqual(self.open()["id"], "2026-11-10-b")
        self.fake_build()
        iterations.close_iteration(self.project, "r")
        self.open(iid="2026-11-10-d")
        self.fake_build()
        iterations.close_iteration(self.project, "r")
        self.assertEqual(self.open()["id"], "2026-11-10-c")  # c is the first free one

    def test_all_fields(self):
        write_file(self.root / "configs" / "c1.yaml", "a: 1\n")
        rec = self.open("improve the calibration", iid="it1", step="6-4", question="Q2", targets=["s1", "v1", "s1"],
                        config_files=["configs/c1.yaml"], executor="claude / Opus")
        self.assertEqual(
            {k: rec[k] for k in ("id", "opened", "closed", "step", "question", "hypothesis", "targets", "config_files", "inputs",
                                 "executor", "reason", "snapshot_sha256", "baseline", "baseline_history")},
            {"id": "it1", "opened": "2026-11-10T09:00:00", "closed": None, "step": "6-4", "question": "Q2",
             "hypothesis": "improve the calibration", "targets": ["s1", "v1"], "config_files": ["configs/c1.yaml"], "inputs": {},
             "executor": "claude / Opus", "reason": None, "snapshot_sha256": None, "baseline": False, "baseline_history": []},
        )
        self.assertEqual(rec["config_digest"], iterations.config_digest(self.project, ["configs/c1.yaml"]))
        self.assertEqual(rec["code_digest"], self.project.code_digest())
        # it is in the ledger, valid, in the documented key order (predictions and failing checks are written only when there are some)
        ledger = io.read_yaml(self.project.iterations_path)
        self.assertEqual(list(ledger[0]), [k for k in iterations.RECORD_FIELDS if k not in iterations.OPTIONAL_FIELDS])  # (the optional fields are written only when non-empty)
        self.assertEqual(rec["predictions"], {})

    def test_refusals(self):
        self.open(iid="it1")
        with self.assertRaisesRegex(Refused, "iteration 'it1' is still open"):
            self.open(iid="it2")
        self.fake_build()
        iterations.close_iteration(self.project, "r")
        for bad in (".hidden", "..", "-x", "a/b", "has space", "tab\t"):
            with self.assertRaisesRegex(Refused, "invalid iteration id", msg=repr(bad)):
                self.open(iid=bad)
        with self.assertRaisesRegex(Refused, "already exists"):
            self.open(iid="it1")
        with self.assertRaisesRegex(Refused, "needs a hypothesis"):
            self.open(hypothesis="   ", iid="it2")
        with self.assertRaisesRegex(Refused, r"targets \['ghost'\] are not in the watch list"):
            self.open(iid="it2", targets=["s1", "ghost"])
        with self.assertRaisesRegex(Refused, "config file 'nope.yaml' not found"):
            self.open(iid="it2", config_files=["nope.yaml"])
        self.assertEqual(set(self.records()), {"it1"})  # nothing was half-written

    def test_twenty_seven_default_ids_in_one_day_are_refused(self):
        ids = [{"id": f"2026-11-10-{c}"} for c in "abcdefghijklmnopqrstuvwxyz"]
        with self.assertRaisesRegex(Refused, "all 26"):
            iterations.default_id(ids)


class ConfigDigestTests(IterCase):
    def test_the_digest_follows_content_not_paths_or_order(self):
        write_file(self.tmp / "x" / "one.yaml", "a: 1\n")
        write_file(self.tmp / "y" / "deeper" / "other-name.yaml", "a: 1\n")
        write_file(self.tmp / "x" / "two.yaml", "b: 2\n")
        write_file(self.tmp / "z" / "two.yaml", "b: 2\n")
        d = lambda *files: iterations.config_digest(self.project, [str(self.tmp / f) for f in files])  # noqa: E731
        self.assertEqual(d("x/one.yaml"), d("y/deeper/other-name.yaml"))
        self.assertEqual(d("x/one.yaml", "x/two.yaml"), d("z/two.yaml", "y/deeper/other-name.yaml"))
        self.assertNotEqual(d("x/one.yaml"), d("x/two.yaml"))
        self.assertNotEqual(d("x/one.yaml"), d("x/one.yaml", "x/two.yaml"))
        write_file(self.tmp / "x" / "one.yaml", "a: 2\n")
        self.assertNotEqual(d("x/one.yaml"), d("y/deeper/other-name.yaml"))

    def test_no_config_files_gives_a_constant_digest(self):
        self.assertEqual(iterations.config_digest(self.project, []), io.sha256_bytes(b""))

    def test_relative_paths_are_found_from_the_current_directory_or_the_project_root(self):
        write_file(self.root / "cfg" / "c.yaml", "a: 1\n")
        old = os.getcwd()
        os.chdir(self.tmp)  # not the project root
        try:
            digest = iterations.config_digest(self.project, ["cfg/c.yaml"])
        finally:
            os.chdir(old)
        self.assertEqual(digest, iterations.config_digest(self.project, [str(self.root / "cfg" / "c.yaml")]))


class CloseTests(IterCase):
    def test_close_records_reason_time_and_hash_and_freezes_the_snapshot(self):
        self.open(iid="it1")
        self.fake_build()
        snap = iterations.snapshot_path(self.project, "it1")
        before = io.sha256_file(snap)
        rec = iterations.close_iteration(self.project, "  looked fine  ")
        self.assertEqual((rec["closed"], rec["reason"], rec["snapshot_sha256"]), ("2026-11-10T09:00:00", "looked fine", before))
        self.assertEqual(stat.S_IMODE(snap.stat().st_mode), 0o444)
        for f in iterations.sidecar_dir(self.project, "it1").iterdir():
            self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o444)
        self.assertEqual(self.records()["it1"]["closed"], "2026-11-10T09:00:00")

    def test_refusals(self):
        with self.assertRaisesRegex(Refused, "no iteration is open"):
            iterations.close_iteration(self.project, "r")
        self.open(iid="it1")
        with self.assertRaisesRegex(Refused, "has not been built"):
            iterations.close_iteration(self.project, "r")
        self.fake_build()
        with self.assertRaisesRegex(Refused, "needs a reason"):
            iterations.close_iteration(self.project, " ")
        self.assertIsNone(self.records()["it1"]["closed"])  # nothing changed

    def test_a_build_with_unknown_values_can_be_closed(self):
        self.open(iid="it1")
        (self.root / "vec.csv").unlink()
        self.fake_build()
        self.assertEqual(iterations.load_snapshot(self.project, self.records()["it1"]).entry("v1")["verdict"], "unknown")
        iterations.close_iteration(self.project, "a column was missing")

    def test_an_open_iteration_may_be_built_many_times(self):
        self.open(iid="it1")
        first = self.fake_build()
        write_file(self.root / "scalars.json", json.dumps({"s1": {"value": 5.0, "unc": 0.1}}))
        second = self.fake_build()
        self.assertEqual(first["parameters"]["s1"]["value"]["value"], 1.0)
        self.assertEqual(second["parameters"]["s1"]["value"]["value"], 5.0)
        snap = iterations.load_snapshot(self.project, self.records()["it1"])
        self.assertEqual(snap.entry("s1")["value"]["value"], 5.0)

    def test_a_rebuild_removes_stale_sidecars(self):
        self.open(iid="it1")
        self.fake_build()
        sdir = iterations.sidecar_dir(self.project, "it1")
        self.assertEqual([f.name for f in sdir.iterdir()], ["smp.npz"])
        (self.root / "arrays.npz").unlink()  # the sample can no longer be read
        self.fake_build()
        self.assertEqual(list(sdir.iterdir()), [])


class LockBaselineTests(IterCase):
    def test_lock_and_move(self):
        for i in ("it1", "it2", "it3"):
            self.run_one(i)
        iterations.lock_baseline(self.project, "it1")
        rec = self.records()
        self.assertTrue(rec["it1"]["baseline"])
        self.assertEqual(rec["it1"]["baseline_history"], [])
        iterations.lock_baseline(self.project, "it2")
        rec = self.records()
        self.assertEqual([rec[i]["baseline"] for i in ("it1", "it2", "it3")], [False, True, False])
        self.assertEqual(rec["it2"]["baseline_history"], ["it1"])
        iterations.lock_baseline(self.project, "it3")
        rec = self.records()
        self.assertEqual([rec[i]["baseline"] for i in ("it1", "it2", "it3")], [False, False, True])
        self.assertEqual(rec["it3"]["baseline_history"], ["it1", "it2"])
        self.assertEqual(iterations.baseline_record(list(rec.values()))["id"], "it3")

    def test_refusals(self):
        self.run_one("it1")
        self.open(iid="it2")
        with self.assertRaisesRegex(Refused, "still open"):
            iterations.lock_baseline(self.project, "it2")
        with self.assertRaisesRegex(Refused, "no iteration 'nope'"):
            iterations.lock_baseline(self.project, "nope")
        iterations.lock_baseline(self.project, "it1")
        with self.assertRaisesRegex(Refused, "already the locked baseline"):
            iterations.lock_baseline(self.project, "it1")


class SnapshotImmutabilityTests(IterCase):
    def closed(self):
        self.run_one("it1")
        return iterations.snapshot_path(self.project, "it1")

    def test_a_closed_snapshot_is_verified_on_every_read(self):
        path = self.closed()
        rec = self.records()["it1"]
        self.assertEqual(iterations.load_snapshot(self.project, rec).id, "it1")
        os.chmod(path, 0o644)
        data = bytearray(path.read_bytes())
        data[len(data) // 2] ^= 0x01  # one byte
        path.write_bytes(bytes(data))
        with self.assertRaisesRegex(SnapshotAltered, "was altered after the iteration closed"):
            iterations.load_snapshot(self.project, rec)

    def test_an_open_snapshot_is_not_verified(self):
        self.open(iid="it1")
        self.fake_build()
        path = iterations.snapshot_path(self.project, "it1")
        text = path.read_text()
        path.write_text(text.replace('"tools_version"', '"tools_version"'))  # rewrite, same content
        iterations.load_snapshot(self.project, self.records()["it1"])

    def test_missing_snapshot(self):
        path = self.closed()
        os.chmod(path, 0o644)
        path.unlink()
        with self.assertRaisesRegex(SnapshotMissing, r"snapshot of the closed iteration 'it1' is missing \(viz/out/snapshots/it1\.json\); it was deleted"):
            iterations.load_snapshot(self.project, self.records()["it1"])
        # an open iteration that was never built is not an error of the same kind
        self.open(iid="it2")
        with self.assertRaisesRegex(SnapshotMissing, "iteration 'it2' has no snapshot.*never built"):
            iterations.load_snapshot(self.project, self.records()["it2"])
        # the command line reports the deleted snapshot of a closed iteration and exits 1; an unbuilt open one is just "—"
        code, out, err = call_main("--project", str(self.root), "iter", "list")
        self.assertEqual(code, 1)
        rows = {l.split()[0]: l for l in out.splitlines()[1:]}
        self.assertTrue(rows["it1"].rstrip().endswith("MISSING"))
        self.assertTrue(rows["it2"].rstrip().endswith("—"))
        self.assertIn("is missing", err)
        code, _, err = call_main("--project", str(self.root), "why", "s1")
        self.assertEqual(code, 1)
        self.assertIn("is missing", err)

    def test_a_snapshot_that_is_not_valid_is_refused(self):
        self.open(iid="it1")
        self.fake_build()
        iterations.snapshot_path(self.project, "it1").write_text('{"iteration": "it1"}')
        with self.assertRaises(ValidationError):
            iterations.load_snapshot(self.project, self.records()["it1"])
        iterations.snapshot_path(self.project, "it1").write_text("{broken")
        with self.assertRaisesRegex(SnapshotError, "not valid JSON"):
            iterations.load_snapshot(self.project, self.records()["it1"])

    def test_a_snapshot_for_another_iteration_is_refused(self):
        self.run_one("it1")
        self.run_one("it2")
        os.chmod(iterations.snapshot_path(self.project, "it2"), 0o644)
        shutil.copy(iterations.snapshot_path(self.project, "it1"), iterations.snapshot_path(self.project, "it2"))
        os.chmod(iterations.snapshot_path(self.project, "it2"), 0o444)
        rec = self.records()["it2"]
        rec["snapshot_sha256"] = io.sha256_file(iterations.snapshot_path(self.project, "it2"))
        with self.assertRaisesRegex(SnapshotError, "says it is iteration 'it1'"):
            iterations.load_snapshot(self.project, rec)

    def test_an_altered_sample_sidecar_is_detected_when_the_value_is_read(self):
        self.closed()
        rec = self.records()["it1"]
        snap = iterations.load_snapshot(self.project, rec)
        p = self.watch.by_id["smp"]
        self.assertEqual(snap.value("smp", p.form)["values"].tolist(), list(np.arange(10.0)))
        side = iterations.sidecar_dir(self.project, "it1") / "smp.npz"
        os.chmod(side, 0o644)
        side.write_bytes(npz_bytes(values=np.arange(10.0) + 1))
        from vizkit.errors import FormError

        with self.assertRaisesRegex(FormError, "altered"):
            snap.value("smp", p.form)

    def test_the_command_line_reports_an_altered_snapshot_with_exit_1(self):
        path = self.closed()
        code, out, err = call_main("--project", str(self.root), "iter", "list")
        self.assertEqual(code, 0, err)
        self.assertNotIn("ALTERED", out)
        os.chmod(path, 0o644)
        path.write_text(path.read_text() + " ")
        code, out, err = call_main("--project", str(self.root), "iter", "list")
        self.assertEqual(code, 1)
        self.assertIn("ALTERED", out)
        self.assertIn("was altered after the iteration closed", err)
        code, _, err = call_main("--project", str(self.root), "iter", "reproduce", "it1")
        self.assertEqual(code, 1)
        self.assertIn("altered", err)


class ReproduceTests(IterCase):
    def results(self, iid="it1", root=None):
        rec = self.records()[iid]
        return {pid: (ok, text) for pid, ok, text in iterations.reproduce(self.project, self.watch, self.products, rec, root)}

    def test_identical_products_reproduce_everything(self):
        self.run_one("it1")
        res = self.results()
        self.assertEqual(set(res), {"s1", "n_raw", "v1", "smp", "twice"})
        self.assertTrue(all(ok for ok, _ in res.values()), res)
        self.assertEqual(res["s1"][1], "reproduced")

    def test_a_changed_product_makes_exactly_its_parameters_differ(self):
        self.run_one("it1")
        write_file(self.root / "scalars.json", json.dumps({"s1": {"value": 1.5, "unc": 0.1}}))
        res = self.results()
        self.assertFalse(res["s1"][0])
        self.assertIn("differs: max deviation 0.5", res["s1"][1])
        self.assertFalse(res["twice"][0])  # computed from s1
        self.assertIn("max deviation 1 (", res["twice"][1])
        for pid in ("n_raw", "v1", "smp"):
            self.assertTrue(res[pid][0], pid)

    def test_float_tolerance_is_1e9_relative_to_max_1_abs(self):
        self.run_one("it1")
        write_file(self.root / "scalars.json", json.dumps({"s1": {"value": 1.0 + 5e-10, "unc": 0.1}}))
        self.assertTrue(self.results()["s1"][0])
        write_file(self.root / "scalars.json", json.dumps({"s1": {"value": 1.0 + 5e-9, "unc": 0.1}}))
        self.assertFalse(self.results()["s1"][0])

    def test_samples_are_compared_after_sorting(self):
        self.run_one("it1")
        shuffled = np.random.default_rng(0).permutation(np.arange(10.0))
        write_file(self.root / "arrays.npz", npz_bytes(pt=shuffled))
        self.assertTrue(self.results()["smp"][0])
        write_file(self.root / "arrays.npz", npz_bytes(pt=np.arange(10.0) + np.eye(10)[3] * 0.5))
        ok, text = self.results()["smp"]
        self.assertFalse(ok)
        self.assertIn("max deviation 0.5", text)
        write_file(self.root / "arrays.npz", npz_bytes(pt=np.arange(9.0)))
        self.assertIn("length 10 became 9", self.results()["smp"][1])

    def test_products_root_override(self):
        self.run_one("it1")
        other = self.tmp / "regenerated"
        shutil.copytree(self.root, other, ignore=shutil.ignore_patterns("viz"))
        write_file(other / "scalars.json", json.dumps({"s1": {"value": 9.0, "unc": 0.1}}))
        res = self.results(root=str(other))
        self.assertFalse(res["s1"][0])
        self.assertTrue(res["v1"][0])
        # the default root is untouched by the override
        self.assertTrue(self.results()["s1"][0])

    def test_unknown_in_both_reproduces_and_unknown_in_one_differs(self):
        self.open(iid="it1")
        (self.root / "vec.csv").unlink()
        self.fake_build()
        iterations.close_iteration(self.project, "r")
        res = self.results()
        self.assertEqual(res["v1"], (True, "reproduced (unknown in both)"))
        write_file(self.root / "vec.csv", "y,dy\n1,0.1\n")
        ok, text = self.results()["v1"]
        self.assertFalse(ok)
        self.assertIn("the snapshot has no value", text)
        self.run_one("it2")
        (self.root / "vec.csv").unlink()
        ok, text = self.results("it2")["v1"]
        self.assertFalse(ok)
        self.assertIn("now unknown", text)
        self.assertIn("expected to exist but is missing", text)

    def test_a_parameter_added_or_removed_since_the_snapshot_differs(self):
        self.run_one("it1")
        extra = WATCH + "- {id: s9, name: new, form: scalar, how: {reader: json, source: scalars.json, value: s1.value}, expectation: {kind: watch}}\n"
        write_file(self.root / "viz" / "watch.yaml", extra)
        self.reload()
        res = self.results()
        self.assertEqual(res["s9"], (False, "differs: the parameter is not in the snapshot of 'it1'"))
        write_file(self.root / "viz" / "watch.yaml", "\n".join(WATCH.strip().splitlines()[:-1]) + "\n")
        self.reload()
        res = self.results()
        self.assertEqual(res["twice"], (False, "differs: the parameter is no longer in the watch list"))

    def test_reproduce_writes_nothing(self):
        self.run_one("it1")

        def fingerprint():
            return sorted((str(p.relative_to(self.root)), io.sha256_file(p), p.stat().st_mtime_ns) for p in self.root.rglob("*") if p.is_file())

        write_file(self.root / "scalars.json", json.dumps({"s1": {"value": 1.5, "unc": 0.1}}))  # so that something differs
        before = fingerprint()
        self.results()
        self.assertEqual(fingerprint(), before)

    def test_unbuilt_and_unknown_iterations(self):
        self.open(iid="it1")
        with self.assertRaisesRegex(SnapshotError, "never built"):
            self.results()
        with self.assertRaisesRegex(Refused, "no iteration 'zzz'"):
            iterations.find_record(iterations.load_iterations(self.project), "zzz")

    def test_command_line(self):
        self.run_one("it1")
        code, out, err = call_main("--project", str(self.root), "iter", "reproduce", "it1")
        self.assertEqual(code, 0, err)
        lines = out.splitlines()
        self.assertEqual(len(lines), 5)
        self.assertTrue(all(l.endswith(": reproduced") for l in lines), out)
        write_file(self.root / "scalars.json", json.dumps({"s1": {"value": 1.5, "unc": 0.1}}))
        code, out, err = call_main("--project", str(self.root), "iter", "reproduce", "it1")
        self.assertEqual(code, 1)
        self.assertIn("s1: differs: max deviation 0.5", out)
        regen = self.tmp / "regen"
        shutil.copytree(self.root, regen, ignore=shutil.ignore_patterns("viz"))
        write_file(regen / "scalars.json", json.dumps({"s1": {"value": 1.0, "unc": 0.1}}))
        code, out, err = call_main("--project", str(self.root), "iter", "reproduce", "it1", "--products-root", str(regen))
        self.assertEqual(code, 0, out)


class SafeAccessorTests(IterCase):
    def test_display_and_summary_of_stored_values(self):
        self.run_one("it1")
        snap = iterations.load_snapshot(self.project, self.records()["it1"])
        w = self.watch.by_id
        self.assertEqual(snap.display("s1", w["s1"].form), "1 ± 0.1")
        self.assertEqual(snap.summary("s1", w["s1"].form), 1.0)
        self.assertEqual(snap.display("v1", w["v1"].form), "vector[3]")
        self.assertIsNone(snap.summary("v1", w["v1"].form))
        # a value of another form is shown as such, not raised
        self.assertEqual(snap.display("s1", w["v1"].form), "(stored as scalar)")
        self.assertIsNone(snap.summary("s1", w["v1"].form))

    def test_unknown_and_a_damaged_sidecar(self):
        self.open(iid="it1")
        (self.root / "vec.csv").unlink()
        self.fake_build()
        iterations.close_iteration(self.project, "r")
        snap = iterations.load_snapshot(self.project, self.records()["it1"])
        self.assertEqual(snap.display("v1", self.watch.by_id["v1"].form), "unknown")
        self.assertIsNone(snap.summary("v1", self.watch.by_id["v1"].form))
        side = iterations.sidecar_dir(self.project, "it1") / "smp.npz"
        os.chmod(side, 0o644)
        side.write_bytes(npz_bytes(values=np.arange(10.0) + 1))
        from vizkit.errors import SidecarError

        with self.assertRaises(SidecarError):  # an integrity problem is never hidden behind "(stored as ...)"
            snap.display("smp", self.watch.by_id["smp"].form)
        with self.assertRaises(SidecarError):
            snap.summary("smp", self.watch.by_id["smp"].form)
        self.assertTrue(issubclass(SidecarError, (SnapshotError, __import__("vizkit.errors", fromlist=["FormError"]).FormError)))


class CompareJsonTests(unittest.TestCase):
    def test_rules(self):
        cj = iterations.compare_json
        self.assertEqual(cj({"a": [1.0, 2.0]}, {"a": [1.0, 2.0]}), (0.0, None))
        dev, note = cj({"a": [1.0, 2.0]}, {"a": [1.0, 2.5]})
        self.assertEqual(dev, 0.5)
        self.assertIn("a[1]", note)
        self.assertEqual(cj(5, 5), (0.0, None))
        self.assertEqual(cj(5, 6)[0], 1)  # integers exactly
        self.assertIsNotNone(cj(5, 6)[1])
        self.assertIsNone(cj(1e6, 1e6 * (1 + 5e-10))[1])
        self.assertIsNotNone(cj(1e6, 1e6 * (1 + 5e-8))[1])
        self.assertIsNone(cj(0.0, 5e-10)[1])  # the floor of 1 in max(1, |v|)
        self.assertIsNotNone(cj(0.0, 5e-8)[1])
        self.assertEqual(cj("a", "a"), (0.0, None))
        self.assertIsNotNone(cj("a", "b")[1])
        self.assertIsNotNone(cj(None, 1.0)[1])
        self.assertIsNotNone(cj(True, 1)[1])
        self.assertIn("fields differ", cj({"a": 1}, {"b": 1})[1])
        self.assertIn("length 2 became 3", cj([1.0, 2.0], [1.0, 2.0, 3.0])[1])
        self.assertIsNone(cj([[1.0, 2.0], [3.0]], [[1.0, 2.0], [3.0]])[1])
        self.assertIsNone(cj(1, 1.0)[1])  # an int and a float that agree


if __name__ == "__main__":
    unittest.main()
