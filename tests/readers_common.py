"""Helpers for the reader tests (sub-plan 2-5): reading through a ReadCtx, and running independent writers (the yoda module,
PyROOT) in the environments that have them. Tests that need an environment skip, with the reason, when it is not there."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from common import REPO, TempCase, write_file

FIXTURES = REPO / "tests" / "fixtures" / "hepdata"


def _setting(name: str):
    """The path in the environment variable ``name``, or None when it is not set (the tests that need it skip, naming it)."""
    value = os.environ.get(name)
    return Path(value) if value else None


#: the environments and files that some reader tests use, from the machine's own settings (none is built in)
RIVET_ENV = _setting("VIZ_TEST_RIVET_ENV")            # a shell file that makes the yoda module importable
ROOT_ENV = _setting("VIZ_TEST_ROOT_ENV")              # a shell file that makes PyROOT importable
HEPDATA_JSON = _setting("VIZ_TEST_HEPDATA_JSON")      # a copy of tests/fixtures/hepdata/169575_1935596_Table_1.json kept elsewhere
HEPDATA_CSV = _setting("VIZ_TEST_HEPDATA_CSV")        # a copy of tests/fixtures/hepdata/1935596_Table_1.csv kept elsewhere
YODA_FILE = _setting("VIZ_TEST_YODA_FILE")            # a large YODA 2.1 file for the smoke test (about 5200 objects)

PREAMBLE = f"""
import json, sys
sys.path.insert(0, {str(REPO)!r})
sys.path.insert(0, {str(REPO / "tests")!r})
from readers_common import read
"""


def make_ctx(root, base: str = "project"):
    """A ReadCtx for a project directory (created if needed); ``base`` is where relative sources are looked up."""
    from vizkit.products import ProductSet
    from vizkit.project import Project
    from vizkit.readers.context import ReadCtx

    root = Path(root)
    if not (root / "viz" / "watch.yaml").is_file():
        write_file(root / "viz" / "watch.yaml", "[]\n")
    project = Project(root).load()
    return ReadCtx(project, ProductSet([], root), {}, {}, {}, default_base=base)


def read(name: str, spec: dict, form_name: str, root, base: str = "project", ctx=None):
    """Run reader ``name`` the way a build does (validate the spec, read, normalise to the form) and return plain data."""
    from vizkit import io
    from vizkit.registry import get_extractor, get_form

    ctx = ctx or make_ctx(root, base)  # loading the project registers the built-in forms and readers
    form = get_form(form_name)
    info = get_extractor(name)
    spec = dict(spec, reader=name)
    if info.validate is not None:
        info.validate(spec, form)
    return io.plain(form.normalize(info.func(spec, form, ctx)))


def run_env(env: Path, script: str, *args: str, timeout: int = 240) -> subprocess.CompletedProcess:
    """Run ``script`` with /usr/bin/python3 after sourcing ``env`` (the script is written to a temporary file)."""
    with tempfile.TemporaryDirectory(prefix="viz-env-") as tmp:
        path = Path(tmp) / "script.py"
        path.write_text(script, encoding="utf-8")
        cmd = f'source "{env}" >/dev/null 2>&1; exec /usr/bin/python3 -P "{path}" "$@"'
        return subprocess.run(["bash", "-c", cmd, "bash", *args], capture_output=True, text=True, timeout=timeout, cwd=tmp)


_AVAILABLE: dict = {}


def environment_has(env, module: str, variable: str = "the environment variable") -> tuple:
    """(available, reason) of importing ``module`` after sourcing ``env``; asked once per test process. ``env`` None: not set."""
    if env is None:
        return (False, f"{variable} is not set")
    key = (str(env), module)
    if key not in _AVAILABLE:
        if not env.is_file():
            _AVAILABLE[key] = (False, f"{env} does not exist")
        else:
            try:
                proc = run_env(env, f"import {module}\nprint('ok')\n", timeout=120)
            except subprocess.TimeoutExpired:
                _AVAILABLE[key] = (False, f"importing {module} after sourcing {env.name} timed out")
            else:
                _AVAILABLE[key] = (proc.returncode == 0 and "ok" in proc.stdout, f"cannot import {module} after sourcing {env.name}: {proc.stderr.strip()[-200:]}")
    return _AVAILABLE[key]


def skip_unless_env(env, module: str, variable: str):
    ok, why = environment_has(env, module, variable)
    return unittest.skipUnless(ok, why)


class ReaderCase(TempCase):
    """A temporary project directory ``self.root``; ``self.read`` runs a reader on files under it."""

    def setUp(self):
        super().setUp()
        self.root = self.tmp / "proj"
        write_file(self.root / "viz" / "watch.yaml", "[]\n")

    def put(self, rel: str, content):
        return write_file(self.root / rel, content)

    def read(self, name, spec, form_name, base: str = "project"):
        return read(name, spec, form_name, self.root, base)
