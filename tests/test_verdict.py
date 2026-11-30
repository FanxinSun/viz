import math
import unittest

import common  # noqa: F401

from vizkit.errors import EngineGap
from vizkit.forms.base import Change
from vizkit.verdict import CODES, VERDICTS, Decision, Facts, decide, reason_sentence


def change(significant, direction=None, statistic=5.0):
    return Change(significant, statistic, "z", direction, "")


def facts(**kw):
    """A parameter with a previous value, within, at the same distance, no significant change - then overrides."""
    base = dict(pid="p", has_previous=True, within=True, d=0.5, prev_d=0.5, change=change(False, 0), earlier_within=(True,))
    base.update(kw)
    return Facts(**base)


def direction(better="lower", **kw):
    return facts(is_direction=True, better=better, within=None, d=None, prev_d=None, earlier_within=(None,), **kw)


class Row(unittest.TestCase):
    def check(self, f, verdict, reason):
        got = decide(f)
        self.assertEqual((got.verdict, got.reason), (verdict, reason))
        self.assertIsInstance(got, Decision)
        self.assertEqual(got.sentence, reason_sentence(reason))
        self.assertEqual(CODES[reason][0], verdict)


class TableRows(Row):
    """One test per row of the table of sub-plan 1-5 (21 rows: 1a-c, 2, 3, 4a-c, 5, 6a-d, 7a-h)."""

    def test_row_1a_extract_failed(self):
        self.check(Facts(pid="p", extract_failed=True), "unknown", "extract_failed")

    def test_row_1b_compare_failed(self):
        self.check(facts(compare_failed=True, change=None), "unknown", "compare_failed")

    def test_row_1c_expectation_failed(self):
        self.check(facts(expectation_failed=True, within=None, d=None), "unknown", "expectation_failed")

    def test_row_2_no_expectation(self):
        self.check(Facts(pid="p", has_expectation=False), "watch", "no_expectation")

    def test_row_3_no_significance_rule(self):
        self.check(Facts(pid="p", has_rule=False), "watch", "no_significance_rule")

    def test_row_4a_first_value_of_a_direction_kind(self):
        self.check(Facts(pid="p", is_direction=True, better="lower", has_previous=False), "watch", "first_value_direction")

    def test_row_4b_first_value_within(self):
        self.check(Facts(pid="p", has_previous=False, within=True, d=0.4), "as_expected", "within_first")

    def test_row_4c_first_value_outside(self):
        self.check(Facts(pid="p", has_previous=False, within=False, d=3.0), "unexpected", "outside_at_first")

    def test_row_5_non_reproducible(self):
        self.check(facts(change=change(True, 1), same_context=True), "unexpected", "non_reproducible")

    def test_row_6a_better_direction_not_significant(self):
        self.check(direction("lower", change=change(False, -1)), "as_expected", "better_direction_not_significant")
        self.check(direction("higher", change=change(False, 1)), "as_expected", "better_direction_not_significant")

    def test_row_6b_direction_kind_otherwise(self):
        self.check(direction("lower", change=change(False, 0)), "unchanged", "no_significant_change")
        self.check(direction("lower", change=change(False, 1)), "unchanged", "no_significant_change")
        self.check(direction("higher", change=change(False, -1)), "unchanged", "no_significant_change")

    def test_row_6c_within_no_change(self):
        self.check(facts(within=True, change=change(False, 0)), "as_expected", "within_no_change")

    def test_row_6d_outside_no_change(self):
        self.check(facts(within=False, d=3.0, prev_d=3.0, change=change(False, 0), earlier_within=(False,)), "unchanged", "outside_no_change")

    def test_row_7a_side_effect(self):
        self.check(facts(change=change(True, 1), targets=("q",)), "unexpected", "side_effect")

    def test_row_7b_left_expectation(self):
        self.check(facts(within=False, d=1.3, prev_d=0.4, change=change(True, 1), earlier_within=(True, True)), "unexpected", "left_expectation")
        self.check(facts(within=False, d=1.3, prev_d=0.4, change=change(True, 1), earlier_within=(True,), targets=("p", "q")), "unexpected", "left_expectation")

    def test_row_7c_better_direction(self):
        self.check(direction("lower", change=change(True, -1)), "improved", "better_direction")
        self.check(direction("higher", change=change(True, 1)), "improved", "better_direction")

    def test_row_7d_worse_direction(self):
        self.check(direction("lower", change=change(True, 1)), "worse", "worse_direction")
        self.check(direction("higher", change=change(True, -1)), "worse", "worse_direction")

    def test_row_7e_closer(self):
        self.check(facts(d=0.1, prev_d=0.9, change=change(True, -1)), "improved", "closer")

    def test_row_7f_farther(self):
        self.check(facts(d=0.6, prev_d=0.0, change=change(True, 1)), "worse", "farther")

    def test_row_7g_within_moved(self):
        self.check(facts(within=True, d=0.0, prev_d=0.0, change=change(True, 1)), "as_expected", "within_moved")

    def test_row_7h_outside_moved(self):
        self.check(facts(within=False, d=2.0, prev_d=2.0, change=change(True, 1), earlier_within=(False,)), "unchanged", "outside_moved")


