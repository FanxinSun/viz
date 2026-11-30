"""Extracting every parameter's value from the products.

A missing product, a failed read or a failed expression never raises out of a build: the parameter's value is
unknown and the error text is kept as its detail. A product that breaks its ``expected`` properties gives an error
on every parameter that uses it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List

from . import checks as checks_mod
from .errors import NonFiniteError, ProductError, SealedError, VizError
from .expr import Namespace
from .products import ProductSet
from .readers.context import ReadCtx
from .watch import Param, Watch


@dataclass
class Extraction:
    values: Dict[str, dict] = field(default_factory=dict)  # pid -> normalised value dict
    errors: Dict[str, str] = field(default_factory=dict)  # pid -> why there is no value
    checks: List[dict] = field(default_factory=list)  # the checks raised while reading (NaN or infinity in a value)
    sealed: Dict[str, str] = field(default_factory=dict)  # pid -> why nothing was read: it reads a product that is sealed until its step closes (C37)
    order: List[str] = field(default_factory=list)  # the evaluation order used
    ctx: object = None  # the ReadCtx the values were read in (its P, V, U namespaces)


def error_text(exc: BaseException) -> str:
    """Our own errors speak for themselves; a foreign exception is shown with its type."""
    return str(exc) if isinstance(exc, VizError) else f"{type(exc).__name__}: {exc}"


def extract_one(project, param: Param, ctx: ReadCtx) -> dict:
    """The normalised value of one parameter; raises on any failure."""
    problems = []
    for pid in sorted(param.uses_products):
        problems += [f"product '{pid}' {m}" for m in ctx.products.read_problems(pid)]
    if problems:
        raise ProductError("; ".join(problems))
    info = project.extractor(param.how["reader"])
    raw = info.func(param.how, param.form, ctx)
    bad = checks_mod.find_non_finite(raw)
    if bad:
        raise NonFiniteError(f"NaN or infinite value: {bad}")
    return param.form.normalize(raw)


def sealed_reason(param: Param, ps: ProductSet, sealed_params) -> str:
    """C37: why a parameter is not extracted, or "" when it is: it reads a product whose seal is in force, or is derived from a parameter that does."""
    for pid in sorted(param.uses_products):
        until = ps.sealed_until(pid) if pid in ps.by_id else None
        if until is not None:
            return f"the product '{pid}' is sealed until step {until} closes: nothing was read"
    for dep in sorted(param.value_deps):
        if dep in sealed_params:
            return f"it is derived from '{dep}', which reads a sealed product: nothing was read"
    return ""


def extract_all(project, watch: Watch, products: ProductSet, after_extract=None) -> Extraction:
    """Extract every parameter in evaluation order. ``after_extract(param, value, ctx)``, if given, is called right after a value
    was read (the build uses it to compute the residuals of a curve before the statistics that are promoted from them are read)."""
    P = Namespace("P", {pid: products.view(pid) for pid in products.by_id})
    V = Namespace("V")
    U = Namespace("U")
    ctx = ReadCtx(project, products, P, V, U, default_base="products")
    out = Extraction(ctx=ctx)
    for param in watch.order():
        out.order.append(param.id)
        ctx.tracker.begin(param.id)
        why = sealed_reason(param, products, out.sealed)
        if why:  # C37: not extracted, not an error: the verdict is watch / sealed
            out.sealed[param.id] = why
            V.unknown[param.id] = why
            U.unknown[param.id] = why
            continue
        try:
            value = extract_one(project, param, ctx)
        except SealedError as exc:  # a file of a sealed product reached by a path of its own (the backstop of C37)
            out.sealed[param.id] = str(exc)
            V.unknown[param.id] = str(exc)
            U.unknown[param.id] = str(exc)
            continue
        except Exception as exc:  # noqa: BLE001 - by contract nothing escapes a build
            msg = error_text(exc)
            if isinstance(exc, NonFiniteError):
                out.checks.append(checks_mod.record("non_finite", checks_mod.FAIL, msg, f"parameter {param.id}", [param.id]))
            out.errors[param.id] = msg
            V.unknown[param.id] = msg
            U.unknown[param.id] = msg
            continue
        out.values[param.id] = value
        V[param.id] = param.form.numeric(value)
        U[param.id] = param.form.uncertainty(value)
        if after_extract is not None:
            after_extract(param, value, ctx)
    return out
