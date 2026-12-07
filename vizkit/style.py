"""The house style of every figure (plan Appendix A, D14; sub-plan 2-1). Readability only.

* **Categorical colours:** the Petroff six-colour sequence in a fixed slot order. Roles take fixed slots: the reference is
  black points with error bars (it is usually the measurement), *now* is slot 1 (solid, with markers), the locked
  baseline slot 2 (dotted), the previous iteration slot 5 (dashed); further series use slots 3, 4 and 6 in that order.
  Never more than six series in one panel: use small multiples instead (``SeriesOverflow`` says so).
* **Verdict colours** always come with a marker shape and a legend label (colour alone never carries a verdict).
* **Maps:** sequential ``viridis``; diverging ``PuOr`` centred on 0 for every signed quantity (a correlation matrix, a data heat map,
  the signs of the pulls and the residual map), the positive end purple and the negative end orange (step 4, C22: one diverging map).
* **Red is reserved for verdicts** (step 3-0, C7, and C22): red reads as "unexpected", so no signed map or sign colour uses it.
* **Reference lines that are not series** (the locked baseline in a trend, the current value of a scanned knob) are neutral dark
  grey, ``REFERENCE_LINE``. The baseline curve of an F1 overlay is a series and stays slot 2.
* **Font:** TeX Gyre Heros (registered from the TeX Live tree), then Nimbus Sans, then DejaVu Sans. The font actually
  used is returned by ``font_name()`` and named in every card.
* **Surface:** white, light only, a recessive grid. One y-axis per panel; units in parentheses; log y when the positive
  data span at least two decades, unless a parameter's ``view: {logy: false}`` says otherwise.

An optional ``viz/series.yaml`` maps roles or entities to slots, markers and line styles for the project's life::

    roles:    {now: {slot: 1, marker: o, linestyle: "-"}, previous: {slot: 5, linestyle: "--"}}
    entities: {epos: {slot: 3, marker: s}, pythia: {color: black, marker: D}}
"""

from __future__ import annotations

import math
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from .errors import SpecError

#: Petroff six-colour sequence (arXiv:2107.02270), slot 1 to 6
PETROFF6 = ("#5790fc", "#f89c20", "#e42536", "#964a8b", "#9c9ca1", "#7a21dd")
BLACK = "#000000"

#: status colours, reserved for verdicts and always shown with a marker and a label
STATUS = {"good": "#0ca30c", "warning": "#fab219", "serious": "#ec835a", "critical": "#d03b3b", "neutral": "#9c9ca1"}

SEQUENTIAL = "viridis"
DIVERGING = "PuOr"
#: every signed quantity (C7, C22): PuOr centred at 0, positive = the purple end, negative = the orange end (no red).
#: The two bar colours are the ends of ColorBrewer's five-class PuOr, which is safe for colour-vision deficiency.
RESIDUAL_MAP = DIVERGING  # the residual map has always been PuOr; the name stays
SIGN_POSITIVE = "#5e3c99"
SIGN_NEGATIVE = "#e66101"
#: the colour of a reference line that is not a series (C7)
REFERENCE_LINE = "#52514e"
#: the one legend label of a shaded expectation: a band, a reference with its tolerance, or the tolerance d <= 1 (C7)
EXPECTATION_LABEL = "expectation (shaded)"

DPI = 200
MAX_SERIES = 6

#: roles: the slot (or "black"), line style and marker each takes by default
ROLE_DEFAULTS = {
    "reference": {"color": BLACK, "linestyle": "none", "marker": "o"},
    "now": {"slot": 1, "linestyle": "-", "marker": "o"},
    "baseline": {"slot": 2, "linestyle": ":", "marker": None},
    "previous": {"slot": 5, "linestyle": "--", "marker": None},
}
#: slots of the further series, in order
FURTHER_SLOTS = (3, 4, 6)
LINESTYLES = ("-", "--", ":", "-.")
MARKERS = ("o", "s", "^", "v", "D", "P")

