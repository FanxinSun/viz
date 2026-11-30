"""The checks that run inside a build (plan D9; sub-plan 2-6).

A check record is ``{check, severity, what, where, params}``: ``severity`` is ``fail`` or ``warn``, ``where`` says where
(a parameter, a product, the figures directory) and ``params`` lists the parameters it concerns (the cards of the figures
that serve them carry the check).

=======================  ========  ===========================================================================
check                    severity  what
=======================  ========  ===========================================================================
``non_finite``           fail      NaN or infinity in an extracted value (any element); the parameter is unknown
``schema_drift``         fail      a product's columns differ from its declared ``expected.columns``
``figure_failed``        fail      a figure could not be drawn
``dead_extractor``       warn      the inputs a parameter reads changed since its previous iteration, but its value is bit-identical
``missing_uncertainty``  warn      the significance rule is ``nsigma`` but the value has no uncertainty (all zero or none)
``log_axis``             warn      ``view: {logy: true}`` but a value is not positive: the figure is drawn on a linear axis
``empty_bins``           warn      opt-in (``checks: {no_empty_bins: true}``): a bin of a curve, vector or matrix is 0
``orphan_figures``       warn      files in ``viz/out/figures/`` that no planned figure produces (``viz build --prune`` deletes them)
``status_stale``         warn      ``viz check`` only: STATUS.md differs from the newest snapshot, a ledger or a product it was built from (a hash is compared, not a time; ``viz status`` rebuilds it)
=======================  ========  ===========================================================================

*Inputs* of the dead-extractor check are the products with ``role: input`` that the parameter reads (the same hashes that make a
result reproducible or not): a parameter whose input data changed but whose value did not is suspect. The intermediate products
of a pipeline change for many reasons that leave one parameter alone, so they are not compared.

Exit codes of ``viz build`` and ``viz check``: 3 if any check fails; else 2 if any value is unknown; else 0.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence

import numpy as np

from . import style

FAIL, WARN = "fail", "warn"
NUMERIC_KEYS = ("value", "values", "unc", "cov", "x", "x_lo", "x_hi", "unc_lo", "unc_hi")
MAX_LISTED = 6


def record(check: str, severity: str, what: str, where: str, params: Sequence[str] = ()) -> dict:
    return {"check": check, "severity": severity, "what": what, "where": where, "params": list(params)}


def _listed(items: List[str], n: int) -> str:
    shown = ", ".join(items[:MAX_LISTED])
    return shown + (f", ... ({n} in all)" if n > MAX_LISTED else "")


def find_non_finite(raw) -> Optional[str]:
    """Where an extractor's output has NaN or infinite numbers, in words; None when it has none (or is not numeric: the form
    reports that itself)."""
    if not isinstance(raw, dict):
        return None
    parts = []
    for key in NUMERIC_KEYS:
        value = raw.get(key)
        if value is None:
            continue
        try:
            arr = np.asarray(value, dtype=float)
        except (TypeError, ValueError):
            continue
        bad = ~np.isfinite(arr)
        if not bad.any():
            continue
        where = [str(i[0]) if arr.ndim == 1 else str(list(map(int, i))).replace(" ", "") for i in np.argwhere(bad)] if arr.ndim else []
        n = int(bad.sum())
        parts.append(f"'{key}' has {n} NaN or infinite entr{'y' if n == 1 else 'ies'}" + (f" (elements {_listed(where, n)} of {arr.size})" if where else ""))
    return "; ".join(parts) or None


def schema_drift(ps, product) -> Optional[str]:
    """The product's columns against its declared ``expected.columns``: None when they agree, or the product has none declared."""
    want = product.expected.get("columns")
    if want is None or product.format not in ("csv", "tsv") or ps.is_sealed(product.id):  # (a sealed product is never opened, C37)
        return None
    try:
        if not ps.exists(product.id):
            return None
        got = ps.prop(product.id, "columns")
    except Exception:  # noqa: BLE001 - an unreadable product is reported by the parameters that read it
        return None
    if got == want:
        return None
    missing = [c for c in want if c not in got]
    extra = [c for c in got if c not in want]
    detail = ("; missing: " + ", ".join(missing) if missing else "") + ("; unexpected: " + ", ".join(extra) if extra else "")
    return f"columns differ from the declared: expected [{', '.join(want)}], found [{', '.join(got)}]{detail}"


