import os
import shutil
import subprocess
import time
import unittest
from pathlib import Path

from common import TempCase, write_file

from vizkit import registry
from vizkit.errors import RegistryError, UsageError, ValidationError, VizError
from vizkit.project import UNVERSIONED, Project

LOCAL_FORM = """
from vizkit.registry import register_form

@register_form("{name}")
class F:
    pass
"""


def make_project(base: Path, name: str = "proj", project_yaml: str = None) -> Path:
    root = base / name
    write_file(root / "viz" / "watch.yaml", "[]\n")
    if project_yaml is not None:
        write_file(root / "viz" / "project.yaml", project_yaml)
    return root


class DiscoveryTests(TempCase):
    def test_walk_up_from_a_nested_directory(self):
        root = make_project(self.tmp)
        nested = root / "a" / "b"
        nested.mkdir(parents=True)
        self.assertEqual(Project.discover(start=str(nested)).root, root)

    def test_from_inside_the_viz_folder(self):
        root = make_project(self.tmp)
        (root / "viz" / "out").mkdir(parents=True)
        self.assertEqual(Project.discover(start=str(root / "viz" / "out")).root, root)

    def test_the_nearest_project_wins(self):
        outer = make_project(self.tmp, "outer")
        inner = make_project(outer / "sub", "inner")
        self.assertEqual(Project.discover(start=str(inner / "deeper")).root, inner)
        self.assertEqual(Project.discover(start=str(outer / "sub")).root, outer)

    def test_project_argument_overrides_the_current_directory(self):
        a = make_project(self.tmp, "a")
        b = make_project(self.tmp, "b")
        self.assertEqual(Project.discover(str(b), start=str(a)).root, b)

    def test_project_argument_without_a_watch_file_is_a_usage_error(self):
        (self.tmp / "empty").mkdir()
        with self.assertRaisesRegex(UsageError, "no viz/watch.yaml"):
            Project.discover(str(self.tmp / "empty"))

    def test_no_project_is_a_usage_error(self):
        (self.tmp / "nowhere").mkdir()
        with self.assertRaisesRegex(UsageError, "no project found"):
            Project.discover(start=str(self.tmp / "nowhere"))


class ProjectYamlTests(TempCase):
    def test_defaults_without_a_project_file(self):
        root = make_project(self.tmp, "myproj")
        p = Project(root)
        self.assertEqual(p.name, "myproj")
        self.assertEqual(p.products_root(), root)
        self.assertIsNone(p.code_paths)
        self.assertEqual(p.local_module_patterns, ["viz/local/*.py"])

    def test_fields(self):
        root = make_project(
            self.tmp,
            project_yaml="name: Demo\nproducts_root: work\ncode_paths: [gen.py]\nlocal_modules: [viz/extra/*.py]\n",
        )
        p = Project(root)
        self.assertEqual(p.name, "Demo")
        self.assertEqual(p.products_root(), root / "work")
        self.assertEqual(p.code_paths, ["gen.py"])
        self.assertEqual(p.local_module_patterns, ["viz/extra/*.py"])
        self.assertEqual(p.products_root("/somewhere/else"), Path("/somewhere/else"))

    def test_unknown_field_names_file_and_field(self):
        root = make_project(self.tmp, project_yaml="name: Demo\nproduct_root: work\n")
        with self.assertRaises(ValidationError) as cm:
            Project(root)
        message = str(cm.exception)
        self.assertIn("project.yaml", message)
        self.assertIn("product_root", message)

    def test_wrong_type(self):
        root = make_project(self.tmp, project_yaml="code_paths: gen.py\n")
        with self.assertRaisesRegex(ValidationError, "code_paths"):
            Project(root)

    def test_empty_project_file_is_fine(self):
        root = make_project(self.tmp, project_yaml="")
        self.assertEqual(Project(root).name, "proj")


class CodeDigestTests(TempCase):
    def test_code_paths_digest_follows_content_not_location(self):
        root = make_project(self.tmp, "one", project_yaml="code_paths: [gen.py, lib/*.py]\n")
        write_file(root / "gen.py", "print(1)\n")
        write_file(root / "lib" / "a.py", "A = 1\n")
        d1 = Project(root).code_digest()
        # a copy somewhere else has the same digest
        shutil.copytree(root, self.tmp / "two")
        self.assertEqual(Project(self.tmp / "two").code_digest(), d1)
        # a change of content changes it
        write_file(root / "lib" / "a.py", "A = 2\n")
        d2 = Project(root).code_digest()
        self.assertNotEqual(d1, d2)
        # a new matching file changes it
        write_file(root / "lib" / "b.py", "B = 1\n")
        self.assertNotEqual(Project(root).code_digest(), d2)

    def test_a_pattern_that_matches_nothing_is_an_error(self):
        root = make_project(self.tmp, project_yaml="code_paths: [missing.py]\n")
        with self.assertRaisesRegex(ValidationError, "matches no file"):
            Project(root).code_digest()

    def test_unversioned_outside_git(self):
        root = make_project(self.tmp)
        self.assertEqual(Project(root).code_digest(), UNVERSIONED)


