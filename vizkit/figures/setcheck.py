"""Checks of what a reader sees in one figure, and across the figures of a set made for one reader.

``check_conventions(fig)`` looks at one drawn matplotlib figure: how its panels are named and what its legends say a colour
means. ``check_set(figs, ...)`` looks at the figures of one set together, with what the set declares (``sets`` in
``viz/figures.yaml``): its cases of interest, what must stay hidden, and what must stay visible. Both return findings
``{kind, severity, figure, where, what}`` and write nothing; ``viz set-check`` runs them over a project's declared sets,
and a script that draws with matplotlib alone can call them on its own figures before it saves them.

The severities are ``fail`` (the set breaks what it declared), ``warn`` (a convention of ``docs/DESIGN.md`` is broken)
and ``note`` (worth a look, never counted).

``check_traces`` is a separate, opt-in check for a view that knows its source measurements and the interval it needs.

**What the set checks cannot see.** They read names, labels and colours. Whether a plotted quantity lets the reader infer
what no word says (a difference of A and B tells that B exists) is decided by the reader test of ``docs/DESIGN.md``.
"""

from __future__ import annotations

import re
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple, Union

from .. import style

#: a panel title that names where the panel is, instead of lettering it: "Top.", "Bottom-Left:", "Upper right)"
_POSITION = re.compile(r"^\s*\(?(?:top|bottom|middle|upper|lower|left|right|centre|center)(?:[ -](?:left|right|middle|centre|center))?\s*[.:)]",
                       re.IGNORECASE)
#: a lettered panel title: "A. ...", "(a) ...", "B: ..."
_LETTER = re.compile(r"^\s*\(?([A-Za-z])[.):]\s")
_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
#: a colour whose channels differ by less than this is a grey: greys carry no category and are never compared
_GREY_SPREAD = 0.15
#: two colours closer than this (the distance of their red, green and blue, each from 0 to 1) are read as one: the palette's red and
#: the red of a verdict are that close to the focus colour
_SAME_COLOUR = 0.2


def _finding(kind: str, severity: str, where: str, what: str, figure: str = "") -> dict:
    return {"kind": kind, "severity": severity, "figure": figure, "where": where, "what": what}


def _draw(fig) -> None:
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    if fig.canvas is None or not hasattr(fig.canvas, "get_renderer"):
        FigureCanvasAgg(fig)
    fig.canvas.draw()


def _squash(text: str) -> str:
    """Lower case, with every run of white space as one space: a term is found across a line break of a wrapped label."""
    return " ".join(str(text).casefold().split())


def _title(ax) -> str:
    return (ax.get_title(loc="left") or ax.get_title(loc="center") or "").strip()


def check_traces(ax, expected: Mapping[str, tuple], *, window: Optional[Tuple[float, float]] = None,
                 figure: str = "") -> List[dict]:
    """Compare observed Line2D data with independent {case: (x, y)} arrays in display units, in source order.

    Tag each measured line with gid="observed:<case>". Other lines (fits, guides) never count as observations.
    An overview must frame all finite pairs. For a targeted comparison supply a closed x interval instead.
    Each trace must span it, contain a measured pair in it and show every such pair. Sampling density, gaps
    inside the interval and fitness for the question still need domain checks. See DESIGN.md section 9.
    """
    import numpy as np

    if not expected:
        raise ValueError("check_traces needs at least one expected case")
    if window is not None:
        lo, hi = window
        if not (np.isfinite(lo) and np.isfinite(hi) and lo < hi):
            raise ValueError("window needs two finite, increasing x bounds")
    found = []
    where = _title(ax) or "traces"

    def fail(kind, case, message):
        found.append(_finding(kind, "fail", where, f"{case}: {message}", figure))

    tagged = {}
    for line in ax.lines:
        gid = line.get_gid()
        if isinstance(gid, str) and gid.startswith("observed:"):
            case = gid.removeprefix("observed:")
            tagged.setdefault(case, []).append(line)
    for case in tagged:
        if case not in expected:
            fail("unexpected_trace", case, "observed line outside the declared cases")
    xmin, xmax = sorted(ax.get_xlim())
    ymin, ymax = sorted(ax.get_ylim())
    if window is not None and (xmin > lo or xmax < hi):
        found.append(_finding("window_clipped", "fail", where, f"required [{lo}, {hi}] outside x limits [{xmin}, {xmax}]", figure))
    for case, (x, y) in expected.items():
        lines = tagged.get(case, [])
        if len(lines) != 1:
            fail("trace_count", case, f"expected one observed line, found {len(lines)}")
            continue
        line = lines[0]
        if not ax.get_visible() or not line.get_visible() or line.get_alpha() == 0:
            fail("hidden_trace", case, "observed line is hidden")
        if np.ndim(x) != 1 or np.ndim(y) != 1 or len(x) != len(y):
            raise ValueError(f"{case}: expected equal-length one-dimensional x and y arrays")
        source = np.ma.column_stack((x, y)).astype(float).filled(np.nan)
        if not np.array_equal(line.get_xydata(), source, equal_nan=True):
            fail("trace_changed", case, "plotted samples or order differ from the source")
            continue
        x, y = source.T
        needed = np.isfinite(x) & np.isfinite(y)
        if not needed.any():
            fail("empty_trace", case, "no finite measurements")
            continue
        if window is not None:
            xs = x[needed]
            needed &= (x >= lo) & (x <= hi)
            if xs.min() > lo or xs.max() < hi or not needed.any():
                fail("window_unsupported", case, f"measured range [{xs.min()}, {xs.max()}], "
                     f"{needed.sum()} samples in required [{lo}, {hi}]")
                continue
        shown = needed & (x >= xmin) & (x <= xmax) & (y >= ymin) & (y <= ymax)
        if shown.sum() != needed.sum():
            fail("trace_clipped", case, f"{shown.sum()} of {needed.sum()} required measurements in frame")
    return found


