"""Data products: every dataset the project holds or writes, the inputs as acquired and the output of each step.

``viz/products.yaml`` lists them: ``id, stage, produced_by (step id), role input|product, path (relative to the
products root; a glob must match exactly one file unless many: true), format json|csv|tsv|npz|text|any, expected
{exists, rows, columns}`` and optionally ``count`` and ``removed`` (dotted paths in the product's properties, for the
data-flow figure). At build each product exposes these properties as ``P[id]``: ``exists``, ``sha256``, ``size``,
``files``, and by format ``rows`` and ``columns`` (csv, tsv), ``data`` (parsed json), ``keys`` (npz). Products are read
where the project keeps them; nothing is copied.

Two optional fields come from step 5-6. ``consumed_by`` (a list of step ids) names the steps that need the product; an input that cannot be
read raises an automatic blocker that blocks them (C31). ``sealed: {until_step: <id>}`` marks a blinded product (C37): until that step is
closed in the steps ledger viz **never opens the file**: it does not read, hash, count the rows of, draw or show it, and only decides by
``stat`` and ``os.access`` whether it is there (``readability``). A product set made without the ledger (``ProductSet(products, root)``)
treats every seal as still in force; ``ProductSet.for_project`` reads the steps ledger and lifts the seals of the steps that are closed.
"""

from __future__ import annotations

import csv
import errno
import glob
import io as _io
import json
import os
import stat as _stat
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, FrozenSet, Iterable, List, Optional, Tuple

import numpy as np

from . import io, schemas
from .errors import ProductError, SealedError, ValidationError

PROPERTIES = ("exists", "sha256", "size", "files", "rows", "columns", "data", "keys")


@dataclass(frozen=True)
class Product:
    id: str
    stage: str
    produced_by: Optional[str]
    role: str
    path: str
    many: bool
    format: str
    expected: dict
    note: Optional[str]
    count: Optional[str] = None  # dotted path in the product's properties to the number of events it holds (data.events, rows)
    removed: Optional[str] = None  # dotted path to the number a cut stage removes (data.removed)
    consumed_by: Tuple[str, ...] = ()  # the steps that need it (C31): an input that cannot be read blocks them
    sealed_until: Optional[str] = None  # a blinded product (C37): never opened until this step is closed in the steps ledger


def load_products(project) -> List[Product]:
    """Read and validate ``viz/products.yaml`` (a project without one has no products)."""
    path = project.products_path
    if not path.is_file():
        return []
    data = io.read_yaml(path)
    data = [] if data is None else data
    schemas.validate("products", data, path)
    seen = set()
    out = []
    known_steps: Optional[List[str]] = None
    for item in data:
        if item["id"] in seen:
            raise ValidationError(f"{path}: item '{item['id']}': field 'id': duplicate product id")
        seen.add(item["id"])
        until = (item.get("sealed") or {}).get("until_step")
        if until is not None:  # C37: the seal names a step of the steps ledger (as C30 does for an iteration), so a typo cannot unseal it for ever
            if known_steps is None:
                from . import steps as steps_mod

                known_steps = sorted(r["id"] for r in steps_mod.load_steps(project))
            if until not in known_steps:
                shown = ", ".join(known_steps[:40]) + (f" ... and {len(known_steps) - 40} more" if len(known_steps) > 40 else "")
                raise ValidationError(f"{path}: item '{item['id']}': field 'sealed.until_step': {until!r} is not a step of the steps ledger "
                                      + (f"(it holds: {shown})" if known_steps else "(the steps ledger is empty: enter the step first, viz ledger open)"))
        out.append(
            Product(
                id=item["id"],
                stage=item["stage"],
                produced_by=item.get("produced_by"),
                role=item["role"],
                path=item["path"],
                many=bool(item.get("many", False)),
                format=item.get("format", "any"),
                expected=dict(item.get("expected") or {}),
                note=item.get("note"),
                count=item.get("count"),
                removed=item.get("removed"),
                consumed_by=tuple(item.get("consumed_by") or ()),
                sealed_until=until,
            )
        )
    return out


