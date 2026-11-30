"""Step 6-0-4-2 (fix 10): ``viz ledger seed`` and ``viz ledger accept`` given a file that is not there end in one ``viz: error: …`` line, not a Python traceback.
The exit code is that of every other refused command, 1 (the sub-plan said 2, which this CLI uses for a build with unknown values: see the report)."""

from __future__ import annotations

import hashlib
import shutil
import unittest
from pathlib import Path

from common import SYNTHETIC, TempCase, call_main


class MissingFileTests(TempCase):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "proj"
        shutil.copytree(SYNTHETIC, self.root, ignore=shutil.ignore_patterns("__pycache__", "work", "out"))
        self.ledger = self.root / "viz" / "ledger" / "steps.yaml"
        self.before = hashlib.sha256(self.ledger.read_bytes()).hexdigest()

    def one_line_error(self, err: str, name: str):
        lines = [l for l in err.split("\n") if l.strip()]
        self.assertEqual(len(lines), 1, err)
        self.assertTrue(lines[0].startswith("viz: error: "), err)
        self.assertIn(name, lines[0])
        self.assertNotIn("Traceback", err)

    def test_accept_of_a_missing_proposal_is_one_line_and_changes_nothing(self):
        code, out, err = call_main("--project", str(self.root), "ledger", "accept", str(self.tmp / "nowhere.yaml"))
        self.assertEqual(code, 1)
        self.one_line_error(err, "nowhere.yaml")
        self.assertEqual(hashlib.sha256(self.ledger.read_bytes()).hexdigest(), self.before)

    def test_accept_of_a_directory_is_one_line_too(self):
        code, out, err = call_main("--project", str(self.root), "ledger", "accept", str(self.tmp))
        self.assertEqual(code, 1)
        self.one_line_error(err, str(self.tmp))

    def test_seed_of_a_missing_plan_or_progress_file_is_one_line_and_writes_no_proposal(self):
        out_file = self.tmp / "proposal.yaml"
        code, out, err = call_main("--project", str(self.root), "ledger", "seed", "--doc", str(self.tmp / "no-doc.md"), "--out", str(out_file))
        self.assertEqual(code, 1)
        self.one_line_error(err, "no-doc.md")
        doc = self.tmp / "steps-doc.md"
        doc.write_text("# Steps\n\n## Step 1: acquire the data\n\nDone 2026-10-22.\n", encoding="utf-8")
        code, out, err = call_main("--project", str(self.root), "ledger", "seed", "--doc", str(doc), "--progress", str(self.tmp / "no-progress.md"), "--out", str(out_file))
        self.assertEqual(code, 1)
        self.one_line_error(err, "no-progress.md")
        self.assertFalse(out_file.exists())

    def test_the_commands_still_work_on_files_that_are_there(self):
        doc = self.tmp / "steps-doc.md"
        doc.write_text("# Steps\n\n## Step 1: acquire the data\n\nDone 2026-10-22.\n", encoding="utf-8")
        out_file = self.tmp / "proposal.yaml"
        code, out, err = call_main("--project", str(self.root), "ledger", "seed", "--doc", str(doc), "--out", str(out_file))
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out_file.is_file())


if __name__ == "__main__":
    unittest.main()
