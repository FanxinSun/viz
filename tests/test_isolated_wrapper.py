"""Tests for the isolated wrapper bin/viz (step 6-1-1 R2).

The wrapper runs as python3 -I, which drops the current directory, script directory,
and any PYTHON* environment variables from sys.path, adding only the repository root
and the user site-packages.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import vizkit
from common import BIN_VIZ, REPO, SYNTHETIC, run_viz


class IsolatedWrapperTests(unittest.TestCase):
    def test_version_prints_package_version_and_exits_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = run_viz("--version", cwd=tmp)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(res.stdout.strip(), vizkit.__version__)

    def test_planted_module_in_current_folder_is_not_imported(self):
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp) / "cwd"
            cwd.mkdir()
            proj = Path(tmp) / "proj"
            shutil.copytree(SYNTHETIC, proj, ignore=shutil.ignore_patterns("__pycache__", "work", "out"))

            marker_yaml = cwd / "marker_yaml.txt"
            marker_json = cwd / "marker_json.txt"
            (cwd / "yaml.py").write_text(
                f"from pathlib import Path\nPath({str(marker_yaml)!r}).write_text('planted yaml imported\\n', encoding='utf-8')\n",
                encoding="utf-8",
            )
            (cwd / "json.py").write_text(
                f"from pathlib import Path\nPath({str(marker_json)!r}).write_text('planted json imported\\n', encoding='utf-8')\n",
                encoding="utf-8",
            )

            res = run_viz("--project", str(proj), "watch", "list", cwd=cwd)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertFalse(marker_yaml.exists(), "Planted yaml.py was imported!")
            self.assertFalse(marker_json.exists(), "Planted json.py was imported!")

            # Control: /usr/bin/python3 in that folder does import planted yaml and writes marker
            ctrl = subprocess.run(["/usr/bin/python3", "-c", "import yaml"], cwd=cwd, capture_output=True, text=True)
            self.assertEqual(ctrl.returncode, 0, ctrl.stderr)
            self.assertTrue(marker_yaml.exists(), "Control failed: planted yaml was not imported by /usr/bin/python3")
            self.assertEqual(marker_yaml.read_text(encoding="utf-8").strip(), "planted yaml imported")

    def test_planted_module_on_pythonpath_is_not_imported(self):
        with tempfile.TemporaryDirectory() as tmp:
            plant_dir = Path(tmp) / "plant"
            plant_dir.mkdir()
            clean_cwd = Path(tmp) / "clean_cwd"
            clean_cwd.mkdir()
            proj = Path(tmp) / "proj"
            shutil.copytree(SYNTHETIC, proj, ignore=shutil.ignore_patterns("__pycache__", "work", "out"))

            marker_yaml = plant_dir / "marker_yaml_pythonpath.txt"
            (plant_dir / "yaml.py").write_text(
                f"from pathlib import Path\nPath({str(marker_yaml)!r}).write_text('planted yaml on pythonpath imported\\n', encoding='utf-8')\n",
                encoding="utf-8",
            )

            env = {"PYTHONPATH": str(plant_dir)}
            res = run_viz("--project", str(proj), "watch", "list", cwd=clean_cwd, env=env)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertFalse(marker_yaml.exists(), "Planted yaml on PYTHONPATH was imported!")

            # Control: /usr/bin/python3 with PYTHONPATH does import planted yaml and writes marker
            ctrl_env = dict(os.environ, PYTHONPATH=str(plant_dir))
            ctrl = subprocess.run(["/usr/bin/python3", "-c", "import yaml"], cwd=clean_cwd, env=ctrl_env, capture_output=True, text=True)
            self.assertEqual(ctrl.returncode, 0, ctrl.stderr)
            self.assertTrue(marker_yaml.exists(), "Control failed: planted yaml on PYTHONPATH was not imported by /usr/bin/python3")
            self.assertEqual(marker_yaml.read_text(encoding="utf-8").strip(), "planted yaml on pythonpath imported")

    def test_scipy_and_matplotlib_are_found_under_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            clean_cwd = Path(tmp) / "clean_cwd"
            clean_cwd.mkdir()
            proj = Path(tmp) / "proj"
            shutil.copytree(SYNTHETIC, proj, ignore=shutil.ignore_patterns("__pycache__", "work", "out"))

            now = "2026-11-26T09:00:00"
            env = dict(os.environ, VIZ_NOW=now)

            gen = subprocess.run(
                [sys.executable, "-P", "generate.py", "--config", "configs/it1.yaml", "--out", "work"],
                cwd=proj,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(gen.returncode, 0, gen.stderr)

            opened = run_viz(
                "--project", str(proj), "iter", "open", "data as found", "--id", "it1", "--step", "s2", "--config", "configs/it1.yaml",
                cwd=clean_cwd,
                env=env,
            )
            self.assertEqual(opened.returncode, 0, opened.stderr)

            build_res = run_viz("--project", str(proj), "build", cwd=clean_cwd, env=env)
            self.assertIn(build_res.returncode, (0, 2), f"Expected 0 or 2, got {build_res.returncode}\nstdout:\n{build_res.stdout}\nstderr:\n{build_res.stderr}")
            self.assertTrue((proj / "viz" / "out" / "figures").is_dir())


if __name__ == "__main__":
    unittest.main()


class InterpreterTests(unittest.TestCase):
    """Step 6-6-3, R8.6: ``VIZ_PYTHON`` names the interpreter, and a Python older than 3.13 is refused before vizkit is imported."""

    def test_without_viz_python_the_help_still_works(self):
        env = {k: v for k, v in os.environ.items() if k != "VIZ_PYTHON"}
        res = subprocess.run([str(BIN_VIZ), "--help"], capture_output=True, text=True, env=env)
        self.assertEqual((res.returncode, res.stderr), (0, ""))
        self.assertIn("usage: viz", res.stdout)

    def test_viz_python_is_the_interpreter_and_it_is_run_isolated(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "args.txt"
            fake = Path(tmp) / "fake python3"
            fake.write_text('#!/bin/sh\nfor a in "$@"; do printf \'%s\\n\' "$a"; done > "' + str(log) + '"\n', encoding="utf-8")
            fake.chmod(0o755)
            env = dict(os.environ, VIZ_PYTHON=str(fake))
            res = subprocess.run([str(BIN_VIZ), "--version", "extra"], capture_output=True, text=True, env=env)
            self.assertEqual(res.returncode, 0, res.stderr)
            args = log.read_text(encoding="utf-8").split("\n")
            self.assertEqual(args[0], "-I")  # the variable names the interpreter; the isolation flag is still passed
            self.assertEqual(args[1], "-c")
            self.assertEqual(args[-4:-1], [str(REPO), "--version", "extra"])  # the kit's folder, then the user's arguments

    def program(self) -> str:
        text = BIN_VIZ.read_text(encoding="utf-8")
        return text.split("-I -c '", 1)[1].split("' \"$root\"", 1)[0]

    def test_a_python_older_than_3_13_ends_with_exit_1_and_the_message_before_vizkit_is_imported(self):
        program = self.program()
        self.assertEqual(program.count("(3, 13)"), 1)
        refused = program.replace("(3, 13)", "(99, 0)")
        planted = tempfile.mkdtemp(prefix="viz-planted-")
        self.addCleanup(shutil.rmtree, planted, True)
        res = subprocess.run(["/usr/bin/python3", "-I", "-c", refused, planted, "--version"], capture_output=True, text=True)
        self.assertEqual(res.returncode, 1)
        self.assertEqual(res.stdout, "")
        self.assertTrue(res.stderr.startswith("viz: /usr/bin/python3 is Python 3."), res.stderr)
        self.assertTrue(res.stderr.rstrip("\n").endswith("; viz needs 3.13 or later: set VIZ_PYTHON to a newer python3"), res.stderr)
        self.assertNotIn("Traceback", res.stderr)
        # and the unchanged program runs on this interpreter
        ok = subprocess.run(["/usr/bin/python3", "-I", "-c", program, str(REPO), "--version"], capture_output=True, text=True)
        self.assertEqual((ok.returncode, ok.stdout.strip()), (0, vizkit.__version__), ok.stderr)
