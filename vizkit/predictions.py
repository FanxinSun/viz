"""Predictions: the direction an iteration's hypothesis expects a target to move (step 3-0, C5).

``viz iter open ... --targets a,b --predict "a:higher,b:closer"`` stores ``predictions: {param: kind}`` in the iteration's record.
Each prediction names a target, and ``higher`` / ``lower`` are allowed on scalars only. After the build the scorecard header says,
for each target, whether the outcome was as predicted. The verdicts themselves do not change: a prediction is read against the
verdict engine's own facts (is the change significant, its sign, the distance now and before), it never feeds into them.

Outcome of one target with a prediction (the labels are the manager's, 3-0):

* ``higher``    as predicted if the change is significant and delta > 0; against prediction if significant and delta < 0.
* ``lower``     mirrors ``higher``.
* ``closer``    as predicted if significant and d_now < d_prev; against prediction if significant and d_now > d_prev.
* ``farther``   mirrors ``closer``.
* ``unchanged`` as predicted if the change is not significant; against prediction if it is.
* ``any``       as predicted if the change is significant.
* otherwise "not significant"; a target without a prediction is "no prediction".

One label is added where nothing was tested at all: **"not judged"**, with a note saying why (no change was computed: a first
iteration, no significance rule, an unknown value or a failed comparison; or the distance needed by ``closer`` / ``farther`` is not
available or did not move). "Not significant" would read as a finding there.
"""

from __future__ import annotations

import math
from typing import Dict, Optional, Sequence, Tuple

from .errors import Refused

KINDS = ("higher", "lower", "closer", "farther", "unchanged", "any")
SCALAR_ONLY = ("higher", "lower")
AS_PREDICTED, AGAINST, NOT_SIGNIFICANT, NO_PREDICTION, NOT_JUDGED = (
    "as predicted", "against prediction", "not significant", "no prediction", "not judged")


def parse(text: Optional[str]) -> Dict[str, str]:
    """``"a:higher,b:lower"`` as ``{"a": "higher", "b": "lower"}``. A malformed item or a parameter named twice is refused."""
    out: Dict[str, str] = {}
    for item in (text or "").split(","):
        item = item.strip()
        if not item:
            continue
        if item.count(":") != 1 or not all(part.strip() for part in item.split(":")):
            raise Refused(f"cannot read the prediction {item!r}: write it as parameter:kind, kind one of {', '.join(KINDS)}")
        pid, kind = (part.strip() for part in item.split(":"))
        if pid in out:
            raise Refused(f"parameter '{pid}' has two predictions ({out[pid]} and {kind}): give one")
        out[pid] = kind
    return out


def validate(predictions: Dict[str, str], targets: Sequence[str], watch) -> Dict[str, str]:
    """The predictions as stored (in the order of the targets), or ``Refused``: each must name a target, be one of ``KINDS``, and
    ``higher`` / ``lower`` need a scalar parameter."""
    for pid, kind in predictions.items():
        if pid not in targets:
            raise Refused(f"the prediction for '{pid}' needs '{pid}' among the targets (targets: {', '.join(targets) or 'none'})")
        if kind not in KINDS:
            raise Refused(f"prediction '{pid}:{kind}': the kind must be one of {', '.join(KINDS)}")
        if kind in SCALAR_ONLY and watch is not None and pid in watch.by_id and watch.by_id[pid].form_name != "scalar":
            raise Refused(f"prediction '{pid}:{kind}': higher and lower are for scalars; '{pid}' is a {watch.by_id[pid].form_name}"
                          " (use closer, farther, unchanged or any)")
    return {pid: predictions[pid] for pid in targets if pid in predictions}


def _finite(x) -> bool:
    return x is not None and not (isinstance(x, float) and math.isnan(x))


def outcome(kind: Optional[str], change, d_now: Optional[float], d_prev: Optional[float]) -> Tuple[str, Optional[str]]:
    """(label, note) of one target. ``change`` is the comparison with the previous iteration (``forms.base.Change`` or None);
    ``d_now`` and ``d_prev`` are the distances to the expectation now and in the previous iteration."""
    if kind is None:
        return NO_PREDICTION, None
    if change is None:
        return NOT_JUDGED, "no change was computed (first iteration, no significance rule, no value, or a failed comparison)"
    significant = bool(change.significant)
    if kind == "unchanged":
        return (AGAINST, None) if significant else (AS_PREDICTED, None)
    if kind == "any":
        return (AS_PREDICTED, None) if significant else (NOT_SIGNIFICANT, None)
    if not significant:
        return NOT_SIGNIFICANT, None
    if kind in SCALAR_ONLY:
        sign = change.direction
        if not sign:
            return NOT_JUDGED, "the change has no direction"
        up = sign > 0
        return (AS_PREDICTED, None) if up == (kind == "higher") else (AGAINST, None)
    # closer / farther: the distance to the expectation
    if not (_finite(d_now) and _finite(d_prev)):
        return NOT_JUDGED, "the distance to the expectation is not available now or before"
    if d_now == d_prev:
        return NOT_JUDGED, "the distance to the expectation did not move"
    nearer = d_now < d_prev
    return (AS_PREDICTED, None) if nearer == (kind == "closer") else (AGAINST, None)
