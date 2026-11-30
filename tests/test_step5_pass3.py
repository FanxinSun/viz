"""Step 5-7 (the third pass of step 5): one class per item.

C41 (the throw-away index keeps the index's mtime) is tested in ``test_project.py`` beside the digest it guards; the other items are here:

* C42: a folder that exists but cannot be read is named in the reason;
* C43: d is printed with one format on every page;
* C44: the blocker figure keeps a gap between its columns;
* C45: the three sentences of the documents.
"""

from __future__ import annotations

import errno
import os
import unittest
from unittest import mock

from common import write_file

from vizkit.products import ProductSet

import test_step5_pass2 as p2  # (imported as a module: its test classes are not collected twice)

# --------------------------------------------------------------------------------------------------------------
# C42 — a folder that cannot be read is named

C42_PRODUCTS = """
- {id: raw, stage: acquired, role: input, path: data/raw.csv, format: csv, consumed_by: [s3]}
- {id: shards, stage: acquired, role: input, path: 'locked/part-*.csv', format: csv, many: true, consumed_by: [s3]}
- {id: listing, stage: acquired, role: input, path: 'listonly/part-*.csv', format: csv, many: true}
- {id: plain, stage: acquired, role: input, path: listonly/plain.csv, format: csv}
- {id: deep, stage: acquired, role: input, path: locked2/sub/deeper/file.csv, format: csv}
- {id: stream, stage: acquired, role: input, path: 'mnt/drive/stream/*', format: any, many: true}
- {id: empty, stage: acquired, role: input, path: 'reads/part-*.csv', format: csv, many: true}
- {id: nowhere, stage: acquired, role: input, path: 'nothere/part-*.csv', format: csv, many: true}
- {id: drive, stage: acquired, role: input, path: '/viz-test-no-such-drive/alpha-project/hadr98_beta/*', format: any, many: true}
"""
C42_STEPS = """\
- {id: s3, title: use the raw data, status: open}
"""


