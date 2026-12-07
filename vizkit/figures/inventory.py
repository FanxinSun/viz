"""Which figures a build makes (sub-plan 2-1).

Default ids:

* ``F2-<param>`` for every parameter, and ``F2-panel`` once;
* ``F1-<param>`` for curve, vector, matrix and sample parameters that have a reference, band, bound or shape expectation,
  or a previous value;
* ``F1R-<param>`` for curves with a ``residuals`` block, and ``F1R-map`` and ``F1R-trend`` once if any residuals exist;
* ``F0-<product>`` for every product, and ``F0-flow`` when ``stages`` are declared.

The optional ``viz/figures.yaml`` has ``disable`` (ids or glob patterns), ``extra`` (a list of ``{id, view, params,
options}`` for project-local views registered with ``register_view``) and ``sets`` (the figures made for one reader, with
what the set declares; ``viz set-check`` reads them, the inventory does not).
"""

from __future__ import annotations

import fnmatch
from typing import Callable, List, Optional

from .. import io, schemas
from ..errors import ValidationError
from .base import FigureSpec

ARRAY_FORMS = ("curve", "vector", "matrix", "sample")
F1_KINDS = ("reference", "band", "bound", "shape")
#: family -> the view that draws it
DEFAULT_VIEWS = {"F2": "f2_trend", "F2-panel": "f2_panel", "F1": "f1_overlay", "F1R": "f1r_residuals", "F1R-map": "f1r_map",
                 "F1R-trend": "f1r_trend", "F0": "f0_stage", "F0-flow": "f0_flow"}


def load_figures_config(project) -> dict:
    path = project.viz_dir / "figures.yaml"
    if not path.is_file():
        return {}
    data = io.read_yaml(path)
    data = {} if data is None else data
    schemas.validate("figures", data, path)
    return data


def plan_inventory(project, watch, products, has_previous: Callable[[str], bool],
                   available: Optional[Callable[[str], bool]] = None) -> List[FigureSpec]:
    """The figures of a build, in reading order: the panel, then every parameter's own figures together (F2, F1, F1R),
    the residual overviews, the data products by stage, the flow, and the project's extras. A default family is planned only
    when its view is registered (``available``); ``figures.yaml`` ``disable`` removes figures by id or glob."""
    available = available or project.has_view
    params = list(watch)
    specs: List[FigureSpec] = []

    def add(spec: FigureSpec) -> None:
        if available(spec.view):
            specs.append(spec)

    add(FigureSpec("F2-panel", "F2", DEFAULT_VIEWS["F2-panel"], [p.id for p in params], overview=True))
    for p in params:
        add(FigureSpec(f"F2-{p.id}", "F2", DEFAULT_VIEWS["F2"], [p.id]))
        if p.form_name in ARRAY_FORMS and (p.expectation["kind"] in F1_KINDS or has_previous(p.id)):
            add(FigureSpec(f"F1-{p.id}", "F1", DEFAULT_VIEWS["F1"], [p.id]))
        if p.residuals is not None:
            add(FigureSpec(f"F1R-{p.id}", "F1R", DEFAULT_VIEWS["F1R"], [p.id]))
    with_residuals = [p.id for p in params if p.residuals is not None]
    if with_residuals:
        add(FigureSpec("F1R-map", "F1R", DEFAULT_VIEWS["F1R-map"], with_residuals, overview=True))
        add(FigureSpec("F1R-trend", "F1R", DEFAULT_VIEWS["F1R-trend"], with_residuals, overview=True))
    for prod in products:
        add(FigureSpec(f"F0-{prod.id}", "F0", DEFAULT_VIEWS["F0"], [p.id for p in params if prod.id in p.uses_products],
                       {"product": prod.id}))
    if project.stages:
        add(FigureSpec("F0-flow", "F0", DEFAULT_VIEWS["F0-flow"], [], {"stages": list(project.stages)}, overview=True))

    config = load_figures_config(project)
    path = project.viz_dir / "figures.yaml"
    for i, item in enumerate(config.get("extra") or []):
        if not project.has_view(item["view"]):
            raise ValidationError(f"{path}: item '{item['id']}': field 'view': no view '{item['view']}' is registered "
                                  f"(register_view in a local module)")
        unknown = [q for q in item.get("params", []) if q not in {p.id for p in params}]
        if unknown:
            raise ValidationError(f"{path}: item '{item['id']}': field 'params': {unknown} are not in the watch list")
        if any(s.id == item["id"] for s in specs):
            raise ValidationError(f"{path}: item '{item['id']}': field 'id': this figure id is already in the inventory")
        family = project.view(item["view"]).family
        specs.append(FigureSpec(item["id"], family, item["view"], list(item.get("params", [])), dict(item.get("options") or {})))
    patterns = list(config.get("disable") or [])
    return [s for s in specs if not any(fnmatch.fnmatchcase(s.id, pat) for pat in patterns)]


def plan_from_items(project, watch, products, items) -> List[FigureSpec]:
    """The inventory of an iteration whose parameters were gathered: a parameter has an F1 when it has a previous value."""
    previous = {it.param.id: it.previous is not None for it in items}
    return plan_inventory(project, watch, products, lambda pid: previous.get(pid, False))


def file_names(figure_id: str) -> List[str]:
    """The five files of a figure."""
    return [f"{figure_id}.{ext}" for ext in ("png", "pdf", "csv", "json", "txt")]