def parse_csv(text: str, what: str, delimiter: str = ",") -> tuple:
    """(header, rows of strings). Blank rows and rows starting with '#' are skipped."""
    reader = csv.reader(_io.StringIO(text), delimiter=delimiter)
    header: Optional[List[str]] = None
    rows: List[List[str]] = []
    for lineno, row in enumerate(reader, start=1):
        if not row or not "".join(row).strip() or row[0].lstrip().startswith("#"):
            continue
        cells = [c.strip() for c in row]
        if header is None:
            header = cells
            continue
        if len(cells) != len(header):
            raise ProductError(f"{what}: line {lineno} has {len(cells)} fields, the header has {len(header)}")
        rows.append(cells)
    if header is None:
        raise ProductError(f"{what}: the file has no header line")
    return header, rows


def _static_prefix(pattern: str) -> str:
    parts = Path(pattern).parts
    keep = []
    for part in parts:
        if glob.has_magic(part):
            break
        keep.append(part)
    return str(Path(*keep)) if keep else "."


def _glob_match(target: str, pattern: str) -> bool:
    """Does the absolute path ``target`` match the glob ``pattern``? ``*`` and ``?`` stay inside one folder; ``**`` crosses folders."""
    import re

    regex, i = "", 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            regex, i = regex + r"(?:.*/)?", i + 3
        elif pattern.startswith("**", i):
            regex, i = regex + r".*", i + 2
        elif c == "*":
            regex, i = regex + r"[^/]*", i + 1
        elif c == "?":
            regex, i = regex + r"[^/]", i + 1
        elif c == "[" and "]" in pattern[i:]:
            j = pattern.index("]", i)
            regex, i = regex + pattern[i:j + 1].replace("[!", "[^"), j + 1
        else:
            regex, i = regex + re.escape(c), i + 1
    return re.fullmatch(regex, target) is not None


def _why_unreadable(exc: OSError) -> str:
    """The cause, in words: a refusal is "permission denied"; anything else (a dead mount answers with an input/output error, no such device, a
    stale handle) is the system's own text."""
    if isinstance(exc, PermissionError) or exc.errno in (errno.EACCES, errno.EPERM):
        return "permission denied"
    return (exc.strerror or type(exc).__name__).lower()


def _unreadable_folder(path: str, listing: bool = False) -> Optional[Tuple[str, str]]:
    """``(folder, cause)`` for the first folder on the way down to ``path`` that exists but cannot be entered, or, with ``listing`` (the folder is
    the fixed part of a glob), cannot be listed either (C42); None when there is none. A folder that refuses the permission answers on what is
    below it; a dead mount answers on its own entry (an input/output error). Decided by ``stat`` and ``os.access``: nothing is opened. A part that
    is not there ends the walk: ``_first_missing_folder`` says that."""
    parts = Path(os.path.abspath(path)).parts
    current = parts[0]
    for part in parts[1:]:
        entry = os.path.join(current, part)
        try:
            os.stat(entry)
        except (FileNotFoundError, NotADirectoryError):
            return None
        except PermissionError:
            return current, "permission denied"  # the folder above cannot be searched
        except OSError as exc:
            return entry, _why_unreadable(exc)  # a dead mount: the entry itself answers with the error
        current = entry
    if listing and os.path.isdir(current):
        try:
            allowed = os.access(current, os.R_OK | os.X_OK)
        except OSError as exc:  # pragma: no cover - access(2) rarely raises
            return current, _why_unreadable(exc)
        if not allowed:
            return current, "permission denied"
    return None


def _first_missing_folder(folder: str) -> Optional[str]:
    """The shallowest folder on the way to ``folder`` that is not there, or None when ``folder`` itself is (so the file is just missing in it):
    where a path breaks, e.g. a mount point that is gone. By ``stat`` alone."""
    current = os.path.abspath(folder)
    missing = None
    while not os.path.isdir(current):
        missing = current
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    return missing