class UnreadableFolderTests(p2.OwnProducts):
    PRODUCTS_YAML = C42_PRODUCTS
    STEPS = C42_STEPS

    def ps(self):
        return ProductSet.for_project(self.project, self.products)

    def locked(self, name, mode):
        """A folder of the project with the given mode, restored when the test ends so that the temporary directory can be removed."""
        folder = self.root / name
        folder.mkdir(parents=True, exist_ok=True)
        os.chmod(folder, mode)
        self.addCleanup(os.chmod, folder, 0o755)
        return folder

    @unittest.skipIf(os.geteuid() == 0, "root can read a folder whatever its mode")
    def test_a_glob_under_a_folder_with_no_permission_names_the_folder_and_the_cause_C42(self):
        write_file(self.root / "locked" / "part-1.csv", "a\n1\n")
        self.locked("locked", 0o000)  # (the manager's case: it used to say "no file matches locked/part-*.csv" and nothing more)
        self.assertEqual(self.ps().readability("shards"), (False, "no file matches locked/part-*.csv (the folder locked cannot be read: permission denied)"))
        self.iteration("it1")
        self.assertEqual(self.build()[0], 0)
        blocker = self.ledger()["auto-product-shards-missing"]
        self.assertEqual((blocker["kind"], blocker["owner"]), ("data_not_available", "user"))
        self.assertIn("the input shards cannot be read: no file matches locked/part-*.csv (the folder locked cannot be read: permission denied)", blocker["what"])

    @unittest.skipIf(os.geteuid() == 0, "root can read a folder whatever its mode")
    def test_a_file_below_a_folder_that_cannot_be_entered_names_that_folder_C42(self):
        write_file(self.root / "data" / "raw.csv", "a\n1\n")
        self.locked("data", 0o000)
        self.assertEqual(self.ps().readability("raw"), (False, "no such file: data/raw.csv (the folder data cannot be read: permission denied)"))

    @unittest.skipIf(os.geteuid() == 0, "root can read a folder whatever its mode")
    def test_a_folder_that_can_be_entered_but_not_listed_is_a_problem_for_a_glob_only_C42(self):
        write_file(self.root / "listonly" / "part-1.csv", "a\n1\n")
        write_file(self.root / "listonly" / "plain.csv", "a\n1\n")
        self.locked("listonly", 0o100)  # --x: a file in it can be looked up by name, the folder cannot be listed
        ps = self.ps()
        self.assertEqual(ps.readability("plain"), (True, None))
        self.assertEqual(ps.readability("listing"), (False, "no file matches listonly/part-*.csv (the folder listonly cannot be read: permission denied)"))

    @unittest.skipIf(os.geteuid() == 0, "root can read a folder whatever its mode")
    def test_the_first_folder_that_cannot_be_read_is_the_one_named_even_above_a_missing_one_C42(self):
        write_file(self.root / "locked2" / "other.txt", "x\n")
        self.locked("locked2", 0o000)
        self.assertEqual(self.ps().readability("deep"), (False, "no such file: locked2/sub/deeper/file.csv (the folder locked2 cannot be read: permission denied)"))

    def test_a_dead_mount_is_named_in_the_systems_own_words_C42(self):
        (self.root / "mnt" / "drive").mkdir(parents=True)
        real, dead = os.stat, str(self.root / "mnt" / "drive")

        def stat(path, *args, **kwargs):
            if str(path) == dead:
                raise OSError(errno.EIO, os.strerror(errno.EIO))  # what a mount whose server is gone answers
            return real(path, *args, **kwargs)

        ps = self.ps()
        with mock.patch("os.stat", stat):
            self.assertEqual(ps.readability("stream"), (False, "no file matches mnt/drive/stream/* (the folder mnt/drive cannot be read: input/output error)"))

    def test_the_other_reasons_are_as_before_C42(self):
        (self.root / "reads").mkdir()
        ps = self.ps()
        self.assertEqual(ps.readability("empty"), (False, "no file matches reads/part-*.csv"))  # a folder that reads and holds no match: nothing to add
        self.assertEqual(ps.readability("nowhere"), (False, "no file matches nothere/part-*.csv (the folder nothere is not there)"))
        self.assertEqual(ps.readability("drive"), (False, "no file matches /viz-test-no-such-drive/alpha-project/hadr98_beta/* (the folder /viz-test-no-such-drive is not there)"))
        write_file(self.root / "data" / "raw.csv", "a\n1\n")
        self.assertEqual(ps.readability("raw"), (True, None))
        (self.root / "data" / "raw.csv").unlink()
        self.assertEqual(self.ps().readability("raw"), (False, "no such file: data/raw.csv"))  # the folder reads, the file is not there


# --------------------------------------------------------------------------------------------------------------
# C43 — one format for d

