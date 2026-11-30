"""Safe expressions. Parsed with ``ast``; only this is allowed, everything else is an ExprError naming the node:

* numeric constants (int, float; not bool, not strings except as subscript keys);
* ``+ - * / ** %`` and unary ``+ -``;
* lists and tuples;
* subscripts with a constant string or integer key (``P['skim']['data']['events']``, ``V['a'][0]``);
* the names ``P`` (product properties), ``V`` (current parameter values: float for scalars, numpy array otherwise)
  and ``U`` (their uncertainties) - only as the base of a subscript, so every dependency is visible;
* calls of ``abs, min, max, sqrt, exp, log, log10, sum, mean``.

No attributes, imports, lambdas, comprehensions, other names, other calls, comparisons, boolean operators.
"""

from __future__ import annotations

import ast
import functools
import math
import operator
from typing import Any, Dict, Mapping, Set

import numpy as np

from .errors import ExprError

NAMESPACES = ("P", "V", "U")
FUNCTION_NAMES = ("abs", "min", "max", "sqrt", "exp", "log", "log10", "sum", "mean")
_BINOPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Mod: operator.mod}
_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def _where(node: ast.AST) -> str:
    return f"at column {getattr(node, 'col_offset', 0)}"


# --------------------------------------------------------------------------------------------------------------
# validation

def _is_numeric_constant(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool)


def _subscript_key(node: ast.AST, *, name_base: bool) -> Any:
    """The constant key of a subscript: a string or an integer (optionally signed). Name bases need a string."""
    sl = node
    if isinstance(sl, ast.Constant) and isinstance(sl.value, str):
        return sl.value
    if name_base:
        raise ExprError(
            f"{_where(node)}: P, V and U are subscripted with a constant string key, e.g. V['id'], not {type(node).__name__}"
        )
    if isinstance(sl, ast.Constant) and isinstance(sl.value, int) and not isinstance(sl.value, bool):
        return sl.value
    if isinstance(sl, ast.UnaryOp) and isinstance(sl.op, (ast.USub, ast.UAdd)) and isinstance(sl.operand, ast.Constant):
        v = sl.operand.value
        if isinstance(v, int) and not isinstance(v, bool):
            return -v if isinstance(sl.op, ast.USub) else v
    raise ExprError(f"{_where(node)}: a subscript key must be a constant string or integer, not {type(node).__name__}")


def _check(node: ast.AST) -> None:
    if isinstance(node, ast.Constant):
        if not _is_numeric_constant(node):
            raise ExprError(f"{_where(node)}: only numeric constants are allowed, got {node.value!r}")
        return
    if isinstance(node, ast.Name):
        if node.id in NAMESPACES:
            raise ExprError(f"{_where(node)}: the name '{node.id}' must be subscripted, e.g. {node.id}['id']")
        raise ExprError(f"{_where(node)}: the name '{node.id}' is not allowed (only P, V and U, subscripted)")
    if isinstance(node, ast.Subscript):
        base = node.value
        if isinstance(base, ast.Name):
            if base.id not in NAMESPACES:
                raise ExprError(f"{_where(base)}: the name '{base.id}' is not allowed (only P, V and U, subscripted)")
            _subscript_key(node.slice, name_base=True)
        else:
            _check(base)
            _subscript_key(node.slice, name_base=False)
        return
    if isinstance(node, ast.BinOp):
        if not isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod, ast.Pow)):
            raise ExprError(f"{_where(node)}: the operator {type(node.op).__name__} is not allowed (+ - * / ** % only)")
        _check(node.left)
        _check(node.right)
        return
    if isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, (ast.UAdd, ast.USub)):
            raise ExprError(f"{_where(node)}: the operator {type(node.op).__name__} is not allowed (unary + - only)")
        _check(node.operand)
        return
    if isinstance(node, (ast.List, ast.Tuple)):
        if isinstance(node.ctx, ast.Load):
            for elt in node.elts:
                _check(elt)
            return
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTION_NAMES:
            name = node.func.id if isinstance(node.func, ast.Name) else type(node.func).__name__
            raise ExprError(f"{_where(node)}: the call of '{name}' is not allowed (only {', '.join(FUNCTION_NAMES)})")
        if node.keywords:
            raise ExprError(f"{_where(node)}: keyword arguments are not allowed")
        if not node.args:
            raise ExprError(f"{_where(node)}: '{node.func.id}' needs an argument")
        for arg in node.args:
            _check(arg)
        return
    raise ExprError(f"{_where(node)}: the construct {type(node).__name__} is not allowed in an expression")


