"""Step 6-6-1: the general core. The machine's configuration (R1), forbidden roots (R2), the registry and ``viz register`` (R3), ``viz guide`` (R4),
``viz doctor`` (R5), the paths and the wording (R6), ``install-viz.sh`` (R7), the version and compatibility (R9). The generality lint (R8) is
``test_generality.py``.

Every test works in temporary folders: ``VIZ_CONFIG_DIR`` and ``VIZ_STATE_DIR`` (set for the whole suite by ``common.py``, and per test here),
and a temporary ``HOME`` for the installer. Nothing is written into the machine's own configuration or into any brand's folder.
"""

from __future__ import annotations

import hashlib
import importlib
import os
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from unittest import mock

from common import BIN_VIZ, REPO, TempCase, call_main, make_project, run_viz

from vizkit import config, doctor, guide, io, overview
from vizkit.errors import VizError


class MachineCase(TempCase):
    """A test with its own configuration and state folders."""

    def setUp(self):
        super().setUp()
        self.cfg, self.state = self.tmp / "cfg", self.tmp / "state"
        patcher = mock.patch.dict(os.environ, {"VIZ_CONFIG_DIR": str(self.cfg), "VIZ_STATE_DIR": str(self.state)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def config_yaml(self, text: str) -> Path:
        self.cfg.mkdir(parents=True, exist_ok=True)
        path = self.cfg / "config.yaml"
        path.write_text(text, encoding="utf-8")
        os.utime(path, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns + 1_000_000))  # a new stamp even within the same tick
        return path


# ---- R1: the machine's configuration ---------------------------------------------------------------------------

class ConfigFolderTests(TempCase):
    def test_the_configuration_and_state_folders_in_their_order_R1(self):
        clean = {k: v for k, v in os.environ.items() if k not in ("VIZ_CONFIG_DIR", "VIZ_STATE_DIR", "XDG_CONFIG_HOME", "XDG_STATE_HOME")}
        with mock.patch.dict(os.environ, clean, clear=True):
            os.environ["HOME"] = str(self.tmp)
            self.assertEqual(config.config_dir(), self.tmp / ".config" / "viz")
            self.assertEqual(config.state_dir(), self.tmp / ".local" / "state" / "viz")
            os.environ["XDG_CONFIG_HOME"], os.environ["XDG_STATE_HOME"] = str(self.tmp / "xc"), str(self.tmp / "xs")
            self.assertEqual(config.config_dir(), self.tmp / "xc" / "viz")
            self.assertEqual(config.state_dir(), self.tmp / "xs" / "viz")
            os.environ["VIZ_CONFIG_DIR"], os.environ["VIZ_STATE_DIR"] = str(self.tmp / "vc"), str(self.tmp / "vs")
            self.assertEqual(config.config_dir(), self.tmp / "vc")
            self.assertEqual(config.state_dir(), self.tmp / "vs")
            self.assertEqual(config.config_file(), self.tmp / "vc" / "config.yaml")
            self.assertEqual(config.projects_file(), self.tmp / "vc" / "projects.yaml")
            os.environ["VIZ_CONFIG_DIR"] = ""  # an empty variable counts as unset
            self.assertEqual(config.config_dir(), self.tmp / "xc" / "viz")


class ConfigFileTests(MachineCase):
    def test_absent_means_nothing_configured(self):
        self.assertEqual(config.load(), {"forbidden_roots": [], "sys_path": [], "read": False})

    def test_both_keys_are_read(self):
        self.config_yaml("forbidden_roots: [~/secret, /data/private]\nsys_path: [/opt/root/lib]\n")
        data = config.load()
        self.assertEqual((data["forbidden_roots"], data["sys_path"], data["read"]), (["~/secret", "/data/private"], ["/opt/root/lib"], True))
        self.assertEqual(config.forbidden_roots()[0], os.path.expanduser("~/secret"))

    def test_an_unknown_key_or_a_value_that_is_not_a_list_of_strings_ends_every_command_with_exit_1_R1(self):
        project = make_project(self.tmp, "p")
        for text, what in (("forbidden_root: [/x]\n", "unknown key forbidden_root"), ("sys_path: /opt/x\n", "sys_path is not a list of strings"),
                           ("forbidden_roots: [1, 2]\n", "forbidden_roots is not a list of strings"), ("sys_path: [relative/dir]\n", "sys_path: relative/dir is not an absolute folder"),
                           ("- a list\n", "not a mapping")):
            path = self.config_yaml(text)
            for argv in (["guide"], ["register", "--list"], ["--project", str(project), "watch", "list"], ["all"]):
                code, out, err = call_main(*argv)
                self.assertEqual(code, 1, (text, argv))
                self.assertEqual(err, f"viz: error: {path}: {what}" + (" (the keys are forbidden_roots and sys_path)" if "unknown" in what or "mapping" in what else "") + "\n", (text, argv))
        self.config_yaml("forbidden_roots: []\nsys_path: []\n")  # the check can pass: a good file lets every command run
        self.assertEqual(call_main("guide")[0], 0)

    def test_the_wrapper_reports_it_too(self):
        path = self.config_yaml("surprise: 1\n")
        res = run_viz("guide", env={"VIZ_CONFIG_DIR": str(self.cfg)})
        self.assertEqual((res.returncode, res.stdout), (1, ""))
        self.assertEqual(res.stderr, f"viz: error: {path}: unknown key surprise (the keys are forbidden_roots and sys_path)\n")


class SysPathTests(MachineCase):
    def test_sys_path_reaches_a_module_and_an_absent_folder_is_skipped_R1(self):
        mods, absent = self.tmp / "mods", self.tmp / "absent"
        name = f"viz_sys_path_probe_{uuid.uuid4().hex[:8]}"
        (mods).mkdir()
        (mods / f"{name}.py").write_text("WHERE = 'the configured folder'\n", encoding="utf-8")
        self.config_yaml(f"sys_path: [{mods}, {absent}]\n")
        before = list(sys.path)
        self.addCleanup(lambda: sys.path.__setitem__(slice(None), before))
        self.addCleanup(sys.modules.pop, name, None)
        with self.assertRaises(ImportError):
            importlib.import_module(name)
        self.assertEqual(call_main("guide")[0], 0)  # viz starts: the folders are appended
        self.assertEqual(sys.path[-1], str(mods))  # at the end
        self.assertNotIn(str(absent), sys.path)  # the absent one is skipped
        self.assertEqual(importlib.import_module(name).WHERE, "the configured folder")
        self.assertEqual(call_main("guide")[0], 0)
        self.assertEqual(sys.path.count(str(mods)), 1)  # once

    def test_through_the_isolated_wrapper_doctor_sees_a_module_that_only_sys_path_reaches(self):
        probe = subprocess.run(["/usr/bin/python3", "-I", "-c", "import ROOT"], capture_output=True)
        if probe.returncode == 0:
            self.skipTest("PyROOT is importable here without sys_path")
        mods = self.tmp / "mods"
        mods.mkdir()
        (mods / "ROOT.py").write_text("__version__ = '0.0-test'\n", encoding="utf-8")
        env = {"VIZ_CONFIG_DIR": str(self.cfg)}
        res = run_viz("doctor", env=env)
        self.assertIn("MISSING    ROOT: the root reader (optional)", res.stdout)
        self.assertIn("sys_path   none", res.stdout)
        self.config_yaml(f"sys_path: [{mods}, {self.tmp / 'absent'}]\n")
        res = run_viz("doctor", env=env)
        self.assertIn("ok         ROOT 0.0-test", res.stdout, res.stderr)
        self.assertIn(f"sys_path   {mods} (exists); {self.tmp / 'absent'} (absent)", res.stdout)


# ---- R2: forbidden roots -----------------------------------------------------------------------------------------

class ForbiddenRootTests(MachineCase):
    def test_no_root_is_built_in_and_no_file_uses_the_allow_marker_R2(self):
        self.assertEqual(io.forbidden_roots(), [])  # a fresh configuration folder: nothing is forbidden
        self.assertFalse(hasattr(io, "BUILTIN_FORBIDDEN_ROOT"))
        self.config_yaml(f"forbidden_roots: [{self.tmp / 'x'}]\n")
        self.assertEqual(io.forbidden_roots(), [os.path.realpath(self.tmp / "x")])
        marker = "generality-lint" + ": allow"
        for rel in ("vizkit", "bin", "tests", "tools"):
            for f in (REPO / rel).rglob("*"):
                if f.is_file() and f.suffix in ("", ".py", ".sh", ".md", ".yaml") and "__pycache__" not in f.parts:
                    self.assertNotIn(marker, f.read_text(encoding="utf-8", errors="replace"), str(f))

    def test_a_configured_forbidden_root_refuses_an_input_like_the_built_in_one_R2(self):
        secret = self.tmp / "home" / "secret"
        secret.mkdir(parents=True)
        (secret / "x.json").write_text("{}", encoding="utf-8")
        (self.tmp / "home" / "ok.json").write_text("{}", encoding="utf-8")
        with mock.patch.dict(os.environ, {"HOME": str(self.tmp / "home")}):
            self.assertEqual(io.read_json(secret / "x.json"), {})  # not configured yet: allowed
            self.config_yaml("forbidden_roots: [~/secret]\n")  # a leading ~ is the home folder
            self.assertIn(os.path.realpath(secret), io.forbidden_roots())
            for call in (io.read_json, io.read_text_input, io.sha256_file):
                with self.assertRaisesRegex(VizError, rf"refused: .*x\.json is under {re.escape(os.path.realpath(secret))}"):
                    call(secret / "x.json")
            self.assertEqual(io.read_json(self.tmp / "home" / "ok.json"), {})  # beside it: allowed

    def test_a_command_refuses_a_folder_under_a_configured_root(self):
        secret = self.tmp / "secret"
        secret.mkdir()
        project = make_project(self.tmp, "p")
        self.config_yaml(f"forbidden_roots: [{secret}]\n")
        code, out, err = call_main("--project", str(project), "brief", "inventory", "--refs", str(secret))
        self.assertEqual(code, 1)
        self.assertIn(f"refused: {secret} is under {os.path.realpath(secret)}", err)


# ---- R3: the registry and viz register ------------------------------------------------------------------------------

class RegisterTests(MachineCase):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        self.p1 = make_project(self.home / "work", "alpha")
        self.p2 = make_project(self.home / "work", "beta")
        patcher = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.file = self.cfg / "projects.yaml"

    def entries(self):
        return overview.load_registry(self.file)

    def test_register_writes_replaces_refuses_a_taken_name_and_lists_R3(self):
        code, out, err = call_main("--project", str(self.p1), "register")
        self.assertEqual((code, err), (0, ""))
        host = overview.host_name()
        self.assertEqual(out, f"registered alpha: ~/work/alpha ({host}) in {self.file}\n")
        self.assertEqual(self.entries(), [{"name": "alpha", "root": "~/work/alpha", "machine": host}])
        # run inside the project, found as the other commands find it, with a name and a machine
        with mock.patch("os.getcwd", return_value=str(self.p2 / "viz")):
            code, out, err = call_main("register", "--name", "b", "--machine", "box")
        self.assertEqual((code, out), (0, f"registered b: ~/work/beta (box) in {self.file}\n"), err)
        # the same root again: replaced, in its place
        self.assertEqual(call_main("--project", str(self.p1), "register", "--machine", "other")[0], 0)
        self.assertEqual(self.entries(), [{"name": "alpha", "root": "~/work/alpha", "machine": "other"}, {"name": "b", "root": "~/work/beta", "machine": "box"}])
        # the same name with another root: refused, nothing written
        before = self.file.read_bytes()
        code, out, err = call_main("--project", str(self.p2), "register", "--name", "alpha")
        self.assertEqual((code, out, err), (1, "", "viz: error: the name alpha is registered for ~/work/alpha: give --name\n"))
        self.assertEqual(self.file.read_bytes(), before)
        # the list: here, and not on this machine
        overview.write_registry(self.file, self.entries() + [{"name": "gone", "root": "~/nowhere", "machine": "mac"}])
        code, out, err = call_main("register", "--list")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.split("\n"), ["alpha  ~/work/alpha  other  here", "b  ~/work/beta  box  here", "gone  ~/nowhere  mac  not on this machine", ""])

    def test_the_default_machine_is_the_host_name_without_the_socket_module(self):
        if hasattr(os, "uname"):
            self.assertEqual(overview.host_name(), os.uname().nodename)  # the node name, which socket.gethostname() also returns
        self.assertTrue(overview.host_name())

    def test_outside_a_project_register_is_refused_and_the_list_of_an_absent_registry_is_empty(self):
        with mock.patch("os.getcwd", return_value=str(self.tmp)):
            code, out, err = call_main("register")
        self.assertEqual(code, 1)
        self.assertIn("viz: error: no project found: no viz/watch.yaml in", err)
        self.assertFalse(self.file.exists())
        self.assertEqual(call_main("register", "--list"), (0, "", ""))

    def test_a_root_outside_the_home_folder_is_written_as_it_is(self):
        outside = make_project(self.tmp, "outside")
        self.assertEqual(call_main("--project", str(outside), "register")[0], 0)
        self.assertEqual(self.entries()[0]["root"], str(outside))

    def test_viz_all_reads_the_registry_and_writes_under_the_state_folder_R3(self):
        self.assertEqual(call_main("--project", str(self.p1), "register")[0], 0)
        overview.write_registry(self.file, self.entries() + [{"name": "gone", "root": "~/nowhere", "machine": "mac"}])
        code, out, err = call_main("all")
        self.assertEqual(code, 0, err)
        page = self.state / "all" / "ALL.md"
        self.assertTrue(out.rstrip().endswith(f"wrote {page} and {self.state / 'all' / 'all.html'} (2 projects; nothing was built, no git command was run, nothing was written in any project)"))
        md = page.read_text(encoding="utf-8")
        self.assertIn("| `alpha` |", md)
        self.assertIn("not built yet", md)
        self.assertIn("not on this machine: ~/nowhere is not a directory here (registered on mac)", md)