def git(root, *args):
    env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=root, env=env, capture_output=True, text=True, check=True,
    ).stdout


@unittest.skipIf(shutil.which("git") is None, "git is not installed")
class DirtyTreeDigestTests(TempCase):
    """Step 1-10: without code_paths, inside a git work tree. A clean tree gives HEAD; a dirty tree gives
    HEAD-dirty-<12 hex> over ``git diff HEAD --binary`` and the untracked, not ignored files of the project directory,
    ignoring viz/ledger and viz/out."""

    def setUp(self):
        super().setUp()
        self.root = make_project(self.tmp)
        write_file(self.root / "code.py", "x = 1\n")
        write_file(self.root / "other.py", "y = 1\n")
        write_file(self.root / "data.bin", bytes(range(256)))
        write_file(self.root / ".gitignore", "scratch/\n*.log\n")
        git(self.root, "init", "-q")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "init")
        self.head = git(self.root, "rev-parse", "HEAD").strip()

    def digest(self, root=None):
        return Project(root or self.root).code_digest()

    def test_a_clean_tree_gives_head(self):
        self.assertEqual(self.digest(), self.head)

    def test_a_work_tree_without_a_commit_is_unversioned(self):
        fresh = make_project(self.tmp, "fresh")
        git(fresh, "init", "-q")
        self.assertEqual(self.digest(fresh), UNVERSIONED)

    def test_a_dirty_tree_gives_head_dirty_and_twelve_hex_digits(self):
        write_file(self.root / "code.py", "x = 2\n")
        self.assertRegex(self.digest(), rf"^{self.head}-dirty-[0-9a-f]{{12}}$")

    def test_two_different_uncommitted_edits_give_different_digests(self):
        write_file(self.root / "code.py", "x = 2\n")
        first = self.digest()
        write_file(self.root / "code.py", "x = 3\n")
        second = self.digest()
        self.assertNotEqual(first, second)
        self.assertEqual(first.split("-dirty-")[0], second.split("-dirty-")[0])  # the same HEAD

    def test_the_same_edit_gives_the_same_digest(self):
        write_file(self.root / "code.py", "x = 2\n")
        first = self.digest()
        self.assertEqual(self.digest(), first)  # stable
        git(self.root, "checkout", "--", "code.py")
        self.assertEqual(self.digest(), self.head)  # reverted: clean again
        write_file(self.root / "code.py", "x = 2\n")
        self.assertEqual(self.digest(), first)  # the same edit again
        git(self.root, "add", "code.py")
        self.assertEqual(self.digest(), first)  # staged or not does not matter: it is the difference to HEAD

    def test_edits_to_different_files_are_different_edits(self):
        write_file(self.root / "code.py", "x = 2\n")
        a = self.digest()
        git(self.root, "checkout", "--", "code.py")
        write_file(self.root / "other.py", "x = 2\n")
        self.assertNotEqual(self.digest(), a)

    def test_deleting_a_tracked_file_and_editing_a_binary_file_count(self):
        (self.root / "other.py").unlink()
        deleted = self.digest()
        self.assertRegex(deleted, r"-dirty-")
        git(self.root, "checkout", "--", "other.py")
        write_file(self.root / "data.bin", bytes(range(255, -1, -1)))
        binary = self.digest()
        self.assertRegex(binary, r"-dirty-")
        self.assertNotEqual(binary, deleted)
        write_file(self.root / "data.bin", bytes(range(256)))  # back to the committed bytes
        self.assertEqual(self.digest(), self.head)

    def test_the_tools_own_directories_do_not_change_the_digest(self):
        write_file(self.root / "viz" / "ledger" / "iterations.yaml", "[]\n")
        write_file(self.root / "viz" / "out" / "SCORECARD.md", "x\n")
        write_file(self.root / "viz" / "out" / "snapshots" / "it1.json", "{}\n")
        self.assertEqual(self.digest(), self.head)
        # also when they are tracked and modified
        git(self.root, "add", "-f", "viz/ledger/iterations.yaml", "viz/out/SCORECARD.md")
        git(self.root, "commit", "-q", "-m", "ledger")
        head = git(self.root, "rev-parse", "HEAD").strip()
        write_file(self.root / "viz" / "ledger" / "iterations.yaml", "- changed: true\n")
        write_file(self.root / "viz" / "out" / "SCORECARD.md", "y\n")
        self.assertEqual(self.digest(), head)
        # but the rest of viz/ (watch.yaml, local modules) is code and does count
        write_file(self.root / "viz" / "watch.yaml", "- id: new\n")
        self.assertRegex(self.digest(), r"-dirty-")

    def test_a_new_untracked_file_changes_it(self):
        write_file(self.root / "new.py", "z = 1\n")
        first = self.digest()
        self.assertRegex(first, rf"^{self.head}-dirty-[0-9a-f]{{12}}$")
        write_file(self.root / "new.py", "z = 2\n")  # its content matters
        second = self.digest()
        self.assertNotEqual(first, second)
        (self.root / "new.py").rename(self.root / "renamed.py")  # and its name
        self.assertNotEqual(self.digest(), second)
        (self.root / "renamed.py").unlink()
        self.assertEqual(self.digest(), self.head)

    def test_the_same_untracked_file_gives_the_same_digest(self):
        write_file(self.root / "new.py", "z = 1\n")
        first = self.digest()
        (self.root / "new.py").unlink()
        write_file(self.root / "new.py", "z = 1\n")  # rewritten: new mtime, same content
        self.assertEqual(self.digest(), first)

    def test_ignored_files_do_not_count(self):
        write_file(self.root / "scratch" / "big.dat", "ignored\n")
        write_file(self.root / "run.log", "ignored\n")
        self.assertEqual(self.digest(), self.head)

    def test_untracked_files_in_a_subdirectory_and_nested_empty_directories(self):
        write_file(self.root / "pkg" / "mod.py", "a = 1\n")
        (self.root / "emptydir").mkdir()  # git does not see an empty directory
        d = self.digest()
        self.assertRegex(d, r"-dirty-")
        write_file(self.root / "pkg" / "mod.py", "a = 2\n")
        self.assertNotEqual(self.digest(), d)

    def test_an_untracked_symlink_counts_by_its_target(self):
        (self.root / "link").symlink_to("code.py")
        a = self.digest()
        (self.root / "link").unlink()
        (self.root / "link").symlink_to("other.py")
        self.assertNotEqual(self.digest(), a)

    def test_changes_outside_the_project_directory_do_not_count(self):
        repo = self.tmp / "repo"
        root = make_project(repo, "proj")
        write_file(repo / "other.txt", "a\n")
        write_file(root / "code.py", "x = 1\n")
        git(repo, "init", "-q")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "init")
        head = git(repo, "rev-parse", "HEAD").strip()
        write_file(repo / "other.txt", "changed\n")
        write_file(repo / "new_outside.txt", "new\n")
        self.assertEqual(self.digest(root), head)
        write_file(root / "code.py", "x = 2\n")  # inside it does
        self.assertRegex(self.digest(root), r"-dirty-")

    def test_digests_of_the_same_edit_in_two_clones_differ_only_by_head(self):
        # the dirty part depends on the content of the change, not on where the repository lives
        clone = self.tmp / "clone"
        subprocess.run(["git", "clone", "-q", str(self.root), str(clone)], check=True, capture_output=True)
        write_file(self.root / "code.py", "x = 9\n")
        write_file(clone / "code.py", "x = 9\n")
        a, b = self.digest(), self.digest(clone)
        self.assertEqual(a.split("-dirty-")[1], b.split("-dirty-")[1])


