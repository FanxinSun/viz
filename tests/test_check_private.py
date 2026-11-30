"""Tests of tools/check_private.py and tools/install-git-hooks.sh.

Every pattern here is a made-up word (SECRETWORD, OTHERWORD). Every file lives
in a temporary folder, and HOME, VIZ_CONFIG_DIR and XDG_CONFIG_HOME are set per
test, so nothing under the real ~/.config is read or written.
"""

import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECKER = ROOT / "tools" / "check_private.py"
INSTALLER = ROOT / "tools" / "install-git-hooks.sh"
PY = "/usr/bin/python3"
WORD = "SECRETWORD"
ZERO = "0" * 40


class Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(prefix="viz-test-cp.")
        self.addCleanup(self._td.cleanup)
        self.tmp = Path(self._td.name)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.cfg = self.tmp / "cfg"
        self.cfg.mkdir()
        (self.cfg / "private-patterns.txt").write_text(WORD + "\n")
        self.pat = self.tmp / "patterns.txt"
        self.pat.write_text(WORD + "\n")

    def env(self, **extra):
        e = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(self.home),
             "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "LC_ALL": "C.UTF-8"}
        e.update(extra)
        return e

    def run_checker(self, *args, stdin=None, env=None):
        p = subprocess.run([PY, "-I", str(CHECKER)] + [str(a) for a in args],
                           input=stdin, capture_output=True, text=True,
                           env=env if env is not None else self.env(), cwd=str(self.tmp))
        return p

    def write(self, rel, text, base=None):
        f = (base or self.tmp) / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
        return f


class TestMessage(Base):
    def test_finding_with_line_and_summary(self):
        f = self.write("msg.txt", "subject\nbody has %s inside\nlast\n" % WORD)
        p = self.run_checker("--patterns", self.pat, "--message", f)
        self.assertEqual(p.returncode, 1)
        lines = p.stdout.split("\n")
        self.assertEqual(lines[0], "%s:2: matches %s" % (f, WORD))
        self.assertEqual(lines[1], "checked 1 file(s), 3 line(s), 0 binary not read: 1 finding(s)")

    def test_clean_message(self):
        f = self.write("msg.txt", "subject\nbody\n")
        p = self.run_checker("--patterns", self.pat, "--message", f)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout, "checked 1 file(s), 2 line(s), 0 binary not read: 0 finding(s)\n")

    def test_lines_are_newline_numbers_not_formfeed_numbers(self):
        f = self.write("msg.txt", "a\x0cb %s\nsecond\n" % WORD)
        p = self.run_checker("--patterns", self.pat, "--message", f)
        self.assertEqual(p.returncode, 1)
        self.assertIn("%s:1: matches" % f, p.stdout)

    def test_two_patterns_on_one_line_are_two_findings(self):
        self.pat.write_text("%s\nOTHERWORD\n" % WORD)
        f = self.write("msg.txt", "%s and OTHERWORD\n" % WORD)
        p = self.run_checker("--patterns", self.pat, "--message", f)
        self.assertEqual(p.returncode, 1)
        self.assertIn(":1: matches SECRETWORD", p.stdout)
        self.assertIn(":1: matches OTHERWORD", p.stdout)
        self.assertTrue(p.stdout.endswith("2 finding(s)\n"))


DIFF = """diff --git a/vizkit/a.py b/vizkit/a.py
index 1111111..2222222 100644
--- a/vizkit/a.py
+++ b/vizkit/a.py
@@ -1,2 +1,3 @@
 keep
-SECRETWORD removed line
+clean added line
+added SECRETWORD here
 SECRETWORD in a context line
diff --git a/docs/b.md b/docs/b.md
new file mode 100644
--- /dev/null
+++ b/docs/b.md
@@ -0,0 +1,2 @@
+first
+second SECRETWORD
\\ No newline at end of file
"""


