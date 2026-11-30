"""The four open registries: parameter forms, expectation kinds, extractors and figure views.

Built-ins register themselves when their module is imported. A project's own modules (``viz/local/*.py``) register
inside a *scope* keyed by the project, so two projects can each define a local form of the same name, while a name
that already exists (as a built-in, or earlier in the same scope) is an error.

    @register_form("scalar")                      # class: instantiated once, stateless
    @register_kind("band", forms=["scalar", ...]) # function: evaluate(form, value, spec, ctx) -> Expect
    @register_extractor("json")                   # function: extract(spec, form, ctx) -> value dict
    @register_view("f2_trend", family="F2")       # function: view(ctx, spec) -> figures.Rendered
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from typing import Callable, Iterator, Optional, Sequence

from .errors import RegistryError

_WHAT = ("form", "kind", "extractor", "view")
_BUILTIN: dict = {w: {} for w in _WHAT}
_SCOPES: dict = {}  # scope key -> {what: {name: obj}}
_ACTIVE: list = []  # stack of active scope keys, innermost last


@dataclass(frozen=True)
class KindInfo:
    name: str
    func: Callable
    forms: tuple
    validate: Optional[Callable] = None  # validate(spec, form) -> None, raises SpecError


@dataclass(frozen=True)
class ExtractorInfo:
    name: str
    func: Callable
    validate: Optional[Callable] = None  # validate(spec, form) -> None, raises SpecError


@dataclass(frozen=True)
class ViewInfo:
    name: str
    func: Callable  # view(ctx, spec) -> figures.Rendered
    family: str  # the family of the figures it draws: F0, F1, F1R, F2, ... or a project's own label


def _scope_tables(key: str) -> dict:
    return _SCOPES.setdefault(key, {w: {} for w in _WHAT})


def _target(what: str) -> dict:
    if _ACTIVE:
        return _scope_tables(_ACTIVE[-1])[what]
    return _BUILTIN[what]


def _add(what: str, name: str, obj) -> None:
    if not isinstance(name, str) or not name:
        raise RegistryError(f"{what} name must be a non-empty string, got {name!r}")
    if name in _BUILTIN[what]:
        raise RegistryError(f"{what} '{name}' is already registered (built-in); a name can be registered only once")
    target = _target(what)
    if name in target:
        where = f" in scope '{_ACTIVE[-1]}'" if _ACTIVE else ""
        raise RegistryError(f"{what} '{name}' is already registered{where}; a name can be registered only once")
    target[name] = obj


@contextlib.contextmanager
def scope(key: str) -> Iterator[None]:
    """Registrations made inside the block belong to the project scope ``key``."""
    _ACTIVE.append(key)
    try:
        yield
    finally:
        _ACTIVE.pop()


def clear_scope(key: str) -> None:
    """Forget everything a project's local modules registered (used before they are imported again)."""
    _SCOPES.pop(key, None)


def register_form(name: str):
    def deco(cls):
        inst = cls() if isinstance(cls, type) else cls
        try:
            inst.name = name
        except AttributeError:  # pragma: no cover - frozen objects
            pass
        _add("form", name, inst)
        return cls

    return deco


def register_kind(name: str, forms: Sequence[str] = (), validate: Optional[Callable] = None):
    def deco(func):
        _add("kind", name, KindInfo(name=name, func=func, forms=tuple(forms), validate=validate))
        return func

    return deco


def register_extractor(name: str, validate: Optional[Callable] = None):
    def deco(func):
        _add("extractor", name, ExtractorInfo(name=name, func=func, validate=validate))
        return func

    return deco


def register_view(name: str, family: str = "X"):
    def deco(func):
        _add("view", name, ViewInfo(name=name, func=func, family=family))
        return func

    return deco


def _lookup(what: str, name: str, scope_key: Optional[str]):
    if scope_key is not None and scope_key in _SCOPES and name in _SCOPES[scope_key][what]:
        return _SCOPES[scope_key][what][name]
    if name in _BUILTIN[what]:
        return _BUILTIN[what][name]
    raise RegistryError(f"unknown {what} '{name}' (registered: {', '.join(names(what, scope_key)) or 'none'})")


def names(what: str, scope_key: Optional[str] = None) -> list:
    out = set(_BUILTIN[what])
    if scope_key is not None and scope_key in _SCOPES:
        out |= set(_SCOPES[scope_key][what])
    return sorted(out)


def has(what: str, name: str, scope_key: Optional[str] = None) -> bool:
    return name in names(what, scope_key)


def get_form(name: str, scope_key: Optional[str] = None):
    return _lookup("form", name, scope_key)


def get_kind(name: str, scope_key: Optional[str] = None) -> KindInfo:
    return _lookup("kind", name, scope_key)


def get_extractor(name: str, scope_key: Optional[str] = None) -> ExtractorInfo:
    return _lookup("extractor", name, scope_key)


def get_view(name: str, scope_key: Optional[str] = None) -> ViewInfo:
    return _lookup("view", name, scope_key)