# ---- R4: viz guide ----------------------------------------------------------------------------------------------------

class GuideTests(MachineCase):
    def test_the_reading_list_is_the_three_lines_of_the_step(self):
        self.assertEqual((REPO / "docs" / "reading-list.txt").read_text(encoding="utf-8"),
                         "docs/KICKOFF.md\tthe order of work: eleven steps, one page\n"
                         "docs/ADOPTING.md\tone item per step: how each is done, with the standing rules\n"
                         "docs/HOWTO-agents.md\tthe manual for after the adoption\n"
                         "docs/DESIGN.md\tvisual craft: layout, typography, layered colour, callouts and the visual QA loop\n")

    def test_viz_guide_and_paths_R4(self):
        from vizkit import __version__

        kit = REPO.resolve()
        code, out, err = call_main("guide")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.split("\n"), [
            f"viz {__version__}: the instructions, in reading order",
            f"1. {kit / 'docs' / 'KICKOFF.md'}  -  the order of work: eleven steps, one page",
            f"2. {kit / 'docs' / 'ADOPTING.md'}  -  one item per step: how each is done, with the standing rules",
            f"3. {kit / 'docs' / 'HOWTO-agents.md'}  -  the manual for after the adoption",
            f"4. {kit / 'docs' / 'DESIGN.md'}  -  visual craft: layout, typography, layered colour, callouts and the visual QA loop",
            "Read every file above, whole, in this order. Then follow the order of work in the first one, in your project's folder, as its viz session.", ""])
        code, out, err = call_main("guide", "--paths")
        self.assertEqual((code, out), (0, "".join(f"{kit / 'docs' / n}\n" for n in ("KICKOFF.md", "ADOPTING.md", "HOWTO-agents.md", "DESIGN.md"))))
        for path in out.split():
            self.assertTrue(os.path.isabs(path) and os.path.isfile(path), path)

    def test_a_listed_file_that_does_not_exist_is_exit_1_R4(self):
        kit = self.tmp / "kit"
        (kit / "docs").mkdir(parents=True)
        (kit / "docs" / "KICKOFF.md").write_text("k\n", encoding="utf-8")
        (kit / "docs" / "reading-list.txt").write_text("docs/KICKOFF.md\tfirst\ndocs/GONE.md\tsecond\n", encoding="utf-8")
        with mock.patch.object(guide, "KIT", kit):
            for argv in (["guide"], ["guide", "--paths"]):
                code, out, err = call_main(*argv)
                self.assertEqual((code, out), (1, ""), argv)
                self.assertEqual(err, f"viz: error: {kit / 'docs' / 'reading-list.txt'}, line 2: {kit / 'docs' / 'GONE.md'} does not exist\n")
            (kit / "docs" / "GONE.md").write_text("g\n", encoding="utf-8")
            self.assertEqual(call_main("guide", "--paths")[1], f"{kit / 'docs' / 'KICKOFF.md'}\n{kit / 'docs' / 'GONE.md'}\n")  # the check can pass

    def test_guide_needs_no_project_and_the_wrapper_runs_it_from_anywhere(self):
        res = run_viz("guide", "--paths", cwd=self.tmp)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(len(res.stdout.split("\n")), 5)