class TestDiff(Base):
    def test_only_added_lines_with_file_and_new_line_number(self):
        p = self.run_checker("--patterns", self.pat, "--diff", stdin=DIFF)
        self.assertEqual(p.returncode, 1)
        out = p.stdout.split("\n")
        self.assertEqual(out[0], "vizkit/a.py:3: matches SECRETWORD")
        self.assertEqual(out[1], "docs/b.md:2: matches SECRETWORD")
        self.assertEqual(out[2], "checked 2 file(s), 4 line(s), 0 binary not read: 2 finding(s)")

    def test_removed_and_context_lines_are_not_findings(self):
        d = DIFF.replace("+added SECRETWORD here", "+added fine").replace("+second SECRETWORD", "+second")
        p = self.run_checker("--patterns", self.pat, "--diff", stdin=d)
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertTrue(p.stdout.endswith("0 finding(s)\n"))

    def test_added_line_that_begins_with_plus_plus_is_checked(self):
        d = ("diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ -0,0 +1,1 @@\n+++%s\n" % WORD)
        p = self.run_checker("--patterns", self.pat, "--diff", stdin=d)
        self.assertEqual(p.returncode, 1)
        self.assertIn("x:1: matches %s" % WORD, p.stdout)

    def test_plus_line_outside_a_hunk_is_checked_by_the_plain_rule(self):
        p = self.run_checker("--patterns", self.pat, "--diff", stdin="+%s\n+++ b/y\n" % WORD)
        self.assertEqual(p.returncode, 1)
        self.assertIn("matches %s" % WORD, p.stdout)

    def test_unified_zero_hunk_without_counts(self):
        d = "--- a/z\n+++ b/z\n@@ -4 +4 @@\n-old\n+new %s\n" % WORD
        p = self.run_checker("--patterns", self.pat, "--diff", stdin=d)
        self.assertEqual(p.returncode, 1)
        self.assertIn("z:4: matches", p.stdout)

    def test_file_name_of_a_header_is_checked(self):
        d = "diff --git a/docs/%s.md b/docs/%s.md\nnew file mode 100644\n--- /dev/null\n+++ b/docs/%s.md\n@@ -0,0 +1 @@\n+clean line\n" % (WORD, WORD, WORD)
        p = self.run_checker("--patterns", self.pat, "--diff", stdin=d)
        self.assertEqual(p.returncode, 1)
        self.assertEqual(p.stdout.split("\n")[0], "docs/%s.md:0: matches %s" % (WORD, WORD))

    def test_clean_file_name_is_not_a_finding(self):
        d = "diff --git a/docs/ok.md b/docs/ok.md\n--- /dev/null\n+++ b/docs/ok.md\n@@ -0,0 +1 @@\n+clean line\n"
        p = self.run_checker("--patterns", self.pat, "--diff", stdin=d)
        self.assertEqual(p.returncode, 0, p.stdout)

    def test_a_deleted_file_name_is_not_checked(self):
        d = "diff --git a/old_%s.md b/old_%s.md\ndeleted file mode 100644\n--- a/old_%s.md\n+++ /dev/null\n@@ -1 +0,0 @@\n-gone\n" % (WORD, WORD, WORD)
        p = self.run_checker("--patterns", self.pat, "--diff", stdin=d)
        self.assertEqual(p.returncode, 0, p.stdout)

    def test_rename_to_is_checked_and_rename_from_is_not(self):
        d = "diff --git a/%s.md b/new.md\nsimilarity index 100%%\nrename from %s.md\nrename to new.md\n" % (WORD, WORD)
        self.assertEqual(self.run_checker("--patterns", self.pat, "--diff", stdin=d).returncode, 0)
        d = "diff --git a/old.md b/%s.md\nsimilarity index 100%%\nrename from old.md\nrename to %s.md\n" % (WORD, WORD)
        p = self.run_checker("--patterns", self.pat, "--diff", stdin=d)
        self.assertEqual(p.returncode, 1)
        self.assertIn("%s.md:0: matches %s" % (WORD, WORD), p.stdout)

    def test_binary_file_name_is_checked(self):
        d = "diff --git a/img/%s.png b/img/%s.png\nnew file mode 100644\nBinary files /dev/null and b/img/%s.png differ\n" % (WORD, WORD, WORD)
        p = self.run_checker("--patterns", self.pat, "--diff", stdin=d)
        self.assertEqual(p.returncode, 1)
        self.assertIn("img/%s.png:0: matches" % WORD, p.stdout)
        d = "diff --git a/img/ok.png b/img/ok.png\nnew file mode 100644\nBinary files /dev/null and b/img/ok.png differ\n"
        self.assertEqual(self.run_checker("--patterns", self.pat, "--diff", stdin=d).returncode, 0)

    def test_empty_diff(self):
        p = self.run_checker("--patterns", self.pat, "--diff", stdin="")
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout, "checked 0 file(s), 0 line(s), 0 binary not read: 0 finding(s)\n")