def collect(g, inputs: Dict[str, Optional[str]]) -> List[dict]:
    """The checks that need only extraction: ``g`` is a ``build.Gathered``, ``inputs`` the hashes of the input products now."""
    from . import iterations

    checks: List[dict] = list(g.extraction.checks)
    for product in g.ps.products:
        drift = schema_drift(g.ps, product)
        if drift:
            users = [p.id for p in g.watch if product.id in p.uses_products]
            checks.append(record("schema_drift", FAIL, drift, f"product {product.id}", users))
    input_ids = set(inputs)
    for it in g.items:
        p, value = it.param, it.value
        if value is None:
            continue
        # dead extractor
        uses = sorted(pid for pid in p.uses_products if pid in input_ids)
        if uses and it.previous is not None:
            before = it.previous.data["inputs"]
            changed = [pid for pid in uses if before.get(pid) != inputs.get(pid)]
            if changed:
                try:
                    prev = it.previous.value(p.id, p.form)
                    same = iterations.comparable(p.form, prev) == iterations.comparable(p.form, value)
                except Exception:  # noqa: BLE001 - another form or a damaged sidecar: reported elsewhere
                    same = False
                if same:
                    checks.append(record("dead_extractor", WARN, f"the input {', '.join(changed)} changed since {it.previous.id}, but the value is "
                                                                   f"bit-identical: does the extractor read it?", f"parameter {p.id}", [p.id]))
        try:
            el = p.form.elements(value)
        except Exception:  # noqa: BLE001 - a form without elements (a sample, a project's own form)
            el = None
        # missing uncertainties
        if p.significance is not None and "nsigma" in p.significance and p.form_name != "sample" and el is not None:
            if el.unc is None or not np.any(el.unc > 0):
                checks.append(record("missing_uncertainty", WARN, "the significance rule is nsigma but the value has no uncertainty "
                                                                    "(none given, or all zero): any change counts as infinitely significant", f"parameter {p.id}", [p.id]))
        # log axis
        if p.view.get("logy") is True and el is not None:
            _, note = style.wants_log(list(el.val), p.view)
            if note:
                checks.append(record("log_axis", WARN, note, f"parameter {p.id}", [p.id]))
        # empty bins (opt-in)
        if p.checks.get("no_empty_bins") and el is not None:
            empty = [int(i) for i in np.where(el.val == 0)[0]]
            if empty:
                names = [p.form.element_label(value, i, p.symbol) for i in empty]
                checks.append(record("empty_bins", WARN, f"{len(empty)} of {el.val.size} bins are empty: {_listed(names, len(empty))}", f"parameter {p.id}", [p.id]))
    return checks


def figure_failures(failures: Sequence[tuple]) -> List[dict]:
    return [record("figure_failed", FAIL, why, f"figure {fid}") for fid, why in failures]


def orphans(project, specs) -> List[str]:
    """The files of ``viz/out/figures/`` that no planned figure produces."""
    from .figures.render import orphans as _orphans

    return _orphans(project.figures_dir, specs)


def orphan_check(project, names: List[str]) -> Optional[dict]:
    if not names:
        return None
    return record("orphan_figures", WARN, f"{len(names)} file{'s' if len(names) != 1 else ''} in {project.rel(project.figures_dir)}/ that this build does not "
                                          f"produce: {_listed(names, len(names))}; viz build --prune deletes them", f"{project.rel(project.figures_dir)}/")


def prune(project, names: List[str]) -> List[str]:
    """Delete the orphan files (only inside the figures directory, only plain files); returns the names deleted."""
    gone = []
    base = project.figures_dir.resolve()
    for name in names:
        path = (project.figures_dir / name)
        if path.is_file() and path.resolve().parent == base:
            path.unlink()
            gone.append(name)
    return gone


def exit_code(checks: Sequence[dict], unknown: bool) -> int:
    """3 if any check failed; else 2 if any value is unknown; else 0."""
    if any(c["severity"] == FAIL for c in checks):
        return 3
    return 2 if unknown else 0


def counts(checks: Sequence[dict]) -> Dict[str, int]:
    return {FAIL: sum(1 for c in checks if c["severity"] == FAIL), WARN: sum(1 for c in checks if c["severity"] == WARN)}


def line(c: dict) -> str:
    return f"{c['severity']}  {c['check']}  {c['where']}: {c['what']}"
