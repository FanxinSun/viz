"""Step 6-0-4-1 (R3): ``viz primer`` and ``viz decisions`` never open a product file. A Python audit hook (it cannot be removed once added, so each run is its own process)
fails on any ``open`` of a path the project's ``viz/products.yaml`` lists. The products of the synthetic project are generated first, so that there is something to open;
a sealed product's file is among them. The one thing that may open an unsealed product is the status page's refresh (it hashes them, as after every ledger command);
a sealed one it never opens either."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path
from unittest import mock

import yaml

from common import REPO, SYNTHETIC, TempCase

DRIVER = textwrap.dedent('''
    import glob, json, os, sys
    import yaml

    root, mode = sys.argv[1], sys.argv[2]
    sys.path.insert(0, sys.argv[3])
    prods = yaml.safe_load(open(os.path.join(root, "viz", "products.yaml"), encoding="utf-8"))
    base = os.path.join(root, yaml.safe_load(open(os.path.join(root, "viz", "project.yaml"), encoding="utf-8")).get("products_root", "."))
    only_sealed = mode.endswith("-sealed")
    files = set()
    for p in prods:
        if only_sealed and not p.get("sealed"):
            continue
        for f in glob.glob(os.path.join(base, p["path"])):
            files.add(os.path.realpath(f))
    opened = []

    def hook(event, args):
        if event == "open" and args and isinstance(args[0], (str, bytes, os.PathLike)):
            try:
                real = os.path.realpath(os.fsdecode(args[0]))
            except (TypeError, ValueError):
                return
            if real in files:
                opened.append(real)

    sys.addaudithook(hook)
    from vizkit import brief, cli, decisions, primer
    from vizkit.project import Project
    from vizkit.products import load_products
    from vizkit.watch import load_watch

    project = Project(root).load()
    if mode.startswith("library"):
        products = load_products(project)
        watch = load_watch(project, products)
        out = os.path.join(root, "audit-out")
        primer.build(project, out)
        decisions.build(project, products, watch, out)
        primer.problems(project)
        primer.inventory(project, os.path.join(root, "docs"))
        decisions.problems(project, decisions.load_spec(project), products, watch)
        brief.build(project, products, watch, out)  # step 6-0-5: the brief, with its kind: viz figures, reads only viz's own output
        brief.problems(project, products, watch)
        brief.points_data(project, brief.load_spec(project), next(f for _, f in brief._all_figure_dicts(brief.load_spec(project)) if f["kind"] == "points"))
    elif mode.startswith("cli"):
        for argv in (["decisions", "status"], ["brief", "check"], ["brief", "build"]):
            assert cli.main(["--project", root] + argv) == 0, argv
    elif mode == "control":  # the hook must see an open of a product, or the test proves nothing
        open(sorted(files)[0], "rb").close()
    print(json.dumps({"files": len(files), "opened": sorted(set(opened))}))
''')


_TEMPLATE: dict = {}


def template() -> Path:
    """The example with a sealed product that exists and a parameter that reads it, its first iteration built (so that the brief's ``kind: viz`` figures have something
    to take), made once for the module: each test works on a copy."""
    if "root" not in _TEMPLATE:
        import atexit
        import tempfile

        tmp = Path(tempfile.mkdtemp(prefix="vizkit-audit-"))
        atexit.register(shutil.rmtree, str(tmp), True)
        root = tmp / "proj"
        shutil.copytree(SYNTHETIC, root, ignore=shutil.ignore_patterns("__pycache__", "work", "out"))
        env = dict(os.environ, VIZ_NOW="2026-11-11T09:00:00")
        subprocess.run([sys.executable, "-P", "generate.py", "--config", "configs/it1.yaml", "--out", "work"], cwd=root, check=True, env=env, capture_output=True)
        # a sealed product that exists, and a parameter that reads it
        with (root / "viz" / "products.yaml").open("a", encoding="utf-8") as fh:
            fh.write("- id: hidden_counts\n  stage: measurement\n  produced_by: measure\n  role: product\n  path: hidden_counts.json\n  format: json\n  sealed:\n    until_step: s6\n")
        (root / "work" / "hidden_counts.json").write_text('{"x": {"value": 0.8, "unc": 0.1}}', encoding="utf-8")
        with (root / "viz" / "watch.yaml").open("a", encoding="utf-8") as fh:
            fh.write("- id: hidden_value\n  name: a hidden value\n  form: scalar\n  how:\n    reader: json\n    source: hidden_counts.json\n    value: x.value\n    unc: x.unc\n"
                     "  uncertainty: from the file\n  why_it_matters: a toy sealed value\n  expectation:\n    kind: band\n    lo: 0\n    hi: 1\n    source: toy\n    set_by: toy\n"
                     "    approved_by: n/a\n    set_on: 2026-11-10\n  significance:\n    nsigma: 3\n")
        for name in ("primer.yaml", "decisions.yaml"):  # step 6-0-5: the old specs are test data now, for the libraries of primer.py and decisions.py
            shutil.copy(Path(__file__).resolve().parent / "fixtures" / name, root / "viz" / name)
        spec = yaml.safe_load((root / "viz" / "decisions.yaml").read_text(encoding="utf-8"))
        spec["parameters"]["hidden_value"] = {"topic": "measurements", "what": "a value that is not looked at yet", "expectation": "D3", "rule": "D1", "action": "D2", "sealed": True}
        (root / "viz" / "decisions.yaml").write_text(yaml.safe_dump(spec, sort_keys=False, allow_unicode=True), encoding="utf-8")
        brief = yaml.safe_load((root / "viz" / "brief.yaml").read_text(encoding="utf-8"))  # step 6-0-5: the brief holds the same sealed parameter
        brief["parameters"]["hidden_value"] = dict(spec["parameters"]["hidden_value"])
        (root / "viz" / "brief.yaml").write_text(yaml.safe_dump(brief, sort_keys=False, allow_unicode=True), encoding="utf-8")
        for argv in (["iter", "open", "data as found", "--id", "it1", "--step", "s2", "--config", "configs/it1.yaml"], ["build"]):
            proc = subprocess.run([str(REPO / "bin" / "viz"), "--project", str(root), *argv], cwd=root, env=env, capture_output=True, text=True)
            assert proc.returncode == 0, proc.stderr[-1500:]
        _TEMPLATE["root"] = root
    return _TEMPLATE["root"]


class NoProductOpenedTests(TempCase):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "proj"
        shutil.copytree(template(), self.root)
        (self.tmp / "driver.py").write_text(DRIVER, encoding="utf-8")
        self.env = dict(os.environ, VIZ_NOW="2026-11-11T09:00:00")

    def run_driver(self, mode: str) -> dict:
        proc = subprocess.run([sys.executable, "-P", str(self.tmp / "driver.py"), str(self.root), mode, str(REPO)], cwd=self.tmp, env=self.env, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        return json.loads(proc.stdout.strip().split("\n")[-1])

    def test_the_audit_hook_sees_an_open_of_a_product(self):
        res = self.run_driver("control")  # the negative case: the same hook, and one deliberate open
        self.assertGreater(res["files"], 5)
        self.assertEqual(len(res["opened"]), 1)

    def test_the_builds_and_the_checks_open_no_product_file_at_all(self):
        res = self.run_driver("library")
        self.assertGreater(res["files"], 5)  # the products exist: this is not an empty folder
        self.assertEqual(res["opened"], [])

    def test_the_commands_never_open_a_sealed_product(self):
        res = self.run_driver("cli-sealed")
        self.assertEqual(res["files"], 1)
        self.assertTrue((self.root / "work" / "hidden_counts.json").is_file())
        self.assertEqual(res["opened"], [])
