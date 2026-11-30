"""Step 5-3: ``viz all``, every registered project on one page, read only (``ALL.md`` and ``all.html``)."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import yaml

from common import REPO, call_main, make_project, md_lines, write_file

from test_blind import PRODUCTS, WATCH, curve_csv, mj
from test_pages import scan
from test_status import StatusCase
from vizkit import overview

NOW = "2026-11-11T09:00:00"


def tree(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}


class OverviewCase(StatusCase):
    """A registry of fixture projects: ``proj`` (built, two iterations, ledgers, blockers), ``proj2`` (built once), ``fresh`` (a viz/ folder
    that was never built), ``mac`` (registered by another machine, but its root exists here), ``nowhere`` (a directory that is not there: not
    on this machine)."""

    def setUp(self):
        super().setUp()
        self.registry = self.tmp / "registry.yaml"
        self.out = self.tmp / "out"
        self.ledgers()
        self.blocker("approve the compute for step s5", "user_decision", "user", "2026-11-08", "steps=s5")
        self.blocker("a download returns HTTP 403", "external_access", "external", "2026-11-01")
        self.iteration("it1", close=True)
        self.iteration("it2", a=11.0, flags=("--targets", "b", "--question", "Q2"))  # a leaves its band with no target: unexpected, and still outside
        self.assertEqual(self.build()[0], 0)
        self.root2 = make_project(self.tmp, "proj2", watch=WATCH, products=PRODUCTS, files={"m.json": mj(a=5.0, b=5.0, w=1.0), "c.csv": curve_csv([10] * 8),
                                                                                              "r.csv": curve_csv([10] * 8), "raw.csv": "x\n1\n2\n"})
        write_file(self.root2 / "cfg" / "x.yaml", "c: x\n")
        for args in (("iter", "open", "h x", "--id", "x1", "--config", "cfg/x.yaml"), ("build", "--no-figures")):
            self.assertEqual(call_main("--project", str(self.root2), *args)[0], 0, args)
        self.fresh = make_project(self.tmp, "fresh", watch="[]\n")
        self.mac = make_project(self.tmp, "mac", watch="[]\n")

    def register(self, *entries):
        write_file(self.registry, yaml.safe_dump(list(entries), sort_keys=False))

    def standard(self):
        self.register({"name": "proj", "root": str(self.root), "machine": "wsl"}, {"name": "proj2", "root": str(self.root2), "machine": "wsl"},
                      {"name": "fresh", "root": str(self.fresh), "machine": "wsl"}, {"name": "mac", "root": str(self.mac), "machine": "m4-mac"},
                      {"name": "nowhere", "root": str(self.tmp / "nowhere"), "machine": "wsl"})

    def run_all(self, *flags):
        return call_main("all", "--registry", str(self.registry), "--out", str(self.out), *flags)

    def rows(self):
        return {r["name"]: r for r in overview.inspect(overview.load_registry(self.registry), here="wsl")}

    def md(self):
        return (self.out / "ALL.md").read_text(encoding="utf-8")


class RegistryTests(OverviewCase):
    def test_the_repository_ships_no_registry_and_the_machines_registry_absent_is_empty_6_6_1_R3(self):
        self.assertFalse((REPO / "projects.yaml").exists())  # removed in step 6-6-1: the registry is the machine's
        self.assertEqual(overview.default_registry(), Path(os.environ["VIZ_CONFIG_DIR"]) / "projects.yaml")
        self.assertEqual(overview.load_registry(self.tmp / "absent.yaml", absent_is_empty=True), [])
        with self.assertRaises(Exception):
            overview.load_registry(self.tmp / "absent.yaml")  # an explicit --registry that does not exist is still refused

    def test_an_empty_registry_gives_a_page_that_says_so_and_still_opens_offline(self):
        self.register()
        code, out, err = self.run_all()
        self.assertEqual((code, err), (0, ""))
        self.assertIn("No project is registered yet", self.md())
        self.assertIn("wrote ", out)
        self.assertIn("(0 projects;", out)
        self.assertTrue((self.out / "all.html").is_file())
        self.assertIn("No project is registered yet", " ".join(scan(self.out / "all.html").main_lines))

    def test_a_missing_registry_a_bad_machine_and_a_duplicate_name_are_refused(self):
        code, out, err = call_main("all", "--registry", str(self.tmp / "nothing.yaml"), "--out", str(self.out))
        self.assertEqual(code, 1)
        self.assertIn("does not exist", err)
        self.register({"name": "p", "root": str(self.root), "machine": ""})  # step 6-6-1: any machine name, but not an empty one
        code, out, err = self.run_all()
        self.assertEqual(code, 1)
        self.assertIn("machine", err)
        self.register({"name": "p", "root": str(self.root), "machine": "windows"})  # a host name of any kind is a machine now
        self.assertEqual(self.run_all()[0], 0)
        shutil.rmtree(self.out)
        self.register({"name": "p", "root": str(self.root), "machine": "wsl"}, {"name": "p", "root": str(self.root2), "machine": "wsl"})
        code, out, err = self.run_all()
        self.assertEqual(code, 1)
        self.assertIn("listed more than once", err)
        self.assertFalse(self.out.exists())  # nothing was written

    def test_a_leading_tilde_in_a_root_is_the_home_directory(self):
        with mock.patch.dict(os.environ, {"HOME": str(self.tmp)}):
            self.register({"name": "p", "root": "~/proj", "machine": "wsl"})
            self.assertIsNone(self.rows()["p"]["state"])


class RowsTests(OverviewCase):
    def test_two_built_projects_show_their_counts_blockers_steps_and_questions(self):
        self.standard()
        rows = self.rows()
        card = json.loads((self.root / "viz" / "out" / "scorecard.json").read_text(encoding="utf-8"))
        status = json.loads((self.root / "viz" / "out" / "status.json").read_text(encoding="utf-8"))
        r = rows["proj"]
        self.assertIsNone(r["state"])
        self.assertEqual((r["iteration"], r["built_at"]), ("it2", card["header"]["built_at"]))
        self.assertEqual(r["unexpected"], card["header"]["verdict_counts"].get("unexpected", 0))
        self.assertGreaterEqual(r["unexpected"], 1)  # `a` is the side effect
        self.assertEqual(r["worse"], card["header"]["verdict_counts"].get("worse", 0))
        self.assertEqual(r["still_outside"], sum(1 for p in card["parameters"] if p["still_outside"]))
        self.assertEqual(r["outside_not_judged"], sum(1 for p in card["parameters"] if p["outside_not_judged"]))  # C32: its own count
        self.assertEqual(r["eye"], sum(1 for p in card["parameters"] if p["disagreement"]))
        board = status["blocked"]["board"]
        self.assertEqual(r["blockers"], {o: sum(1 for b in board if b["owner"] == o) for o in ("user", "agent", "external")})
        self.assertGreaterEqual(r["blockers"]["user"], 1)
        self.assertEqual(r["blocked_steps"], ["s4"])  # the fixture's step s4 is blocked
        self.assertEqual(r["questions"], [f"{q['id']} ({q['state']})" for q in status["disagree"]["questions"]])
        self.assertTrue(r["questions"])
        r2 = rows["proj2"]
        self.assertEqual((r2["state"], r2["iteration"], r2["unexpected"], r2["blocked_steps"], r2["questions"]), (None, "x1", 0, [], []))
        self.assertEqual(r2["blockers"], {"user": 0, "agent": 0, "external": 0})

    def test_the_page_has_one_row_per_project_in_the_order_of_the_registry_with_the_users_blockers_first(self):
        self.standard()
        self.assertEqual(self.run_all()[0], 0)
        md = self.md()
        names = re.findall(r"^\| `(\w+)` \|", md, flags=re.M)
        self.assertEqual(names, ["proj", "proj2", "fresh", "mac", "nowhere"])
        row = next(l for l in md.splitlines() if l.startswith("| `proj` |"))
        cells = [c.strip() for c in row.strip("|").split(" | ")]
        self.assertEqual(len(cells), len(overview.HEADER))
        self.assertTrue(cells[2].startswith(NOW) and "(it2)" in cells[2])
        self.assertEqual(cells[6], "0")  # outside, not judged (C32): the fixture's parameters all have their rules
        self.assertRegex(cells[8], r"^user \d+(, agent \d+)?(, external \d+)?$")  # by owner, the user's first
        self.assertEqual(cells[9], "s4")
        self.assertIn("Q2 (under_test)", cells[10])

    def test_a_project_that_was_never_built_is_listed_with_its_state_in_words(self):
        self.standard()
        r = self.rows()["fresh"]
        self.assertEqual(r["state"], "not built yet: viz/out/status.json or scorecard.json is missing")
        self.assertIsNone(r["unexpected"])
        self.assertEqual(self.run_all()[0], 0)
        row = next(l for l in self.md().splitlines() if l.startswith("| `fresh` |"))
        self.assertIn("not built yet", row)
        self.assertEqual(row.count("| —"), 8)  # a dash in every other column

    def test_an_entry_whose_root_does_not_exist_is_not_on_this_machine_and_is_not_read_6_6_1_R3(self):
        self.standard()
        self.assertEqual(self.rows()["nowhere"]["state"], f"not on this machine: {self.tmp / 'nowhere'} is not a directory here (registered on wsl)")
        self.assertIn("not built yet", self.rows()["mac"]["state"])  # the machine field decides nothing: its root exists here, so it is read
        read = []
        real = overview._json
        with mock.patch.object(overview, "_json", lambda p: (read.append(str(p)), real(p))[1]):
            overview.inspect(overview.load_registry(self.registry), here="wsl")
        self.assertFalse([p for p in read if "/nowhere/" in p])  # not a file of it was opened
        rows = {r["name"]: r for r in overview.inspect(overview.load_registry(self.registry), here="m4-mac")}  # the same from any machine name
        self.assertIsNone(rows["proj"]["state"])
        with mock.patch.dict(os.environ, {"VIZ_MACHINE": "m4-mac"}):
            self.assertEqual(overview.this_machine(), "m4-mac")
        with mock.patch.dict(os.environ, {"VIZ_MACHINE": ""}):
            self.assertEqual(overview.this_machine(), overview.host_name())

    def test_a_project_that_cannot_be_found_has_no_folder_or_a_broken_status_is_listed_too(self):
        self.standard()
        rows = self.rows()
        self.assertIn("not on this machine:", rows["nowhere"]["state"])
        bare = self.tmp / "bare"
        bare.mkdir()
        self.register({"name": "bare", "root": str(bare), "machine": "wsl"}, {"name": "proj", "root": str(self.root), "machine": "wsl"})
        self.assertEqual(self.rows()["bare"]["state"], "no viz/ folder yet (not adopted)")
        (self.root / "viz" / "out" / "status.json").write_text("{ not json", encoding="utf-8")
        self.assertRegex(self.rows()["proj"]["state"], r"^status unreadable: ")
        (self.root / "viz" / "out" / "status.json").write_text("[]", encoding="utf-8")
        self.assertRegex(self.rows()["proj"]["state"], r"^status unreadable: ")
        self.assertEqual(self.run_all()[0], 0)  # and the page is still written


class StalenessTests(OverviewCase):
    def test_a_fresh_build_is_not_stale_and_a_ledger_changed_by_hand_makes_it_stale_until_the_page_is_rebuilt(self):
        self.standard()
        self.assertEqual(self.rows()["proj"]["stale"], [])
        self.assertEqual(self.run_all()[0], 0)
        self.assertNotIn("**stale**", self.md())
        path = self.root / "viz" / "ledger" / "steps.yaml"
        path.write_text(path.read_text(encoding="utf-8") + "- {id: s9, title: added by hand, status: planned}\n", encoding="utf-8")
        self.assertEqual(self.rows()["proj"]["stale"], ["the steps ledger changed"])
        self.assertEqual(self.run_all()[0], 0)
        row = next(l for l in self.md().splitlines() if l.startswith("| `proj` |"))
        self.assertIn("**stale**: the steps ledger changed since the page was built", row)
        self.assertEqual(self.rows()["proj2"]["stale"], [])  # only that project
        self.assertEqual(call_main("--project", str(self.root), "status")[0], 0)  # the project's viz session rebuilds the page
        self.assertEqual(self.rows()["proj"]["stale"], [])

    def test_a_viz_command_that_writes_a_ledger_refreshes_the_page_so_the_project_is_not_stale(self):
        self.standard()
        self.assertEqual(self.viz("block", "add", "a new one", "--kind", "other", "--owner", "user")[0], 0)
        self.assertEqual(self.rows()["proj"]["stale"], [])
        status = json.loads((self.root / "viz" / "out" / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(self.rows()["proj"]["blockers"]["user"], sum(1 for b in status["blocked"]["board"] if b["owner"] == "user"))

    def test_a_new_snapshot_after_the_page_was_built_makes_it_stale_too(self):
        self.standard()
        snaps = self.root / "viz" / "out" / "snapshots"
        newest = sorted(snaps.glob("*.json"))[-1]
        newest.chmod(0o644)
        newest.write_text(newest.read_text(encoding="utf-8") + " ", encoding="utf-8")  # the file changed
        self.assertTrue(any("snapshot" in w for w in self.rows()["proj"]["stale"]), self.rows()["proj"]["stale"])


class ReadOnlyTests(OverviewCase):
    def test_nothing_is_written_in_any_project_and_no_command_is_run(self):
        self.standard()
        before = {p: tree(Path(p)) for p in (self.root, self.root2, self.fresh, self.mac)}
        with mock.patch("subprocess.run", side_effect=AssertionError("a subprocess was run")), mock.patch("subprocess.Popen", side_effect=AssertionError("a subprocess was run")):
            self.assertEqual(self.run_all()[0], 0)
        self.assertEqual({p: tree(Path(p)) for p in before}, before)

    def test_it_runs_no_git_command_and_imports_no_code_of_the_project(self):
        self.standard()
        write_file(self.root / "viz" / "project.yaml", "local_modules:\n  - viz/local/boom.py\n")
        write_file(self.root / "viz" / "local" / "boom.py", "raise RuntimeError('the project code must not be imported by viz all')\n")
        subprocess.run(["git", "-C", str(self.root), "init", "-q"], check=True)  # a git work tree: the digest would run git; viz all must not
        calls = []
        real = subprocess.run
        with mock.patch("subprocess.run", lambda cmd, *a, **k: (calls.append(cmd), real(cmd, *a, **k))[1]):
            self.assertEqual(self.run_all()[0], 0)
        self.assertEqual(calls, [])
        self.assertNotIn("not read", self.md())
        self.assertIsNone(self.rows()["proj"]["state"])

    def test_the_module_does_not_import_what_could_run_the_projects_code_or_git(self):
        text = (REPO / "vizkit" / "overview.py").read_text(encoding="utf-8")
        self.assertNotIn("subprocess", text)
        self.assertNotIn(".load(", text)  # (Project(root) reads project.yaml only; .load() would import the local modules)


class PageTests(OverviewCase):
    def test_all_html_is_well_formed_offline_and_says_what_all_md_says(self):
        self.standard()
        self.assertEqual(self.run_all()[0], 0)
        page = self.out / "all.html"
        s = scan(page)
        self.assertEqual(s.errors, [])
        self.assertEqual(s.scripts, 0)
        text = page.read_text(encoding="utf-8")
        self.assertNotRegex(text, r"https?://|@import|url\(")
        self.assertNotIn("/home/", text)
        for ref in s.links + s.srcs:  # the crawl: every link is relative and resolves beside the page
            self.assertFalse(ref.startswith(("/", "http:", "https:", "file:", "//")), ref)
            self.assertTrue((self.out / ref.split("#")[0]).is_file() or ref.startswith("#"), ref)
        self.assertEqual(s.main_lines, md_lines(self.md()))  # the two forms say the same, line by line
        self.assertEqual(len(s.tables), 1)
        self.assertGreaterEqual(s.tables[0]["th_col"], len(overview.HEADER))  # header cells

    def test_the_pages_are_deterministic_apart_from_the_time_they_were_built(self):
        self.standard()
        self.assertEqual(self.run_all()[0], 0)
        first = (self.md(), (self.out / "all.html").read_text(encoding="utf-8"))
        self.assertEqual(self.run_all()[0], 0)
        self.assertEqual((self.md(), (self.out / "all.html").read_text(encoding="utf-8")), first)  # (the clock is frozen)
        with mock.patch.dict(os.environ, {"VIZ_NOW": "2026-11-12T10:00:00"}):
            self.assertEqual(self.run_all()[0], 0)
        a, b = first[0].splitlines(), self.md().splitlines()
        self.assertEqual([l for l in a if l not in b], [f"Built 2026-11-11T09:00:00 on this machine ({overview.this_machine()}) from `registry.yaml`. It reads each project's `viz/out/status.json` and `scorecard.json` and nothing else: it builds nothing, runs no git command and writes nothing in any project."])

    def test_viz_all_without_a_registry_reads_the_machines_registry_6_6_1_R3(self):
        cfg, state = self.tmp / "cfg", self.tmp / "state"
        with mock.patch.dict(os.environ, {"VIZ_CONFIG_DIR": str(cfg), "VIZ_STATE_DIR": str(state)}):
            code, out, err = call_main("all", "--out", str(self.out))
            self.assertEqual(code, 0, err)
            self.assertIn("No project is registered yet", out)  # absent means empty
            self.assertEqual(call_main("--project", str(self.root), "register", "--name", "proj")[0], 0)
            code, out, err = call_main("all")
            self.assertEqual(code, 0, err)
            self.assertIn("| `proj` |", out)
            self.assertIn(f"wrote {state / 'all' / 'ALL.md'} and {state / 'all' / 'all.html'}", out)  # under the state folder, both paths printed
            self.assertTrue((state / "all" / "all.html").is_file())

    def test_the_default_output_is_all_in_the_state_folder_6_6_1_R3(self):
        self.assertEqual(overview.default_out(), Path(os.environ["VIZ_STATE_DIR"]) / "all")
        self.assertFalse(hasattr(overview, "REGISTRY") or hasattr(overview, "OUT"))
