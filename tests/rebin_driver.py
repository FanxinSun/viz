"""The manager's probe of the first pass: a curve whose binning changes once, 10 -> 20 -> 20 -> 20 bins.

    run_rebinning(root, viz)

``viz(*args)`` runs one command of the command line against the project in ``root`` and returns ``(exit code, stdout,
stderr)``: either in-process (``common.call_main``) or as a subprocess of ``bin/viz`` (``common.run_viz``). The function plays
four iterations, each: write the data, ``viz iter open``, ``viz build``, ``viz iter close``; and returns what each build
said. The expected outcome (1-9): ``unknown / compare_failed`` at the second iteration (the binning changed), then
``as_expected / within_no_change`` at the third and the fourth, each with the immediately preceding iteration as its previous.
"""

from __future__ import annotations

import json
from pathlib import Path

from common import write_file

BINS = [10, 20, 20, 20]

WATCH = (
    "- id: spectrum\n"
    "  name: a rebinned spectrum\n"
    "  form: curve\n"
    "  how: {reader: csv, source: spec.csv, x_lo: lo, x_hi: hi, y: y, unc: u}\n"
    "  expectation: {kind: band, lo: 0, hi: 100, source: rebinning probe, set_on: '2026-11-10'}\n"
    "  significance: {nsigma: 3}\n"
)


def spec_csv(nbins: int) -> str:
    """The same spectrum (constant 50 +- 1 in a band [0, 100]) between 0 and 10, in ``nbins`` equal bins."""
    width = 10.0 / nbins
    rows = [f"{i * width:g},{(i + 1) * width:g},50,1" for i in range(nbins)]
    return "lo,hi,y,u\n" + "\n".join(rows) + "\n"


def make_rebinning_project(base: Path) -> Path:
    root = Path(base) / "rebin"
    write_file(root / "viz" / "watch.yaml", WATCH)
    return root


def run_rebinning(root: Path, viz) -> list:
    results = []
    for i, nbins in enumerate(BINS, start=1):
        iid = f"it{i}"
        write_file(root / "spec.csv", spec_csv(nbins))
        steps = {}
        steps["open"] = viz("iter", "open", f"the spectrum in {nbins} bins", "--id", iid)
        steps["build"] = viz("build")
        card = json.loads((root / "viz" / "out" / "scorecard.json").read_text(encoding="utf-8"))
        md = (root / "viz" / "out" / "SCORECARD.md").read_text(encoding="utf-8")
        steps["close"] = viz("iter", "close", "--reason", f"{nbins} bins")
        row = {r["id"]: r for r in card["parameters"]}["spectrum"]
        results.append({"id": iid, "bins": nbins, "steps": steps, "card": card, "md": md, "row": row})
    results[-1]["why"] = viz("why", "spectrum")
    return results


def assert_rebinning_outcome(tc, results) -> None:
    """The outcome 1-9 asks for: unknown / compare_failed at the second iteration (the binning changed), then as_expected /
    within_no_change at the third and the fourth, each with the immediately preceding iteration as its previous."""
    tc.assertEqual([r["bins"] for r in results], BINS)
    got = [(r["id"], r["row"]["verdict"], r["row"]["reason"], r["row"]["previous_iteration"]) for r in results]
    tc.assertEqual(got, [
        ("it1", "as_expected", "within_first", None),
        ("it2", "unknown", "compare_failed", "it1"),  # the binning changed: no comparison, but it1 is still the previous
        ("it3", "as_expected", "within_no_change", "it2"),  # compared with it2 (20 bins), not with the old binning
        ("it4", "as_expected", "within_no_change", "it3"),
    ])
    tc.assertEqual([r["steps"]["build"][0] for r in results], [0, 2, 0, 0])  # exit 2 only where a value is unknown
    for r in results:
        tc.assertEqual(r["steps"]["open"][0], 0, r["steps"]["open"][2])
        tc.assertEqual(r["steps"]["close"][0], 0, r["steps"]["close"][2])
