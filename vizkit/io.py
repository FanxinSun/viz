"""File conventions: YAML, deterministic JSON, sha256, atomic writes, the clock, and the input guard.

* YAML is read with a SafeLoader that leaves timestamps as strings (so ``opened: 2026-11-10T09:10:00`` and
  ``set_on: 2026-11-10`` stay strings and validate against the JSON Schemas) and written with ``sort_keys=False``.
* JSON is written with ``sort_keys=True, indent=1`` and no NaN/Infinity (infinite distances are the string "inf").
* Every write goes through a temporary file and ``os.replace``.
* ``VIZ_NOW`` (an ISO-8601 string) freezes the clock for tests; it only touches fields named ``built_at``,
  ``opened``, ``closed`` and ``at``.
* Every file that is read as an *input* passes ``guard_input_path``: nothing under a forbidden root is ever read (the built-in
  ``forbidden_roots`` of the machine's ``config.yaml``, see ``config.py``; no root is built in).
"""

from __future__ import annotations

import datetime
import hashlib
import json
import math
import os
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
import yaml

from .errors import ValidationError, VizError

# --------------------------------------------------------------------------------------------------------------
# the input guard: forbidden roots

#: Directories whose contents are never an input, added by code (tests). Evaluated lazily so that HOME can be changed in tests.
EXTRA_FORBIDDEN_ROOTS: list = []


def configured_forbidden_roots() -> list:
    """The forbidden roots of the machine's ``config.yaml`` (``config.py``), resolved."""
    from . import config

    return [os.path.realpath(r) for r in config.forbidden_roots()]


def forbidden_roots() -> list:
    """The roots in force: those of the machine's ``config.yaml`` (none is built in), and those added by code."""
    roots = configured_forbidden_roots()
    roots += [os.path.realpath(r) for r in EXTRA_FORBIDDEN_ROOTS]
    return roots


def guard_input_path(path: Any) -> None:
    """Raise unless ``path`` is allowed as an input (nothing under a forbidden root)."""
    real = os.path.realpath(os.fspath(path))
    for root in forbidden_roots():
        if real == root or real.startswith(root + os.sep):
            raise VizError(f"refused: {path} is under {root}; nothing from there is ever an input (a forbidden root)")


def read_bytes_input(path: Any) -> bytes:
    guard_input_path(path)
    with open(path, "rb") as fh:
        return fh.read()


def read_text_input(path: Any) -> str:
    return read_bytes_input(path).decode("utf-8")


# --------------------------------------------------------------------------------------------------------------
# hashes

def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Any) -> str:
    guard_input_path(path)
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_lines(lines) -> str:
    """Digest of a list of text lines (used for config and code digests)."""
    return sha256_bytes(("\n".join(lines)).encode("utf-8"))


# --------------------------------------------------------------------------------------------------------------
# the clock

def now_iso() -> str:
    env = os.environ.get("VIZ_NOW")
    if env:
        return env
    return datetime.datetime.now().astimezone().replace(microsecond=0).isoformat()


def today() -> str:
    return now_iso()[:10]


# --------------------------------------------------------------------------------------------------------------
# plain-data conversion

def plain(obj: Any, *, stringify_keys: bool = False, allow_nonfinite: bool = False) -> Any:
    """Convert numpy scalars/arrays, tuples, sets and paths into plain JSON/YAML data."""
    if obj is None or isinstance(obj, (bool, str)):
        return obj
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        f = float(obj)
        if not allow_nonfinite and not math.isfinite(f):
            raise ValueError(f"non-finite number {f!r} cannot be stored (infinite distances are the string 'inf')")
        return f
    if isinstance(obj, np.ndarray):
        return plain(obj.tolist(), stringify_keys=stringify_keys, allow_nonfinite=allow_nonfinite)
    if isinstance(obj, dict):
        return {
            (str(k) if stringify_keys else k): plain(v, stringify_keys=stringify_keys, allow_nonfinite=allow_nonfinite)
            for k, v in obj.items()
        }
    if isinstance(obj, (list, tuple)):
        return [plain(v, stringify_keys=stringify_keys, allow_nonfinite=allow_nonfinite) for v in obj]
    if isinstance(obj, (set, frozenset)):
        return [plain(v, stringify_keys=stringify_keys, allow_nonfinite=allow_nonfinite) for v in sorted(obj)]
    if isinstance(obj, Path):
        return str(obj)
    raise TypeError(f"cannot store an object of type {type(obj).__name__}")


def enc_float(x: float):
    """A float for JSON: infinities become the strings 'inf' / '-inf'."""
    x = float(x)
    if math.isnan(x):
        raise ValueError("NaN cannot be stored")
    if math.isinf(x):
        return "inf" if x > 0 else "-inf"
    return x


def dec_float(x):
    if x is None:
        return None
    if isinstance(x, str):
        if x == "inf":
            return math.inf
        if x == "-inf":
            return -math.inf
        raise ValueError(f"not a number: {x!r}")
    return float(x)


# --------------------------------------------------------------------------------------------------------------
# atomic writes

def atomic_write_bytes(path: Any, data: bytes, mode: int = 0o644) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix="." + path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def atomic_write_text(path: Any, text: str, mode: int = 0o644) -> None:
    atomic_write_bytes(path, text.encode("utf-8"), mode)


# --------------------------------------------------------------------------------------------------------------
# JSON

def dumps_json(obj: Any) -> str:
    return json.dumps(plain(obj, stringify_keys=True), sort_keys=True, indent=1, ensure_ascii=False, allow_nan=False) + "\n"


def write_json(path: Any, obj: Any, mode: int = 0o644) -> None:
    atomic_write_text(path, dumps_json(obj), mode)


def read_json(path: Any) -> Any:
    return json.loads(read_text_input(path))


# --------------------------------------------------------------------------------------------------------------
# YAML

def _without_timestamps(cls):
    cls.yaml_implicit_resolvers = {
        k: [(tag, rx) for tag, rx in v if tag != "tag:yaml.org,2002:timestamp"]
        for k, v in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }
    return cls


@_without_timestamps
class _Loader(yaml.SafeLoader):
    pass


@_without_timestamps
class _Dumper(yaml.SafeDumper):
    def ignore_aliases(self, data):  # never write anchors/aliases
        return True


def load_yaml_text(text: str) -> Any:
    return yaml.load(text, Loader=_Loader)  # a SafeLoader subclass: nothing executable


def read_yaml(path: Any) -> Any:
    """Read a YAML file (guarded as an input). An empty file reads as None. A syntax error is a ``ValidationError`` that names the file, the line
    and the column, never a traceback (a hand-edited file is the usual case: a colon followed by a space inside an unquoted note)."""
    text = read_text_input(path)
    try:
        return load_yaml_text(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" (line {mark.line + 1}, column {mark.column + 1})" if mark is not None else ""
        why = getattr(exc, "problem", None) or str(exc).splitlines()[0]
        raise ValidationError(f"{path}: not valid YAML{where}: {why}") from None


def dump_yaml(obj: Any) -> str:
    return yaml.dump(
        plain(obj), Dumper=_Dumper, sort_keys=False, allow_unicode=True, default_flow_style=False, width=1_000_000
    )


def write_yaml(path: Any, obj: Any) -> None:
    atomic_write_text(path, dump_yaml(obj))