# ---- R5: viz doctor ----------------------------------------------------------------------------------------------------

LABELS = ("python", "ok", "MISSING", "config", "forbidden", "sys_path", "registry", "on PATH")


class DoctorTests(MachineCase):
    def setUp(self):
        super().setUp()
        # in this process the optional modules count as absent: the test process may reach PyROOT through PYTHONPATH (bin/viz never does),
        # and importing it here would be slow and would start ROOT's own shell scripts
        patcher = mock.patch.dict(sys.modules, {"ROOT": None, "h5py": None})
        patcher.start()
        self.addCleanup(patcher.stop)

    def lines(self):
        code, out, err = call_main("doctor")
        self.assertEqual(err, "")
        return code, out.rstrip("\n").split("\n")

    def test_the_lines_in_their_order_at_most_40_R5(self):
        code, lines = self.lines()
        self.assertLessEqual(len(lines), 40)
        from vizkit import __version__

        self.assertEqual(lines[0], f"viz {__version__}  at {REPO.resolve()}")
        self.assertEqual(lines[1], f"python     {sys.executable} {__import__('platform').python_version()}")
        body = lines[2:]
        labels = [l[:11].rstrip() for l in body]
        self.assertEqual(labels[-5:], ["config", "forbidden", "sys_path", "registry", "on PATH"])
        checked = body[:-5]
        self.assertEqual(len(checked), len(doctor.REQUIRED_MODULES) + len(doctor.OPTIONAL_MODULES) + len(doctor.REQUIRED_PROGRAMS) + len(doctor.OPTIONAL_PROGRAMS))
        names = [re.split(r"[ :]", l[11:])[0] for l in checked]
        self.assertEqual(names, [m[0] for m in doctor.REQUIRED_MODULES + doctor.OPTIONAL_MODULES] + [p[0] for p in doctor.REQUIRED_PROGRAMS + doctor.OPTIONAL_PROGRAMS])
        for l in checked:
            self.assertRegex(l, r"^(ok         \S+ \S.*|MISSING    \S+: \S.*)$")
        self.assertEqual(body[-5], f"config     {self.cfg} (config.yaml: absent)")
        self.assertEqual(body[-4], "forbidden  none configured")
        self.assertEqual(body[-3], "sys_path   none")
        self.assertEqual(body[-2], f"registry   0 project(s) in {self.cfg / 'projects.yaml'}")
        self.assertRegex(body[-1], rf"^on PATH    (yes: /\S+|no: run {re.escape(str(REPO / 'install-viz.sh'))})$")
        required_ok = all(f"ok         {m[0]} " in "\n".join(body) for m in doctor.REQUIRED_MODULES) and all(shutil.which(p[0]) for p in doctor.REQUIRED_PROGRAMS)
        self.assertEqual(code, 0 if required_ok else 1)

    def test_the_configured_parts_are_shown(self):
        self.config_yaml(f"forbidden_roots: [{self.tmp / 'a'}, {self.tmp / 'b'}]\nsys_path: [{self.tmp}]\n")
        (self.cfg / "projects.yaml").write_text("- {name: x, root: /nowhere, machine: m}\n", encoding="utf-8")
        code, lines = self.lines()
        body = "\n".join(lines)
        self.assertIn(f"config     {self.cfg} (config.yaml: read)", body)
        self.assertIn(f"forbidden  {self.tmp / 'a'}; {self.tmp / 'b'}", body)
        self.assertIn(f"sys_path   {self.tmp} (exists)", body)
        self.assertIn(f"registry   1 project(s) in {self.cfg / 'projects.yaml'}", body)

    def test_doctor_alone_prints_its_report_when_the_file_is_wrong_and_says_why_R7(self):
        good_code, good_lines = self.lines()
        for text, what in (("forbidden_root: [/x]\n", "unknown key forbidden_root"), ("sys_path: [relative/dir]\n", "sys_path: relative/dir is not an absolute folder")):
            path = self.config_yaml(text)
            code, out, err = call_main("doctor")
            self.assertEqual(err, "", text)
            self.assertEqual(code, good_code, text)  # the exit code is about the required modules and programs, as before
            lines = out.rstrip("\n").split("\n")
            self.assertEqual([l for l in lines if l.startswith("config")][0][:len(f"config     {self.cfg} (config.yaml: not read: {path}: {what}")],
                             f"config     {self.cfg} (config.yaml: not read: {path}: {what}", text)
            self.assertEqual([l for l in lines if l.startswith("forbidden")], ["forbidden  not read (config.yaml was not read)"])
            self.assertEqual(len(lines), len(good_lines))  # the same report, every other line there
        self.config_yaml("forbidden_roots: []\n")
        self.assertIn(f"config     {self.cfg} (config.yaml: read)", call_main("doctor")[1])

    def test_doctor_prints_its_report_without_pyyaml_also_when_a_config_exists_R7(self):
        self.config_yaml("forbidden_roots: []\n")
        with mock.patch.dict(sys.modules, {"yaml": None}):
            code, out, err = call_main("doctor")
        self.assertEqual(err, "")
        lines = out.rstrip("\n").split("\n")
        self.assertEqual(code, 1)  # PyYAML is a required module and it is missing
        self.assertIn("MISSING    yaml: every file of viz/", lines)
        config_line = [l for l in lines if l.startswith("config")][0]
        self.assertRegex(config_line, rf"^config     {re.escape(str(self.cfg))} \(config\.yaml: not read: (ImportError|ModuleNotFoundError): ")
        self.assertEqual([l for l in lines if l.startswith("forbidden")], ["forbidden  not read (config.yaml was not read)"])
        self.assertTrue(lines[-1].startswith("on PATH"))
        # and another command still ends with the traceback-free error it always had: only doctor is let through
        with mock.patch.dict(sys.modules, {"yaml": None}):
            with self.assertRaises(ImportError):
                call_main("guide")

    def test_doctor_prints_its_report_in_a_process_that_cannot_import_pyyaml_R7(self):
        self.config_yaml("forbidden_roots: []\n")
        code = ("import sys\n"
                "class Block:\n"
                "    def find_spec(self, name, path=None, target=None):\n"
                "        if name == 'yaml' or name.startswith('yaml.'):\n"
                "            raise ImportError('blocked for the test: ' + name)\n"
                "sys.meta_path.insert(0, Block())\n"
                f"sys.path.insert(0, {str(REPO)!r})\n"
                "from vizkit.cli import main\n"
                "raise SystemExit(main(['doctor']))\n")
        env = dict(os.environ, VIZ_CONFIG_DIR=str(self.cfg), VIZ_STATE_DIR=str(self.state))
        res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=str(self.tmp))
        self.assertNotIn("Traceback", res.stderr)
        self.assertEqual(res.returncode, 1, res.stderr)
        self.assertIn("MISSING    yaml: every file of viz/", res.stdout)
        self.assertRegex(res.stdout, rf"config     {re.escape(str(self.cfg))} \(config\.yaml: not read: ImportError: ")

    def test_every_module_vizkit_imports_outside_the_standard_library_is_listed_R7(self):
        import ast

        found = {}
        for path in sorted((REPO / "vizkit").rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else ([node.module] if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module else [])
                for n in names:
                    top = n.split(".")[0]
                    if top not in sys.stdlib_module_names and top not in ("vizkit", "__future__"):
                        found.setdefault(top, f"{path.relative_to(REPO)}:{node.lineno}")
        listed = {m[0] for m in doctor.REQUIRED_MODULES + doctor.OPTIONAL_MODULES}
        self.assertEqual(set(found), listed, found)
        # the scan can find a new one
        self.assertEqual([n.names[0].name for n in ast.walk(ast.parse("import brandnewmodule.sub\n"))if isinstance(n, ast.Import)], ["brandnewmodule.sub"])

    def test_a_required_program_absent_from_the_PATH_is_exit_1_and_an_optional_module_never_changes_it_R5(self):
        empty = self.tmp / "bin"
        empty.mkdir()
        with mock.patch.dict(os.environ, {"PATH": str(empty)}):
            code, lines = self.lines()
        self.assertEqual(code, 1)
        for name, need in doctor.REQUIRED_PROGRAMS:
            self.assertIn(f"MISSING    {name}: {need}", lines)
        self.assertIn(f"on PATH    no: run {REPO / 'install-viz.sh'}", lines)  # step 6-6-3 R8.3: the kit's real folder
        # the programs back: an optional module that is missing leaves the exit code alone; a required one does not
        real = importlib.import_module
        for missing, expected in (("h5py", 0), ("ROOT", 0), ("jinja2", 1)):
            def fake(name, package=None, _m=missing):
                if name == _m:
                    raise ImportError(f"no {name}")
                return real(name, package)
            if not all(shutil.which(p) for p, _ in doctor.REQUIRED_PROGRAMS):
                self.skipTest("a required program is not on this machine")
            with mock.patch.object(doctor.importlib, "import_module", fake):
                code, lines = self.lines()
            self.assertEqual(code, expected, missing)
            self.assertTrue(any(l.startswith(f"MISSING    {missing}: ") for l in lines), missing)

    def test_the_doctor_names_the_real_install_script_of_a_copy_of_the_kit_R8_3(self):
        kit = self.tmp / "kit copy"
        kit.mkdir()
        for name in ("bin", "vizkit", "schema", "templates"):
            shutil.copytree(REPO / name, kit / name, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(REPO / "install-viz.sh", kit / "install-viz.sh")
        env = dict(os.environ, PATH="/usr/bin:/bin", VIZ_CONFIG_DIR=str(self.cfg), VIZ_STATE_DIR=str(self.state))
        res = subprocess.run([str(kit / "bin" / "viz"), "doctor"], capture_output=True, text=True, env=env, cwd=str(self.tmp))
        self.assertEqual(res.stderr, "")
        lines = res.stdout.rstrip("\n").split("\n")
        self.assertEqual(lines[0].split("  at ", 1)[1], str(kit.resolve()))  # the first line names the copy
        self.assertEqual(lines[-1], f"on PATH    no: run {kit.resolve() / 'install-viz.sh'}")
        self.assertNotIn("~/AI-management", res.stdout)

    def test_every_program_vizkit_starts_is_listed_and_no_other_R5(self):
        def started(text: str) -> set:
            return set(re.findall(r'subprocess\.run\(\[\s*"([\w-]+)"', text)) | set(re.findall(r'shutil\.which\("([\w-]+)"\)', text))

        found = set()
        for path in (REPO / "vizkit").rglob("*.py"):
            if path.name != "doctor.py":
                found |= started(path.read_text(encoding="utf-8"))
        listed = {p for p, _ in doctor.REQUIRED_PROGRAMS + doctor.OPTIONAL_PROGRAMS}
        self.assertEqual(found, listed)
        self.assertEqual({p for p, _ in doctor.REQUIRED_PROGRAMS}, {"xelatex", "pdftotext", "pdftoppm"})
        self.assertEqual(started('x = subprocess.run(["gnuplot", "-e"])\ny = shutil.which("convert")'), {"gnuplot", "convert"})  # the scan can find a new one

    def test_the_required_modules_R5(self):
        self.assertEqual({m[0] for m in doctor.REQUIRED_MODULES}, {"numpy", "scipy", "matplotlib", "yaml", "jinja2", "jsonschema", "markupsafe", "cycler"})
        self.assertEqual({m[0] for m in doctor.OPTIONAL_MODULES}, {"h5py", "ROOT", "PIL", "fontTools"})


# ---- R6: the paths and the wording -------------------------------------------------------------------------------------

def flat(text: str) -> str:
    return " ".join(text.split())


class WordingTests(TempCase):
    def test_the_checklist_line_of_item_11_R7(self):
        text = (REPO / "docs" / "ADOPTING.md").read_text(encoding="utf-8")
        line = ("- [ ] item 11: `viz/` is its own repository and the project's repository does not track it, the project is registered (`viz register`), "
                "the `.gitignore` is in place, cited figures are pinned.\n")
        self.assertEqual(text.count(line), 1)  # step 6-6-3 R2.8 (step 6-6-2 R7.3 had the reading-order line here)
        self.assertNotIn("the registration line", text)

    def test_kickoff_R6_4(self):
        text = (REPO / "docs" / "KICKOFF.md").read_text(encoding="utf-8")
        first = flat(text.split("\n\n")[1])
        self.assertTrue(first.startswith("For an agent whose user asked it to visualize the project it works in, or to adopt viz there, and for a user who wants that. "
                                         "Read the files that `viz guide` lists, whole, before the first command."), first)
        self.assertIn("`~/AI-management/viz/docs/ADOPTING.md` with the same number says how it is done", first)
        words = flat(text.split("## The words to give the session")[1].split("These words")[0]).replace("> ", "")
        self.assertEqual(words, "Read the files that `~/AI-management/viz/bin/viz guide` lists and adopt viz in this project, in the order of `KICKOFF.md`, as this project's viz session: work only in `viz/`, which is its own git repository. "
                                "Write the brief yourself, from this project's own references and documents. Ask me only the decisions, in plain words, in this session. "
                                "Commit and push as this project's own rules say.")
        self.assertIn("1. **Set up** (item 1): `viz doctor`; when `viz` is not found, `~/AI-management/viz/install-viz.sh` first.\n", text)
        self.assertIn("11. **Records, registration, git** (item 11): `viz register`; commit in `viz/`'s own repository.\n", text)
        self.assertTrue(flat(text).endswith("**Commits and pushes follow the project's own rules**; a project whose rules ask for the user's yes gets that question outside the decisions."))

    def test_adopting_R6_5(self):
        text = flat((REPO / "docs" / "ADOPTING.md").read_text(encoding="utf-8"))
        for needle in ("is `HOWTO-agents.md`. viz is for any project that produces something worth following: a physics analysis, a piece of software, a data pipeline, an experiment. "
                       "Where an example says \"article\" or \"detector\", read the project's own kind of source and of product. **The standing rules.**",
                       "**The standing rules.** - **A project's viz is the work of a viz session of its own.**",
                       "- The kit lives in `~/AI-management/viz` and serves any project; **each adopting project keeps its own `viz/` folder, a git repository of its own in the project's folder**, "
                       "designed for that project. No folder is stamped from a template.",
                       "- Nothing under a forbidden root is ever an input: a forbidden root is a private folder that must never feed a project, set for the machine (`viz doctor` lists them). "
                       "Nothing is contacted outside the machine, and nothing is published. - Commits and pushes follow the project's own rules; where the project has none, ask the user before the first push. -",
                       "**How.** `viz` is on the `PATH` once `~/AI-management/viz/install-viz.sh` has run on the machine",
                       "may let viz read them. A library that only a `PYTHON*` variable made importable",
                       "a product's file or lies under a forbidden root, a road"):
            self.assertIn(needle, text, needle)
        self.assertNotIn("the session that keeps the shared tools", text)

    def test_the_scaffolds_readme_names_the_kit_R6_3(self):
        from vizkit import scaffold

        self.assertIn("Made by `viz scaffold` (`viz guide` lists the kit's instructions). Nothing here was designed yet", scaffold.README)
        self.assertNotIn("VIZ_HOME", scaffold.README)
        self.assertNotIn("~/AI-management", scaffold.README)  # step 6-6-3 R8.3: the scaffolded README names no folder of the development machine
        self.assertNotIn("~/AI-management", "\n".join(scaffold.files().values()))


# ---- R7: install-viz.sh ---------------------------------------------------------------------------------------------------

class InstallerTests(TempCase):
    def run_installer(self, *args):
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_HOME", "CODEX_HOME", "GEMINI_CONFIG_DIR")}
        env["HOME"] = str(self.tmp)  # never the real home folder
        return subprocess.run([str(REPO / "install-viz.sh"), *args], capture_output=True, text=True, env=env, cwd=str(self.tmp))

    def test_install_twice_then_uninstall_under_a_temporary_home_R7(self):
        (self.tmp / ".claude").mkdir()
        (self.tmp / ".gemini" / "config").mkdir(parents=True)  # agy's folder; no Codex on this "machine"
        link = self.tmp / ".local" / "bin" / "viz"
        expected = [f"linked: {link} -> {REPO / 'bin' / 'viz'}",
                    f"installed the skill for Claude Code: {self.tmp / '.claude' / 'skills' / 'viz' / 'SKILL.md'}",
                    f"skipped Codex: {self.tmp / '.codex'} does not exist (not on this machine)",
                    f"installed the skill for agy: {self.tmp / '.gemini' / 'config' / 'skills' / 'viz' / 'SKILL.md'}", ""]
        for _ in range(2):  # idempotent
            res = self.run_installer()
            self.assertEqual((res.returncode, res.stderr), (0, ""))
            self.assertEqual(res.stdout.split("\n"), expected)
            self.assertTrue(link.is_symlink())
            self.assertEqual(Path(os.path.realpath(link)), (REPO / "bin" / "viz").resolve())
            for skill in (self.tmp / ".claude" / "skills" / "viz" / "SKILL.md", self.tmp / ".gemini" / "config" / "skills" / "viz" / "SKILL.md"):
                self.assertEqual(skill.read_bytes(), (REPO / "skill" / "SKILL.md").read_bytes())
            self.assertFalse((self.tmp / ".codex").exists())
        version = subprocess.run([str(link), "--version"], capture_output=True, text=True)
        self.assertEqual(version.returncode, 0, version.stderr)
        res = self.run_installer("--uninstall")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.split("\n"), [f"removed: {link}", f"removed the skill for Claude Code: {self.tmp / '.claude' / 'skills' / 'viz'}",
                                                  f"nothing to remove for Codex: no viz skill in {self.tmp / '.codex' / 'skills' / 'viz'}",
                                                  f"removed the skill for agy: {self.tmp / '.gemini' / 'config' / 'skills' / 'viz'}", ""])
        self.assertFalse(link.exists() or link.is_symlink())
        self.assertFalse((self.tmp / ".claude" / "skills" / "viz").exists())
        self.assertTrue((self.tmp / ".claude").is_dir())  # the brand's own folder stays

    def test_a_file_that_is_not_a_symlink_is_never_replaced_and_an_unknown_argument_is_refused(self):
        link = self.tmp / ".local" / "bin" / "viz"
        link.parent.mkdir(parents=True)
        link.write_text("someone else's viz\n", encoding="utf-8")
        res = self.run_installer()
        self.assertEqual(res.returncode, 1)
        self.assertIn("exists and is not a symlink: not replaced", res.stderr)
        self.assertEqual(link.read_text(encoding="utf-8"), "someone else's viz\n")
        res = self.run_installer("--frobnicate")
        self.assertEqual(res.returncode, 1)
        self.assertIn("unknown argument", res.stderr)
        res = self.run_installer("--uninstall")
        self.assertEqual(res.returncode, 0)
        self.assertEqual(link.read_text(encoding="utf-8"), "someone else's viz\n")  # not ours: kept

    def test_the_brands_folders_are_those_of_the_colab_installer_R7(self):
        text = (REPO / "install-viz.sh").read_text(encoding="utf-8")
        for folder in ('"${CLAUDE_HOME:-$HOME/.claude}"', '"${CODEX_HOME:-$HOME/.codex}"', '"${GEMINI_CONFIG_DIR:-$HOME/.gemini/config}"'):
            self.assertIn(folder, text)


# ---- R9: the version, the sample, compatibility ------------------------------------------------------------------------

class CompatibilityTests(TempCase):
    def test_the_version_is_0_8_0_R9(self):
        import vizkit

        self.assertEqual(vizkit.__version__, "0.8.0")

    def test_the_synthetic_brief_is_not_edited_R9(self):
        data = (REPO / "examples" / "synthetic" / "viz" / "brief.yaml").read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(), "a5b41c7586e4bfac13df66e5c91c45424d39b97e50733a9adbffa954effbe986")  # step 6-6-3 R5.3, and the comment worded for the viz session (wording step)

    def test_the_repository_holds_no_registry_and_the_new_commands_exist_R3_R9(self):
        self.assertFalse((REPO / "projects.yaml").exists())
        res = subprocess.run([str(BIN_VIZ), "--help"], capture_output=True, text=True)
        for name in ("register", "guide", "doctor", "all", "scaffold", "build"):
            self.assertRegex(res.stdout, rf"\b{name}\b", name)