@functools.lru_cache(maxsize=512)
def parse(text: str) -> ast.Expression:
    """Parse and validate ``text``; raise ExprError naming the offending node."""
    if not isinstance(text, str) or not text.strip():
        raise ExprError("an expression must be a non-empty string")
    try:
        tree = ast.parse(text.strip(), mode="eval")
    except (SyntaxError, ValueError) as exc:
        msg = getattr(exc, "msg", str(exc))
        raise ExprError(f"syntax error in expression {text!r}: {msg}") from None
    _check(tree.body)
    return tree


def names_used(text: str) -> Dict[str, Set[str]]:
    """The keys the expression reads from each namespace: ``{'P': {...}, 'V': {...}, 'U': {...}}``."""
    found: Dict[str, Set[str]] = {n: set() for n in NAMESPACES}
    for node in ast.walk(parse(text)):
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id in NAMESPACES:
            found[node.value.id].add(node.slice.value)  # type: ignore[attr-defined]
    return found


# --------------------------------------------------------------------------------------------------------------
# the namespaces

class Namespace(dict):
    """P, V or U: a dict whose missing keys raise an ExprError that says why (unknown value, unregistered id)."""

    def __init__(self, label: str, data: Mapping = (), unknown: Mapping = ()):
        super().__init__(data)
        self.label = label
        self.unknown = dict(unknown)

    def __missing__(self, key):
        if key in self.unknown:
            raise ExprError(f"{self.label}[{key!r}] is unknown: {self.unknown[key]}")
        raise ExprError(f"{self.label}[{key!r}]: no such entry (known: {', '.join(sorted(map(str, self))) or 'none'})")


# --------------------------------------------------------------------------------------------------------------
# evaluation

def _arr(x):
    return np.asarray(x, dtype=float)


def _is_array(x) -> bool:
    return isinstance(x, (list, tuple, np.ndarray)) and np.ndim(x) > 0


def _py(x):
    """numpy scalars/0-d arrays to Python numbers."""
    if isinstance(x, np.ndarray) and x.ndim == 0:
        return x.item()
    if isinstance(x, np.generic):
        return x.item()
    return x


def _f_abs(*a):
    (x,) = _one("abs", a)
    return np.abs(_arr(x)) if _is_array(x) else abs(x)


def _f_sqrt(*a):
    (x,) = _one("sqrt", a)
    if _is_array(x):
        with np.errstate(all="ignore"):
            return np.sqrt(_arr(x))
    return math.sqrt(x)


def _f_exp(*a):
    (x,) = _one("exp", a)
    if _is_array(x):
        with np.errstate(all="ignore"):
            return np.exp(_arr(x))
    return math.exp(x)


def _f_log(*a):
    (x,) = _one("log", a)
    if _is_array(x):
        with np.errstate(all="ignore"):
            return np.log(_arr(x))
    return math.log(x)


def _f_log10(*a):
    (x,) = _one("log10", a)
    if _is_array(x):
        with np.errstate(all="ignore"):
            return np.log10(_arr(x))
    return math.log10(x)


def _one(name, args):
    if len(args) != 1:
        raise ExprError(f"{name} takes exactly one argument")
    return args


def _flat(args):
    """One array argument -> its elements; several arguments -> themselves."""
    if len(args) == 1 and _is_array(args[0]):
        return _arr(args[0]).ravel()
    return _arr(list(args)).ravel()