def panels(fig) -> List[Tuple[object, str]]:
    """The visible, titled axes of a drawn figure with their titles, in reading order: the rows from the top, each row from the left."""
    items = [(ax, _title(ax)) for ax in fig.axes if ax.get_visible() and _title(ax)]
    box = {id(ax): ax.get_position() for ax, _ in items}
    rows: List[List[Tuple[object, str]]] = []
    for item in sorted(items, key=lambda it: -box[id(it[0])].y1):
        b = box[id(item[0])]
        mid = (b.y0 + b.y1) / 2.0
        for row in rows:
            first = box[id(row[0][0])]
            if first.y0 <= mid <= first.y1:
                row.append(item)
                break
        else:
            rows.append([item])
    return [item for row in rows for item in sorted(row, key=lambda it: box[id(it[0])].x0)]


def _hex(color) -> Optional[str]:
    from matplotlib import colors as mcolors

    try:
        return mcolors.to_hex(color, keep_alpha=False)
    except (ValueError, TypeError):
        return None


def _is_grey(hex_color: str) -> bool:
    from matplotlib import colors as mcolors

    r, g, b = mcolors.to_rgb(hex_color)
    return max(r, g, b) - min(r, g, b) < _GREY_SPREAD


def _close(a: str, b: str) -> bool:
    from matplotlib import colors as mcolors

    return sum((x - y) ** 2 for x, y in zip(mcolors.to_rgb(a), mcolors.to_rgb(b))) ** 0.5 < _SAME_COLOUR


def _handle_color(handle) -> Optional[str]:
    """The colour a legend handle shows: a line's colour (a marker's face when it has no line), a patch's or a collection's face."""
    from matplotlib.collections import Collection
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch

    if isinstance(handle, Line2D):
        no_line = str(handle.get_linestyle()).lower() in ("none", "", " ")
        has_marker = str(handle.get_marker()).lower() not in ("none", "", " ")
        return _hex(handle.get_markerfacecolor() if no_line and has_marker else handle.get_color())
    if isinstance(handle, Patch):
        return _hex(handle.get_facecolor())
    if isinstance(handle, Collection):
        for colors in (handle.get_facecolor(), handle.get_edgecolor()):
            if len(colors):
                return _hex(colors[0])
    return None


def legend_entries(fig, figure: str = "") -> List[dict]:
    """Every legend entry of a figure: ``{figure, where, legend, label, color}``; ``legend`` numbers the legends of the figure."""
    legends = [(_title(ax) or f"axes[{i}]", ax.get_legend()) for i, ax in enumerate(fig.axes) if ax.get_visible() and ax.get_legend() is not None]
    legends += [("figure", leg) for leg in fig.legends]
    out = []
    for n, (where, leg) in enumerate(legends):
        if not leg.get_visible():
            continue
        handles = getattr(leg, "legend_handles", None) or getattr(leg, "legendHandles", None) or []
        for handle, text in zip(handles, leg.get_texts()):
            label, color = text.get_text().strip(), _handle_color(handle)
            if color == _hex(style.FOCUS["tint"]):  # the band of the case of interest: the same case as its line or its marker elsewhere
                color = style.FOCUS["color"]
            if label and color:
                out.append({"figure": figure, "where": where, "legend": (figure, n), "label": label, "color": color})
    return out