@unittest.skipIf(shutil.which("git") is None, "git is not installed")
class IndexCopyTimestampTests(TempCase):
    """Step 5-7 (C41): the throw-away copy of ``.git/index`` that the digest works on keeps the real index's mtime. git decides which entries are
    racily clean (stamped in the second the index was written, so that a later same-size edit in that second leaves size and mtime unchanged) by
    the index file's mtime: a copy with a new mtime makes git trust a stat that it must not trust, and the digest of a dirty tree is the clean HEAD."""

    def setUp(self):
        super().setUp()
        self.root = make_project(self.tmp)
        write_file(self.root / "code.py", "x = 1\n")
        git(self.root, "init", "-q")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "init")
        self.head = git(self.root, "rev-parse", "HEAD").strip()

    @staticmethod
    def start_of_a_second():
        """Sleep until just after a whole second, so that the few git commands that follow stay inside it."""
        time.sleep(1.0 - (time.time() % 1.0) + 0.02)

    def test_a_same_size_edit_in_the_second_of_a_checkout_is_seen_by_a_digest_a_second_later_C41(self):
        code, index = self.root / "code.py", self.root / ".git" / "index"
        write_file(code, "x = 2\n")  # 1. a dirty file: the digest of this edit is what the same edit must give again
        dirty = Project(self.root).code_digest()
        self.assertRegex(dirty, rf"^{self.head}-dirty-[0-9a-f]{{12}}$")
        for _ in range(8):
            self.start_of_a_second()
            git(self.root, "checkout", "--", "code.py")  # 2. restored: git restamps the entry and rewrites the index in this second
            write_file(code, "x = 2\n")  # 3. the same-size edit, in the same second
            if int(code.stat().st_mtime) == int(code.stat().st_ctime) == int(index.stat().st_mtime):
                break
        else:
            self.skipTest("the checkout and the edit did not fit in one second: the machine is too busy for this test (the next one does not depend on the clock)")
        time.sleep(1.1)  # 4. the digest runs in a later second, so a copy made then is newer than the entry
        self.assertEqual(Project(self.root).code_digest(), dirty)  # the clean HEAD here is the defect

    def test_the_index_copy_has_the_bytes_and_the_mtime_of_the_real_index_and_the_index_is_left_alone_C41(self):
        real = self.root / ".git" / "index"
        st = real.stat()
        os.utime(real, ns=(st.st_atime_ns, 1_700_000_000_123_456_789))  # a stamp that is neither now nor a whole second
        before = (real.read_bytes(), real.stat().st_mtime_ns)
        project = Project(self.root)
        with project._index_copy():
            copy = Path(project._git_index)
            self.assertNotEqual(copy, real)
            self.assertEqual(copy.read_bytes(), before[0])
            self.assertEqual(copy.stat().st_mtime_ns, before[1])
        self.assertEqual((real.read_bytes(), real.stat().st_mtime_ns), before)  # as found, with its mtime (C28)