#: verdict -> (status colour, marker, legend label, filled). "still_outside" is `unchanged` while outside its expectation.
VERDICT_STYLE = {
    "as_expected": ("good", "o", "as expected", True),
    "improved": ("good", "^", "improved", True),
    "still_outside": ("warning", "s", "still outside", True),
    "worse": ("serious", "v", "worse", True),
    "unexpected": ("critical", "D", "unexpected", True),
    "watch": ("neutral", "o", "watch", False),
    "unknown": ("neutral", "x", "unknown", True),
    "unchanged": ("neutral", "o", "unchanged", True),
}
#: the order of a verdict legend
VERDICT_ORDER = ("as_expected", "improved", "still_outside", "unchanged", "watch", "worse", "unexpected", "unknown")

#: what a blind figure uses for every data point: no verdict colour, no verdict marker
BLIND_POINT = {"color": "#444444", "marker": "o", "filled": True}

#: layered palette tokens (Layer 0 context bands -> Layer 1 PETROFF6 data -> Layer 2 focal accents & callouts)
PASTEL_BANDS = ("#dbe9f6", "#fdebd0", "#e8f8f5", "#f4ecf7", "#eaf2f8", "#fce4ec")
EXCLUDED_TINT = "#ffe8e8"
NEUTRAL_TINT = "#f0f0f0"
TAIL_TINT = "#c8e6c9"
ACCENTS = {
    "crimson": "#c41e3a",
    "emerald": "#006b3c",
    "purple": "#6a0dad",
    "teal": "#008b8b",
    "amber": "#d95f02",
    "gold": "#ffd700",
    "charcoal": "#222222",
}
#: the case of interest of a figure set (the run, unit or item the set is about): one colour, one marker and one tint in every
#: figure that shows it; ``gid`` is the prefix of the tag its artists carry, by which ``viz set-check`` finds a figure that forgot it
FOCUS = {"color": ACCENTS["crimson"], "marker": "*", "tint": "#f8d7dc", "gid": "viz-focus"}
#: a diagram that compares two versions has two fills and no third: what is unchanged, and what changed
CHANGE_FILLS = {
    "unchanged": {"facecolor": "#e8eff7", "edgecolor": "#486581"},
    "changed": {"facecolor": "#fff3cd", "edgecolor": "#c05621"},
}
CALLOUT_STYLES = {
    "info": {"facecolor": "white", "edgecolor": "#bbbbbb", "textcolor": "#222222", "arrowcolor": "#444444"},
    "insight": {"facecolor": "#fffdf5", "edgecolor": "#999999", "textcolor": "#222222", "arrowcolor": "#333333"},
    "positive": {"facecolor": "#f2faf4", "edgecolor": "#006b3c", "textcolor": "#145a14", "arrowcolor": "#006b3c"},
    "warning": {"facecolor": "#fff8ee", "edgecolor": "#d95f02", "textcolor": "#7a3200", "arrowcolor": "#d95f02"},
    "critical": {"facecolor": "#fff5f5", "edgecolor": "#c41e3a", "textcolor": "#8b0000", "arrowcolor": "#c41e3a"},
    "badge": {"facecolor": "white", "edgecolor": "#6a0dad", "textcolor": "#4b0082", "arrowcolor": "#6a0dad"},
}


class SeriesOverflow(SpecError):
    """More than six series in one panel."""


def slot_color(slot: int) -> str:
    if not 1 <= int(slot) <= len(PETROFF6):
        raise SpecError(f"a colour slot is 1 to {len(PETROFF6)}, got {slot!r}")
    return PETROFF6[int(slot) - 1]


def check_series_count(n: int, what: str = "series") -> None:
    """Never more than six series side by side: the caller uses small multiples instead."""
    if n > MAX_SERIES:
        raise SeriesOverflow(f"{n} {what} in one panel is more than {MAX_SERIES}: use small multiples instead")


def verdict_key(verdict: Optional[str], within: Optional[bool]) -> str:
    """The style key of a computed verdict: `unchanged` while outside its expectation is "still_outside"."""
    if verdict == "unchanged" and within is False:
        return "still_outside"
    return verdict if verdict in VERDICT_STYLE else "unknown"


def verdict_style(key: str) -> dict:
    """matplotlib keyword arguments (``color``, ``marker``, ``filled``) and the legend ``label`` of a verdict key."""
    status, marker, label, filled = VERDICT_STYLE[key]
    return {"color": STATUS[status], "marker": marker, "label": label, "filled": filled}


# --------------------------------------------------------------------------------------------------------------
# series.yaml

