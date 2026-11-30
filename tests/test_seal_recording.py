"""Step 6-0-4-3 R3.12: when is a seal recorded? The guide (item 4) says: by ``viz build``, in the iteration's snapshot; ``viz check`` writes nothing; a seal removed
before the first build after it was registered goes unseen, and one removed after a build raises ``auto-sealed-<id>-opened-early``. This runs it."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import unittest
from unittest import mock

from common import SYNTHETIC, TempCase, call_main

SEAL = "- id: hidden_counts\n  stage: measurement\n  produced_by: measure\n  role: product\n  path: hidden_counts.json\n  format: json\n  sealed:\n    until_step: s6\n"
UNSEAL = "- id: hidden_counts\n  stage: measurement\n  produced_by: measure\n  role: product\n  path: hidden_counts.json\n  format: json\n"


class SealRecordingTests(TempCase):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "proj"
        shutil.copytree(SYNTHETIC, self.root, ignore=shutil.ignore_patterns("__pycache__", "work", "out"))
        env = mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-11T09:00:00"})
        env.start()
        self.addCleanup(env.stop)
        subprocess.run([sys.executable, "-P", "generate.py", "--config", "configs/it1.yaml", "--out", "work"], cwd=self.root, check=True, capture_output=True)
        self.products = (self.root / "viz" / "products.yaml")
        self.orig = self.products.read_text(encoding="utf-8")
        code, out, err = call_main("--project", str(self.root), "iter", "open", "data as found", "--id", "it1", "--step", "s2", "--question", "Q1", "--config", "configs/it1.yaml")
        self.assertEqual(code, 0, err)

    def set_products(self, extra: str):
        self.products.write_text(self.orig + extra, encoding="utf-8")

    def snapshots(self):
        d = self.root / "viz" / "out" / "snapshots"
        return sorted(p.name for p in d.iterdir() if p.suffix == ".json") if d.is_dir() else []

    def blockers(self) -> str:
        code, out, err = call_main("--project", str(self.root), "block", "list")
        self.assertEqual(code, 0, err)
        return out

    def test_a_seal_removed_before_the_first_build_goes_unseen_and_viz_check_records_nothing(self):
        self.set_products(SEAL)
        self.assertEqual(self.snapshots(), [])
        code, out, err = call_main("--project", str(self.root), "check")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.snapshots(), [])  # viz check writes nothing: no snapshot records the seal
        self.set_products(UNSEAL)
        code, out, err = call_main("--project", str(self.root), "build")
        self.assertIn(code, (0, 2), err)
        self.assertNotIn("auto-sealed-hidden_counts-opened-early", self.blockers())  # nothing recorded the seal, so its removal is not seen

    def test_a_seal_recorded_by_a_build_and_then_removed_raises_the_blocker_the_control(self):
        self.set_products(SEAL)
        code, out, err = call_main("--project", str(self.root), "build")
        self.assertIn(code, (0, 2), err)
        self.assertEqual(self.snapshots(), ["it1.json"])
        self.assertIn("hidden_counts", (self.root / "viz" / "out" / "snapshots" / "it1.json").read_text(encoding="utf-8"))  # the snapshot recorded the seal
        self.set_products(UNSEAL)
        code, out, err = call_main("--project", str(self.root), "build")
        self.assertIn(code, (0, 2), err)
        self.assertIn("auto-sealed-hidden_counts-opened-early", self.blockers())


if __name__ == "__main__":
    unittest.main()