PRODUCTS_YAML = """\
- {id: result, stage: fit, role: product, path: out.json, format: json}
- {id: skim, stage: selection, role: product, path: "skims/*.csv", many: true, format: csv}
"""


@unittest.skipIf(shutil.which("git") is None, "git is not installed")
class ProductsAreNotCodeTests(TempCase):
    """Step 2-0 (C1): the digest of uncommitted work leaves out the products root (when it is a strict subdirectory of the
    project root) and every file that a path in products.yaml matches, so regenerating products changes nothing."""

    def make(self, project_yaml="products_root: work\n", name="proj"):
        root = make_project(self.tmp, name, project_yaml)
        write_file(root / "viz" / "products.yaml", PRODUCTS_YAML)
        write_file(root / "code.py", "x = 1\n")
        write_file(root / "work" / "out.json", '{"v": 1}\n')
        write_file(root / "work" / "skims" / "a.csv", "x\n1\n")
        git(root, "init", "-q")
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "init")
        return root, git(root, "rev-parse", "HEAD").strip()

    def test_regenerated_products_change_neither_the_clean_nor_the_dirty_digest(self):
        root, head = self.make()
        write_file(root / "work" / "out.json", '{"v": 2}\n')  # tracked and regenerated
        write_file(root / "work" / "skims" / "b.csv", "x\n2\n")  # new and untracked
        write_file(root / "work" / "other" / "scratch.txt", "untracked\n")
        self.assertEqual(Project(root).code_digest(), head)  # clean: only products moved
        write_file(root / "code.py", "x = 2\n")
        dirty = Project(root).code_digest()
        self.assertRegex(dirty, rf"^{head}-dirty-[0-9a-f]{{12}}$")
        write_file(root / "work" / "out.json", '{"v": 3}\n')
        write_file(root / "work" / "skims" / "c.csv", "x\n3\n")
        write_file(root / "work" / "other" / "scratch.txt", "regenerated\n")
        self.assertEqual(Project(root).code_digest(), dirty)  # regenerated again: the same digest

    def test_a_changed_tracked_code_file_still_changes_the_digest(self):
        root, head = self.make()
        write_file(root / "code.py", "x = 2\n")
        first = Project(root).code_digest()
        write_file(root / "code.py", "x = 3\n")
        second = Project(root).code_digest()
        self.assertNotEqual(first, second)
        self.assertRegex(first, r"-dirty-")
        write_file(root / "newcode.py", "z = 1\n")  # a new untracked source file outside the products root counts too
        self.assertNotEqual(Project(root).code_digest(), second)

    def test_a_product_outside_the_products_root_is_excluded_by_its_path(self):
        root, head = self.make(project_yaml="name: p\n")  # products_root defaults to the project root itself
        write_file(root / "out.json", '{"v": 9}\n')  # the registered path, now untracked
        write_file(root / "skims" / "z.csv", "x\n9\n")  # matched by the glob
        self.assertEqual(Project(root).code_digest(), head)
        write_file(root / "skims" / "notes.txt", "not a product\n")  # not matched: it is code-like and counts
        self.assertRegex(Project(root).code_digest(), r"-dirty-")

    def test_the_products_root_equal_to_the_project_root_is_not_excluded_as_a_whole(self):
        root, head = self.make(project_yaml="products_root: .\n")
        write_file(root / "script.sh", "echo hi\n")
        self.assertRegex(Project(root).code_digest(), r"-dirty-")

    def test_a_products_root_outside_the_project_directory_is_harmless(self):
        root, head = self.make(project_yaml="products_root: ../elsewhere\n")
        write_file(root / "code.py", "x = 5\n")
        self.assertRegex(Project(root).code_digest(), rf"^{head}-dirty-")

    def test_the_excludes_name_the_root_and_each_registered_path(self):
        root, _ = self.make()
        specs = Project(root).digest_excludes()
        self.assertEqual(specs[:2], [":(exclude)viz/ledger", ":(exclude)viz/out"])
        self.assertIn(":(exclude,literal)work", specs)
        self.assertIn(":(exclude,literal)work/out.json", specs)
        self.assertIn(":(exclude,glob)work/skims/*.csv", specs)

    def test_a_project_without_products_is_unaffected(self):
        root = make_project(self.tmp, "bare")
        write_file(root / "code.py", "x = 1\n")
        git(root, "init", "-q")
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "init")
        head = git(root, "rev-parse", "HEAD").strip()
        self.assertEqual(Project(root).code_digest(), head)
        write_file(root / "code.py", "x = 2\n")
        self.assertRegex(Project(root).code_digest(), r"-dirty-")


