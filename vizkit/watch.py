"""The watch list: the parameters of interest (``viz/watch.yaml``).

Each entry: ``id, name, form, how {reader, ...}, expectation {kind, ...}`` and optionally ``unit, uncertainty,
why_it_matters, significance, on_unexpected, action_hints, figures``.

Validation (every error names the file, the item id and the field): ids are unique; the form, the reader and the
expectation kind are registered and compatible; the significance rule is valid for the form; every parameter named
by ``V[...]``, ``U[...]`` or ``other`` exists, every product named by ``P[...]``, ``how.product`` or ``how.uses``
exists, and there are no dependency cycles.

Evaluation order: parameters read from the products in file order, then ``expr`` parameters and promoted residual statistics
(``res.<param>.<stat>``, ``how: {reader: residual}``) in dependency order, each after the parameters it reads. A process
statistic (``proc.<stat>``, ``how: {reader: process}``) is read from the ledgers like a parameter read from the products.
"""

from __future__ import annotations

import fnmatch
import posixpath
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Union

from . import io, schemas
from .errors import ExprError, RegistryError, SpecError, ValidationError
from .expect import product_references, references, validate_expectation
from .expr import names_used
from .products import Product
from .verdict import CODES, VERDICTS


@dataclass
class Param:
    index: int
    id: str
    name: str
    form_name: str
    form: object
    unit: Optional[str]
    how: dict
    uncertainty: object
    why_it_matters: Optional[str]
    expectation: dict
    kind: object  # registry.KindInfo
    significance: Optional[dict]
    on_unexpected: Optional[str]
    action_hints: List[Union[str, dict]]  # a string, or {when: [verdicts / reason codes], text}
    figures: List[str]
    symbol: Optional[str] = None  # how messages name one element of a vector or matrix (e.g. "ρ")
    view: dict = field(default_factory=dict)  # how the parameter's figures are drawn, e.g. {logy: false}
    checks: dict = field(default_factory=dict)  # opt-in checks, e.g. {no_empty_bins: true}
    residuals: Optional[dict] = None  # the residuals block of a curve (against, pattern_p, regions)
    value_deps: Set[str] = field(default_factory=set)  # parameters the extractor reads (expr readers)
    refs: Set[str] = field(default_factory=set)  # every parameter this one refers to (extractor and expectation)
    uses_products: Set[str] = field(default_factory=set)

    @property
    def is_expr(self) -> bool:
        return self.how.get("reader") == "expr"

    @property
    def is_derived(self) -> bool:
        """Read from other parameters, not from the products: an ``expr``, or a promoted residual statistic."""
        return self.how.get("reader") in ("expr", "residual")


class Watch:
    def __init__(self, params: List[Param], path):
        self.params = params
        self.by_id: Dict[str, Param] = {p.id: p for p in params}
        self.path = path

    def __iter__(self):
        return iter(self.params)

    def __len__(self):
        return len(self.params)

    def order(self) -> List[Param]:
        """Evaluation order: parameters read from the products in file order, then the derived ones (expr, promoted
        residuals) in dependency order."""
        first = [p for p in self.params if not p.is_derived]
        pending = [p for p in self.params if p.is_derived]
        done = {p.id for p in first}
        out = list(first)
        while pending:
            ready = [p for p in pending if all(d in done or d not in self.by_id or not self.by_id[d].is_derived for d in p.value_deps)]
            if not ready:  # cannot happen after validation (cycles are rejected at load)
                raise ValidationError(f"{self.path}: the expr parameters {[p.id for p in pending]} depend on each other")
            nxt = ready[0]  # file order breaks ties
            out.append(nxt)
            done.add(nxt.id)
            pending.remove(nxt)
        return out


def check_hints(hints: list) -> None:
    """Every ``when`` entry must be a verdict or a reason code; raise SpecError."""
    known = set(VERDICTS) | set(CODES)
    for i, hint in enumerate(hints):
        if isinstance(hint, dict):
            unknown = [w for w in hint["when"] if w not in known]
            if unknown:
                raise SpecError(f"action_hints[{i}].when: {unknown} are neither verdicts nor reason codes (verdicts: {', '.join(VERDICTS)}; "
                                f"reason codes: {', '.join(sorted(CODES))})")


