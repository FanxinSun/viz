"""Form ``curve``: a histogram or a set of points.

Value dict: ``x_lo`` [n] and ``x_hi`` [n] (bin edges) or ``x`` [n] (points); ``value`` [n]; ``unc`` [n] or null;
``cov`` [n][n] or null; optionally ``unc_lo`` [n] and ``unc_hi`` [n] (the downward and upward uncertainty of an asymmetric
measurement, kept for drawing: every comparison uses ``unc``, which is their mean).  Two curves are comparable only with the
same binning (same kind, length and x values).  Significance as for a vector.
"""

from __future__ import annotations

import numpy as np

from ..errors import FormError
from ..registry import register_form
from .base import ArrayForm, Elements, float_array, fmt
from .vector import check_covariance, check_unc


@register_form("curve")
class Curve(ArrayForm):
    def normalize(self, v) -> dict:
        if not isinstance(v, dict):
            raise FormError("a curve value is a mapping with x_lo/x_hi (bins) or x (points), 'value', 'unc'")
        extra = set(v) - {"x_lo", "x_hi", "x", "value", "unc", "cov", "unc_lo", "unc_hi"}
        if extra:
            raise FormError(f"unknown field(s) in a curve value: {sorted(extra)}")
        has_bins = v.get("x_lo") is not None or v.get("x_hi") is not None
        has_points = v.get("x") is not None
        if has_bins and has_points:
            raise FormError("a curve has either bin edges (x_lo, x_hi) or points (x), not both")
        if not has_bins and not has_points:
            raise FormError("a curve needs x_lo and x_hi (bin edges) or x (points)")
        if v.get("value") is None:
            raise FormError("a curve value needs 'value'")
        val = float_array(v["value"], "value", 1)
        n = val.size
        out: dict = {}
        if has_bins:
            if v.get("x_lo") is None or v.get("x_hi") is None:
                raise FormError("bin edges need both x_lo and x_hi")
            lo = float_array(v["x_lo"], "x_lo", 1, (n,))
            hi = float_array(v["x_hi"], "x_hi", 1, (n,))
            if np.any(hi <= lo):
                raise FormError("every bin needs x_hi > x_lo")
            out["x_lo"], out["x_hi"] = lo.tolist(), hi.tolist()
        else:
            out["x"] = float_array(v["x"], "x", 1, (n,)).tolist()
        out["value"] = val.tolist()
        out["unc"] = None if v.get("unc") is None else check_unc(v["unc"], (n,)).tolist()
        out["cov"] = None if v.get("cov") is None else check_covariance(v["cov"], n).tolist()
        if v.get("unc_lo") is not None or v.get("unc_hi") is not None:
            if v.get("unc_lo") is None or v.get("unc_hi") is None:
                raise FormError("asymmetric uncertainties need both unc_lo and unc_hi")
            out["unc_lo"] = check_unc(v["unc_lo"], (n,), "unc_lo").tolist()
            out["unc_hi"] = check_unc(v["unc_hi"], (n,), "unc_hi").tolist()
        return out

    def elements(self, v) -> Elements:
        v = self.normalize(v)
        val = np.array(v["value"], dtype=float)
        cov = None if v["cov"] is None else np.array(v["cov"], dtype=float)
        if v["unc"] is not None:
            unc = np.array(v["unc"], dtype=float)
        elif cov is not None:
            unc = np.sqrt(np.clip(np.diag(cov), 0.0, None))
        else:
            unc = None
        return Elements(val=val, unc=unc, cov=cov, shape=(val.size,))

    @staticmethod
    def axes(v) -> tuple:
        """("bins", x_lo, x_hi) or ("points", x, None)."""
        if "x_lo" in v:
            return "bins", np.array(v["x_lo"], dtype=float), np.array(v["x_hi"], dtype=float)
        return "points", np.array(v["x"], dtype=float), None

    def check_compatible(self, prev, now) -> None:
        p, n = self.normalize(prev), self.normalize(now)
        kp, ap, bp = self.axes(p)
        kn, an, bn = self.axes(n)
        if kp != kn:
            raise FormError(f"curve binning differs: previous has {kp}, now has {kn}")
        if ap.size != an.size:
            raise FormError(f"curve binning differs: {ap.size} {kp} before, {an.size} now")
        if not np.allclose(ap, an, rtol=1e-9, atol=1e-12) or (bp is not None and not np.allclose(bp, bn, rtol=1e-9, atol=1e-12)):
            raise FormError(f"curve binning differs: the {kp} edges/positions are not the same")

    def display(self, v) -> str:
        v = self.normalize(v)
        kind, a, _ = self.axes(v)
        return f"curve[{a.size} {'bins' if kind == 'bins' else 'points'}]"

    def element_label(self, v, index: int, symbol=None) -> str:
        """``bin 7 [7, 8)`` (bins are numbered from 0) or ``point 7 (x = 3.5)``."""
        v = self.normalize(v)
        kind, a, b = self.axes(v)
        if kind == "bins":
            return f"bin {index} [{fmt(float(a[index]))}, {fmt(float(b[index]))})"
        return f"point {index} (x = {fmt(float(a[index]))})"

    def to_json(self, v, sidecar_dir, pid):
        return self.normalize(v)

    def from_json(self, obj, sidecar_dir):
        return self.normalize(obj)
