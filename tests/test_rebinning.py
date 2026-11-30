"""Step 1-9: a curve that is rebinned once must not stay unknown for ever (the manager's probe of the first pass)."""

import re
import unittest

from common import TempCase, call_main, run_viz

from rebin_driver import assert_rebinning_outcome, make_rebinning_project, run_rebinning


def in_process(root):
    return lambda *args: call_main("--project", str(root), *args)


def subprocess_viz(root):
    def run(*args):
        proc = run_viz("--project", str(root), *args)
        return proc.returncode, proc.stdout, proc.stderr

    return run


class RebinningSequence(TempCase):
    """10 -> 20 -> 20 -> 20 bins, through the command line."""

    def test_in_process(self):
        root = make_rebinning_project(self.tmp)
        assert_rebinning_outcome(self, run_rebinning(root, in_process(root)))

    def test_through_bin_viz(self):
        root = make_rebinning_project(self.tmp)
        assert_rebinning_outcome(self, run_rebinning(root, subprocess_viz(root)))

    def test_what_the_scorecards_and_why_say(self):
        root = make_rebinning_project(self.tmp)
        results = run_rebinning(root, in_process(root))
        it2, it3, it4 = results[1], results[2], results[3]
        # it2: the value is shown, the comparison is not possible, and the reason is stated in words
        row = it2["row"]
        self.assertEqual((row["now"], row["previous"]), ("curve[20 bins]", "curve[10 bins]"))
        self.assertIn("**unknown** (compare_failed)", it2["md"])
        self.assertIn("could not be compared with the previous iteration", it2["md"])
        self.assertIn("comparison with iteration 'it1' failed: curve binning differs", it2["md"])
        self.assertEqual(row["within"], True)  # the distance to the expectation could still be computed
        # it3, it4: previous is the immediately preceding iteration, with the same binning
        for r, prev in ((it3, "it2"), (it4, "it3")):
            self.assertEqual((r["row"]["now"], r["row"]["previous"], r["row"]["previous_iteration"]), ("curve[20 bins]", "curve[20 bins]", prev))
            self.assertEqual(r["card"]["header"]["verdict_counts"]["unknown"], 0)
        # the snapshot of it2 stores the value, so a later iteration can use it
        why = results[-1]["why"][1]
        rows = [line for line in why.splitlines() if re.match(r"it\d", line)]
        self.assertEqual(len(rows), 4)
        self.assertRegex(rows[0], r"it1\s+curve\[10 bins\]\s+yes\s+\S+\s+as_expected\s+within_first")
        self.assertRegex(rows[1], r"it2\s+curve\[20 bins\]\s+yes\s+\S+\s+unknown\s+compare_failed")
        self.assertRegex(rows[2], r"it3\s+curve\[20 bins\]\s+yes\s+\S+\s+as_expected\s+within_no_change")
        self.assertRegex(rows[3], r"it4\s+curve\[20 bins\]\s+yes\s+\S+\s+as_expected\s+within_no_change")

    def test_the_trend_shows_the_unknown_comparison_but_not_a_gap(self):
        root = make_rebinning_project(self.tmp)
        results = run_rebinning(root, in_process(root))
        # a curve's trend is its distance d; the distance was computable at every iteration
        self.assertEqual(results[-1]["row"]["trend_text"], "▄▄▄▄")


if __name__ == "__main__":
    unittest.main()