def products_used_by_how(how: dict, products: List[Product]) -> tuple:
    """(explicit, implicit) product ids a reader spec depends on.

    Explicit: ``product``, ``uses`` and ``P[...]`` in expressions (these must exist in products.yaml). Implicit: a
    ``source`` that is a product's path (``base: products`` only).
    """
    explicit: Set[str] = set()
    if isinstance(how.get("product"), str):
        explicit.add(how["product"])
    explicit |= {u for u in how.get("uses", []) if isinstance(u, str)}
    if how.get("reader") == "expr":
        for key in ("expr", "unc"):
            if isinstance(how.get(key), str):
                explicit |= names_used(how[key])["P"]
    implicit: Set[str] = set()
    source = how.get("source")
    if isinstance(source, str) and how.get("base", "products") == "products":
        norm = posixpath.normpath(source)
        for p in products:
            if norm == posixpath.normpath(p.path) or fnmatch.fnmatchcase(norm, p.path):
                implicit.add(p.id)
    return explicit, implicit


def _find_cycle(edges: Dict[str, Set[str]]) -> Optional[List[str]]:
    state: Dict[str, int] = {}
    stack: List[str] = []

    def visit(node: str) -> Optional[List[str]]:
        state[node] = 1
        stack.append(node)
        for nxt in sorted(edges.get(node, ())):
            if state.get(nxt, 0) == 0:
                found = visit(nxt)
                if found:
                    return found
            elif state[nxt] == 1:
                return stack[stack.index(nxt):] + [nxt]
        stack.pop()
        state[node] = 2
        return None

    for n in edges:
        if state.get(n, 0) == 0:
            found = visit(n)
            if found:
                return found
    return None


