"""Parameter forms (an open registry). Each form module registers itself when imported.

The built-ins: scalar, vector, curve, matrix, sample. A project adds forms of its own in ``viz/local/*.py``.
"""

from . import base, curve, matrix, sample, scalar, vector  # noqa: F401  (importing registers the built-ins)
from .base import Change, Elements, Form  # noqa: F401
