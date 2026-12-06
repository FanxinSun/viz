"""Figures: the views, the inventory of a build, and the cards.

Import ``vizkit.figures.render`` to draw (it imports matplotlib), ``vizkit.figures.inventory`` to plan. A project's own
module in ``viz/local/`` registers a view with::

    from vizkit.figures import Rendered, register_view

    @register_view("my_view", family="X")
    def my_view(ctx, spec):
        ...
        return Rendered(title=..., caption=..., what_to_look_for=..., params_served=[...], columns=[...], rows=[...], draw=draw)
"""

from ..registry import register_view  # noqa: F401
from . import craft  # noqa: F401
from .base import FigureSpec, Rendered, csv_cell, drawn_texts, text_only  # noqa: F401