@dataclass(frozen=True)
class SeriesStyle:
    color: str
    linestyle: str
    marker: Optional[str]

    def kwargs(self) -> dict:
        return {"color": self.color, "linestyle": self.linestyle, "marker": self.marker}


class Series:
    """The line and marker styles of a project: defaults, overridden by ``viz/series.yaml``."""

    def __init__(self, roles: Optional[dict] = None, entities: Optional[dict] = None):
        self.roles = roles or {}
        self.entities = entities or {}

    @classmethod
    def load(cls, project) -> "Series":
        from . import io, schemas  # here, not at the top: a script that only draws imports the style, craft and setcheck with numpy and matplotlib alone

        path = Path(project.viz_dir) / "series.yaml"
        if not path.is_file():
            return cls()
        data = io.read_yaml(path)
        data = {} if data is None else data
        schemas.validate("series", data, path)
        return cls(data.get("roles"), data.get("entities"))

    @staticmethod
    def _resolve(base: dict, over: Optional[dict]) -> SeriesStyle:
        spec = dict(base)
        if over:
            if "color" in over:
                spec.pop("slot", None)
            if "slot" in over:
                spec.pop("color", None)
            spec.update(over)
        color = spec["color"] if "color" in spec else slot_color(spec["slot"])
        if color == "black":
            color = BLACK
        return SeriesStyle(color=color, linestyle=spec.get("linestyle", "-"), marker=spec.get("marker"))

    def role(self, name: str) -> SeriesStyle:
        if name not in ROLE_DEFAULTS:
            raise SpecError(f"unknown series role '{name}' (roles: {', '.join(ROLE_DEFAULTS)})")
        return self._resolve(ROLE_DEFAULTS[name], self.roles.get(name))

    def further(self, index: int) -> SeriesStyle:
        """The ``index``-th further series (0, 1, 2): slots 3, 4 and 6; beyond that is more than six series."""
        if index >= len(FURTHER_SLOTS):
            raise SeriesOverflow(f"further series #{index + 1}: only {len(FURTHER_SLOTS)} slots remain after now, baseline and previous; use small multiples")
        return self._resolve({"slot": FURTHER_SLOTS[index], "linestyle": LINESTYLES[index % len(LINESTYLES)],
                              "marker": MARKERS[index % len(MARKERS)]}, None)

    def entity(self, name: str, index: int) -> SeriesStyle:
        """The style of a named entity (a curve, a model): the one ``series.yaml`` gives it, else the ``index``-th slot of the
        sequence in order (slot 1 to 6)."""
        if index >= len(PETROFF6) and name not in self.entities:
            raise SeriesOverflow(f"entity #{index + 1} '{name}': more than {MAX_SERIES} series in one panel; use small multiples")
        base = {"slot": (index % len(PETROFF6)) + 1, "linestyle": "-", "marker": MARKERS[index % len(MARKERS)]}
        return self._resolve(base, self.entities.get(name))


# --------------------------------------------------------------------------------------------------------------
# fonts and matplotlib settings

TEXGYRE_DIR = Path("/usr/share/texmf/fonts/opentype/public/tex-gyre")
HEROS_FILES = ("texgyreheros-regular.otf", "texgyreheros-bold.otf", "texgyreheros-italic.otf", "texgyreheros-bolditalic.otf")
FONT_CHAIN = ("TeX Gyre Heros", "Nimbus Sans", "DejaVu Sans")

_state: Dict[str, object] = {}


def _texgyre_dirs() -> List[Path]:
    """Candidate directories holding TeX Gyre Heros OpenType files across Linux and macOS TeX Live trees."""
    dirs: List[Path] = [
        TEXGYRE_DIR,
        Path("/Library/TeX/Root/texmf-dist/fonts/opentype/public/tex-gyre"),
    ]
    texlive_root = Path("/usr/local/texlive")
    if texlive_root.is_dir():
        dirs.extend(sorted(texlive_root.glob("*/texmf-dist/fonts/opentype/public/tex-gyre"), reverse=True))
    dirs.append(Path("/opt/homebrew/share/texmf-dist/fonts/opentype/public/tex-gyre"))
    kpse = shutil.which("kpsewhich")
    if kpse:
        try:
            proc = subprocess.run([kpse, HEROS_FILES[0]], capture_output=True, text=True, timeout=5, check=False)
            found = proc.stdout.strip()
            if proc.returncode == 0 and found:
                dirs.append(Path(found).parent)
        except (OSError, subprocess.SubprocessError):
            pass
    seen = set()
    unique: List[Path] = []
    for d in dirs:
        if d not in seen:
            seen.add(d)
            unique.append(d)
    return unique