def _f_sum(*a):
    return float(np.sum(_flat(a)))


def _f_mean(*a):
    return float(np.mean(_flat(a)))


def _f_min(*a):
    return float(np.min(_flat(a)))


def _f_max(*a):
    return float(np.max(_flat(a)))


_FUNCS = {"abs": _f_abs, "min": _f_min, "max": _f_max, "sqrt": _f_sqrt, "exp": _f_exp, "log": _f_log,
          "log10": _f_log10, "sum": _f_sum, "mean": _f_mean}


def _power(a, b):
    if _is_array(a) or _is_array(b):
        with np.errstate(all="ignore"):
            return np.power(_arr(a), _arr(b))
    return math.pow(a, b)  # floats: OverflowError / ValueError instead of huge ints or complex numbers


def _binop(op, a, b):
    if isinstance(op, ast.Pow):
        return _power(a, b)
    fn = _BINOPS[type(op)]
    if _is_array(a) or _is_array(b):
        with np.errstate(all="ignore"):
            return fn(_arr(a) if _is_array(a) else a, _arr(b) if _is_array(b) else b)
    return fn(a, b)


def _eval(node: ast.AST, ns: Mapping[str, Mapping]) -> Any:
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Subscript):
        base_node = node.value
        if isinstance(base_node, ast.Name):
            base: Any = ns[base_node.id]
            key = node.slice.value  # validated: a constant string
        else:
            base = _eval(base_node, ns)
            key = _subscript_key(node.slice, name_base=False)
        try:
            return _py(base[key])
        except ExprError:
            raise
        except (KeyError, IndexError, TypeError) as exc:
            raise ExprError(f"cannot read [{key!r}]: {type(exc).__name__}: {exc}") from None
    if isinstance(node, ast.BinOp):
        try:
            return _py(_binop(node.op, _eval(node.left, ns), _eval(node.right, ns)))
        except (ZeroDivisionError, OverflowError, ValueError, TypeError) as exc:
            raise ExprError(f"{type(node.op).__name__} failed: {type(exc).__name__}: {exc}") from None
    if isinstance(node, ast.UnaryOp):
        v = _eval(node.operand, ns)
        try:
            return _py(_UNARY[type(node.op)](_arr(v) if _is_array(v) else v))
        except TypeError as exc:
            raise ExprError(f"unary operator failed: {exc}") from None
    if isinstance(node, (ast.List, ast.Tuple)):
        items = [_eval(e, ns) for e in node.elts]
        return items if isinstance(node, ast.List) else tuple(items)
    if isinstance(node, ast.Call):
        args = [_eval(a, ns) for a in node.args]
        try:
            return _py(_FUNCS[node.func.id](*args))  # type: ignore[attr-defined]
        except (ZeroDivisionError, OverflowError, ValueError, TypeError) as exc:
            raise ExprError(f"{node.func.id}() failed: {type(exc).__name__}: {exc}") from None  # type: ignore[attr-defined]
    raise ExprError(f"cannot evaluate {type(node).__name__}")  # pragma: no cover (parse() rejects it)


def evaluate(text: str, P: Mapping, V: Mapping, U: Mapping) -> Any:
    """Evaluate a validated expression; returns a number, a numpy array or a list."""
    tree = parse(text)
    return _eval(tree.body, {"P": P, "V": V, "U": U})


def evaluate_scalar(text: str, P: Mapping, V: Mapping, U: Mapping) -> float:
    """Evaluate and require a finite real number."""
    value = evaluate(text, P, V, U)
    if isinstance(value, np.ndarray) and value.size == 1:
        value = value.item()
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ExprError(f"expression {text!r} did not give a number (got {type(value).__name__})")
    value = float(value)
    if not math.isfinite(value):
        raise ExprError(f"expression {text!r} gave a non-finite number ({value})")
    return value