def _place(entry: dict) -> str:
    return f"{entry['figure']}: {entry['where']}" if entry["figure"] else entry["where"]


def label_colour_findings(entries: Sequence[dict], figure: str = "") -> List[dict]:
    """One thing keeps one colour (``label_two_colours``, a warning): a legend label is drawn in one colour wherever it appears."""
    found = []
    by_label: Dict[str, List[dict]] = {}
    for e in entries:
        by_label.setdefault(e["label"], []).append(e)
    for label, group in by_label.items():
        colors = list(dict.fromkeys(e["color"] for e in group))
        if len(colors) > 1:
            places = "; ".join(f"{c} in {_place(next(e for e in group if e['color'] == c))}" for c in colors)
            found.append(_finding("label_two_colours", "warn", "legends", f"'{label}' is drawn in {len(colors)} colours ({places}): one thing keeps one colour", figure))
    return found


def colour_meaning_findings(entries: Sequence[dict], figure: str = "") -> List[dict]:
    """One colour keeps one meaning inside a figure (``colour_two_meanings``, a note).

    It compares the entries of the different legends of one figure: inside one legend, two entries of one colour differ by their
    line style or marker, which is a second dimension and not a second meaning. Greys carry no category and are never compared.
    Across the figures of a set a palette of six is bound to be used again, so only the colour of the case of interest is
    watched there (``check_set``)."""
    found = []
    by_color: Dict[str, Dict[str, dict]] = {}
    for e in entries:
        if not _is_grey(e["color"]):
            by_color.setdefault(e["color"], {}).setdefault(e["label"], e)
    for color, first in by_color.items():
        if len(first) > 1 and len({e["legend"] for e in first.values()}) > 1:
            meanings = "; ".join(f"'{label}' in {e['where']}" for label, e in first.items())
            found.append(_finding("colour_two_meanings", "note", "legends", f"{color} stands for {len(first)} things ({meanings}): one colour keeps one meaning", figure))
    return found


def panel_findings(fig, figure: str = "", *, lettered: bool = False) -> List[dict]:
    """Panels are lettered ``A.``, ``B.``, ``C.`` in reading order and never named by their position.

    A figure whose panels carry no letter at all is left alone (small multiples, each titled by what it shows), unless ``lettered``
    asks for letters: the figures of a set made for a reader are cited by panel, so each of them is lettered."""
    found = []
    titled = panels(fig)
    for _, title in titled:
        if _POSITION.match(title):
            found.append(_finding("panel_named_by_position", "warn", title[:40], "the panel title names a position: letter the panels A., B., C. in reading order", figure))
    if len(titled) < 2:
        return found
    letters = [(_LETTER.match(title).group(1).upper() if _LETTER.match(title) else None) for _, title in titled]
    if not any(letters) and not lettered:
        return found
    expected = list(_LETTERS[:len(titled)])
    if letters != expected:
        shown = ", ".join(letter or "none" for letter in letters)
        found.append(_finding("panel_letters", "warn", "panels", f"in reading order the panels are lettered {shown}; expected {', '.join(expected)}", figure))
    return found


def check_conventions(fig, figure: str = "", *, lettered: bool = False) -> List[dict]:
    """The findings of one figure: its panel names (``panel_findings``), and what its legends say of a colour
    (``label_colour_findings``, ``colour_meaning_findings``)."""
    _draw(fig)
    entries = legend_entries(fig, figure)
    return panel_findings(fig, figure, lettered=lettered) + label_colour_findings(entries, figure) + colour_meaning_findings(entries, figure)


def focus_cases(fig) -> set:
    """The cases of interest a figure marks: the names its artists carry in ``gid`` (``craft.focus_points`` and its siblings set it)."""
    prefix = style.FOCUS["gid"] + ":"
    return {a.get_gid()[len(prefix):] for a in fig.findobj(lambda a: isinstance(a.get_gid(), str) and a.get_gid().startswith(prefix))}


def drawn_text(fig) -> str:
    """Everything written on a figure (titles, labels, ticks, legends, annotations), squashed for a search."""
    from matplotlib.text import Text

    return " \n ".join(_squash(t.get_text()) for t in fig.findobj(Text) if t.get_text().strip())


