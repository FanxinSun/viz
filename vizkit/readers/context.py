"""The context an extractor reads in: the project, the products, the namespaces P/V/U and the file caches."""

from __future__ import annotations

import io as _io
import json
import os
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

import numpy as np

from .. import io
from ..errors import ReaderError, SealedError
from ..products import ProductSet, parse_csv


class Tracker:
    """Which files each parameter reads (its extractor and its expectation's references), for the provenance of figures."""

    def __init__(self):
        self.current: Optional[str] = None
        self.by_param: Dict[str, set] = {}

    def begin(self, pid: str) -> None:
        self.current = pid
        self.by_param.setdefault(pid, set())

    def note(self, path) -> None:
        if self.current is not None:
            self.by_param[self.current].add(str(path))


class ReadCtx:
    """``source`` paths of a reader spec are relative to the products root (``base: products``, the default for a
    parameter's ``how``) or to the project root (``base: project``, the default for the references of an
    expectation). Files are cached for the lifetime of the context (one build)."""

    def __init__(self, project, products: ProductSet, P: Mapping, V: Mapping, U: Mapping, default_base: str = "products",
                 cache: Optional[Dict] = None, tracker: Optional[Tracker] = None, residuals: Optional[Dict] = None,
                 residual_errors: Optional[Dict] = None, notes: Optional[Dict] = None):
        self.project = project
        self.products = products
        self.P, self.V, self.U = P, V, U
        self.default_base = default_base
        self._cache: Dict = {} if cache is None else cache
        self.tracker = Tracker() if tracker is None else tracker
        self.residuals: Dict = {} if residuals is None else residuals  # parameter id -> residuals.ResidualResult
        self.residual_errors: Dict = {} if residual_errors is None else residual_errors  # parameter id -> why there are none
        self.notes: Dict = {} if notes is None else notes  # parameter id -> what a reader wants to say without failing

    def derive(self, default_base: str) -> "ReadCtx":
        return ReadCtx(self.project, self.products, self.P, self.V, self.U, default_base, self._cache, self.tracker,
                       self.residuals, self.residual_errors, self.notes)

    def note(self, message: str) -> None:
        """A reader's remark about the value it returned (for example that a file was read only in part). It is shown beside the
        parameter on the scorecard; it does not fail the read."""
        if self.tracker.current is not None:
            self.notes.setdefault(self.tracker.current, []).append(message)

    # ---- paths ---------------------------------------------------------------------------------------------

    def path_for(self, spec: Mapping) -> Path:
        source = spec.get("source")
        if not isinstance(source, str) or not source:
            raise ReaderError("the reader spec has no 'source'")
        base = spec.get("base", self.default_base)
        root = self.project.root if base == "project" else self.products.root
        p = Path(source)
        full = p if p.is_absolute() else root / p
        io.guard_input_path(full)
        sealed = self.products.sealed_for_path(full)
        if sealed is not None:  # C37: a file of a sealed product is never opened, whatever path a reader was given for it
            raise SealedError(f"{self.show(full)} is a file of the product '{sealed[0]}', sealed until step {sealed[1]} closes: viz does not open it")
        self.tracker.note(full)
        return full

    def show(self, path) -> str:
        """A path as shown in messages: relative to the project root when it is inside it (so that scorecards do not
        depend on where the project happens to live)."""
        try:
            return Path(os.path.relpath(path, self.project.root)).as_posix()
        except ValueError:  # pragma: no cover - another drive
            return str(path)

    def _read(self, path: Path) -> bytes:
        try:
            return io.read_bytes_input(path)
        except FileNotFoundError:
            raise ReaderError(f"{self.show(path)}: no such file") from None
        except IsADirectoryError:
            raise ReaderError(f"{self.show(path)}: is a directory") from None

    # ---- cached loaders ------------------------------------------------------------------------------------

    def json_doc(self, path: Path) -> Any:
        key = ("json", str(path))
        if key not in self._cache:
            try:
                self._cache[key] = json.loads(self._read(path).decode("utf-8"))
            except json.JSONDecodeError as exc:
                raise ReaderError(f"{self.show(path)}: not valid JSON: {exc}") from None
        return self._cache[key]

    def csv_table(self, path: Path, delimiter: str = ",") -> tuple:
        key = ("csv", str(path), delimiter)
        if key not in self._cache:
            self._cache[key] = parse_csv(self._read(path).decode("utf-8"), self.show(path), delimiter)
        return self._cache[key]

    def text(self, path: Path, max_bytes: Optional[int] = None) -> tuple:
        """(text, truncated): the file as text, at most ``max_bytes`` of it (cut at a line end) when a limit is given."""
        key = ("text", str(path), max_bytes)
        if key not in self._cache:
            io.guard_input_path(path)
            try:
                with open(path, "rb") as fh:
                    raw = fh.read() if max_bytes is None else fh.read(max_bytes + 1)
            except FileNotFoundError:
                raise ReaderError(f"{self.show(path)}: no such file") from None
            except IsADirectoryError:
                raise ReaderError(f"{self.show(path)}: is a directory") from None
            truncated = max_bytes is not None and len(raw) > max_bytes
            if truncated:
                raw = raw[:max_bytes]
                cut = raw.rfind(b"\n")
                raw = raw if cut < 0 else raw[:cut + 1]
            self._cache[key] = (raw.decode("utf-8", "replace"), truncated)
        return self._cache[key]

    def npz(self, path: Path):
        key = ("npz", str(path))
        if key not in self._cache:
            try:
                self._cache[key] = np.load(_io.BytesIO(self._read(path)), allow_pickle=False)
            except (ValueError, OSError) as exc:
                raise ReaderError(f"{self.show(path)}: not a valid npz file: {exc}") from None
        return self._cache[key]