def have(cmd):
    return shutil.which(cmd) is not None


class TestTree(Base):
    def setUp(self):
        super().setUp()
        self.tree = self.tmp / "tree"
        self.tree.mkdir()

    def check(self, **kw):
        return self.run_checker("--patterns", self.pat, "--tree", self.tree, **kw)

    def test_clean_tree(self):
        self.write("a/b.txt", "fine\nalso fine\n", self.tree)
        p = self.check()
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout, "checked 1 file(s), 2 line(s), 0 binary not read: 0 finding(s)\n")

    def test_finding_in_content_with_line_number(self):
        self.write("a/b.txt", "one\ntwo %s\n" % WORD, self.tree)
        p = self.check()
        self.assertEqual(p.returncode, 1)
        self.assertEqual(p.stdout.split("\n")[0], "a/b.txt:2: matches %s" % WORD)

    def test_finding_in_a_file_name_and_a_folder_name(self):
        self.write("notes_%s.txt" % WORD, "clean\n", self.tree)
        self.write("%s_dir/ok.txt" % WORD, "clean\n", self.tree)
        p = self.check()
        self.assertEqual(p.returncode, 1)
        self.assertIn("notes_%s.txt:0: matches %s" % (WORD, WORD), p.stdout)
        self.assertIn("%s_dir/ok.txt:0: matches %s" % (WORD, WORD), p.stdout)

    def test_dot_git_is_skipped(self):
        self.write(".git/config", "%s\n" % WORD, self.tree)
        self.write(".git/objects/%s" % WORD, "x\n", self.tree)
        self.write("ok.txt", "fine\n", self.tree)
        p = self.check()
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn("checked 1 file(s)", p.stdout)

    def test_binary_is_counted_and_not_read(self):
        (self.tree / "blob.bin").write_bytes(b"\x00\x01" + WORD.encode() + b"\n")
        p = self.check()
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertEqual(p.stdout, "checked 1 file(s), 0 line(s), 1 binary not read: 0 finding(s)\n")

    def test_nul_after_the_first_8192_bytes_is_still_text(self):
        (self.tree / "late.txt").write_bytes(b"a" * 9000 + b"\x00" + WORD.encode() + b"\n")
        p = self.check()
        self.assertEqual(p.returncode, 1)
        self.assertIn("late.txt:1: matches", p.stdout)

    def test_symlink_target_is_checked_and_not_followed(self):
        os.symlink("/somewhere/%s/file" % WORD, str(self.tree / "link"))
        p = self.check()
        self.assertEqual(p.returncode, 1)
        self.assertIn("link:1: matches %s" % WORD, p.stdout)

    def _pdf(self, name, body):
        if not have("xelatex"):
            self.skipTest("xelatex is not installed: the PDF case was not run")
        work = self.tmp / "tex"
        work.mkdir(exist_ok=True)
        (work / "doc.tex").write_text("\\documentclass{article}\\begin{document}%s\\end{document}\n" % body)
        p = subprocess.run(["xelatex", "-interaction=nonstopmode", "-halt-on-error", "doc.tex"],
                           cwd=str(work), capture_output=True, text=True, env=self.env())
        self.assertEqual(p.returncode, 0, p.stdout[-500:])
        shutil.copy(str(work / "doc.pdf"), str(self.tree / name))

    def test_pdf_text_is_checked(self):
        if not have("pdftotext"):
            self.skipTest("pdftotext is not installed")
        self._pdf("with.pdf", "Plain words and %s here." % WORD)
        p = self.check()
        self.assertEqual(p.returncode, 1)
        self.assertRegex(p.stdout, r"with\.pdf:\d+: matches %s" % WORD)

    def test_clean_pdf_passes(self):
        if not have("pdftotext"):
            self.skipTest("pdftotext is not installed")
        self._pdf("clean.pdf", "Plain words only.")
        p = self.check()
        self.assertEqual(p.returncode, 0, p.stdout)

    def _pdf_titled(self, name, title):
        if not have("xelatex"):
            self.skipTest("xelatex is not installed: the PDF case was not run")
        work = self.tmp / "tex2"
        work.mkdir(exist_ok=True)
        (work / "doc.tex").write_text("\\documentclass{article}\\usepackage{hyperref}\\hypersetup{pdftitle={%s},pdfauthor={An Author}}"
                                      "\\begin{document}Plain words only.\\end{document}\n" % title)
        p = subprocess.run(["xelatex", "-interaction=nonstopmode", "-halt-on-error", "doc.tex"],
                           cwd=str(work), capture_output=True, text=True, env=self.env())
        self.assertEqual(p.returncode, 0, p.stdout[-500:])
        shutil.copy(str(work / "doc.pdf"), str(self.tree / name))

    def test_pdf_document_information_is_checked(self):
        if not have("pdfinfo"):
            self.skipTest("pdfinfo is not installed")
        self._pdf_titled("titled.pdf", "A title with %s" % WORD)
        p = self.check()
        self.assertEqual(p.returncode, 1)
        self.assertRegex(p.stdout, r"titled\.pdf:\d+: matches %s" % WORD)

    def test_pdf_with_clean_information_passes(self):
        if not have("pdfinfo"):
            self.skipTest("pdfinfo is not installed")
        self._pdf_titled("titled.pdf", "A clean title")
        p = self.check()
        self.assertEqual(p.returncode, 0, p.stdout)

    def test_missing_pdfinfo_alone_is_a_finding(self):
        if not have("pdftotext"):
            self.skipTest("pdftotext is not installed")
        self._pdf("plain.pdf", "Plain words only.")
        only = self.tmp / "onlytotext"
        only.mkdir()
        os.symlink(shutil.which("pdftotext"), str(only / "pdftotext"))
        p = self.check(env=self.env(PATH=str(only)))
        self.assertEqual(p.returncode, 1)
        self.assertIn("plain.pdf:0: pdfinfo is not available", p.stdout)
        self.assertNotIn("pdftotext", p.stdout)

    def test_failing_pdfinfo_is_a_finding(self):
        if not have("pdfinfo"):
            self.skipTest("pdfinfo is not installed")
        (self.tree / "broken.pdf").write_bytes(b"this is not a pdf\n")
        p = self.check()
        self.assertIn("broken.pdf:0: pdfinfo failed", p.stdout)

    def test_broken_pdf_is_a_finding(self):
        if not have("pdftotext"):
            self.skipTest("pdftotext is not installed")
        (self.tree / "broken.pdf").write_bytes(b"this is not a pdf\n")
        p = self.check()
        self.assertEqual(p.returncode, 1)
        self.assertIn("broken.pdf:0: pdftotext failed", p.stdout)

    def test_missing_pdftotext_is_a_finding(self):
        (self.tree / "any.pdf").write_bytes(b"%PDF-1.4\n")
        empty = self.tmp / "emptybin"
        empty.mkdir()
        p = self.check(env=self.env(PATH=str(empty)))
        self.assertEqual(p.returncode, 1)
        self.assertIn("any.pdf:0: pdftotext is not available", p.stdout)

    def test_tree_that_is_not_a_folder(self):
        p = self.run_checker("--patterns", self.pat, "--tree", self.tmp / "nope")
        self.assertEqual(p.returncode, 2)


