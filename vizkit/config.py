"""The machine's configuration of viz (step 6-6-1, R1): where it is, what it says, and where viz keeps its own state.

* **The configuration folder:** ``$VIZ_CONFIG_DIR`` when set; else ``$XDG_CONFIG_HOME/viz`` when ``XDG_CONFIG_HOME`` is set; else
  ``~/.config/viz``. An empty variable counts as unset.
* **The state folder:** ``$VIZ_STATE_DIR`` when set; else ``$XDG_STATE_HOME/viz`` when ``XDG_STATE_HOME`` is set; else ``~/.local/state/viz``.
  ``viz all`` writes its pages under ``<state folder>/all/``.
* **``config.yaml``** in the configuration folder, optional, with two optional keys:

  - ``forbidden_roots``: a list of folders (a leading ``~`` is the home folder) whose contents are never an input (no root is built in);
  - ``sys_path``: a list of absolute folders; each one that exists is appended to the end of ``sys.path`` when viz starts, before any reader
    is imported (how a library that only a ``PYTHON*`` variable made importable, such as PyROOT, is reached by the isolated ``bin/viz``).

  An unknown key, or a value that is not a list of strings, ends every command with exit 1 and ``viz: error: <file>: <what>``.
* **``projects.yaml``** in the configuration folder: the machine's registry of the projects that use viz (``viz register`` writes it,
  ``viz all`` reads it). Absent means empty.

This module reads only the configuration file; it imports nothing of a project.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .errors import ValidationError

KEYS = ("forbidden_roots", "sys_path")
_CACHE: Dict[str, Tuple[Optional[Tuple[int, int]], dict]] = {}


def _env_dir(own: str, xdg: str, default: Tuple[str, ...]) -> Path:
    value = os.environ.get(own)
    if value:
        return Path(value)
    base = os.environ.get(xdg)
    if base:
        return Path(base) / "viz"
    return Path.home().joinpath(*default)


def config_dir() -> Path:
    """The configuration folder (see the module docstring)."""
    return _env_dir("VIZ_CONFIG_DIR", "XDG_CONFIG_HOME", (".config", "viz"))


def state_dir() -> Path:
    """The state folder (see the module docstring)."""
    return _env_dir("VIZ_STATE_DIR", "XDG_STATE_HOME", (".local", "state", "viz"))


def config_file() -> Path:
    return config_dir() / "config.yaml"


def projects_file() -> Path:
    return config_dir() / "projects.yaml"


def _strings(path: Path, key: str, value) -> List[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise ValidationError(f"{path}: {key} is not a list of strings")
    return list(value)


def _parse(path: Path) -> dict:
    import yaml  # here, so that viz doctor runs (and says so) on a machine without PyYAML and without a config.yaml

    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" (line {mark.line + 1}, column {mark.column + 1})" if mark is not None else ""
        raise ValidationError(f"{path}: not valid YAML{where}: {getattr(exc, 'problem', None) or str(exc).splitlines()[0]}") from None
    except (OSError, UnicodeDecodeError) as exc:
        raise ValidationError(f"{path}: cannot be read ({type(exc).__name__}: {exc})") from None
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ValidationError(f"{path}: not a mapping (the keys are {' and '.join(KEYS)})")
    unknown = sorted(str(k) for k in data if k not in KEYS)
    if unknown:
        raise ValidationError(f"{path}: unknown key {', '.join(unknown)} (the keys are {' and '.join(KEYS)})")
    out = {"forbidden_roots": [], "sys_path": [], "read": True}
    if "forbidden_roots" in data:
        out["forbidden_roots"] = _strings(path, "forbidden_roots", data.get("forbidden_roots"))
    if "sys_path" in data:
        out["sys_path"] = _strings(path, "sys_path", data.get("sys_path"))
        relative = [p for p in out["sys_path"] if not os.path.isabs(p)]
        if relative:
            raise ValidationError(f"{path}: sys_path: {relative[0]} is not an absolute folder")
    return out


def load() -> dict:
    """``{"forbidden_roots": [...], "sys_path": [...], "read": bool}`` of ``config.yaml``; ``read`` is False when the file is absent. Cached
    while the file's size and modification time stay the same."""
    path = config_file()
    try:
        st = path.stat()
        stamp: Optional[Tuple[int, int]] = (st.st_mtime_ns, st.st_size)
    except FileNotFoundError:
        stamp = None
    key = str(path)
    hit = _CACHE.get(key)
    if hit is not None and hit[0] == stamp:
        return hit[1]
    if stamp is None:
        data = {"forbidden_roots": [], "sys_path": [], "read": False}
    else:
        data = _parse(path)
    _CACHE[key] = (stamp, data)
    return data


def forbidden_roots() -> List[str]:
    """The configured forbidden roots, with a leading ``~`` expanded."""
    return [os.path.expanduser(r) for r in load()["forbidden_roots"]]


def apply_sys_path() -> List[str]:
    """Append each folder of ``sys_path`` that exists to the end of ``sys.path`` (once); returns the folders appended now."""
    added = []
    for folder in load()["sys_path"]:
        if os.path.isdir(folder) and folder not in sys.path:
            sys.path.append(folder)
            added.append(folder)
    return added