def font_name() -> str:
    """The first font of the chain that matplotlib can find (TeX Gyre Heros is registered from the TeX Live tree first)."""
    if "font" not in _state:
        import logging
        from matplotlib import font_manager

        fm_logger = logging.getLogger("matplotlib.font_manager")
        prev_level = fm_logger.level
        if prev_level < logging.ERROR:
            fm_logger.setLevel(logging.ERROR)  # avoid stderr noise when an intermediate fallback in FONT_CHAIN is absent on this OS
        for folder in _texgyre_dirs():
            if (folder / HEROS_FILES[0]).is_file():
                for f in HEROS_FILES:
                    path = folder / f
                    if path.is_file():
                        font_manager.fontManager.addfont(str(path))
                break
        chosen = FONT_CHAIN[-1]
        for family in FONT_CHAIN:
            try:
                font_manager.findfont(font_manager.FontProperties(family=family), fallback_to_default=False)
            except ValueError:
                continue
            chosen = family
            break
        _state["font"] = chosen
    return str(_state["font"])


def rc() -> dict:
    """The matplotlib settings every figure is drawn with (applied with ``matplotlib.rc_context``)."""
    from cycler import cycler

    chain = [font_name()] + [f for f in FONT_CHAIN if f != font_name()]
    return {
        "font.family": chain,
        "font.size": 9.5,
        "axes.titlesize": 11.0,
        "axes.titleweight": "bold",
        "axes.titlepad": 8.0,
        "axes.labelsize": 9.8,
        "axes.labelpad": 5.0,
        "xtick.labelsize": 8.5,
        "ytick.labelsize": 8.5,
        "figure.titlesize": 12.5,
        "figure.titleweight": "bold",
        "legend.fontsize": 8.2,
        "legend.frameon": True,
        "legend.framealpha": 0.92,
        "legend.facecolor": "white",
        "legend.edgecolor": "#cccccc",
        "legend.fancybox": True,
        "legend.borderpad": 0.4,
        "legend.handlelength": 2.0,
        "figure.facecolor": "white",
        "axes.facecolor": "white",
        "savefig.facecolor": "white",
        "axes.edgecolor": "#444851",
        "axes.linewidth": 0.9,
        "axes.grid": True,
        "grid.color": "#d4d7de",
        "grid.linestyle": ":",
        "grid.linewidth": 0.7,
        "grid.alpha": 0.65,
        "axes.axisbelow": True,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.prop_cycle": cycler(color=list(PETROFF6)),
        "lines.linewidth": 1.5,
        "lines.markersize": 5.2,
        "image.cmap": SEQUENTIAL,
        "pdf.fonttype": 3,  # TeX Gyre Heros is OpenType CFF (.otf); Type 3 embeds scalable vector Bezier paths without Poppler CFF/TrueType warnings
        "text.parse_math": False,  # text in a figure is literal: a title in the data such as "$e^+e^-\\rightarrow\\textrm{Hadrons}$" is no formula (mathtext failed the figure)
        "figure.dpi": 100,
        "savefig.dpi": DPI,
    }


# --------------------------------------------------------------------------------------------------------------
# axes

def wants_log(values, view: Optional[dict] = None) -> tuple:
    """(use a log axis, a note or None). Log when the positive data span at least two decades, unless the parameter's
    ``view: {logy: false}`` says otherwise; ``view: {logy: true}`` asks for it, and falls back to linear (with the note) when
    a value is not positive."""
    logy = (view or {}).get("logy", "auto")
    finite = [float(v) for v in values if v is not None and math.isfinite(float(v))]
    if logy is False or not finite:
        return False, None
    if logy is True:
        if min(finite) <= 0:
            return False, "log axis requested but some values are not positive: drawn on a linear axis"
        return True, None
    positive = [v for v in finite if v > 0]
    if len(positive) == len(finite) and positive and max(positive) / min(positive) >= 100.0:
        return True, None
    return False, None
