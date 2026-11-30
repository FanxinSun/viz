"""Form ``sample``: a one-dimensional set of values (a distribution).  Value dict: ``values`` (a numpy array in memory).

Significance: {test: ks|ad, nsigma: k}  two-sample Kolmogorov-Smirnov (scipy.stats.ks_2samp) or Anderson-Darling
(scipy.stats.anderson_ksamp) with p < p_k;  {any_change: true}  any element differs (compared after sorting).
A sample is serialised to a sidecar ``<sidecar_dir>/<pid>.npz`` whose sha256 is stored in the snapshot JSON.
The Anderson-Darling p-value is scipy's asymptotic one, limited to [0.001, 0.25].
"""

from __future__ import annotations

import io as _io
import warnings
from pathlib import Path

import numpy as np

from .. import io
from ..errors import FormError, SidecarError, SpecError
from ..registry import register_form
from .base import Change, Elements, Form, changed, float_array, fmt, p_from_nsigma


def two_sample_p(test: str, a: np.ndarray, b: np.ndarray) -> float:
    """p-value of the two-sample test ``ks`` or ``ad``."""
    if test == "ks":
        from scipy.stats import ks_2samp

        return float(ks_2samp(a, b).pvalue)
    if test == "ad":
        from scipy.stats import anderson_ksamp

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # scipy warns when the p-value is capped/floored
            try:
                res = anderson_ksamp([a, b], variant="midrank")
            except TypeError:  # older scipy has no 'variant'
                res = anderson_ksamp([a, b])
        p = getattr(res, "pvalue", None)
        if p is None:
            p = res.significance_level
        return float(p)
    raise SpecError(f"unknown two-sample test '{test}' (use ks or ad)")


@register_form("sample")
class Sample(Form):
    rule_sets = [{"any_change"}, {"test", "nsigma"}]
    rule_hint = "{any_change: true} or {test: ks|ad, nsigma: k}"

    def check_rule(self, rule) -> None:
        if isinstance(rule, dict) and set(rule) == {"nsigma"}:
            raise SpecError("a sample's {nsigma: k} requires a test: use {test: ks, nsigma: k} or {test: ad, nsigma: k}")
        super().check_rule(rule)

    def normalize(self, v) -> dict:
        if not isinstance(v, dict) or set(v) != {"values"}:
            raise FormError("a sample value is a mapping with exactly one field, 'values'")
        return {"values": float_array(v["values"], "values", 1)}

    def coerce(self, obj) -> dict:
        if isinstance(obj, (list, tuple, np.ndarray)):
            return self.normalize({"values": list(obj)})
        return self.normalize(obj)

    def elements(self, v) -> Elements:
        arr = self.normalize(v)["values"]
        return Elements(val=arr.ravel(), unc=None, cov=None, shape=(arr.size,))

    def display(self, v) -> str:
        arr = self.normalize(v)["values"]
        return f"sample n={arr.size}, mean {fmt(float(arr.mean()))}"

    # ---- serialisation: the array goes to a sidecar -----------------------------------------------------

    def to_json(self, v, sidecar_dir, pid):
        if sidecar_dir is None:
            raise FormError("a sample needs a sidecar directory to be serialised")
        arr = self.normalize(v)["values"]
        directory = Path(sidecar_dir)
        directory.mkdir(parents=True, exist_ok=True)
        buf = _io.BytesIO()
        np.savez(buf, values=arr)
        data = buf.getvalue()
        io.atomic_write_bytes(directory / f"{pid}.npz", data)
        return {"n": int(arr.size), "mean": float(arr.mean()), "sidecar": f"{pid}.npz", "sha256": io.sha256_bytes(data)}

    def from_json(self, obj, sidecar_dir):
        if sidecar_dir is None:
            raise FormError("a sample needs its sidecar directory to be read")
        if not isinstance(obj, dict) or not {"n", "sidecar", "sha256"} <= set(obj):
            raise FormError("a serialised sample has n, sidecar and sha256")
        path = Path(sidecar_dir) / obj["sidecar"]
        try:
            data = io.read_bytes_input(path)
        except FileNotFoundError:
            raise SidecarError(f"sample sidecar {path} is missing") from None
        if io.sha256_bytes(data) != obj["sha256"]:
            raise SidecarError(f"sample sidecar {path} was altered (sha256 does not match the snapshot)")
        with np.load(_io.BytesIO(data), allow_pickle=False) as npz:
            arr = np.array(npz["values"], dtype=float)
        if arr.size != obj["n"]:
            raise FormError(f"sample sidecar {path} has {arr.size} values, the snapshot says {obj['n']}")
        return {"values": arr}

    # ---- comparison -------------------------------------------------------------------------------------

    def change(self, prev, now, rule) -> Change:
        self.check_rule(rule)
        a = np.sort(self.normalize(prev)["values"])
        b = np.sort(self.normalize(now)["values"])
        if "any_change" in rule:
            if a.size != b.size:
                return Change(True, float(max(a.size, b.size)), "n_changed", None, f"sample sizes differ: {a.size} vs {b.size}")
            count = int(np.sum(changed(a, b)))
            return Change(count > 0, float(count), "n_changed", None, f"{count} of {a.size} elements changed")
        test, k = rule["test"], float(rule["nsigma"])
        p = two_sample_p(test, a, b)
        p_n = p_from_nsigma(k)
        detail = f"{test.upper()} p = {p:.3g}, significant if p < {p_n:.3g} ({fmt(k)} sigma); n = {a.size} vs {b.size}"
        return Change(p < p_n, p, f"p_{test}", None, detail)
