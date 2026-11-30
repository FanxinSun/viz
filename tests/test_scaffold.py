"""Step 5-2: ``viz scaffold``, the gitignore template of the project's own ``viz/`` and ``viz pin``."""

import hashlib
import os
import shutil
import subprocess
import unittest
import unittest.mock
from pathlib import Path

import yaml

from common import REPO, TempCase, call_main, write_file

from test_index import IndexCase
from vizkit import __version__, scaffold

LEDGERS = ("iterations", "steps", "questions", "blockers", "eye")
EXPECTED_FILES = sorted(["project.yaml", "watch.yaml", "products.yaml", "probes.yaml", "series.yaml", "figures.yaml", "local/README.md", "README.md", ".gitignore",
                         *(f"ledger/{n}.yaml" for n in LEDGERS)])


def tree(root: Path) -> dict:
    """{relative path: sha256} of every file under ``root`` (an empty directory counts as itself)."""
    out = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        out[rel] = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "<dir>"
    return out


class ScaffoldTests(TempCase):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "proj"
        self.root.mkdir()
        write_file(self.root / "README.md", "the project's own readme\n")
        write_file(self.tmp / "neighbour.txt", "not mine\n")

    def scaffold(self, *flags):
        return call_main("scaffold", "--project", str(self.root), *flags)

    def test_it_creates_the_empty_skeleton_in_a_project_that_has_no_viz_folder(self):
        code, out, err = self.scaffold()
        self.assertEqual((code, err), (0, ""))
        files = sorted(p.relative_to(self.root / "viz").as_posix() for p in (self.root / "viz").rglob("*") if p.is_file())
        self.assertEqual([f for f in files if not f.startswith(".git/")], EXPECTED_FILES)
        self.assertIn(f"scaffolded {self.root / 'viz'}: 14 files created", out)
        for rel in ("project.yaml", "watch.yaml", "products.yaml", "probes.yaml", "series.yaml", "figures.yaml", *(f"ledger/{n}.yaml" for n in LEDGERS)):
            data = yaml.safe_load((self.root / "viz" / rel).read_text(encoding="utf-8"))
            self.assertIn(data, ([], {}), rel)  # empty lists and empty mappings (the commented examples are comments)

    def test_every_optional_field_of_project_yaml_is_commented_and_each_list_has_one_commented_example(self):
        text = (self.root / "viz" / "project.yaml").read_text(encoding="utf-8") if self.scaffold()[0] == 0 else ""
        for field in ("name", "products_root", "code_paths", "local_modules", "stages", "history_formats", "plan_doc"):
            self.assertIn(f"# {field}:", text, field)
        for rel, example in (("watch.yaml", "# - id:"), ("products.yaml", "# - id:"), ("probes.yaml", "# - id:"), ("series.yaml", "# roles:"), ("figures.yaml", "# disable:")):
            self.assertIn(example, (self.root / "viz" / rel).read_text(encoding="utf-8"), rel)

    def test_the_skeleton_is_a_valid_project_that_every_reading_command_accepts(self):
        self.assertEqual(self.scaffold()[0], 0)
        for args in (("watch", "list"), ("products", "list"), ("ledger", "list"), ("question", "list"), ("block", "list"), ("iter", "list"), ("probe", "list"), ("status",)):
            code, out, err = call_main("--project", str(self.root), *args)
            self.assertEqual(code, 0, (args, err))

    def test_it_refuses_a_folder_that_exists_and_changes_nothing(self):
        self.assertEqual(self.scaffold()[0], 0)
        write_file(self.root / "viz" / "watch.yaml", "- {id: mine}\n")
        before = tree(self.tmp)
        code, out, err = self.scaffold()
        self.assertEqual(code, 1)
        self.assertIn("exists already", err)
        self.assertIn("--missing-only", err)
        self.assertEqual(tree(self.tmp), before)

    def test_missing_only_adds_the_files_that_are_missing_and_changes_none(self):
        self.assertEqual(self.scaffold()[0], 0)
        write_file(self.root / "viz" / "watch.yaml", "- {id: mine, form: scalar}\n")  # a file the user made
        write_file(self.root / "viz" / "ledger" / "steps.yaml", "- {id: s0, title: first, status: closed}\n")
        (self.root / "viz" / "figures.yaml").unlink()
        (self.root / "viz" / "local" / "README.md").unlink()
        kept = {rel: (self.root / "viz" / rel).read_bytes() for rel in ("watch.yaml", "ledger/steps.yaml", "project.yaml", ".gitignore")}
        code, out, err = self.scaffold("--missing-only")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("2 files created, 12 left as they were", out)
        for rel, data in kept.items():
            self.assertEqual((self.root / "viz" / rel).read_bytes(), data, rel)  # not one existing file was touched
        self.assertTrue((self.root / "viz" / "figures.yaml").is_file())
        self.assertTrue((self.root / "viz" / "local" / "README.md").is_file())

    def test_missing_only_on_a_project_with_no_folder_creates_it_all(self):
        code, out, err = self.scaffold("--missing-only")
        self.assertEqual(code, 0, err)
        self.assertIn("14 files created", out)

    def test_it_writes_nothing_outside_viz(self):
        before = tree(self.tmp)
        self.assertEqual(self.scaffold()[0], 0)
        after = tree(self.tmp)
        new = sorted(set(after) - set(before))
        self.assertTrue(all(p == "proj/viz" or p.startswith("proj/viz/") for p in new), new)
        self.assertEqual({k: v for k, v in before.items()}, {k: after[k] for k in before})  # and nothing that was there changed
        self.assertEqual((self.root / "README.md").read_text(encoding="utf-8"), "the project's own readme\n")

    def test_the_reading_order_is_in_the_scaffolded_readme_and_no_line_is_printed_for_the_project(self):
        code, out, err = self.scaffold()
        self.assertNotIn("The line to add to the project's reading order", out)
        self.assertNotIn("then `viz/out/INDEX.md`", out)
        self.assertEqual((self.root / "README.md").read_text(encoding="utf-8"), "the project's own readme\n")  # the project's own text is not touched
        readme = (self.root / "viz" / "README.md").read_text(encoding="utf-8")
        self.assertIn(scaffold.READING_ORDER, readme)
        self.assertIn("then `viz/out/INDEX.md` (what needs attention), `viz/out/SCORECARD.md` (each parameter's verdict and the action) and `viz/out/STATUS.md` (the project's state, written for the user)", readme)
        for p in (self.root / "viz").rglob("*"):
            if p.is_file() and p.name != "README.md" and ".git" not in p.relative_to(self.root / "viz").parts:
                self.assertNotIn("then `viz/out/INDEX.md`", p.read_text(encoding="utf-8"), p.name)

    def test_it_refuses_what_is_not_a_project_directory_and_writes_nothing_through_a_symlink(self):
        code, out, err = call_main("scaffold", "--project", str(self.tmp / "nowhere"))
        self.assertEqual(code, 1)
        self.assertIn("is not a directory", err)
        elsewhere = self.tmp / "elsewhere"
        elsewhere.mkdir()
        os.symlink(elsewhere, self.root / "viz")
        code, out, err = self.scaffold("--missing-only")
        self.assertEqual(code, 1)
        self.assertIn("symbolic link", err)
        self.assertEqual(list(elsewhere.iterdir()), [])
        os.unlink(self.root / "viz")
        self.assertEqual(self.scaffold()[0], 0)
        shutil.rmtree(self.root / "viz" / "ledger")
        os.symlink(elsewhere, self.root / "viz" / "ledger")
        code, out, err = self.scaffold("--missing-only")
        self.assertEqual(code, 1)
        self.assertIn("symbolic link", err)
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_the_project_default_is_the_current_directory(self):
        cwd = os.getcwd()
        os.chdir(self.root)
        try:
            code, out, err = call_main("scaffold")
        finally:
            os.chdir(cwd)
        self.assertEqual(code, 0, err)
        self.assertTrue((self.root / "viz" / "watch.yaml").is_file())


