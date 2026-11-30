"""Form ``matrix``: an r x c array.  Value dict: ``value`` [r][c], ``unc`` [r][c] or null.

Significance as for a vector, on the flattened (row-major) elements.
"""

from __future__ import annotations

import numpy as np

from ..errors import FormError
from ..registry import register_form
from .base import ArrayForm, Elements, float_array
from .vector import check_unc


@register_form("matrix")
class Matrix(ArrayForm):
    def normalize(self, v) -> dict:
        if not isinstance(v, dict):
            raise FormError("a matrix value is a mapping with 'value' [r][c] and an optional 'unc' [r][c]")
        extra = set(v) - {"value", "unc"}
        if extra:
            raise FormError(f"unknown field(s) in a matrix value: {sorted(extra)}")
        if v.get("value") is None:
            raise FormError("a matrix value needs 'value'")
        val = float_array(v["value"], "value", 2)
        unc = None if v.get("unc") is None else check_unc(v["unc"], val.shape)
        return {"value": val.tolist(), "unc": None if unc is None else unc.tolist()}

    def coerce(self, obj) -> dict:
        if isinstance(obj, (list, tuple, np.ndarray)):
            return self.normalize({"value": [list(r) for r in obj]})
        return self.normalize(obj)

    def elements(self, v) -> Elements:
        v = self.normalize(v)
        val = np.array(v["value"], dtype=float)
        unc = None if v["unc"] is None else np.array(v["unc"], dtype=float).ravel()
        return Elements(val=val.ravel(), unc=unc, cov=None, shape=val.shape)

    def display(self, v) -> str:
        r, c = np.array(self.normalize(v)["value"]).shape
        return f"matrix {r}×{c}"

    def element_label(self, v, index: int, symbol=None) -> str:
        """``ρ[0,1]`` with a symbol, else ``element [0,1]`` (row, column)."""
        _, c = np.array(self.normalize(v)["value"]).shape
        i, j = divmod(index, c)
        return f"{symbol}[{i},{j}]" if symbol else f"element [{i},{j}]"

    def to_json(self, v, sidecar_dir, pid):
        return self.normalize(v)

    def from_json(self, obj, sidecar_dir):
        return self.normalize(obj)
