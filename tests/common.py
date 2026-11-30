"""Shared helpers of the test suite. Tests never write inside the repository tree: they use temporary directories."""

from __future__ import annotations

import atexit
import contextlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

#: when the suite started: every test module imports this module while the tests are being collected, before the first test runs
SUITE_START = time.monotonic()

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

BIN_VIZ = REPO / "bin" / "viz"
SYNTHETIC = REPO / "examples" / "synthetic"

#: step 6-6-1: the suite never reads or writes the machine's own configuration or state folder. Both point at a temporary folder for the
#: whole run (inherited by every bin/viz the tests start); a test that needs its own sets the variables itself.
#: where this machine's configuration folder is, as the suite was started (read before the override below; only the privacy test of
#: ``test_generality.py`` uses it, to find ``private-patterns.txt``)
STARTED_WITH_CONFIG_DIR = os.path.abspath(
    os.environ.get("VIZ_CONFIG_DIR") or (os.path.join(os.environ["XDG_CONFIG_HOME"], "viz") if os.environ.get("XDG_CONFIG_HOME")
                                         else os.path.join(os.path.expanduser("~"), ".config", "viz")))
_MACHINE_DIRS = tempfile.mkdtemp(prefix="vizkit-machine-")
os.environ["VIZ_CONFIG_DIR"] = os.path.join(_MACHINE_DIRS, "config")
os.environ["VIZ_STATE_DIR"] = os.path.join(_MACHINE_DIRS, "state")
atexit.register(shutil.rmtree, _MACHINE_DIRS, True)


class TempCase(unittest.TestCase):
    """A test case with a fresh temporary directory ``self.tmp`` (removed afterwards)."""

    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="vizkit-test-")
        self.tmp = Path(self._tmp)
        self.addCleanup(shutil.rmtree, self._tmp, True)

    def write(self, rel: str, text: str) -> Path:
        path = self.tmp / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path


def write_file(path: Path, text) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(text, bytes):
        path.write_bytes(text)
    else:
        path.write_text(text, encoding="utf-8")
    return path


def make_project(base: Path, name: str = "proj", watch: str = "[]\n", products: str = None, project_yaml: str = None,
                 files: dict = None, local: dict = None) -> Path:
    """A project directory: viz/watch.yaml, optional viz/products.yaml and project.yaml, data files, local modules."""
    root = Path(base) / name
    write_file(root / "viz" / "watch.yaml", watch)
    if products is not None:
        write_file(root / "viz" / "products.yaml", products)
    if project_yaml is not None:
        write_file(root / "viz" / "project.yaml", project_yaml)
    for rel, content in (files or {}).items():
        write_file(root / rel, content)
    for rel, content in (local or {}).items():
        write_file(root / "viz" / "local" / rel, content)
    return root


def load_all(root: Path):
    """(project, products, watch) for a project directory, loaded as the CLI does."""
    from vizkit.products import load_products
    from vizkit.project import Project
    from vizkit.watch import load_watch

    project = Project(root).load()
    products = load_products(project)
    return project, products, load_watch(project, products)


def run_viz(*args: str, cwd=None, env=None) -> subprocess.CompletedProcess:
    """Run bin/viz as a subprocess (the only way the acceptance test drives the tool)."""
    full_env = dict(os.environ)
    full_env.pop("SYNTH_HIDDEN_STATE", None)
    if env:
        full_env.update(env)
    return subprocess.run(
        [str(BIN_VIZ), *args], cwd=cwd, env=full_env, capture_output=True, text=True, encoding="utf-8", check=False
    )


def md_lines(md: str):
    """The lines of a Markdown page as a reader sees them: the markup of headings, lists, emphasis, code spans, links and images taken off,
    the cells of a table row joined by `` | `` and the separator row of a table dropped (what the pages show for the same content: compare
    with the text lines of ``status.html``)."""
    out = []
    for raw in md.splitlines():
        line = raw.strip()
        if not line or re.fullmatch(r"\|(?:\s*:?-{3,}:?\s*\|)+", line):
            continue
        if line.startswith("|"):
            line = " | ".join(c.strip() for c in re.split(r"(?<!\\)\|", line)[1:-1])
        elif line.startswith("#"):
            line = line.lstrip("#").strip()
        else:
            line = re.sub(r"^(?:[-*]|\d+\.)\s+", "", line)
        line = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", line)
        line = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", line)
        line = re.sub(r"\s+", " ", line.replace("**", "").replace("`", "").replace("\\|", "|")).strip()
        if line:
            out.append(line)
    return out


def call_main(*args: str):
    """Run vizkit.cli.main in-process; returns (exit code, stdout, stderr)."""
    from vizkit import cli

    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(list(args))
        except SystemExit as exc:  # argparse --version / --help
            code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
    return code, out.getvalue(), err.getvalue()


def forbid(case: unittest.TestCase) -> Path:
    """A new temporary folder that is a forbidden root for the rest of the test (``io.EXTRA_FORBIDDEN_ROOTS``); its name holds ``vizkit-forbidden-``."""
    from vizkit import io as vizio

    root = Path(tempfile.mkdtemp(prefix="vizkit-forbidden-"))
    vizio.EXTRA_FORBIDDEN_ROOTS.append(str(root))
    case.addCleanup(lambda: vizio.EXTRA_FORBIDDEN_ROOTS.remove(str(root)))
    case.addCleanup(shutil.rmtree, str(root), True)
    return root
