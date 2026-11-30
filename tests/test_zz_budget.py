"""The budget of the whole suite: under 450 s (240 s in step 2, 300 s in step 3; the step-4 handover raised it; 450 s in step 6-0-5: the brief's typeset length checks and its sample build), with no network.

The name sorts last, so the suite has run by the time this module's tests do (the loader takes the modules in alphabetical order).
Run alone, the time test passes trivially. The network test is static: the tool imports no module that can open a socket.
"""

import ast
import re
import time
import unittest
from pathlib import Path

from common import REPO, SUITE_START

BUDGET_SECONDS = 450
#: the standard-library and third-party modules that open a connection; the tool and its tests' helpers import none of them
NETWORK_MODULES = {"socket", "ssl", "http", "urllib", "urllib2", "urllib3", "requests", "httpx", "aiohttp", "ftplib", "smtplib",
                   "poplib", "imaplib", "telnetlib", "xmlrpc", "socketserver", "asyncio", "paramiko", "websockets", "grpc"}


class SuiteBudget(unittest.TestCase):
    def test_the_whole_suite_runs_in_under_450_seconds(self):
        self.assertLess(time.monotonic() - SUITE_START, BUDGET_SECONDS)


class NoNetwork(unittest.TestCase):
    @staticmethod
    def imported_modules(path: Path):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    yield alias.name.split(".")[0], node.lineno
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                yield node.module.split(".")[0], node.lineno

    def test_no_module_of_the_tool_imports_anything_that_can_reach_the_network(self):
        files = sorted((REPO / "vizkit").rglob("*.py"))
        self.assertGreater(len(files), 30)
        found = [(str(p.relative_to(REPO)), line, mod) for p in files for mod, line in self.imported_modules(p) if mod in NETWORK_MODULES]
        self.assertEqual(found, [])

    def test_the_wrapper_script_runs_no_network_program(self):
        words = set(re.findall(r"[A-Za-z0-9_.-]+", (REPO / "bin" / "viz").read_text(encoding="utf-8")))
        self.assertEqual(words & {"curl", "wget", "ssh", "scp", "rsync", "nc", "ncat", "ftp", "sftp", "git"}, set())

    def test_the_example_project_imports_none_either(self):
        files = sorted((REPO / "examples").rglob("*.py"))
        self.assertGreater(len(files), 1)
        found = [(str(p.relative_to(REPO)), line, mod) for p in files for mod, line in self.imported_modules(p) if mod in NETWORK_MODULES]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