def _under_root(path: str) -> str:
    """``path`` as the messages say it: a relative path is under the products root, an absolute one (a drive, a scratch disk) is just there."""
    return path if Path(path).is_absolute() else f"{path} under the products root"


class ProductSet:
    """The products of a project at one products root, with lazily computed, cached properties."""

    def __init__(self, products: List[Product], root: Path, closed_steps: Optional[Iterable[str]] = None):
        self.root = Path(root)
        self.products = list(products)
        self.by_id: Dict[str, Product] = {p.id: p for p in products}
        self.closed_steps: FrozenSet[str] = frozenset(closed_steps or ())
        self._files: Dict[str, List[Path]] = {}
        self._props: Dict[tuple, Any] = {}
        self._problems: Dict[str, List[str]] = {}

    @classmethod
    def for_project(cls, project, products: List[Product], root: Optional[Path] = None) -> "ProductSet":
        """The product set of a project: the seals of the steps that are closed in its steps ledger are lifted (C37), and the products of a
        closed step are the ones whose loss is a fault (C31). ``root`` replaces the products root (a build that reads elsewhere)."""
        from . import steps as steps_mod

        closed = {r["id"] for r in steps_mod.load_steps(project) if r["status"] == "closed"}
        return cls(products, project.products_root() if root is None else root, closed)

    # ---- sealed products (C37) ---------------------------------------------------------------------------

    def sealed_until(self, pid: str) -> Optional[str]:
        """The step whose closing lifts the seal of the product, or None when it is not sealed (or its step is closed)."""
        until = self.get(pid).sealed_until
        return until if until is not None and until not in self.closed_steps else None

    def is_sealed(self, pid: str) -> bool:
        return self.sealed_until(pid) is not None

    def sealed(self) -> Dict[str, str]:
        """``{product id: step}`` of every product whose seal is in force."""
        return {p.id: self.sealed_until(p.id) for p in self.products if self.sealed_until(p.id) is not None}

    def sealed_for_path(self, path) -> Optional[Tuple[str, str]]:
        """``(product id, step)`` when ``path`` is a file of a sealed product (by its declared path or glob): a reader that was given the file
        directly, outside the product, is refused the same way (the backstop of C37)."""
        target = os.path.normpath(os.path.abspath(os.fspath(path)))
        for pid, until in self.sealed().items():
            pattern = os.path.normpath(self.pattern(self.get(pid)))
            if target == pattern or (glob.has_magic(pattern) and _glob_match(target, pattern)):
                return pid, until
        return None

    # ---- files -------------------------------------------------------------------------------------------

    def get(self, pid: str) -> Product:
        try:
            return self.by_id[pid]
        except KeyError:
            raise ProductError(f"no product '{pid}' is registered (known: {', '.join(sorted(self.by_id)) or 'none'})") from None

    def pattern(self, product: Product) -> str:
        p = Path(product.path)
        return str(p if p.is_absolute() else self.root / p)

    def files(self, pid: str) -> List[Path]:
        """The files the product resolves to (sorted); empty when it does not exist. A sealed product is refused: its files are not for reading."""
        until = self.sealed_until(pid)
        if until is not None:
            raise SealedError(f"product '{pid}' is sealed until step {until} closes: viz does not open it")
        return self._resolve(pid)

    def _resolve(self, pid: str) -> List[Path]:
        """What the product's path matches, by ``stat`` and the names in a directory only; nothing is opened (so it may be asked of a sealed
        product, for C31)."""
        if pid in self._files:
            return self._files[pid]
        product = self.get(pid)
        pattern = self.pattern(product)
        io.guard_input_path(_static_prefix(pattern))
        if glob.has_magic(product.path):
            # the products root is a literal directory, only the product's own path is a pattern
            base = product.path if Path(product.path).is_absolute() else os.path.join(glob.escape(str(self.root)), product.path)
            hits = sorted(Path(h) for h in glob.glob(base, recursive=True) if os.path.isfile(h))
        else:
            hits = [Path(pattern)] if os.path.isfile(pattern) else []
        for h in hits:
            io.guard_input_path(h)
        if len(hits) > 1 and not product.many:
            raise ProductError(f"product '{pid}': the glob {product.path!r} matches {len(hits)} files; set many: true")
        self._files[pid] = hits
        return hits

    def exists(self, pid: str) -> bool:
        return bool(self._resolve(pid))  # by stat: allowed for a sealed product too

    def readability(self, pid: str) -> Tuple[bool, Optional[str]]:
        """``(True, None)`` when the product can be read, else ``(False, why)``: decided by ``stat`` and ``os.access`` without opening a file (C31).
        Not readable means no file, an empty glob, a folder that cannot be listed (a dead mount), or no read permission."""
        product = self.get(pid)
        pattern = self.pattern(product)
        try:
            hits = self._resolve(pid)
        except ProductError as exc:  # an ambiguous glob is the project's own mistake, not a missing file
            return False, str(exc)
        if not hits:
            magic = glob.has_magic(product.path)
            first = f"no file matches {product.path}" if magic else f"no such file: {product.path}"
            fixed = _static_prefix(pattern) if magic else pattern  # the fixed part of a glob, or the whole path of a file
            trouble = _unreadable_folder(fixed, listing=magic)
            if trouble is not None:  # C42: the folder is there and cannot be read: say which and why, as for a folder that is not there
                return False, f"{first} (the folder {self._folder_text(product, trouble[0])} cannot be read: {trouble[1]})"
            missing = _first_missing_folder(fixed if magic else os.path.dirname(pattern))
            return False, first if missing is None else f"{first} (the folder {self._folder_text(product, missing)} is not there)"
        for hit in hits:
            try:
                readable = os.access(hit, os.R_OK)
            except OSError as exc:  # pragma: no cover - access(2) rarely raises
                return False, f"{self.rel(hit)} cannot be checked ({exc.strerror})"
            if not readable:
                return False, f"no read permission on {self.rel(hit)}"
        return True, None

    def _folder_text(self, product: Product, folder: str) -> str:
        """A folder as a message says it: relative to the products root for a product given by a relative path, else as it is."""
        return folder if Path(product.path).is_absolute() else self.rel(Path(folder))

    def expected_words(self, pid: str) -> str:
        """The Data table's "Expected properties" cell (C46): ``as expected``, or what breaks. A product that cannot be read says why, in the words
        of its blocker (``cannot be read: no file matches … (the folder … cannot be read: permission denied)``), not the generic "is missing"."""
        problems = self.problems(pid)
        if not problems:
            return "as expected"
        ok, why = self.readability(pid)
        if not ok and why:
            problems = [f"cannot be read: {why}" if m.startswith("expected to exist but is missing") else m for m in problems]
        return "; ".join(problems)

    def not_readable(self, pid: str) -> Optional[Tuple[str, str]]:
        """C31: ``(why, owner)`` when the product cannot be read and that is a fault, else None. An input that cannot be read is a fault (owner the
        user: the data are not there); so is the product of a *closed* step (owner the agent: it was made and is now lost). The product of a step
        that is not closed, or of no step, has simply not been produced yet; and a product declared absent (``expected: {exists: false}``) is not
        a fault."""
        product = self.get(pid)
        ok, why = self.readability(pid)
        if ok or product.expected.get("exists") is False:
            return None
        if product.role == "input":
            return why, "user"
        if product.produced_by is not None and product.produced_by in self.closed_steps:
            return why, "agent"
        return None

    def state_words(self, pid: str) -> str:
        """What the Data table says of the product: ``yes``; ``no`` (cannot be read, a fault); ``not produced yet``; and, for a sealed product,
        ``sealed until <step>`` with what else is known (``; not produced yet``, ``; cannot be read``)."""
        until = self.sealed_until(pid)
        ok, _ = self.readability(pid)
        fault = self.not_readable(pid) is not None
        if until is not None:
            return f"sealed until {until}" + ("" if ok else "; cannot be read" if fault else "; not produced yet")
        return "yes" if ok else ("no" if fault else "not produced yet")

    def _need(self, pid: str) -> List[Path]:
        files = self.files(pid)
        if not files:
            raise ProductError(f"product '{pid}' does not exist: nothing at {_under_root(self.get(pid).path)}")
        return files

    def rel(self, path: Path) -> str:
        try:
            return Path(os.path.relpath(path, self.root)).as_posix()
        except ValueError:  # pragma: no cover
            return str(path)

    # ---- properties --------------------------------------------------------------------------------------

    def prop(self, pid: str, name: str) -> Any:
        if name not in PROPERTIES:
            raise ProductError(f"product '{pid}' has no property '{name}' (properties: {', '.join(PROPERTIES)})")
        key = (pid, name)
        if key not in self._props:
            try:
                self._props[key] = getattr(self, "_p_" + name)(pid)
            except OSError as exc:  # a file that exists but cannot be opened (no permission, a dead mount): a product error, never a crashed build
                raise ProductError(f"product '{pid}' cannot be read ({exc.strerror or exc})") from None
        return self._props[key]

    def _p_exists(self, pid):
        return self.exists(pid)

    def _p_files(self, pid):
        return [self.rel(f) for f in self._need(pid)]

    def _p_size(self, pid):
        return int(sum(f.stat().st_size for f in self._need(pid)))

    def _p_sha256(self, pid):
        files = self._need(pid)
        if len(files) == 1:
            return io.sha256_file(files[0])
        return io.sha256_lines(sorted(f"{self.rel(f)}\t{io.sha256_file(f)}" for f in files))

    def _table(self, pid):
        product = self.get(pid)
        files = self._need(pid)
        if product.format not in ("csv", "tsv"):
            raise ProductError(f"product '{pid}' has format {product.format}; rows and columns are defined for csv and tsv")
        header: Optional[List[str]] = None
        nrows = 0
        for f in files:
            h, rows = parse_csv(io.read_text_input(f), f"product '{pid}' ({self.rel(f)})", "\t" if product.format == "tsv" else ",")
            if header is not None and h != header:
                raise ProductError(f"product '{pid}': the files do not share one header ({self.rel(f)})")
            header = h
            nrows += len(rows)
        return header, nrows

    def table_data(self, pid: str, max_rows: Optional[int] = None) -> tuple:
        """(header, rows of strings, total rows) of a csv or tsv product, all its files joined; at most ``max_rows`` rows are
        returned (the total is still counted)."""
        product = self.get(pid)
        files = self._need(pid)
        if product.format not in ("csv", "tsv"):
            raise ProductError(f"product '{pid}' has format {product.format}; a table is defined for csv and tsv")
        header: Optional[List[str]] = None
        out: List[List[str]] = []
        total = 0
        for f in files:
            h, rows = parse_csv(io.read_text_input(f), f"product '{pid}' ({self.rel(f)})", "\t" if product.format == "tsv" else ",")
            if header is not None and h != header:
                raise ProductError(f"product '{pid}': the files do not share one header ({self.rel(f)})")
            header = h
            total += len(rows)
            if max_rows is None or len(out) < max_rows:
                out.extend(rows if max_rows is None else rows[: max_rows - len(out)])
        return header, out, total

    def _p_rows(self, pid):
        return self._table(pid)[1]

    def _p_columns(self, pid):
        return list(self._table(pid)[0])

    def _p_data(self, pid):
        product = self.get(pid)
        files = self._need(pid)
        if product.format != "json":
            raise ProductError(f"product '{pid}' has format {product.format}; data is defined for json")
        if len(files) != 1:
            raise ProductError(f"product '{pid}': data needs exactly one file, found {len(files)}")
        try:
            return json.loads(io.read_text_input(files[0]))
        except json.JSONDecodeError as exc:
            raise ProductError(f"product '{pid}' ({self.rel(files[0])}) is not valid JSON: {exc}") from None

    def _p_keys(self, pid):
        product = self.get(pid)
        files = self._need(pid)
        if product.format != "npz":
            raise ProductError(f"product '{pid}' has format {product.format}; keys is defined for npz")
        if len(files) != 1:
            raise ProductError(f"product '{pid}': keys needs exactly one file, found {len(files)}")
        try:
            with np.load(_io.BytesIO(io.read_bytes_input(files[0])), allow_pickle=False) as npz:
                return sorted(npz.files)
        except (ValueError, OSError) as exc:
            raise ProductError(f"product '{pid}' ({self.rel(files[0])}) is not a valid npz file: {exc}") from None

    # ---- expectations on the product itself --------------------------------------------------------------

    def problems(self, pid: str) -> List[str]:
        """What breaks the product's ``expected`` properties; empty when it is as expected."""
        if pid in self._problems:
            return self._problems[pid]
        product = self.get(pid)
        want = product.expected
        out: List[str] = []
        if self.is_sealed(pid):  # nothing of it is read, so no property of it is checked (C37)
            self._problems[pid] = out
            return out
        try:
            exists = self.exists(pid)
        except ProductError as exc:
            out.append(str(exc))
            self._problems[pid] = out
            return out
        want_exists = want.get("exists", True)
        if exists != want_exists:
            if "exists" not in want and not exists and self.not_readable(pid) is None:
                pass  # C31: the product of a step that is not closed has not been produced yet; nothing was declared about it, so nothing is broken
            else:
                out.append(f"expected to {'exist' if want_exists else 'be absent'} but is {'present' if exists else 'missing'} (path {_under_root(product.path)})")
        elif exists:
            for key in ("rows", "columns"):
                if want.get(key) is None:
                    continue
                try:
                    got = self.prop(pid, key)
                except ProductError as exc:
                    out.append(str(exc))
                    continue
                if got != want[key]:
                    out.append(f"expected {key} {want[key]!r}, found {got!r}")
        self._problems[pid] = out
        return out

    def read_problems(self, pid: str) -> List[str]:
        """``problems`` as a parameter that reads the product sees them. A parameter expects the product it reads to exist, whatever was (not)
        declared about its existence, so a product not produced yet is a problem *for the parameter* (its value is unknown) though not for the
        Data table (C31)."""
        out = list(self.problems(pid))
        product = self.get(pid)
        if not out and "exists" not in product.expected and not self.is_sealed(pid) and not self.exists(pid):
            out.append(f"expected to exist but is missing (path {_under_root(product.path)})")
        return out

    def input_hashes(self) -> Dict[str, Optional[str]]:
        """``{product id: sha256}`` of the products with role input (None when missing)."""
        out: Dict[str, Optional[str]] = {}
        for p in self.products:
            if p.role != "input":
                continue
            try:
                out[p.id] = self.prop(p.id, "sha256") if self.exists(p.id) and not self.is_sealed(p.id) else None
            except ProductError:  # unreadable: no hash (C31 reports it)
                out[p.id] = None
        return out

    def all_hashes(self) -> Dict[str, Optional[str]]:
        """``{product id: sha256}`` of every product (None when missing or unreadable): what ``viz iter close`` compares with the
        hashes the snapshot recorded."""
        out: Dict[str, Optional[str]] = {}
        for p in self.products:
            try:
                out[p.id] = self.prop(p.id, "sha256") if self.exists(p.id) and not self.is_sealed(p.id) else None  # a sealed product is not hashed
            except ProductError:
                out[p.id] = None
        return out

    # ---- the P namespace ---------------------------------------------------------------------------------

    def view(self, pid: str) -> "ProductView":
        return ProductView(self, pid)


class ProductView(Mapping):
    """``P[id]``: the properties of one product, read on access."""

    def __init__(self, ps: ProductSet, pid: str):
        self._ps = ps
        self._pid = pid

    def __getitem__(self, key):
        if key not in PROPERTIES:
            raise KeyError(f"product '{self._pid}' has no property '{key}' (properties: {', '.join(PROPERTIES)})")
        try:
            return self._ps.prop(self._pid, key)
        except ProductError as exc:
            from .errors import ExprError

            raise ExprError(str(exc)) from None

    def __iter__(self):
        return iter(PROPERTIES)

    def __len__(self):
        return len(PROPERTIES)
