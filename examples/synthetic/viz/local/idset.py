"""Project-local extensions of the synthetic project: a form, an expectation kind and a reader of its own.

This is how a project adds what its case needs without touching the shared tools:

* form ``idset``      a set of integers (here: the runs flagged by quality control); compared by ``{any_change: true}``
* kind ``subset_of``  the set must stay inside an ``allowed`` list; d = 0 if it is a subset, else 1 + the number of extra members
* reader ``idset_json``  reads a JSON list of integers into an ``idset``
"""

from __future__ import annotations

import numpy as np

from vizkit.errors import FormError, SpecError
from vizkit.expect import COMMON, Expect
from vizkit.forms.base import Change, Elements, Form
from vizkit.readers.basic import dig
from vizkit.registry import register_extractor, register_form, register_kind


def _ids(v) -> list:
    if not isinstance(v, dict) or set(v) != {"ids"}:
        raise FormError("an idset value is a mapping with exactly one field, 'ids'")
    ids = v["ids"]
    if not isinstance(ids, (list, tuple, set, frozenset)):
        raise FormError(f"ids must be a list of integers, got {type(ids).__name__}")
    for i in ids:
        if isinstance(i, bool) or not isinstance(i, (int, np.integer)):
            raise FormError(f"ids must be integers, got {i!r}")
    return sorted({int(i) for i in ids})


@register_form("idset")
class IdSet(Form):
    rule_sets = [{"any_change"}]
    rule_hint = "{any_change: true}"

    def normalize(self, v) -> dict:
        return {"ids": _ids(v)}

    def display(self, v) -> str:
        return "{" + ", ".join(str(i) for i in _ids(v)) + "}"

    def to_json(self, v, sidecar_dir, pid):
        return self.normalize(v)

    def from_json(self, obj, sidecar_dir):
        return self.normalize(obj)

    def elements(self, v) -> Elements:
        ids = np.array(_ids(v), dtype=float)
        return Elements(val=ids, unc=None, cov=None, shape=(ids.size,))

    def change(self, prev, now, rule) -> Change:
        self.check_rule(rule)
        a, b = set(_ids(prev)), set(_ids(now))
        moved = a != b
        detail = f"{self.display(prev)} became {self.display(now)}" if moved else f"unchanged at {self.display(now)}"
        return Change(moved, float(len(a ^ b)), "n_changed", None, detail)


def _v_subset_of(spec, form):
    extra = sorted(set(spec) - set(COMMON) - {"allowed"})
    if extra:
        raise SpecError(f"expectation kind 'subset_of': unknown field(s) {extra}")
    allowed = spec.get("allowed")
    if not isinstance(allowed, list) or not all(isinstance(i, int) and not isinstance(i, bool) for i in allowed):
        raise SpecError("expectation kind 'subset_of' needs allowed: a list of integers")


@register_kind("subset_of", forms=["idset"], validate=_v_subset_of)
def subset_of(form, value, spec, ctx):
    members, allowed = set(_ids(value)), set(spec["allowed"])
    extra = sorted(members - allowed)
    d = 0.0 if not extra else 1.0 + len(extra)
    detail = "every member is allowed" if not extra else f"members {extra} are not allowed"
    return Expect(within=d <= 1.0, d=d, detail=detail, ref_display=f"subset of {sorted(allowed)}")


@register_extractor("idset_json")
def idset_json(spec, form, ctx):
    path = ctx.path_for(spec)
    return {"ids": dig(ctx.json_doc(path), spec["value"], "value", ctx.show(path))}
