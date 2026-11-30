"""What a figure is, before and after it is drawn.

A *spec* (``FigureSpec``) is one planned figure: its id, family, view and the parameters it serves. A *view* is a
registered function ``view(ctx, spec) -> Rendered``; ``ctx`` is the ``FigureContext`` (everything a figure may draw about
the parameters of one iteration). ``Rendered`` carries the numbers that are drawn (they become the card's CSV, so the CSV
is by construction what the figure shows), the words of the card, the marked elements, and ``draw(fig)``, which draws
them on a matplotlib figure.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

import numpy as np

DEFAULT_FIGSIZE = (7.0, 4.5)


@dataclass
class FigureSpec:
    id: str
    family: str  # F0, F1, F1R, F2 or a project's own label
    view: str  # the registered view that draws it
    params: List[str] = field(default_factory=list)  # the parameters it serves
    options: dict = field(default_factory=dict)
    overview: bool = False  # an overview (panel, map, trend, flow): not listed in a parameter's Figures cell


@dataclass
class Rendered:
    title: str
    caption: str
    what_to_look_for: str
    params_served: List[str]
    columns: List[str]  # the CSV columns, in the HEPData vocabulary where the figure allows it (x_lo, x_hi, y, unc, ...)
    rows: List[dict]  # every number drawn
    marked: List[dict] = field(default_factory=list)  # [{element, label, reason}]: flagged bins, elements or stages
    draw: Optional[Callable] = None  # draw(fig): draws onto a matplotlib Figure; None = a figure that is only text
    text: str = ""  # lines for the terminal rendering beyond the card: a small table, a sparkline
    inputs: List[str] = field(default_factory=list)  # extra files drawn (project-relative or absolute), besides the parameters' own
    own_inputs: bool = False  # the card lists exactly ``inputs`` (a data product's figure: its own files, not those of the parameters served)
    notes: List[str] = field(default_factory=list)  # for example "log axis fell back to linear: some values are not positive"
    figsize: Tuple[float, float] = DEFAULT_FIGSIZE
    residuals: Optional[dict] = None  # {param: the residual statistics and label} of an F1R figure (C10); None in a blind figure


def csv_cell(v) -> str:
    """A CSV value as deterministic text: ten significant digits for floats, empty for None, ``inf`` for infinity."""
    if v is None:
        return ""
    if isinstance(v, (bool, np.bool_)):
        return "true" if v else "false"
    if isinstance(v, (int, np.integer)):
        return str(int(v))
    if isinstance(v, (float, np.floating)):
        f = float(v)
        if math.isnan(f):
            return "nan"
        if math.isinf(f):
            return "inf" if f > 0 else "-inf"
        return format(f, ".10g")
    return str(v)


def drawn_texts(fig) -> List[str]:
    """Every string drawn on a matplotlib figure (titles, labels, tick labels, legend entries, annotations)."""
    from matplotlib.text import Text

    return [t.get_text() for t in fig.findobj(Text) if t.get_text()]


def text_only(fig, lines: List[str]) -> None:
    """Draw a figure that holds only text (a product that has no image view): one block, no axes."""
    fig.clear()
    fig.text(0.5, 0.5, "\n".join(lines), ha="center", va="center", fontsize=10, wrap=True)
