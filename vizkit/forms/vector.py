"""Form ``vector``: n numbers.  Value dict: ``value`` [n], ``unc`` [n] or null, ``cov`` [n][n] or null.

Significance (flattened): {nsigma: k} chi^2 of the change with S = S_now + S_prev (cov if given, else diag unc^2),
p = chi2_sf(chi^2, n) < p_k;  {abs: a} max|d_i| >= a;  {rel: r} max|d_i|/|prev_i| >= r;  {any_change: true}.
"""

from __future__ import annotations

import numpy as np

from ..errors import FormError
from ..registry import register_form
from .base import ArrayForm, Elements, fmt, float_array  # noqa: F401


def check_covariance(cov, n: int) -> np.ndarray:
    c = float_array(cov, "cov", 2, (n, n))
    scale = float(np.max(np.abs(c))) or 1.0
    if not np.allclose(c, c.T, rtol=1e-8, atol=1e-12 * scale):
        raise FormError("cov is not symmetric")
    w = np.linalg.eigvalsh(0.5 * (c + c.T))
    if float(w.min()) < -1e-8 * max(float(w.max()), scale * 1e-300):
        raise FormError("cov is not positive semi-definite")
    return c


def check_unc(unc, shape: tuple, what: str = "unc") -> np.ndarray:
    u = float_array(unc, what, len(shape), shape)
    if np.any(u < 0):
        raise FormError(f"{what} must be >= 0")
    return u


@register_form("vector")
class Vector(ArrayForm):
    def normalize(self, v) -> dict:
        if not isinstance(v, dict):
            raise FormError("a vector value is a mapping with 'value' and optional 'unc' / 'cov'")
        extra = set(v) - {"value", "unc", "cov"}
        if extra:
            raise FormError(f"unknown field(s) in a vector value: {sorted(extra)}")
        if v.get("value") is None:
            raise FormError("a vector value needs 'value'")
        val = float_array(v["value"], "value", 1)
        n = val.size
        unc = None if v.get("unc") is None else check_unc(v["unc"], (n,))
        cov = None if v.get("cov") is None else check_covariance(v["cov"], n)
        return {"value": val.tolist(), "unc": None if unc is None else unc.tolist(), "cov": None if cov is None else cov.tolist()}

    def coerce(self, obj) -> dict:
        if isinstance(obj, (list, tuple, np.ndarray)):
            return self.normalize({"value": list(obj)})
        return self.normalize(obj)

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

    def display(self, v) -> str:
        return f"vector[{len(self.normalize(v)['value'])}]"

    def to_json(self, v, sidecar_dir, pid):
        return self.normalize(v)

    def from_json(self, obj, sidecar_dir):
        return self.normalize(obj)