class TestPatternsAndUsage(Base):
    def setUp(self):
        super().setUp()
        self.msg = self.write("msg.txt", "has %s\n" % WORD)

    def test_missing_patterns_file_exits_0_with_the_stated_line(self):
        gone = self.tmp / "gone.txt"
        p = self.run_checker("--patterns", gone, "--message", self.msg)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout, "check_private: no patterns file at %s: nothing is checked\n" % gone)

    def test_missing_patterns_file_exits_2_when_required(self):
        gone = self.tmp / "gone.txt"
        p = self.run_checker("--patterns", gone, "--require-patterns", "--message", self.msg)
        self.assertEqual(p.returncode, 2)
        self.assertIn("no patterns file at %s" % gone, p.stderr)

    def test_comments_and_blank_lines_are_skipped(self):
        self.pat.write_text("# OTHERWORD would match\n\n   \n%s\n" % WORD)
        m2 = self.write("m2.txt", "OTHERWORD only\n")
        p = self.run_checker("--patterns", self.pat, "--message", m2)
        self.assertEqual(p.returncode, 0, p.stdout)
        p = self.run_checker("--patterns", self.pat, "--message", self.msg)
        self.assertEqual(p.returncode, 1)

    def test_patterns_are_regular_expressions(self):
        self.pat.write_text(r"SECRET\w+D" + "\n")
        p = self.run_checker("--patterns", self.pat, "--message", self.msg)
        self.assertEqual(p.returncode, 1)
        self.assertIn("matches SECRET\\w+D", p.stdout)

    def test_bad_regular_expression_is_a_usage_error(self):
        self.pat.write_text("(unclosed\n")
        p = self.run_checker("--patterns", self.pat, "--message", self.msg)
        self.assertEqual(p.returncode, 2)

    def test_a_patterns_file_with_no_pattern(self):
        self.pat.write_text("# only a comment\n")
        p = self.run_checker("--patterns", self.pat, "--message", self.msg)
        self.assertEqual(p.returncode, 0)
        p = self.run_checker("--patterns", self.pat, "--require-patterns", "--message", self.msg)
        self.assertEqual(p.returncode, 2)

    def test_default_location_viz_config_dir(self):
        p = self.run_checker("--message", self.msg, env=self.env(VIZ_CONFIG_DIR=str(self.cfg)))
        self.assertEqual(p.returncode, 1)

    def test_default_location_xdg_config_home(self):
        xdg = self.tmp / "xdg"
        (xdg / "viz").mkdir(parents=True)
        (xdg / "viz" / "private-patterns.txt").write_text(WORD + "\n")
        p = self.run_checker("--message", self.msg, env=self.env(XDG_CONFIG_HOME=str(xdg)))
        self.assertEqual(p.returncode, 1)

    def test_default_location_home_dot_config(self):
        d = self.home / ".config" / "viz"
        d.mkdir(parents=True)
        (d / "private-patterns.txt").write_text(WORD + "\n")
        p = self.run_checker("--message", self.msg)
        self.assertEqual(p.returncode, 1)

    def test_viz_config_dir_wins_over_xdg(self):
        xdg = self.tmp / "xdg"
        (xdg / "viz").mkdir(parents=True)
        (xdg / "viz" / "private-patterns.txt").write_text("NOTTHISONE\n")
        p = self.run_checker("--message", self.msg,
                             env=self.env(VIZ_CONFIG_DIR=str(self.cfg), XDG_CONFIG_HOME=str(xdg)))
        self.assertEqual(p.returncode, 1)
        self.assertIn("matches %s" % WORD, p.stdout)

    def test_no_default_file_means_nothing_is_checked(self):
        p = self.run_checker("--message", self.msg)
        self.assertEqual(p.returncode, 0)
        self.assertIn("nothing is checked", p.stdout)
        p = self.run_checker("--require-patterns", "--message", self.msg)
        self.assertEqual(p.returncode, 2)

    def test_exactly_one_mode(self):
        self.assertEqual(self.run_checker("--patterns", self.pat).returncode, 2)
        self.assertEqual(self.run_checker("--patterns", self.pat, "--diff", "--message", self.msg, stdin="").returncode, 2)
        self.assertEqual(self.run_checker("--patterns", self.pat, "--tree", self.tmp, "--message", self.msg).returncode, 2)