class PrecedenceTests(Row):
    def test_first_matching_rule_wins(self):
        # 1a beats everything, 1b beats 1c, and 1b/1c beat 2 and 3 (a watch parameter whose comparison raised is unknown)
        self.check(Facts(pid="p", extract_failed=True, compare_failed=True, expectation_failed=True, has_expectation=False, has_rule=False),
                   "unknown", "extract_failed")
        self.check(facts(compare_failed=True, expectation_failed=True, change=None), "unknown", "compare_failed")
        self.check(facts(expectation_failed=True, has_expectation=False, has_rule=False, within=None, d=None), "unknown", "expectation_failed")
        self.check(facts(compare_failed=True, has_expectation=False, change=None), "unknown", "compare_failed")
        # 2 beats 3 and 4
        self.check(Facts(pid="p", has_expectation=False, has_rule=False, has_previous=False), "watch", "no_expectation")
        # 3 beats 4 and 5
        self.check(facts(has_rule=False, change=change(True, 1), same_context=True), "watch", "no_significance_rule")
        # 4 beats nothing below (no previous means no comparison)
        self.check(Facts(pid="p", has_previous=False, is_direction=True, better="lower", within=False), "watch", "first_value_direction")
        # 5 beats 7a, 7b, 7c, 7e
        self.check(facts(change=change(True, 1), same_context=True, targets=("q",)), "unexpected", "non_reproducible")
        self.check(direction("lower", change=change(True, -1), same_context=True), "unexpected", "non_reproducible")
        self.check(facts(within=False, d=2.0, prev_d=0.1, change=change(True, 1), same_context=True), "unexpected", "non_reproducible")
        # 5 needs a significant change: the same context with no change is a plain 6
        self.check(facts(change=change(False, 0), same_context=True), "as_expected", "within_no_change")
        # 7a beats 7b, 7c and 7e
        self.check(facts(within=False, d=2.0, prev_d=0.1, change=change(True, 1), targets=("q",)), "unexpected", "side_effect")
        self.check(direction("lower", change=change(True, -1), targets=("q",)), "unexpected", "side_effect")
        # 7b beats 7e/7f
        self.check(facts(within=False, d=1.1, prev_d=0.9, change=change(True, 1)), "unexpected", "left_expectation")

    def test_declared_targets_are_what_makes_a_change_a_side_effect(self):
        self.check(facts(change=change(True, 1), targets=()), "as_expected", "within_moved")  # no targets declared: no side effect
        self.check(facts(change=change(True, 1), targets=("p",)), "as_expected", "within_moved")  # targeted: not a side effect

    def test_7b_needs_the_expectation_to_have_been_met_at_every_earlier_iteration(self):
        for earlier in ((True, False), (False,), (None,), (True, None), ()):
            f = facts(within=False, d=2.0, prev_d=1.5, change=change(True, 1), earlier_within=earlier)
            self.assertEqual(decide(f).reason, "farther", earlier)

    def test_7b_cannot_fire_for_kinds_without_a_distance(self):
        f = direction("lower", change=change(True, -1))
        self.assertNotEqual(decide(f).reason, "left_expectation")


class DistanceEdgeTests(Row):
    def test_infinite_distances(self):
        inf = math.inf
        self.check(facts(within=True, d=0.0, prev_d=inf, change=change(True, -1), earlier_within=(False,)), "improved", "closer")
        self.check(facts(within=False, d=inf, prev_d=0.0, change=change(True, 1), earlier_within=(True,), targets=("p",)), "unexpected", "left_expectation")
        self.check(facts(within=False, d=inf, prev_d=1.5, change=change(True, 1), earlier_within=(False,)), "worse", "farther")
        self.check(facts(within=False, d=inf, prev_d=inf, change=change(True, 1), earlier_within=(False,)), "unchanged", "outside_moved")

    def test_equal_distances_tolerate_float_noise(self):
        self.check(facts(d=0.3, prev_d=0.3 + 1e-14, change=change(True, 1)), "as_expected", "within_moved")
        self.check(facts(d=0.3 + 1e-6, prev_d=0.3, change=change(True, 1)), "worse", "farther")
        self.check(facts(d=0.3, prev_d=0.3 + 1e-6, change=change(True, -1)), "improved", "closer")


