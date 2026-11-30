import os
import unittest

from common import BIN_VIZ, TempCase, call_main, run_viz
from vizkit import __version__


class WrapperTests(TempCase):
    def test_version_prints_exactly_the_version(self):
        r = run_viz("--version")
        self.assertEqual((r.returncode, r.stdout), (0, f"{__version__}\n"), r.stderr)

    def test_wrapper_is_executable_and_independent_of_the_current_directory(self):
        self.assertTrue(os.access(BIN_VIZ, os.X_OK))
        r = run_viz("--version", cwd=self.tmp)
        self.assertEqual(r.stdout, f"{__version__}\n")

    def test_wrapper_follows_symlinks(self):
        link = self.tmp / "viz-link"
        link.symlink_to(BIN_VIZ)
        import subprocess

        r = subprocess.run([str(link), "--version"], capture_output=True, text=True, cwd=self.tmp)
        self.assertEqual(r.stdout, f"{__version__}\n")

    def test_a_stray_module_in_the_current_directory_is_not_imported(self):
        self.write("json.py", "raise SystemExit('the stray json.py was imported')\n")
        self.write("yaml.py", "raise SystemExit('the stray yaml.py was imported')\n")
        r = run_viz("--version", cwd=self.tmp)
        self.assertEqual((r.returncode, r.stdout), (0, f"{__version__}\n"), r.stderr)


class ExitCodeTests(TempCase):
    def test_version_in_process(self):
        code, out, _ = call_main("--version")
        self.assertEqual((code, out), (0, f"{__version__}\n"))

    def test_no_command_is_exit_1(self):
        code, _, err = call_main()
        self.assertEqual(code, 1)
        self.assertIn("usage", err)

    def test_usage_errors_are_exit_1_not_argparse_2(self):
        code, _, err = call_main("--no-such-option")
        self.assertEqual(code, 1)
        self.assertIn("error", err)
        r = run_viz("--no-such-option")
        self.assertEqual(r.returncode, 1)


if __name__ == "__main__":
    unittest.main()
