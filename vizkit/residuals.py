"""Residuals of a curve against a reference: what still disagrees, and whether it is structure or noise (plan F1R, D17).

For a curve ``y`` with a reference ``ref`` (same binning), per element::

    r_i    = y_i - ref_i
    pull_i = r_i / sqrt(sigma_y,i^2 + sigma_ref,i^2)

With a covariance C (the sum of the two covariances, a diagonal one where only uncertainties are given) the chi-square is
r^T C^-1 r and the pulls are decorrelated as L^-1 r with C = L L^T (Cholesky), so that the sum of the squared pulls is the
chi-square. A singular C keeps the chi-square (pseudo-inverse of the positive part, as everywhere else) and shows the plain
diagonal pulls instead.

``chi2``, ``ndf`` (the elements that have a variance), ``chi2ndf``, the largest |pull| and its element, ``n_pull_gt3``
and ``n_outside`` (the elements outside a per-element expectation) are summaries; so is the Wald-Wolfowitz **runs test** on
the signs of r (zeros dropped)::

    E = 2 n+ n- / n + 1        Var = 2 n+ n- (2 n+ n- - n) / (n^2 (n - 1))
    z = (R - E + 0.5) / sqrt(Var)        p = Phi(z), the lower tail: too few runs is a coherent pattern

``label`` is ``pattern`` when p < ``pattern_p`` and ``noise`` otherwise; without ``pattern_p`` the residuals are
"not classified". If every non-zero residual has one sign the test conditions on nothing (n- or n+ is 0), so p is the
probability that n fair, independent signs all agree, 2^(1-n). The **share** of a region is its part of the chi-square (the
sum of the squared decorrelated pulls of its elements, over the total); a region contains the elements whose bin centre (or
point) lies in [lo, hi).

The stored form (``ResidualResult.stored()``) goes into the snapshot beside the parameter; ``res.<param>.<stat>`` watch
entries with ``how: {reader: residual}`` promote one statistic to a parameter of its own.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np

from . import io
from .errors import FormError, ReaderError
from .forms.base import ArrayForm, chi2_ndf, fmt

STATS = ("chi2ndf", "max_pull", "n_pull_gt3", "n_outside", "runs_p")
LABELS = ("pattern", "noise", "not classified")
SHARE_PREFIX = "share."


def parse_stat(stat: str) -> str:
    """Validate a ``<stat>`` name: one of STATS or ``share.<region>``."""
    if stat in STATS or (stat.startswith(SHARE_PREFIX) and len(stat) > len(SHARE_PREFIX)):
        return stat
    raise ReaderError(f"unknown residual statistic '{stat}' (use one of {', '.join(STATS)} or share.<region>)")


def split_id(pid: str) -> tuple:
    """``res.<param>.<stat>`` -> (param, stat). A parameter id may itself contain dots, so the stat is the longest tail that is
    one: ``share.<region>`` or one of STATS (``res.a.b.share.low`` is parameter ``a.b``, stat ``share.low``)."""
    if not pid.startswith("res."):
        raise ReaderError(f"'{pid}' is not a residual parameter: its id must be res.<param>.<stat>")
    body = pid[len("res."):]
    if SHARE_PREFIX in body:
        head, _, region = body.partition("." + SHARE_PREFIX)
        if head and region:
            return head, SHARE_PREFIX + region
    head, _, stat = body.rpartition(".")
    if not head:
        raise ReaderError(f"'{pid}': expected res.<param>.<stat> with <stat> one of {', '.join(STATS)} or share.<region>")
    return head, parse_stat(stat)


# --------------------------------------------------------------------------------------------------------------
# the runs test

def runs_test(r) -> dict:
    """Wald-Wolfowitz runs test on the signs of ``r`` (zeros dropped): ``{n_plus, n_minus, runs, p}``; p is None when fewer than
    two residuals are non-zero."""
    signs = np.sign(np.asarray(r, dtype=float))
    signs = signs[signs != 0]
    n = int(signs.size)
    n_plus, n_minus = int(np.sum(signs > 0)), int(np.sum(signs < 0))
    if n < 2:
        return {"n_plus": n_plus, "n_minus": n_minus, "runs": n, "p": None}
    runs = 1 + int(np.sum(signs[1:] != signs[:-1]))
    if n_plus == 0 or n_minus == 0:  # one sign only: the probability that n fair, independent signs all agree
        return {"n_plus": n_plus, "n_minus": n_minus, "runs": runs, "p": float(2.0 ** (1 - n))}
    mean = 2.0 * n_plus * n_minus / n + 1.0
    var = 2.0 * n_plus * n_minus * (2.0 * n_plus * n_minus - n) / (n * n * (n - 1.0))
    if var <= 0:  # n+ = n- = 1 (n = 2): a single possible split
        return {"n_plus": n_plus, "n_minus": n_minus, "runs": runs, "p": 1.0}
    z = (runs - mean + 0.5) / math.sqrt(var)
    return {"n_plus": n_plus, "n_minus": n_minus, "runs": runs, "p": float(0.5 * math.erfc(-z / math.sqrt(2.0)))}


# --------------------------------------------------------------------------------------------------------------
# residuals and pulls

def residual_and_pulls(now_el, ref_el) -> tuple:
    """(r, pulls, chi2, ndf, decorrelated) of the elements of a value against the elements of its reference."""
    if now_el.val.shape != ref_el.val.shape:
        raise FormError(f"the curve has {now_el.val.size} element(s) but its reference has {ref_el.val.size}")
    r = now_el.val - ref_el.val
    n = r.size
    kind, var = ArrayForm._variance_pair(now_el.unc, now_el.cov, ref_el.unc, ref_el.cov, n)
    scale = np.maximum(np.abs(now_el.val), np.abs(ref_el.val))
    if kind == "diag":
        chi2, ndf = chi2_ndf(r, var=var, scale=scale)
        ok = var > 0
        with np.errstate(divide="ignore", invalid="ignore"):
            pulls = np.where(ok, r / np.sqrt(np.where(ok, var, 1.0)), np.where(r != 0, np.inf * np.sign(r), 0.0))
        return r, pulls, chi2, ndf, True
    chi2, ndf = chi2_ndf(r, cov=var, scale=scale)
    cov = 0.5 * (var + var.T)
    try:
        chol = np.linalg.cholesky(cov)
    except np.linalg.LinAlgError:  # singular: the chi-square stays, the pulls are the plain diagonal ones
        sd = np.sqrt(np.clip(np.diag(cov), 0.0, None))
        with np.errstate(divide="ignore", invalid="ignore"):
            pulls = np.where(sd > 0, r / np.where(sd > 0, sd, 1.0), np.where(r != 0, np.inf * np.sign(r), 0.0))
        return r, pulls, chi2, ndf, False
    return r, np.linalg.solve(chol, r), chi2, ndf, True


def element_positions(value: dict) -> np.ndarray:
    """The x of every element: a bin's centre, or a point's x."""
    if "x_lo" in value:
        return (np.asarray(value["x_lo"], dtype=float) + np.asarray(value["x_hi"], dtype=float)) / 2.0
    return np.asarray(value["x"], dtype=float)


def region_mask(positions: np.ndarray, bounds) -> np.ndarray:
    lo, hi = float(bounds[0]), float(bounds[1])
    return (positions >= lo) & (positions < hi)


@dataclass
class ResidualResult:
    """Residuals of one curve against one reference, with everything a figure needs."""

    r: np.ndarray
    pulls: np.ndarray
    chi2: float
    ndf: int
    max_pull: float  # the largest |pull|
    max_pull_signed: float
    max_pull_element: int
    n_pull_gt3: int
    n_outside: Optional[int]
    runs: dict
    label: str
    pattern_p: Optional[float]
    shares: Dict[str, Optional[float]]
    regions: Dict[str, list]
    positions: np.ndarray
    ref: dict  # the reference curve (a value dict)
    decorrelated: bool = True
    outside: Optional[np.ndarray] = None  # per element, from a per-element expectation
    mean_pulls: Dict[str, Optional[float]] = field(default_factory=dict)

    @property
    def chi2ndf(self) -> Optional[float]:
        if self.ndf <= 0:
            return None
        return self.chi2 / self.ndf if math.isfinite(self.chi2) else math.inf

    def stored(self) -> dict:
        """The statistics as they are stored in the snapshot (JSON-able; infinities are the strings "inf")."""
        enc = lambda x: None if x is None else io.enc_float(x)  # noqa: E731
        return {
            "chi2": enc(self.chi2), "ndf": int(self.ndf), "chi2ndf": enc(self.chi2ndf), "max_pull": enc(self.max_pull),
            "max_pull_signed": enc(self.max_pull_signed), "max_pull_element": int(self.max_pull_element),
            "n_pull_gt3": int(self.n_pull_gt3), "n_outside": self.n_outside,
            "runs": {"n_plus": self.runs["n_plus"], "n_minus": self.runs["n_minus"], "runs": self.runs["runs"], "p": enc(self.runs["p"])},
            "label": self.label, "pattern_p": self.pattern_p, "shares": {k: enc(v) for k, v in self.shares.items()},
        }

    def stat(self, name: str) -> float:
        """The value of one promotable statistic; raises ReaderError when it is not defined for these residuals."""
        name = parse_stat(name)
        if name == "chi2ndf":
            if self.chi2ndf is None:
                raise ReaderError("the residuals have no degrees of freedom, so chi2/ndf is not defined")
            return self.chi2ndf
        if name == "max_pull":
            return self.max_pull
        if name == "n_pull_gt3":
            return float(self.n_pull_gt3)
        if name == "n_outside":
            if self.n_outside is None:
                raise ReaderError("n_outside needs an expectation that is per element (band, bound, or a reference with abs/rel/nsigma tolerance)")
            return float(self.n_outside)
        if name == "runs_p":
            if self.runs["p"] is None:
                raise ReaderError("the runs test is not defined: fewer than two residuals are non-zero")
            return float(self.runs["p"])
        region = name[len(SHARE_PREFIX):]
        if region not in self.shares:
            raise ReaderError(f"no region '{region}' is declared (regions: {', '.join(self.shares) or 'none'})")
        if self.shares[region] is None:
            raise ReaderError(f"the share of region '{region}' is not defined: the total chi-square is zero or infinite")
        return float(self.shares[region])


def compute(now: dict, ref: dict, form, *, pattern_p: Optional[float] = None, regions: Optional[dict] = None,
            outside: Optional[np.ndarray] = None) -> ResidualResult:
    """The residuals of the curve value ``now`` against the curve ``ref`` (same binning)."""
    form.check_compatible(ref, now)
    now_el, ref_el = form.elements(now), form.elements(ref)
    r, pulls, chi2, ndf, decorrelated = residual_and_pulls(now_el, ref_el)
    i_max = int(np.argmax(np.abs(pulls)))
    positions = element_positions(now)
    regions = {name: list(bounds) for name, bounds in (regions or {}).items()}
    shares: Dict[str, Optional[float]] = {}
    mean_pulls: Dict[str, Optional[float]] = {}
    finite_total = math.isfinite(chi2) and chi2 > 0
    for name, bounds in regions.items():
        mask = region_mask(positions, bounds)
        shares[name] = float(np.sum(pulls[mask] ** 2) / chi2) if finite_total and np.all(np.isfinite(pulls)) else None
        mean_pulls[name] = float(np.mean(pulls[mask])) if mask.any() and np.all(np.isfinite(pulls[mask])) else None
    runs = runs_test(r)
    if pattern_p is None or runs["p"] is None:
        label = "not classified"
    else:
        label = "pattern" if runs["p"] < pattern_p else "noise"
    return ResidualResult(
        r=r, pulls=pulls, chi2=chi2, ndf=ndf, max_pull=float(np.abs(pulls[i_max])), max_pull_signed=float(pulls[i_max]),
        max_pull_element=i_max, n_pull_gt3=int(np.sum(np.abs(pulls) > 3.0)),
        n_outside=None if outside is None else int(np.sum(outside)), runs=runs, label=label, pattern_p=pattern_p,
        shares=shares, regions=regions, positions=positions, ref=ref, decorrelated=decorrelated,
        outside=None if outside is None else np.asarray(outside, dtype=bool), mean_pulls=mean_pulls,
    )


def card_record(param, value: dict, result: ResidualResult) -> dict:
    """The residual statistics and the label of one curve as an F1R card carries them (step 3-0, C10): what the snapshot stores,
    plus the largest pull's element named in words and the region that carries most of the chi-square."""
    rec = result.stored()
    rec["max_pull_label"] = param.form.element_label(value, rec["max_pull_element"], param.symbol)
    shares = {k: io.dec_float(v) for k, v in rec["shares"].items() if v is not None}
    top = max(shares, key=lambda k: (shares[k], -list(shares).index(k))) if shares else None
    rec["top_region"] = top
    rec["top_share"] = None if top is None else io.enc_float(shares[top])
    return rec
