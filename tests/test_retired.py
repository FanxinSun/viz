"""Step 6-0-5 phase B (R9, R11): the commands that ``viz brief`` replaced are retired. Each prints one line on stderr that names its replacement, exits 1 and does nothing;
the files that R9 removes are gone; the two commands that stay (``viz decisions answer`` and ``status``) work."""

from __future__ import annotations

import shutil
import unittest

from common import REPO, SYNTHETIC, TempCase, call_main

RETIRED = (
    (("primer", "inventory", "--refs", "docs"), "viz primer inventory is replaced by viz brief inventory"),
    (("primer", "draft"), "viz primer draft is replaced by viz brief draft"),
    (("primer", "check"), "viz primer check is replaced by viz brief check"),
    (("primer", "build"), "viz primer build is replaced by viz brief build"),
    (("decisions", "check"), "viz decisions check is replaced by viz brief check"),
    (("decisions", "build"), "viz decisions build is replaced by viz brief build"),
)


def listing(root) -> list:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())


class RetiredCommandsTests(TempCase):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "proj"
        shutil.copytree(SYNTHETIC, self.root, ignore=shutil.ignore_patterns("__pycache__", "work", "out"))

    def test_each_retired_command_names_its_replacement_exits_1_and_writes_nothing(self):
        before = listing(self.root)
        for argv, line in RETIRED:
            code, out, err = call_main("--project", str(self.root), *argv)
            self.assertEqual(code, 1, argv)
            self.assertEqual(out, "", argv)
            self.assertEqual(err, f"viz: error: {line}\n", argv)  # one line, on stderr
        self.assertEqual(listing(self.root), before)  # nothing was written

    def test_the_old_options_still_reach_the_message(self):
        code, out, err = call_main("--project", str(self.root), "primer", "inventory", "--refs", "docs", "--hepdata", "hep")
        self.assertEqual((code, err), (1, "viz: error: viz primer inventory is replaced by viz brief inventory\n"))
        code, out, err = call_main("primer", "build")  # not even a project is needed to be told
        self.assertEqual((code, err), (1, "viz: error: viz primer build is replaced by viz brief build\n"))

    def test_the_replacements_exist(self):
        from test_docs import command_tree

        tree = command_tree()
        for _argv, line in RETIRED:
            replacement = line.split(" is replaced by viz ")[1].split()
            self.assertIn(replacement[1], tree[replacement[0]][1], line)

    def test_the_commands_that_stay_work_and_read_the_brief(self):
        code, out, err = call_main("--project", str(self.root), "decisions", "status")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("0 of 4 answered", out)
        code, out, err = call_main("--project", str(self.root), "decisions", "answer", "D1: yes")
        self.assertEqual((code, err), (0, ""))

    def test_the_four_files_r9_removes_are_gone_and_git_kept_them_as_test_data(self):
        for rel in ("examples/synthetic/viz/primer.yaml", "examples/synthetic/viz/decisions.yaml", "docs/samples/synthetic-primer.pdf", "docs/samples/synthetic-decisions.pdf"):
            self.assertFalse((REPO / rel).exists(), rel)
        for name in ("primer.yaml", "decisions.yaml"):  # the library tests of primer.py and decisions.py read the old specs from here: test data only
            self.assertTrue((REPO / "tests" / "fixtures" / name).is_file(), name)

    def test_the_guide_does_not_name_a_retired_command_or_the_fixtures(self):
        for name in ("KICKOFF.md", "ADOPTING.md", "HOWTO-agents.md"):
            text = (REPO / "docs" / name).read_text(encoding="utf-8")
            for old in ("viz primer", "viz decisions check", "viz decisions build", "primer.yaml", "tests/fixtures", "synthetic-primer", "synthetic-decisions"):
                self.assertNotIn(old, text, f"{name}: {old}")


if __name__ == "__main__":
    unittest.main()