def strings_of(value) -> Iterable[str]:
    """Every string inside a nested value of lists and mappings (a view's options, a card's rows)."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for v in value.values():
            yield from strings_of(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from strings_of(v)


def check_set(
    figs: Mapping[str, object],
    *,
    focus: Sequence[str] = (),
    no_focus: Optional[Mapping[str, str]] = None,
    hidden: Sequence[str] = (),
    must_show: Sequence[Union[str, Mapping]] = (),
    exposed: Optional[Mapping[str, Sequence[str]]] = None,
    lettered: bool = True,
) -> List[dict]:
    """The findings of a set of figures made for one reader.

    ``figs`` maps a figure's name to its matplotlib figure. ``focus`` names the cases of interest: every figure marks each of them
    (``craft.focus_points``, ``focus_line``, ``focus_tick``, ``focus_band``), except a figure that ``no_focus`` lists with its reason;
    and the focus colour is theirs alone: a legend entry in that colour, or in one too close to tell apart, names one of the cases
    in its label.
    ``hidden`` are terms no figure may show: a term is searched, whatever its case, in what the figure draws and in what ``exposed``
    lists for the figure without drawing it (the columns it reads, its card's words, its inputs). ``must_show`` are terms that must
    still be drawn: a string (in at least one figure) or ``{term, in: [figures]}`` (in each of those). ``lettered`` asks every
    figure of two panels or more for the letters A, B, C.
    """
    no_focus = dict(no_focus or {})
    exposed = dict(exposed or {})
    found: List[dict] = []
    entries: List[dict] = []
    texts: Dict[str, str] = {}
    for name, fig in figs.items():
        _draw(fig)
        found += panel_findings(fig, name, lettered=lettered)
        own = legend_entries(fig, name)
        found += colour_meaning_findings(own, name)
        entries += own
        texts[name] = drawn_text(fig)
        marked = focus_cases(fig)
        if name not in no_focus:
            for case in focus:
                if case not in marked:
                    found.append(_finding("focus_not_marked", "warn", "figure", f"the case of interest '{case}' is not marked: mark it as in the other figures, "
                                          f"or give this figure a no_focus reason", name))
    found += label_colour_findings(entries)
    if focus:
        names = [_squash(case) for case in focus]
        reused = {}
        for e in entries:
            if _close(e["color"], style.FOCUS["color"]) and not any(n in _squash(e["label"]) for n in names):
                reused.setdefault((e["figure"], e["label"]), e)
        for (name, label), e in reused.items():
            how = "in" if e["color"] == style.FOCUS["color"] else f"in {e['color']}, too close to"
            found.append(_finding("focus_colour_reused", "warn", e["where"], f"'{label}' is drawn {how} the colour of the case of interest ({style.FOCUS['color']}): "
                                  f"that colour is the case's alone in the set, and a legend entry of the case names it", name))
    for term in hidden:
        needle = _squash(term)
        for name in figs:
            if needle in texts[name]:
                found.append(_finding("hidden_term_drawn", "fail", "text", f"'{term}' must stay hidden from this reader and is written on the figure", name))
            elif any(needle in _squash(s) for s in exposed.get(name, ())):
                found.append(_finding("hidden_term_read", "fail", "inputs", f"'{term}' must stay hidden from this reader and is among what the figure reads or its "
                                      f"card says: a quantity computed from it shows it", name))
    for item in must_show:
        term, where = (item, None) if isinstance(item, str) else (item["term"], item.get("in"))
        needle = _squash(term)
        if where:
            for name in where:
                if name in texts and needle not in texts[name]:
                    found.append(_finding("must_show_missing", "fail", "text", f"'{term}' must stay visible and is not written on the figure", name))
        elif not any(needle in text for text in texts.values()):
            found.append(_finding("must_show_missing", "fail", "set", f"'{term}' must stay visible and no figure of the set writes it"))
    return found


def counts(findings: Sequence[dict]) -> Dict[str, int]:
    return {sev: sum(1 for f in findings if f["severity"] == sev) for sev in ("fail", "warn", "note")}


def line(finding: dict) -> str:
    """One finding as a line of ``viz set-check``."""
    figure = f"{finding['figure']}  " if finding["figure"] else ""
    return f"{finding['severity'].upper():<5} {figure}{finding['kind']}  {finding['where']}: {finding['what']}"