def load_watch(project, products: List[Product]) -> Watch:
    path = project.watch_path
    data = io.read_yaml(path)
    data = [] if data is None else data
    schemas.validate("watch", data, path)
    ids = [item["id"] for item in data]
    product_ids = {p.id for p in products}

    def fail(pid: str, fld: str, msg: str):
        raise ValidationError(f"{path}: item '{pid}': field '{fld}': {msg}")

    seen: Set[str] = set()
    params: List[Param] = []
    for index, item in enumerate(data):
        pid = item["id"]
        if pid in seen:
            fail(pid, "id", "duplicate parameter id")
        seen.add(pid)
        try:
            form = project.form(item["form"])
        except RegistryError as exc:
            fail(pid, "form", str(exc))
        how = dict(item["how"])
        try:
            extractor = project.extractor(how["reader"])
        except RegistryError as exc:
            fail(pid, "how.reader", str(exc))
        try:
            if extractor.validate is not None:
                extractor.validate(how, form)
        except (SpecError, ExprError) as exc:
            fail(pid, "how", str(exc))
        exp = dict(item["expectation"])
        try:
            kind = project.kind(exp["kind"])
        except RegistryError as exc:
            fail(pid, "expectation.kind", str(exc))
        try:
            validate_expectation(exp, kind, form)
        except (SpecError, ExprError) as exc:
            fail(pid, "expectation", str(exc))
        sig = item.get("significance")
        if sig is not None:
            try:
                form.check_rule(sig)
            except SpecError as exc:
                fail(pid, "significance", str(exc))
            sig = dict(sig)
        try:
            check_hints(list(item.get("action_hints") or []))
        except SpecError as exc:
            fail(pid, "action_hints", str(exc))
        if item.get("checks", {}).get("no_empty_bins") and item["form"] not in ("curve", "vector", "matrix"):
            fail(pid, "checks", f"no_empty_bins applies to curves, vectors and matrices; the form is '{item['form']}'")
        residuals = item.get("residuals")
        if residuals is not None:
            if item["form"] != "curve":
                fail(pid, "residuals", f"residuals are defined for curves; the form is '{item['form']}'")
            if "against" not in residuals and exp["kind"] not in ("reference", "shape"):
                fail(pid, "residuals", f"needs a reference: set residuals.against, or use an expectation of kind reference or shape "
                                       f"(this one is '{exp['kind']}')")
            for name, bounds in (residuals.get("regions") or {}).items():
                if not bounds[0] < bounds[1]:
                    fail(pid, "residuals.regions", f"region '{name}' {bounds} must have lo < hi")
            if "against" in residuals:
                try:
                    against = project.extractor(residuals["against"]["reader"])
                    if against.validate is not None:
                        against.validate(residuals["against"], form)
                except (RegistryError, SpecError) as exc:
                    fail(pid, "residuals.against", str(exc))
        # what the extractor and the expectation refer to
        value_deps: Set[str] = set()
        if how["reader"] == "expr":
            for key in ("expr", "unc"):
                if isinstance(how.get(key), str):
                    used = names_used(how[key])
                    value_deps |= used["V"] | used["U"]
        elif how["reader"] == "residual":
            from .errors import ReaderError
            from .residuals import split_id

            try:
                parent, stat = (how["of"], how["stat"]) if "of" in how and "stat" in how else split_id(pid)
                if "of" in how or "stat" in how:
                    parent = how.get("of", parent)
                    stat = how.get("stat", stat)
            except ReaderError as exc:
                fail(pid, "how", str(exc))
            how["of"], how["stat"] = parent, stat
            value_deps.add(parent)
        elif how["reader"] == "process":
            from .steps import STAT_NAMES

            stat = how.get("stat") or (pid[len("proc."):] if pid.startswith("proc.") else None)
            if stat is None:
                fail(pid, "how", "a process statistic is named by the id (proc.<stat>) or by how.stat")
            if stat not in STAT_NAMES:
                fail(pid, "how", f"no process statistic '{stat}' (statistics: {', '.join(STAT_NAMES)})")
            how["stat"] = stat
        refs = value_deps | references(exp)
        for ref in sorted(refs):
            if ref not in ids:
                fail(pid, "expectation" if ref not in value_deps else "how", f"refers to the parameter '{ref}', which is not in the watch list")
        explicit, implicit = products_used_by_how(how, products)
        for ref in sorted(explicit):
            if ref not in product_ids:
                fail(pid, "how", f"refers to the product '{ref}', which is not in products.yaml")
        in_expectation = product_references(exp)
        for ref in sorted(in_expectation):
            if ref not in product_ids:
                fail(pid, "expectation", f"refers to the product '{ref}', which is not in products.yaml")
        uses = explicit | in_expectation | implicit
        params.append(
            Param(
                index=index,
                id=pid,
                name=item["name"],
                form_name=item["form"],
                form=form,
                unit=item.get("unit"),
                how=how,
                uncertainty=item.get("uncertainty"),
                why_it_matters=item.get("why_it_matters"),
                expectation=exp,
                kind=kind,
                significance=sig,
                on_unexpected=item.get("on_unexpected"),
                action_hints=list(item.get("action_hints") or []),
                figures=list(item.get("figures") or []),
                symbol=item.get("symbol"),
                view=dict(item.get("view") or {}),
                checks=dict(item.get("checks") or {}),
                residuals=None if residuals is None else dict(residuals),
                value_deps=value_deps,
                refs=refs,
                uses_products=uses,
            )
        )
    for p in params:  # a promoted residual statistic needs a parent with a residuals block, and (for a share) a declared region
        if p.how["reader"] != "residual":
            continue
        parent = next((q for q in params if q.id == p.how["of"]), None)
        if parent is None:
            continue  # reported above as a reference to a parameter that is not in the watch list
        if parent.residuals is None:
            raise ValidationError(f"{path}: item '{p.id}': field 'how': the parameter '{parent.id}' has no residuals block to take {p.how['stat']} from")
        if p.how["stat"].startswith("share."):
            region = p.how["stat"][len("share."):]
            if region not in (parent.residuals.get("regions") or {}):
                raise ValidationError(f"{path}: item '{p.id}': field 'how': the parameter '{parent.id}' declares no region '{region}' "
                                      f"(regions: {', '.join(parent.residuals.get('regions') or {}) or 'none'})")
    cycle = _find_cycle({p.id: p.refs for p in params})
    if cycle:
        raise ValidationError(f"{path}: item '{cycle[0]}': field 'how': dependency cycle {' -> '.join(cycle)}")
    return Watch(params, path)
