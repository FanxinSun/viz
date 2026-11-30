"""Form ``scalar``: one number with an uncertainty.  Value dict: ``value`` (float), ``unc`` (float >= 0, default 0)."""

from __future__ import annotations

import math

import numpy as np

from ..errors import FormError
from ..registry import register_form
from .base import Change, Elements, Form, changed, fmt, number, p_from_nsigma, sign_of_change  # noqa: F401


@register_form("scalar")
class Scalar(Form):
    """Significance: {nsigma: k} z = |d|/sqrt(s^2+s_p^2) >= k;  {abs: a} |d| >= a;  {rel: r} |d|/|prev| >= r;
    {any_change: true} d != 0 (beyond 1e-12 relative)."""

    def normalize(self, v) -> dict:
        if not isinstance(v, dict):
            raise FormError("a scalar value is a mapping with 'value' and an optional 'unc'")
        extra = set(v) - {"value", "unc"}
        if extra:
            raise FormError(f"unknown field(s) in a scalar value: {sorted(extra)}")
        if "value" not in v:
            raise FormError("a scalar value needs 'value'")
        value = number(v["value"], "value")
        unc = 0.0 if v.get("unc") is None else number(v["unc"], "unc")
        if unc < 0:
            raise FormError(f"unc must be >= 0, got {unc}")
        return {"value": value, "unc": unc}

    def coerce(self, obj) -> dict:
        if isinstance(obj, (int, float, np.integer, np.floating)) and not isinstance(obj, bool):
            return self.normalize({"value": obj})
        return self.normalize(obj)

    def display(self, v) -> str:
        v = self.normalize(v)
        return fmt(v["value"]) + (f" ± {fmt(v['unc'])}" if v["unc"] > 0 else "")

    def summary(self, v):
        return self.normalize(v)["value"]

    def element_label(self, v, index: int, symbol=None) -> str:
        return ""  # a scalar has nothing to point at

    def elements(self, v) -> Elements:
        v = self.normalize(v)
        return Elements(val=np.array([v["value"]]), unc=np.array([v["unc"]]), cov=None, shape=())

    def to_json(self, v, sidecar_dir, pid):
        return self.normalize(v)

    def from_json(self, obj, sidecar_dir):
        return self.normalize(obj)

    def change(self, prev, now, rule) -> Change:
        self.check_rule(rule)
        p, n = self.normalize(prev), self.normalize(now)
        pv, nv = p["value"], n["value"]
        delta = nv - pv
        moved = bool(changed(pv, nv))
        direction = sign_of_change(pv, nv)
        context = f"now {self.display(n)}, previous {self.display(p)}"
        if "nsigma" in rule:
            k = float(rule["nsigma"])
            var = n["unc"] ** 2 + p["unc"] ** 2
            z = abs(delta) / math.sqrt(var) if var > 0 else (math.inf if moved else 0.0)
            return Change(z >= k, z, "z", direction, f"z = {fmt(z)}, significant if >= {fmt(k)}; {context}")
        if "abs" in rule:
            a = float(rule["abs"])
            return Change(abs(delta) >= a, abs(delta), "abs", direction, f"|delta| = {fmt(abs(delta))}, significant if >= {fmt(a)}; {context}")
        if "rel" in rule:
            r = float(rule["rel"])
            if pv == 0:
                rel = math.inf if moved else 0.0
            else:
                rel = abs(delta) / abs(pv)
            return Change(rel >= r, rel, "rel", direction, f"|delta|/|prev| = {fmt(rel)}, significant if >= {fmt(r)}; {context}")
        return Change(moved, abs(delta), "delta", direction, f"{'changed' if moved else 'unchanged'}; {context}")