class EngineGapTests(unittest.TestCase):
    def gap(self, f):
        with self.assertRaises(EngineGap) as cm:
            decide(f)
        self.assertIn("report it as a defect of viz", str(cm.exception))
        self.assertIn("'p'", str(cm.exception))

    def test_cases_the_table_does_not_cover_are_reported_not_guessed(self):
        self.gap(Facts(pid="p", has_previous=False, within=None))  # no previous and no distance
        self.gap(facts(change=None))  # a previous value and a rule but no comparison
        self.gap(facts(within=None, d=None, change=change(False, 0)))  # not significant, no distance
        self.gap(facts(within=None, d=None, prev_d=None, change=change(True, 1)))  # significant, no distance
        self.gap(facts(within=True, d=None, prev_d=0.5, change=change(True, 1)))  # significant, no distance now
        self.gap(direction("lower", change=change(True, 0)))  # significant but no direction
        self.gap(facts(is_direction=True, better=None, within=None, change=change(False, 0)))  # direction kind without 'better'


class MissingPreviousDistanceTests(Row):
    """P may hold a value without a distance (its expectation could not be evaluated there, rule 1c): 7e and 7f cannot
    apply, the comparison falls to 7g or 7h on the current ``within``, and the decision says so."""

    def test_within_now_falls_to_7g(self):
        got = decide(facts(within=True, d=0.3, prev_d=None, change=change(True, 1), earlier_within=(None,)))
        self.assertEqual((got.verdict, got.reason, got.prev_distance_missing), ("as_expected", "within_moved", True))

    def test_outside_now_falls_to_7h(self):
        got = decide(facts(within=False, d=2.0, prev_d=None, change=change(True, 1), earlier_within=(None,)))
        self.assertEqual((got.verdict, got.reason, got.prev_distance_missing), ("unchanged", "outside_moved", True))

    def test_7b_cannot_fire_when_an_earlier_within_is_unknown(self):
        # the expectation was never evaluated at P: "an earlier None is never within"
        got = decide(facts(within=False, d=2.0, prev_d=None, change=change(True, 1), earlier_within=(True, None)))
        self.assertEqual(got.reason, "outside_moved")

    def test_the_other_rules_are_not_affected(self):
        for kwargs, reason in (
            (dict(change=change(False, 0)), "within_no_change"),  # 6c: no change needs no previous distance
            (dict(change=change(True, 1), targets=("q",)), "side_effect"),  # 7a first
            (dict(change=change(True, 1), same_context=True), "non_reproducible"),  # 5 first
        ):
            got = decide(facts(prev_d=None, earlier_within=(None,), **kwargs))
            self.assertEqual((got.reason, got.prev_distance_missing), (reason, False), reason)
        got = decide(direction("lower", change=change(True, -1)))  # a direction kind never needs a distance
        self.assertEqual((got.reason, got.prev_distance_missing), ("better_direction", False))

    def test_a_known_previous_distance_is_used_as_before(self):
        got = decide(facts(within=True, d=0.1, prev_d=0.9, change=change(True, -1)))
        self.assertEqual((got.reason, got.prev_distance_missing), ("closer", False))


class CodeTableTests(unittest.TestCase):
    def test_twenty_two_reason_codes_with_valid_verdicts_and_sentences(self):  # step 5-6 (C37) added `sealed` to the 21 of step 1-2
        self.assertEqual(len(CODES), 22)
        for code, (verdict, sentence) in CODES.items():
            self.assertIn(verdict, VERDICTS, code)
            self.assertTrue(sentence and sentence == sentence.strip() and not sentence.endswith("."), code)

    def test_the_table_of_the_step_file(self):
        expected = {
            "sealed": "watch",  # step 5-6 (C37)
            "extract_failed": "unknown", "compare_failed": "unknown", "expectation_failed": "unknown", "no_expectation": "watch", "no_significance_rule": "watch",
            "first_value_direction": "watch", "within_first": "as_expected", "outside_at_first": "unexpected",
            "non_reproducible": "unexpected", "better_direction_not_significant": "as_expected",
            "no_significant_change": "unchanged", "within_no_change": "as_expected", "outside_no_change": "unchanged",
            "side_effect": "unexpected", "left_expectation": "unexpected", "better_direction": "improved",
            "worse_direction": "worse", "closer": "improved", "farther": "worse", "within_moved": "as_expected",
            "outside_moved": "unchanged",
        }
        self.assertEqual({c: v for c, (v, _) in CODES.items()}, expected)

    def test_the_sentence_given_in_the_step_file(self):
        self.assertEqual(reason_sentence("side_effect"), "changed significantly although this iteration did not target it")


if __name__ == "__main__":
    unittest.main()