@unittest.skipIf(shutil.which("git") is None, "git is not installed")
class GitignoreTemplateTests(TempCase):
    KEPT = ("watch.yaml", "products.yaml", "project.yaml", "ledger/iterations.yaml", "ledger/steps.yaml", "ledger/eye.yaml", "README.md", ".gitignore",
            "out/snapshots/it1.json", "out/snapshots/it1/sel_eff.npz", "out/SCORECARD.md", "out/scorecard.json", "out/STATUS.md", "out/status.json",
            "out/INDEX.md", "out/index.json", "out/figures/F2-a.json", "out/figures/F2-a.csv", "out/figures/F2-a.txt", "out/pinned/it1/F2-a.png",
            "out/pinned/it1/F2-a.pdf", "out/pinned/it1/F2-a.csv")
    IGNORED = ("out/figures/F2-a.png", "out/figures/F2-a.pdf", "out/figures/F2-a.html", "out/status.html", "out/index.html", "out/panel.html", "out/changes.html",
               "out/snapshot.pdf", "out/snapshot/snapshot.tex", "out/history/it1/figures/F2-a.png", "out/history/it1/figures/F2-a.json", "out/blind/it1/F2-a.png",
               "out/scorecards/it1.json", "out/status-history/2026.json", "out/probes/p/F3-p.png", "out/process/F4-board.png", "out/process/F4-board.json",
               "local/__pycache__/x.pyc", "out/anything-else.txt")

    def setUp(self):
        super().setUp()
        self.root = self.tmp / "proj"
        self.root.mkdir()
        self.assertEqual(call_main("scaffold", "--project", str(self.root))[0], 0)
        self.assertTrue((self.root / "viz" / ".git").exists())  # step 6-6-3: the scaffold made viz/ a git repository of its own; its .gitignore decides there
        for rel in (*self.KEPT, *self.IGNORED):
            if not (self.root / "viz" / rel).exists():
                write_file(self.root / "viz" / rel, "x\n")

    def ignored(self, rel: str) -> bool:
        run = subprocess.run(["git", "-C", str(self.root / "viz"), "check-ignore", "-q", rel], capture_output=True)
        return run.returncode == 0

    def test_what_is_regenerated_is_ignored(self):
        self.assertEqual([r for r in self.IGNORED if not self.ignored(r)], [])

    def test_what_is_kept_is_not_ignored(self):
        self.assertEqual([r for r in self.KEPT if self.ignored(r)], [])

    def test_git_add_takes_exactly_the_kept_files(self):
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
        subprocess.run(["git", "-C", str(self.root / "viz"), "add", "-A"], check=True, env=env)
        listed = subprocess.run(["git", "-C", str(self.root / "viz"), "ls-files"], capture_output=True, text=True, check=True, env=env).stdout.split()
        added = sorted(listed)
        self.assertEqual(added, sorted(set(self.KEPT) | set(EXPECTED_FILES)))  # the skeleton and the kept outputs, and nothing regenerated
        for rel in self.KEPT:
            self.assertIn(rel, added, rel)
        for rel in self.IGNORED:
            self.assertNotIn(rel, added, rel)


