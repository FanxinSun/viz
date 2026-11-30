"""``pyhf_workspace``: the bins of a channel of a pyhf (HistFactory JSON) workspace, as a vector.

    pyhf_workspace  source, channel, what: observed|sample|total, sample (for what: sample)        -> vector (by bin)

``observed`` is the channel's observed data (its uncertainty the Poisson sqrt(n)), ``sample`` the nominal data of the named sample
and ``total`` the sum of the nominal data of every sample of the channel (before any modifier acts); the last two have no
uncertainty. The workspace is read as JSON: pyhf itself is not needed.
"""

from __future__ import annotations

import math

from ..errors import ReaderError, SpecError
from ..registry import register_extractor
from .basic import _check_how, _need_form

WHAT = ("observed", "sample", "total")


def _v_pyhf(spec, form):
    _check_how(spec, "pyhf_workspace", required=("source", "channel", "what"), optional=("sample",))
    _need_form("pyhf_workspace", form, ("vector",))
    if spec["what"] not in WHAT:
        raise SpecError(f"reader 'pyhf_workspace': what is one of {', '.join(WHAT)}, got {spec['what']!r}")
    if spec["what"] == "sample" and "sample" not in spec:
        raise SpecError("reader 'pyhf_workspace': what: sample needs the name of the sample")
    if spec["what"] != "sample" and "sample" in spec:
        raise SpecError("reader 'pyhf_workspace': sample is only used with what: sample")


def _named(items, name: str, what: str, where: str) -> dict:
    for it in items:
        if isinstance(it, dict) and it.get("name") == name:
            return it
    known = [it.get("name") for it in items if isinstance(it, dict)]
    raise ReaderError(f"{where}: no {what} '{name}' (found: {', '.join(map(str, known)) or 'none'})")


@register_extractor("pyhf_workspace", validate=_v_pyhf)
def read_pyhf(spec, form, ctx):
    """One channel of a pyhf workspace. See the module docstring."""
    path = ctx.path_for(spec)
    doc = ctx.json_doc(path)
    where = ctx.show(path)
    if not isinstance(doc, dict) or not isinstance(doc.get("channels"), list):
        raise ReaderError(f"{where}: not a pyhf workspace (it has no 'channels')")
    channel = _named(doc["channels"], spec["channel"], "channel", where)
    if spec["what"] == "observed":
        obs = _named(doc.get("observations", []), spec["channel"], "observation", where)
        data = [float(x) for x in obs["data"]]
        return {"value": data, "unc": [math.sqrt(max(x, 0.0)) for x in data]}
    samples = channel.get("samples", [])
    if spec["what"] == "sample":
        data = [float(x) for x in _named(samples, spec["sample"], "sample", f"{where}: channel '{spec['channel']}'")["data"]]
        return {"value": data, "unc": None}
    if not samples:
        raise ReaderError(f"{where}: channel '{spec['channel']}' has no samples to add up")
    n = {len(s["data"]) for s in samples}
    if len(n) != 1:
        raise ReaderError(f"{where}: the samples of channel '{spec['channel']}' have different numbers of bins ({sorted(n)})")
    total = [sum(float(s["data"][i]) for s in samples) for i in range(n.pop())]
    return {"value": total, "unc": None}