class OneFormatForDTests(p2.OwnProducts):
    """A band [0, 10] gives d = 1 + (x - 10) / 10: 19.99 is d = 1.999 and 16 is d = 1.6. The table printed 2.00 and 1.60 while the Attention lines of
    the scorecard and of INDEX.md printed 1.999 and 1.6; the status page printed two decimals."""

    WATCH = p2.watch_json("calib", sig=None) + p2.watch_json("lumi", sig=None)
    FILES = {"m.json": p2.mj(calib=19.99, lumi=16.0)}

    def test_the_attention_lines_the_tables_and_the_status_page_print_d_the_same_way_C43(self):
        self.iteration("it1")
        self.assertEqual(self.build()[0], 0)
        card = self.out("SCORECARD.md")
        self.assertIn("`calib` — **outside, not judged** (no significance rule): outside its expectation since it1, d = 2.00;", card)
        self.assertIn("`lumi` — **outside, not judged** (no significance rule): outside its expectation since it1, d = 1.60;", card)
        self.assertRegex(card, r"\| `calib` \|[^\n]*\| 2\.00 \|")
        self.assertRegex(card, r"\| `lumi` \|[^\n]*\| 1\.60 \|")
        index = self.out("INDEX.md")
        self.assertIn("outside its expectation since it1, d = 2.00;", index)
        self.assertRegex(index, r"\| `lumi` \| watch \(no_significance_rule\) \| — \| 1\.60 \|")
        page = self.out("STATUS.md")
        self.assertIn("`calib` — outside its expectation since it1, d = 2.00;", page)
        self.assertIn("`lumi` — outside its expectation since it1, d = 1.60;", page)
        for name in ("SCORECARD.md", "INDEX.md", "STATUS.md"):
            self.assertNotRegex(self.out(name), r"d = 1\.999|d = 1\.6[^0]", name)

    def test_viz_compare_and_viz_why_print_it_that_way_too_C43(self):
        self.iteration("it1")
        self.build()
        self.close()
        self.iteration("it2", calib=11.0, lumi=16.0)  # d = 1.1 and 1.6
        self.build()
        self.close()
        compare = self.viz("compare", "it1", "it2")[1]
        self.assertRegex(compare, r"calib\s.*\s2\.00 → 1\.10")
        self.assertRegex(compare, r"lumi\s.*\s1\.60 → 1\.60")
        history = self.viz("why", "calib")[1]
        self.assertRegex(history, r"it1\s+19\.99 ± 0\.1\s+no\s+2\.00\s")
        self.assertRegex(history, r"it2\s+11 ± 0\.1\s+no\s+1\.10\s")

    def test_inf_and_no_distance_are_as_before_C43(self):
        from vizkit.scorecard import d_cell
        from vizkit.text import format_d

        self.assertEqual([format_d(x) for x in (None, "inf", float("inf"), 0, 1.999, 1.6)], ["", "inf", "inf", "0.00", "2.00", "1.60"])
        self.assertEqual((d_cell({"d": None}), d_cell({"d": "inf"}), d_cell({"d": 1.999})), ("", "inf", "2.00"))


# --------------------------------------------------------------------------------------------------------------
# C45 — three sentences in the documents

from common import REPO  # noqa: E402


class DocSentencesTests(unittest.TestCase):
    ADOPTING = (REPO / "docs" / "ADOPTING.md").read_text(encoding="utf-8")
    HOWTO = (REPO / "docs" / "HOWTO-agents.md").read_text(encoding="utf-8")

    def flat(self, text):
        return " ".join(text.split())

    def test_the_guide_says_when_a_seal_is_recorded_and_what_follows_C45_R3_12(self):
        """Step 6-0-4-3 R3.12: the old sentence "Build once right after registering a seal" is replaced by what the tool does: a seal is recorded by ``viz build`` in the
        iteration's snapshot, ``viz check`` writes nothing (tests/test_seal_recording.py runs it), and a seal removed before that build goes unseen."""
        guide = self.flat(self.ADOPTING)
        self.assertNotIn("Build once right after registering a seal", guide)
        self.assertIn("A seal is recorded by `viz build`, in the iteration's snapshot** (`viz check` writes nothing)", guide)
        self.assertIn("a seal removed before the first build after it was registered goes unseen, so leave a registered seal in place", guide)
        self.assertIn("removing it while its step is open raises `auto-sealed-<id>-opened-early` for the user", guide)

    def test_the_guide_says_what_git_may_do_with_a_sealed_file_and_that_nothing_of_it_reaches_the_pages_C45(self):
        guide = self.flat(self.ADOPTING)
        self.assertIn("viz itself never opens a sealed file. git, which the build runs for the code digest, may hash a tracked one when it refreshes its own copy of the index; "
                      "nothing of the file reaches viz's pages, because the digest leaves products out.", guide)

    def test_the_howto_says_to_resolve_a_declared_blocker_as_superseded_and_that_the_build_does_not_link_them_C45(self):
        howto = self.flat(self.HOWTO)
        self.assertIn('resolve yours as superseded and name the automatic one (`viz block resolve B1 "superseded by auto-…"`)', howto)
        self.assertIn("the build does not link the two", howto)
        self.assertLessEqual(len(self.HOWTO.split()), 1000)  # two pages of ten-point text
        self.assertLessEqual(len(self.HOWTO.splitlines()), 110)
