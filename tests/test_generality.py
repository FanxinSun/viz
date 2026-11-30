"""The generality lint, without a private word in it (step 6-6-2, R3.5).

It checks the tracked files that ``tools/public/allowlist.txt`` exports (in an exported tree, where the allowlist is not exported, every
tracked file):

* no line holds the home folder of the machine that runs the test (``str(Path.home())``);
* ``tools/check_private.py --tree`` finds nothing in them with the machine's ``private-patterns.txt``. The test is skipped, with its
  reason, on a machine that has no such file. The file is read from the configuration folder the suite was started with (``common.py``
  replaces ``VIZ_CONFIG_DIR`` for the run itself).

No pattern of the machine is written here. The negative cases use made-up words in temporary folders.
"""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

from common import REPO, STARTED_WITH_CONFIG_DIR, TempCase

SKIP_SUFFIXES = (".pdf", ".png")
EXPORT_TOOL = REPO / "tools" / "public" / "export_public.py"
CHECKER = REPO / "tools" / "check_private.py"
PATTERNS = Path(STARTED_WITH_CONFIG_DIR) / "private-patterns.txt"
MADE_UP = "MADEUPWORD"


def tracked() -> list:
    out = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z"], capture_output=True, check=True).stdout.decode("utf-8")
    return [p for p in out.split("\0") if p]


def exported_files() -> list:
    """The tracked files that the allowlist exports (every tracked file where the allowlist is not part of the tree), as paths."""
    names = tracked()
    allowlist = REPO / "tools" / "public" / "allowlist.txt"
    if allowlist.is_file() and EXPORT_TOOL.is_file():
        spec = importlib.util.spec_from_file_location("export_public_for_generality", str(EXPORT_TOOL))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        rules = module.load_allowlist(str(allowlist))
        names = [n for n in names if module.allowed(rules, n)]
    return [REPO / n for n in names if (REPO / n).is_file()]


def is_text(path: Path) -> bool:
    return path.suffix.lower() not in SKIP_SUFFIXES and b"\0" not in path.read_bytes()[:8192]


def lines_holding(needle: str, paths) -> list:
    """``[(file, line number)]`` of the lines that hold ``needle``; line numbers count newlines (``split('\\n')``)."""
    found = []
    for path in paths:
        if not is_text(Path(path)):
            continue
        for n, line in enumerate(Path(path).read_text(encoding="utf-8", errors="replace").split("\n"), 1):
            if needle in line:
                found.append((str(path), n))
    return found


def private_findings(folder: Path, patterns: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-I", str(CHECKER), "--tree", str(folder), "--require-patterns", "--patterns", str(patterns)],
                          capture_output=True, text=True)


class ExportedFilesTests(unittest.TestCase):
    def test_the_exported_files_are_listed(self):
        files = exported_files()
        self.assertGreater(len(files), 100)  # a lint over nothing proves nothing
        for must in ("README.md", "install-viz.sh", "bin/viz", "vizkit/io.py", "docs/ADOPTING.md", "skill/SKILL.md", "schema/projects.schema.json"):
            self.assertIn(REPO / must, files, must)

    def test_no_line_holds_the_home_folder_of_this_machine(self):
        home = str(Path.home())
        self.assertEqual(lines_holding(home, exported_files()), [])

    @unittest.skipUnless(PATTERNS.is_file() and CHECKER.is_file(), f"no private-patterns.txt in {PATTERNS.parent} (or no tools/check_private.py): the machine's privacy check is skipped")
    def test_the_machines_private_patterns_find_nothing_in_the_exported_files(self):
        import tempfile

        files = exported_files()
        stage = Path(tempfile.mkdtemp(prefix="vizkit-generality-"))
        self.addCleanup(shutil.rmtree, str(stage), True)
        for f in files:
            target = stage / f.relative_to(REPO)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(str(f), str(target))
        res = private_findings(stage, PATTERNS)
        # the findings name a file and a line; the output is not repeated here, because it holds the pattern
        findings = [l.rsplit(": matches ", 1)[0] for l in res.stdout.split("\n") if ": matches " in l]
        self.assertEqual((res.returncode, findings), (0, []))
        self.assertIn(f"checked {len(files)} file(s)", res.stdout)


class NegativeTests(TempCase):
    def test_a_line_that_holds_a_home_folder_is_found(self):
        path = self.write("a.md", f"clean\nsee {self.tmp}/x for it\n")
        self.assertEqual(lines_holding(str(self.tmp), [path]), [(str(path), 2)])
        self.assertEqual(lines_holding(str(self.tmp) + "-other", [path]), [])

    def test_binary_files_are_not_read_for_the_home_folder(self):
        blob = self.tmp / "b.bin"
        blob.write_bytes(b"\0" + str(self.tmp).encode())
        pdf = self.tmp / "p.pdf"
        pdf.write_bytes(str(self.tmp).encode())
        self.assertEqual(lines_holding(str(self.tmp), [blob, pdf]), [])

    def test_the_checker_finds_a_made_up_word_in_a_folder_and_passes_a_clean_one(self):
        patterns = self.write("patterns.txt", MADE_UP + "\n")
        self.write("dirty/a.md", f"one\ntwo {MADE_UP}\n")
        self.write("clean/a.md", "one\ntwo\n")
        bad = private_findings(self.tmp / "dirty", patterns)
        self.assertEqual(bad.returncode, 1)
        self.assertIn("a.md:2: matches " + MADE_UP, bad.stdout)
        good = private_findings(self.tmp / "clean", patterns)
        self.assertEqual(good.returncode, 0, good.stdout)

    def test_without_a_patterns_file_the_checker_refuses_to_call_a_folder_clean(self):
        self.write("clean/a.md", "one\n")
        res = private_findings(self.tmp / "clean", self.tmp / "absent.txt")
        self.assertEqual(res.returncode, 2)


if __name__ == "__main__":
    unittest.main()