class LocalModuleTests(TempCase):
    def tearDown(self):
        registry._BUILTIN["form"].pop("__fake__", None)

    def test_local_modules_register_in_the_project_scope(self):
        root = make_project(self.tmp)
        write_file(root / "viz" / "local" / "a.py", LOCAL_FORM.format(name="localform"))
        p = Project(root).load()
        self.assertEqual(p.form("localform").name, "localform")
        with self.assertRaises(RegistryError):
            registry.get_form("localform")  # not visible without the scope

    def test_two_projects_may_define_the_same_local_name(self):
        a = make_project(self.tmp, "a")
        b = make_project(self.tmp, "b")
        for r in (a, b):
            write_file(r / "viz" / "local" / "f.py", LOCAL_FORM.format(name="shared"))
        pa, pb = Project(a).load(), Project(b).load()
        self.assertIsNot(pa.form("shared"), pb.form("shared"))

    def test_loading_the_same_project_twice_is_fine(self):
        root = make_project(self.tmp)
        write_file(root / "viz" / "local" / "a.py", LOCAL_FORM.format(name="again"))
        Project(root).load()
        Project(root).load()

    def test_a_local_name_cannot_shadow_a_builtin(self):
        registry._BUILTIN["form"]["__fake__"] = object()
        root = make_project(self.tmp)
        write_file(root / "viz" / "local" / "a.py", LOCAL_FORM.format(name="__fake__"))
        with self.assertRaisesRegex(VizError, "already registered"):
            Project(root).load()

    def test_a_broken_module_names_the_file(self):
        root = make_project(self.tmp)
        write_file(root / "viz" / "local" / "bad.py", "raise RuntimeError('boom')\n")
        with self.assertRaisesRegex(VizError, r"bad\.py.*boom"):
            Project(root).load()

    def test_two_modules_with_the_same_registration_clash(self):
        root = make_project(self.tmp)
        write_file(root / "viz" / "local" / "a.py", LOCAL_FORM.format(name="dup"))
        write_file(root / "viz" / "local" / "b.py", LOCAL_FORM.format(name="dup"))
        with self.assertRaisesRegex(VizError, "already registered"):
            Project(root).load()

    def test_modules_are_found_by_the_configured_patterns(self):
        root = make_project(self.tmp, project_yaml="local_modules: [custom/*.py]\n")
        write_file(root / "viz" / "local" / "ignored.py", "raise RuntimeError('must not be imported')\n")
        write_file(root / "custom" / "m.py", LOCAL_FORM.format(name="fromcustom"))
        self.assertEqual(Project(root).load().form("fromcustom").name, "fromcustom")

    def test_no_local_folder_is_fine(self):
        root = make_project(self.tmp)
        self.assertEqual(Project(root).local_module_paths(), [])
        Project(root).load()


if __name__ == "__main__":
    unittest.main()
