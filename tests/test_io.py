import json
import os
import unittest
from unittest import mock

from common import TempCase

from vizkit import io
from vizkit.errors import VizError


class YamlTests(TempCase):
    def test_timestamps_stay_strings(self):
        data = io.load_yaml_text("a: 2026-11-10\nb: 2026-11-10T09:10:00\nc: [1, 2.5, true, null]\n")
        self.assertEqual(data["a"], "2026-11-10")
        self.assertEqual(data["b"], "2026-11-10T09:10:00")
        self.assertEqual(data["c"], [1, 2.5, True, None])

    def test_round_trip_keeps_order_and_unicode(self):
        obj = {"zeta": 1, "alpha": {"nested": ["x", "±", "σ"]}, "when": "2026-11-10T09:10:00", "none": None}
        path = self.tmp / "x.yaml"
        io.write_yaml(path, obj)
        text = path.read_text(encoding="utf-8")
        self.assertLess(text.index("zeta"), text.index("alpha"))  # sort_keys=False
        self.assertIn("±", text)
        self.assertEqual(io.read_yaml(path), obj)

    def test_dump_has_no_anchors_for_shared_objects(self):
        shared = [1, 2]
        text = io.dump_yaml({"a": shared, "b": shared})
        self.assertNotIn("&", text)
        self.assertNotIn("*id", text)

    def test_numpy_values_are_written_as_plain_data(self):
        import numpy as np

        text = io.dump_yaml({"a": np.float64(1.5), "b": np.arange(3), "c": np.int64(4)})
        self.assertEqual(io.load_yaml_text(text), {"a": 1.5, "b": [0, 1, 2], "c": 4})

    def test_empty_file_reads_as_none(self):
        path = self.write("e.yaml", "")
        self.assertIsNone(io.read_yaml(path))

    def test_unsafe_tags_are_refused(self):
        import yaml

        with self.assertRaises(yaml.YAMLError):
            io.load_yaml_text("!!python/object/apply:os.system ['true']\n")


class JsonTests(TempCase):
    def test_deterministic_text(self):
        a = io.dumps_json({"b": 1, "a": [1, 2], "c": {"y": 1, "x": 2}})
        b = io.dumps_json({"c": {"x": 2, "y": 1}, "a": [1, 2], "b": 1})
        self.assertEqual(a, b)
        self.assertTrue(a.endswith("\n"))
        self.assertEqual(json.loads(a), {"a": [1, 2], "b": 1, "c": {"x": 2, "y": 1}})
        self.assertIn('\n "a"', a)  # indent=1

    def test_non_finite_numbers_are_refused(self):
        for bad in (float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                io.dumps_json({"x": bad})

    def test_enc_dec_float(self):
        self.assertEqual(io.enc_float(float("inf")), "inf")
        self.assertEqual(io.enc_float(-float("inf")), "-inf")
        self.assertEqual(io.enc_float(1.5), 1.5)
        self.assertEqual(io.dec_float("inf"), float("inf"))
        self.assertIsNone(io.dec_float(None))
        with self.assertRaises(ValueError):
            io.enc_float(float("nan"))
        with self.assertRaises(ValueError):
            io.dec_float("big")

    def test_write_read(self):
        path = self.tmp / "d" / "x.json"
        io.write_json(path, {"k": [1.25, 2]})
        self.assertEqual(io.read_json(path), {"k": [1.25, 2]})


class AtomicAndHashTests(TempCase):
    def test_atomic_write_replaces_and_leaves_no_temp_file(self):
        path = self.tmp / "sub" / "f.txt"
        io.atomic_write_text(path, "one")
        io.atomic_write_text(path, "two")
        self.assertEqual(path.read_text(), "two")
        self.assertEqual([p.name for p in path.parent.iterdir()], ["f.txt"])

    def test_atomic_write_replaces_a_read_only_file(self):
        path = self.tmp / "ro.txt"
        io.atomic_write_text(path, "one", mode=0o444)
        self.assertEqual(path.stat().st_mode & 0o777, 0o444)
        io.atomic_write_text(path, "two")
        self.assertEqual(path.read_text(), "two")

    def test_sha256(self):
        path = self.write("h.txt", "abc")
        self.assertEqual(io.sha256_file(path), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")
        self.assertEqual(io.sha256_bytes(b"abc"), io.sha256_file(path))
        self.assertEqual(io.sha256_lines(["b", "a"]), io.sha256_bytes(b"b\na"))


class GuardTests(TempCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(io.EXTRA_FORBIDDEN_ROOTS.clear)

    def test_no_root_is_built_in_and_a_configured_one_is_in_force(self):
        cfg = self.tmp / "cfg"
        cfg.mkdir()
        with mock.patch.dict(os.environ, {"VIZ_CONFIG_DIR": str(cfg)}):
            self.assertEqual(io.forbidden_roots(), [])  # nothing configured: nothing forbidden
            (cfg / "config.yaml").write_text("forbidden_roots: [%s]\n" % (self.tmp / "private"), encoding="utf-8")
            self.assertEqual(io.forbidden_roots(), [os.path.realpath(self.tmp / "private")])
        self.assertFalse(hasattr(io, "BUILTIN_FORBIDDEN_ROOT"))
        self.assertFalse(hasattr(io, "builtin_forbidden_root"))

    def test_a_path_under_a_forbidden_root_is_refused_everywhere(self):
        forbidden = self.tmp / "forbidden"
        forbidden.mkdir()
        secret = forbidden / "x.json"
        secret.write_text("{}")
        io.EXTRA_FORBIDDEN_ROOTS.append(str(forbidden))
        for call in (io.read_json, io.read_yaml, io.read_text_input, io.read_bytes_input, io.sha256_file):
            with self.assertRaisesRegex(VizError, "refused"):
                call(secret)
        # a symlink that leads in is refused too
        link = self.tmp / "link.json"
        link.symlink_to(secret)
        with self.assertRaisesRegex(VizError, "refused"):
            io.read_json(link)
        # a sibling directory with a similar prefix is not forbidden
        sibling = self.tmp / "forbidden2"
        sibling.mkdir()
        (sibling / "ok.json").write_text('{"ok": 1}')
        self.assertEqual(io.read_json(sibling / "ok.json"), {"ok": 1})


class ClockTests(unittest.TestCase):
    def test_viz_now_freezes_the_clock(self):
        old = os.environ.get("VIZ_NOW")
        os.environ["VIZ_NOW"] = "2026-11-10T09:10:00"
        try:
            self.assertEqual(io.now_iso(), "2026-11-10T09:10:00")
            self.assertEqual(io.today(), "2026-11-10")
        finally:
            if old is None:
                os.environ.pop("VIZ_NOW")
            else:
                os.environ["VIZ_NOW"] = old

    def test_real_clock_looks_like_iso(self):
        old = os.environ.pop("VIZ_NOW", None)
        try:
            now = io.now_iso()
            self.assertRegex(now, r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$")
        finally:
            if old is not None:
                os.environ["VIZ_NOW"] = old


if __name__ == "__main__":
    unittest.main()
