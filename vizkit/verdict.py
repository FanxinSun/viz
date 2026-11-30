"""The verdict engine: the decision procedure of sub-plan 1-5, implemented exactly.

For parameter p at the iteration I being built, P is the newest closed iteration before I in which p has a known value.
``within`` and ``d`` come from the expectation, ``change`` from the form's comparator under p's significance rule.
First matching rule wins:

    #   condition                                                        verdict      reason code
    0   the parameter reads a sealed product (C37): nothing was read     watch        sealed
    1a  the value could not be extracted                                 unknown      extract_failed
    1b  extracted, but the comparison with P raised (binning changed)    unknown      compare_failed
    1c  extracted, but the expectation could not be evaluated            unknown      expectation_failed
    2   no expectation, or kind watch                                    watch        no_expectation
    3   no significance rule                                             watch        no_significance_rule
    4a  no previous, and a direction kind                                watch        first_value_direction
    4b  no previous, and within                                          as_expected  within_first
    4c  no previous, and not within                                      unexpected   outside_at_first
    5   significant, and I and P have equal config_digest, code_digest   unexpected   non_reproducible
        and inputs
    6a  not significant, direction kind, direction = the better sense    as_expected  better_direction_not_significant
    6b  not significant, direction kind, otherwise                       unchanged    no_significant_change
    6c  not significant, within                                          as_expected  within_no_change
    6d  not significant, not within                                      unchanged    outside_no_change
    7a  significant, targets declared, p not among them                  unexpected   side_effect
    7b  significant, p was within at every earlier iteration where it    unexpected   left_expectation
        had a value, and is not within now
    7c  significant, direction kind, the better sense                    improved     better_direction
    7d  significant, direction kind, the worse sense                     worse        worse_direction
    7e  significant, d_now < d_prev                                      improved     closer
    7f  significant, d_now > d_prev                                      worse        farther
    7g  significant, d equal, within                                     as_expected  within_moved
    7h  significant, d equal, not within                                 unchanged    outside_moved

Rules 7b, 6c-6d and 7e-7h apply only where ``within`` is a boolean; for kinds whose ``within`` is None (direction,
watch) an earlier None is never "within", so 7b cannot fire. P is the newest closed iteration in which the parameter
has a known *value*, whatever its verdict (a value stored under rule 1b or 1c still counts, otherwise a rebinned curve
would stay unknown for ever). P may then hold no distance (rule 1c): rules 7e and 7f cannot apply and the comparison
falls to 7g or 7h on the current ``within``; the decision says so (``prev_distance_missing``). A case the table does not
cover raises EngineGap: it is reported as a defect of viz, never papered over.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional, Sequence

from .errors import EngineGap
from .forms.base import Change

#: reason code -> (verdict, plain-language sentence for the scorecard)
CODES = {
    "sealed": ("watch", "a product it reads is sealed until its step closes, so nothing was read"),
    "extract_failed": ("unknown", "the value could not be extracted from the products"),
    "compare_failed": ("unknown", "the value was extracted, but it could not be compared with the previous iteration's (for example its binning changed)"),
    "expectation_failed": ("unknown", "the value was extracted, but its expectation could not be evaluated (for example an unreadable reference)"),
    "no_expectation": ("watch", "no expectation is declared, so only the trend is shown"),
    "no_significance_rule": ("watch", "no significance rule is declared, so no change verdict is computed; the trend is shown"),
    "first_value_direction": ("watch", "first value of a parameter that has a direction but no absolute target; it sets the starting point"),
    "within_first": ("as_expected", "first value, and it is within the expectation"),
    "outside_at_first": ("unexpected", "first value, and it is already outside the expectation"),
    "non_reproducible": ("unexpected", "changed significantly although configuration, code and inputs are identical to the previous iteration"),
    "better_direction_not_significant": ("as_expected", "moved in the better direction, though not significantly"),
    "no_significant_change": ("unchanged", "no significant change"),
    "within_no_change": ("as_expected", "no significant change, and within the expectation"),
    "outside_no_change": ("unchanged", "no significant change, and still outside the expectation"),
    "side_effect": ("unexpected", "changed significantly although this iteration did not target it"),
    "left_expectation": ("unexpected", "changed significantly and left the expectation it had met at every earlier iteration"),
    "better_direction": ("improved", "moved significantly in the better direction"),
    "worse_direction": ("worse", "moved significantly in the worse direction"),
    "closer": ("improved", "changed significantly and is now closer to the expectation"),
    "farther": ("worse", "changed significantly and is now farther from the expectation"),
    "within_moved": ("as_expected", "changed significantly but stayed within the expectation at the same distance"),
    "outside_moved": ("unchanged", "changed significantly but is still outside the expectation at the same distance"),
}

VERDICTS = ("as_expected", "improved", "worse", "unexpected", "unchanged", "watch", "unknown")


@dataclass
class Facts:
    """Everything the decision procedure looks at, for one parameter at one iteration."""

    pid: str
    sealed: bool = False  # rule 0: the parameter reads a product that is sealed until its step closes (nothing was read)
    extract_failed: bool = False  # rule 1a: the value could not be extracted
    compare_failed: bool = False  # rule 1b: extracted, but the comparison with P raised
    expectation_failed: bool = False  # rule 1c: extracted, but the expectation could not be evaluated
    has_expectation: bool = True  # an expectation of a kind other than watch
    is_direction: bool = False
    better: Optional[str] = None  # "higher" or "lower", for a direction kind
    has_rule: bool = True  # a significance rule is declared
    has_previous: bool = False  # a closed earlier iteration in which p has a known value
    within: Optional[bool] = None
    d: Optional[float] = None
    change: Optional[Change] = None  # the comparator's result against P
    targets: Sequence[str] = ()  # the iteration's declared targets (empty: none declared)
    same_context: bool = False  # I and P have equal config_digest, code_digest and inputs
    prev_d: Optional[float] = None
    earlier_within: Sequence[Optional[bool]] = field(default_factory=tuple)  # within at every earlier iteration with a value


@dataclass(frozen=True)
class Decision:
    verdict: str
    reason: str
    prev_distance_missing: bool = False  # 7g/7h reached because P holds no distance to compare with

    @property
    def sentence(self) -> str:
        return CODES[self.reason][1]


def _decision(code: str, **flags) -> Decision:
    return Decision(CODES[code][0], code, **flags)


def reason_sentence(code: str) -> str:
    return CODES[code][1]


def _gap(f: Facts, why: str) -> EngineGap:
    return EngineGap(f"the verdict table does not cover this case ({why}) for parameter '{f.pid}': report it as a defect of viz")


def _better_sense(f: Facts) -> int:
    if f.better == "lower":
        return -1
    if f.better == "higher":
        return 1
    raise _gap(f, "a direction kind without better: higher|lower")


def decide(f: Facts) -> Decision:
    # 0
    if f.sealed:
        return _decision("sealed")
    # 1a, 1b, 1c
    if f.extract_failed:
        return _decision("extract_failed")
    if f.compare_failed:
        return _decision("compare_failed")
    if f.expectation_failed:
        return _decision("expectation_failed")
    # 2
    if not f.has_expectation:
        return _decision("no_expectation")
    # 3
    if not f.has_rule:
        return _decision("no_significance_rule")
    # 4
    if not f.has_previous:
        if f.is_direction:
            return _decision("first_value_direction")
        if f.within is True:
            return _decision("within_first")
        if f.within is False:
            return _decision("outside_at_first")
        raise _gap(f, "no previous value and no distance to the expectation")
    ch = f.change
    if ch is None:
        raise _gap(f, "a previous value and a significance rule but no comparison")
    # 5
    if ch.significant and f.same_context:
        return _decision("non_reproducible")
    # 6
    if not ch.significant:
        if f.is_direction:
            return _decision("better_direction_not_significant" if ch.direction == _better_sense(f) else "no_significant_change")
        if f.within is True:
            return _decision("within_no_change")
        if f.within is False:
            return _decision("outside_no_change")
        raise _gap(f, "no significant change and no distance to the expectation")
    # 7
    if f.targets and f.pid not in f.targets:
        return _decision("side_effect")
    if f.within is False and len(f.earlier_within) > 0 and all(w is True for w in f.earlier_within):
        return _decision("left_expectation")
    if f.is_direction:
        better = _better_sense(f)
        if ch.direction == better:
            return _decision("better_direction")
        if ch.direction == -better:
            return _decision("worse_direction")
        raise _gap(f, "a significant change with no direction")
    if f.within is None or f.d is None:
        raise _gap(f, "a significant change without a distance to the expectation")
    if f.prev_d is None:  # P holds a value but no distance (its expectation could not be evaluated there)
        return _decision("within_moved" if f.within else "outside_moved", prev_distance_missing=True)
    if math.isclose(f.d, f.prev_d, rel_tol=1e-12, abs_tol=1e-12):
        return _decision("within_moved" if f.within else "outside_moved")
    return _decision("closer" if f.d < f.prev_d else "farther")