@unittest.skipIf(shutil.which("git") is None, "git is not installed")
class ScaffoldGitTests(TempCase):
    """Step 6-6-3, R5.1: ``viz/`` becomes a git repository of its own, and the project's repository does not see it. Temporary folders and repositories only."""

    def setUp(self):
        super().setUp()
        patcher = unittest.mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, "GIT_CEILING_DIRECTORIES": str(self.tmp)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.root = self.tmp / "proj"
        self.root.mkdir()

    def git(self, *args, cwd=None):
        return subprocess.run(["git", "-C", str(cwd or self.root), *args], capture_output=True, text=True, check=True, env=dict(os.environ,
                              GIT_AUTHOR_NAME="T", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="T", GIT_COMMITTER_EMAIL="t@example.invalid")).stdout

    def scaffold(self, *flags, root=None):
        return call_main("scaffold", "--project", str(root or self.root), *flags)

    def exclude(self, root=None) -> Path:
        return Path(self.git("rev-parse", "--path-format=absolute", "--git-path", "info/exclude", cwd=root).strip())

    def test_a_new_project_in_a_git_work_tree_gets_viz_git_and_the_exclude_line(self):
        self.git("init", "-q")
        code, out, err = self.scaffold()
        self.assertEqual((code, err), (0, ""))
        self.assertTrue((self.root / "viz" / ".git").is_dir())
        self.assertEqual(self.exclude().read_text(encoding="utf-8").split("\n").count("/viz/"), 1)
        self.assertIn("viz/ is now a git repository of its own", out)
        self.assertIn("added /viz/ to ", out)
        self.assertEqual(self.git("status", "--porcelain"), "")  # the project's repository does not see viz/
        self.assertEqual(self.git("check-ignore", "viz/watch.yaml").strip(), "viz/watch.yaml")
        self.assertEqual(self.git("rev-parse", "--show-toplevel", cwd=self.root / "viz").strip(), str(self.root / "viz"))  # viz/ is a repository of its own

    def test_a_second_run_adds_nothing(self):
        self.git("init", "-q")
        self.assertEqual(self.scaffold()[0], 0)
        before_exclude = self.exclude().read_bytes()
        before_viz = sorted(p.relative_to(self.root / "viz").as_posix() for p in (self.root / "viz").rglob("*"))
        head = (self.root / "viz" / ".git" / "HEAD").read_bytes()
        code, out, err = self.scaffold("--missing-only")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.exclude().read_bytes(), before_exclude)
        self.assertEqual(sorted(p.relative_to(self.root / "viz").as_posix() for p in (self.root / "viz").rglob("*")), before_viz)
        self.assertEqual((self.root / "viz" / ".git" / "HEAD").read_bytes(), head)
        self.assertNotIn("git repository of its own", out)
        self.assertNotIn("added /viz/", out)

    def test_a_project_folder_that_is_not_in_a_work_tree_gets_viz_git_and_no_exclude_line(self):
        code, out, err = self.scaffold()
        self.assertEqual((code, err), (0, ""))
        self.assertTrue((self.root / "viz" / ".git").is_dir())
        self.assertIn("viz/ is now a git repository of its own", out)
        self.assertNotIn("exclude", out)
        self.assertFalse((self.root / ".git").exists())

    def test_a_project_that_tracks_viz_gets_the_message_and_no_viz_git_and_untracking_then_finishes_it(self):
        self.git("init", "-q")
        write_file(self.root / "viz" / "watch.yaml", "[]\n")
        write_file(self.root / "README.md", "x\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "the project, with its viz/")
        exclude_before = self.exclude().read_bytes() if self.exclude().exists() else b""
        code, out, err = self.scaffold("--missing-only")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("viz/ is tracked by the project's repository: untrack it once (git rm -r --cached viz, then a commit of the project), then run viz scaffold --missing-only", out)
        self.assertFalse((self.root / "viz" / ".git").exists())
        self.assertEqual(self.exclude().read_bytes() if self.exclude().exists() else b"", exclude_before)
        self.assertEqual((self.root / "viz" / "watch.yaml").read_text(encoding="utf-8"), "[]\n")  # the file there was not touched
        self.git("rm", "-r", "-q", "--cached", "viz")
        self.git("commit", "-q", "-m", "untrack viz/")
        code, out, err = self.scaffold("--missing-only")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue((self.root / "viz" / ".git").is_dir())
        self.assertEqual(self.exclude().read_text(encoding="utf-8").split("\n").count("/viz/"), 1)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_a_project_folder_below_the_top_of_the_work_tree_gets_the_line_with_its_path(self):
        subprocess.run(["git", "init", "-q", str(self.tmp / "top")], check=True)
        sub = self.tmp / "top" / "sub"
        sub.mkdir()
        code, out, err = self.scaffold(root=sub)
        self.assertEqual((code, err), (0, ""))
        lines = self.exclude(self.tmp / "top").read_text(encoding="utf-8").split("\n")
        self.assertEqual((lines.count("/sub/viz/"), lines.count("/viz/")), (1, 0))
        self.assertEqual(self.git("status", "--porcelain", cwd=self.tmp / "top"), "")

    def test_the_line_already_there_is_not_added_again(self):
        self.git("init", "-q")
        ex = self.exclude()
        ex.parent.mkdir(parents=True, exist_ok=True)
        ex.write_text("# mine\n/viz/\n", encoding="utf-8")
        code, out, err = self.scaffold()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(ex.read_text(encoding="utf-8"), "# mine\n/viz/\n")
        self.assertNotIn("added /viz/", out)
        self.assertTrue((self.root / "viz" / ".git").is_dir())

    def test_without_git_on_the_path_nothing_is_initialized_and_it_says_so(self):
        empty = self.tmp / "nobin"
        empty.mkdir()
        with unittest.mock.patch.dict(os.environ, {"PATH": str(empty)}):
            code, out, err = self.scaffold()
        self.assertEqual((code, err), (0, ""))
        self.assertIn("git is not on the PATH: nothing was initialized", out)
        self.assertFalse((self.root / "viz" / ".git").exists())
        self.assertTrue((self.root / "viz" / "watch.yaml").is_file())  # the folder itself was made

    def test_every_git_command_it_runs_has_no_optional_locks(self):
        shim = self.tmp / "shim"
        shim.mkdir()
        log = self.tmp / "git-args.log"
        real = shutil.which("git")
        (shim / "git").write_text(f'#!/bin/sh\necho "$1" >> "{log}"\nexec "{real}" "$@"\n', encoding="utf-8")
        (shim / "git").chmod(0o755)
        self.git("init", "-q")
        with unittest.mock.patch.dict(os.environ, {"PATH": str(shim) + os.pathsep + os.environ["PATH"]}):
            self.assertEqual(self.scaffold()[0], 0)
        first = log.read_text(encoding="utf-8").split("\n")[:-1]
        self.assertGreaterEqual(len(first), 4)
        self.assertEqual(set(first), {"--no-optional-locks"})


class PinTests(IndexCase):
    """`viz pin` on the two-iteration project of the page tests: it1 closed (its figures kept), it2 open and built with figures. The project is built
    once for the class (a build with figures takes seconds); every test starts from the same figures with nothing pinned."""

    @classmethod
    def setUpClass(cls):
        cls.fixture = IndexCase()
        cls.fixture.setUp()
        cls.fixture.ledgers()
        for iid, close in (("it1", True), ("it2", False)):
            write_file(cls.fixture.root / "cfg" / f"{iid}.yaml", f"c: {iid}\n")
            assert cls.fixture.viz("iter", "open", f"h {iid}", "--id", iid, "--config", f"cfg/{iid}.yaml")[0] == 0
            assert cls.fixture.build(figures=True)[0] == 0
            if close:  # built with its figures, so that closing keeps them under out/history/it1/figures/
                assert cls.fixture.viz("iter", "close", "--reason", "r")[0] == 0

    @classmethod
    def tearDownClass(cls):
        cls.fixture.doCleanups()

    def setUp(self):
        TempCase.setUp(self)
        self.root = self.fixture.root
        self.out = self.root / "viz" / "out"
        shutil.rmtree(self.out / "pinned", ignore_errors=True)
        self.addCleanup(shutil.rmtree, self.out / "pinned", True)
        self.env = unittest.mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-11T09:00:00"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def viz(self, *args):
        return call_main("--project", str(self.root), *args)

    def pinned(self, iteration: str):
        return sorted(p.name for p in (self.out / "pinned" / iteration).iterdir()) if (self.out / "pinned" / iteration).is_dir() else []

    def test_pin_copies_the_five_data_files_of_a_figure_of_the_current_build_byte_for_byte_and_no_page(self):
        code, out, err = self.viz("pin", "F2-a")
        self.assertEqual(code, 0, err)
        self.assertIn("pinned F2-a of it2: png, pdf, csv, json, txt -> viz/out/pinned/it2/", out)
        self.assertEqual(self.pinned("it2"), [f"F2-a.{e}" for e in ("csv", "json", "pdf", "png", "txt")])  # five files, no .html
        for ext in ("png", "pdf", "csv", "json", "txt"):
            self.assertEqual((self.out / "pinned" / "it2" / f"F2-a.{ext}").read_bytes(), (self.out / "figures" / f"F2-a.{ext}").read_bytes(), ext)

    def test_pin_with_an_iteration_takes_the_figure_that_iteration_kept_when_it_closed(self):
        code, out, err = self.viz("pin", "F2-a", "--iteration", "it1")
        self.assertEqual(code, 0, err)
        self.assertIn("pinned F2-a of it1: png, csv, json, txt", out)
        self.assertIn("not there, so not pinned: pdf (a closed iteration keeps the formats of history_formats in project.yaml)", out)
        kept = self.out / "history" / "it1" / "figures"
        for ext in ("png", "csv", "json", "txt"):
            self.assertEqual((self.out / "pinned" / "it1" / f"F2-a.{ext}").read_bytes(), (kept / f"F2-a.{ext}").read_bytes(), ext)
        self.assertEqual(self.pinned("it1"), ["F2-a.csv", "F2-a.json", "F2-a.png", "F2-a.txt"])

    def test_the_current_iteration_named_explicitly_comes_from_the_current_build(self):
        self.assertEqual(self.viz("pin", "F2-a", "--iteration", "it2")[0], 0)
        self.assertIn("F2-a.pdf", self.pinned("it2"))  # (the open iteration has no kept copy: the files are the build's)

    def test_a_pin_outlives_the_next_build_and_pinning_again_replaces_it(self):
        import tempfile

        with tempfile.TemporaryDirectory(prefix="vizkit-pin-") as tmp:  # on a private copy: this test builds again
            root = Path(tmp) / "proj"
            shutil.copytree(self.root, root)
            run = lambda *a: call_main("--project", str(root), *a)  # noqa: E731
            self.assertEqual(run("pin", "F2-a")[0], 0)
            first = (root / "viz" / "out" / "pinned" / "it2" / "F2-a.csv").read_bytes()
            write_file(root / "m.json", '{"a": {"value": 12.5, "unc": 0.1}, "b": {"value": 5.0, "unc": 0.1}, "w": {"value": 1.0, "unc": 0.1}}')
            self.assertEqual(run("build")[0], 0)  # the figures are drawn again with another value
            figure = (root / "viz" / "out" / "figures" / "F2-a.csv").read_bytes()
            self.assertNotEqual(figure, first)
            self.assertEqual((root / "viz" / "out" / "pinned" / "it2" / "F2-a.csv").read_bytes(), first)  # the pin is the figure of its moment
            self.assertEqual(run("pin", "F2-a")[0], 0)
            self.assertEqual((root / "viz" / "out" / "pinned" / "it2" / "F2-a.csv").read_bytes(), figure)  # until it is pinned again

    def test_the_figures_of_the_ledgers_and_the_probes_belong_to_the_iteration_of_the_current_build(self):
        code, out, err = self.viz("pin", "F4-board")
        self.assertEqual(code, 0, err)
        self.assertIn("pinned F4-board of it2:", out)

    def test_list_names_what_is_pinned_and_says_so_when_nothing_is(self):
        self.assertIn("nothing is pinned", self.viz("pin", "--list")[1])
        self.assertEqual(self.viz("pin", "F2-a")[0], 0)
        self.assertEqual(self.viz("pin", "F2-a", "--iteration", "it1")[0], 0)
        out = self.viz("pin", "--list")[1]
        self.assertRegex(out, r"it1\s+F2-a\s+png csv json txt")
        self.assertRegex(out, r"it2\s+F2-a\s+png pdf csv json txt")

    def test_it_refuses_what_it_cannot_find_and_says_where_it_looked(self):
        code, out, err = self.viz("pin", "F9-nothing")
        self.assertEqual(code, 1)
        self.assertIn("no figure 'F9-nothing' in the current build", err)
        code, out, err = self.viz("pin", "F2-a", "--iteration", "it9")
        self.assertEqual(code, 1)
        self.assertIn("neither in the current build nor kept in viz/out/history/it9/figures/ (kept for: it1)", err)
        code, out, err = self.viz("pin")
        self.assertEqual(code, 1)
        self.assertIn("needs a figure id", err)
        self.assertFalse((self.out / "pinned").exists())  # nothing was written by any of them