def git_env(base_env):
    e = dict(base_env)
    e.update({"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "t@example.invalid",
              "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "t@example.invalid"})
    return e


class TestHooks(Base):
    def setUp(self):
        super().setUp()
        self.repo = self.tmp / "toy"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        (self.repo / "tools").mkdir()
        shutil.copy(str(CHECKER), str(self.repo / "tools" / "check_private.py"))
        shutil.copy(str(INSTALLER), str(self.repo / "tools" / "install-git-hooks.sh"))
        self.envv = git_env(self.env(VIZ_CONFIG_DIR=str(self.cfg)))

    def git(self, *args, repo=None, env=None, check=True):
        p = subprocess.run(["git"] + list(args), cwd=str(repo or self.repo), capture_output=True, text=True,
                           env=env or getattr(self, "envv", None) or git_env(self.env()))
        if check and p.returncode != 0:
            self.fail("git %s failed: %s%s" % (" ".join(args), p.stdout, p.stderr))
        return p

    def install(self, repo=None):
        return subprocess.run(["bash", str(INSTALLER)], cwd=str(repo or self.repo), capture_output=True,
                              text=True, env=self.envv)

    def commit(self, name, text, msg, *extra):
        self.write(name, text, self.repo)
        self.git("add", "-A")
        return self.git("commit", "-q", "-m", msg, *extra, check=False)

    def head(self, repo=None):
        return self.git("rev-parse", "HEAD", repo=repo).stdout.strip()

    def test_install_writes_two_executable_hooks_and_is_repeatable(self):
        p = self.install()
        self.assertEqual(p.returncode, 0, p.stderr)
        hooks = self.repo / ".git" / "hooks"
        for h in ("commit-msg", "pre-push"):
            f = hooks / h
            self.assertTrue(f.is_file(), h)
            self.assertTrue(f.stat().st_mode & stat.S_IXUSR, h)
            self.assertIn("# viz check_private hook\n", f.read_text())
        self.assertEqual(self.install().returncode, 0)
        self.assertFalse(list(hooks.glob("*.partial")))

    def test_install_refuses_to_overwrite_a_hook_it_did_not_write(self):
        hooks = self.repo / ".git" / "hooks"
        (hooks / "pre-push").write_text("#!/bin/sh\necho mine\n")
        p = self.install()
        self.assertEqual(p.returncode, 1)
        self.assertIn("not overwritten", p.stderr)
        self.assertEqual((hooks / "pre-push").read_text(), "#!/bin/sh\necho mine\n")
        self.assertFalse((hooks / "commit-msg").exists(), "nothing is installed when one hook is foreign")

    def test_install_outside_a_checkout_fails(self):
        out = self.tmp / "plain"
        out.mkdir()
        p = subprocess.run(["bash", str(INSTALLER)], cwd=str(out), capture_output=True, text=True,
                           env=dict(self.envv, GIT_CEILING_DIRECTORIES=str(self.tmp)))
        self.assertEqual(p.returncode, 2)

    def test_install_refuses_arguments(self):
        p = subprocess.run(["bash", str(INSTALLER), "x"], cwd=str(self.repo), capture_output=True, text=True, env=self.envv)
        self.assertEqual(p.returncode, 2)

    def test_commit_msg_refuses_the_word_and_passes_a_clean_message(self):
        self.install()
        first = self.commit("a.txt", "a\n", "clean first")
        self.assertEqual(first.returncode, 0, first.stderr)
        before = self.head()
        bad = self.commit("b.txt", "b\n", "message with %s inside" % WORD)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("matches %s" % WORD, bad.stdout + bad.stderr)
        self.assertEqual(self.head(), before, "the refused commit must not exist")
        ok = self.commit("b.txt", "b\n", "another clean message")
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertNotEqual(self.head(), before)

    def test_without_a_patterns_file_both_hooks_let_everything_pass(self):
        empty = self.tmp / "emptycfg"
        empty.mkdir()
        self.envv = git_env(self.env(VIZ_CONFIG_DIR=str(empty)))
        self.install()
        c = self.commit("a.txt", "%s\n" % WORD, "message with %s" % WORD)
        self.assertEqual(c.returncode, 0, c.stderr)
        bare = self.tmp / "remote.git"
        self.git("init", "-q", "--bare", str(bare), repo=self.tmp)
        self.git("remote", "add", "origin", str(bare))
        p = self.git("push", "origin", "main", check=False)
        self.assertEqual(p.returncode, 0, p.stderr)

    def _remote(self):
        bare = self.tmp / "remote.git"
        self.git("init", "-q", "--bare", str(bare), repo=self.tmp)
        self.git("remote", "add", "origin", str(bare))
        return bare

    def _remote_head(self, bare, ref="main"):
        p = self.git("--git-dir=%s" % bare, "rev-parse", "--verify", "-q", "refs/heads/%s" % ref, repo=self.tmp, check=False)
        return p.stdout.strip()

    def test_pre_push_refuses_an_added_line_and_passes_a_clean_push(self):
        self.install()
        self.assertEqual(self.commit("a.txt", "a\n", "first").returncode, 0)
        bare = self._remote()
        p = self.git("push", "origin", "main", check=False)
        self.assertEqual(p.returncode, 0, p.stderr)
        good = self._remote_head(bare)
        self.assertEqual(good, self.head())
        # a clean message, an added line with the word: the commit passes, the push does not
        self.assertEqual(self.commit("b.txt", "keep\nline with %s\n" % WORD, "second, clean message").returncode, 0)
        p = self.git("push", "origin", "main", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("b.txt:2: matches %s" % WORD, p.stdout + p.stderr)
        self.assertEqual(self._remote_head(bare), good, "the refused push must not move the remote")
        # drop that commit, add a clean one: the push passes
        self.git("reset", "-q", "--hard", good)
        self.assertEqual(self.commit("c.txt", "fine\n", "third, clean").returncode, 0)
        p = self.git("push", "origin", "main", check=False)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self._remote_head(bare), self.head())

    def test_pre_push_refuses_a_commit_message_in_the_range(self):
        self.install()
        self.assertEqual(self.commit("a.txt", "a\n", "first").returncode, 0)
        bare = self._remote()
        self.assertEqual(self.git("push", "origin", "main", check=False).returncode, 0)
        good = self._remote_head(bare)
        # --no-verify skips commit-msg, so only pre-push stands in the way
        self.assertEqual(self.commit("b.txt", "b\n", "message with %s" % WORD, "--no-verify").returncode, 0)
        p = self.git("push", "origin", "main", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("matches %s" % WORD, p.stdout + p.stderr)
        self.assertEqual(self._remote_head(bare), good)

    def test_pre_push_finds_a_line_that_one_commit_adds_and_a_later_one_removes(self):
        self.install()
        self.assertEqual(self.commit("a.txt", "a\n", "first").returncode, 0)
        bare = self._remote()
        self.assertEqual(self.git("push", "origin", "main", check=False).returncode, 0)
        good = self._remote_head(bare)
        self.assertEqual(self.commit("b.txt", "added %s\n" % WORD, "second, clean message").returncode, 0)
        self.assertEqual(self.commit("b.txt", "now clean\n", "third, clean message").returncode, 0)
        # the net change of the range is clean; the second commit is not
        net = self.git("diff", good, "HEAD").stdout
        self.assertNotIn(WORD, net)
        p = self.git("push", "origin", "main", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("b.txt:1: matches %s" % WORD, p.stdout + p.stderr)
        self.assertEqual(self._remote_head(bare), good)

    def test_pre_push_of_two_clean_commits_passes(self):
        self.install()
        self.assertEqual(self.commit("a.txt", "a\n", "first").returncode, 0)
        bare = self._remote()
        self.assertEqual(self.git("push", "origin", "main", check=False).returncode, 0)
        self.assertEqual(self.commit("b.txt", "b\n", "second").returncode, 0)
        self.assertEqual(self.commit("b.txt", "bb\n", "third").returncode, 0)
        p = self.git("push", "origin", "main", check=False)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self._remote_head(bare), self.head())

    def test_pre_push_refuses_a_file_name(self):
        self.install()
        self.assertEqual(self.commit("a.txt", "a\n", "first").returncode, 0)
        bare = self._remote()
        self.assertEqual(self.git("push", "origin", "main", check=False).returncode, 0)
        good = self._remote_head(bare)
        self.assertEqual(self.commit("note_%s.txt" % WORD, "clean content\n", "clean message").returncode, 0)
        p = self.git("push", "origin", "main", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("note_%s.txt:0: matches %s" % (WORD, WORD), p.stdout + p.stderr)
        self.assertEqual(self._remote_head(bare), good)

    def test_pre_push_of_a_new_branch_checks_the_whole_history(self):
        self.install()
        self.assertEqual(self.commit("a.txt", "a\n", "bad first %s" % WORD, "--no-verify").returncode, 0)
        self.assertEqual(self.commit("b.txt", "b\n", "clean second").returncode, 0)
        bare = self._remote()
        p = self.git("push", "origin", "main", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(self._remote_head(bare), "")

    def test_pre_push_of_a_new_branch_checks_the_files_against_the_empty_tree(self):
        self.install()
        self.assertEqual(self.commit("a.txt", "has %s\n" % WORD, "clean message").returncode, 0)
        bare = self._remote()
        p = self.git("push", "origin", "main", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("a.txt:1: matches %s" % WORD, p.stdout + p.stderr)
        self.assertEqual(self._remote_head(bare), "")

    def test_pre_push_lets_a_deleted_ref_pass(self):
        self.install()
        self.assertEqual(self.commit("a.txt", "a\n", "first").returncode, 0)
        bare = self._remote()
        self.assertEqual(self.git("push", "origin", "main", "main:side", check=False).returncode, 0)
        self.assertNotEqual(self._remote_head(bare, "side"), "")
        p = self.git("push", "origin", ":side", check=False)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self._remote_head(bare, "side"), "")


if __name__ == "__main__":
    unittest.main()
