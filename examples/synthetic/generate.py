#!/usr/bin/env python3
"""A deterministic toy pipeline: the test bed of the viz tools (step 1).

    generate.py --config configs/it2.yaml --out work       write the data products of one iteration
    generate.py --config configs/it4.yaml --set cut=1.2 --out /tmp/x    the same with one config key overridden (repeatable)
    generate.py --write-refs refs                         (re)write the committed reference files

The same config always gives byte-identical products (fixed seeds, no clock, no randomness beyond the seeds). The
environment variable SYNTH_HIDDEN_STATE=1 is a *hidden* input that the config does not capture: it changes only the
product that ``repro_probe`` reads (probe.json), which is how a non-reproducible result is planted.

Two optional config keys (step 3; a config that omits them behaves as before):
  cut        a knob, default 1.0, that tightens the selection: the efficiency of the selection is
             ``selection_efficiency - 0.07 (cut - 1)``, so ``sel_eff`` falls as ``cut`` rises (a probe scans it); the events a stage
             removes are always accounted for in cutflow.json, so ``events_lost`` stays 0 at every value
  nan_noise  true writes NaN as the value of ``noise_level`` in scalars.json (a corrupted product; the build's checks fail)

Products (all in the --out directory; stale ones from an earlier iteration are removed first):
  raw_events.csv   run,event,pt                 the inputs as acquired (constant in every iteration)
  cutflow.json     the selection's bookkeeping: events_in, removed, events_out
  skim.csv         the events that passed; with ``drop_bug_events`` > 0 some are silently lost (the planted bug)
  scalars.json     calib_offset, sel_eff, peak_width, noise_level, cost_per_event, mean_pt, bkg_ratio (value, unc)
  spectrum.csv     x_lo,x_hi,y,unc               ten bins
  fit.json         params, errors, corr, corr_unc
  aux.json         written only when ``write_aux`` is true
  runs.json        the flagged runs
  pt_sample.npz    pt: 2000 values
  probe.json       value, unc
  model_pattern.csv  x_lo,x_hi,y,unc   twenty bins on [0, 20): the reference times (1 + s (x - 10)), a coherent residual
  model_noise.csv    x_lo,x_hi,y,unc   the same bins: the reference plus Gaussian noise of its combined uncertainty
The two model curves do not depend on the configuration: they are the same in every iteration (refs/model_ref.csv is their reference).
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
from pathlib import Path

import numpy as np
import yaml

PRODUCT_FILES = ["raw_events.csv", "cutflow.json", "skim.csv", "scalars.json", "spectrum.csv", "fit.json", "aux.json", "runs.json",
                 "pt_sample.npz", "probe.json", "model_pattern.csv", "model_noise.csv"]
N_BINS = 10
MODEL_BINS = 20
UNC_REFERENCE, UNC_MODEL = 0.05, 0.02  # relative uncertainty of the reference and of the model curves
PATTERN_SLOPE = -0.010  # model_pattern = ref (1 + s (x - 10)): the residual is positive below x = 10 and negative above (two runs)
NOISE_SEED = 12  # model_noise: with this seed chi2/ndf = 0.94 and the runs test gives p = 0.73
N_SAMPLE = 2000
REQUIRED = ["n_events", "raw_seed", "sample_seed", "selection_efficiency", "sel_eff_unc", "drop_bug_events", "write_aux", "calib_offset",
            "peak_width", "noise_level", "cost_per_event", "bkg_ratio", "spectrum", "fit", "aux", "flagged_runs", "probe"]
OPTIONAL = {"cut": 1.0, "nan_noise": False}  # keys a config may leave out, with their defaults (step 3)
CUT_SLOPE = 0.07  # the selection efficiency falls by this much per unit of the knob ``cut``


def nominal_spectrum() -> np.ndarray:
    """A falling spectrum: 800 exp(-(i + 0.5)/3) in ten unit bins."""
    return 800.0 * np.exp(-(np.arange(N_BINS) + 0.5) / 3.0)


def exp_sample(seed: int, n: int) -> np.ndarray:
    """Exponential(1) values by inversion of a uniform stream; only the bit-generator stream is relied upon."""
    u = np.random.default_rng(seed).random(n)
    return -np.log1p(-u)


def normal_sample(seed: int, n: int) -> np.ndarray:
    """Standard normal values by the Box-Muller transform of a uniform stream (only the bit-generator stream is relied upon)."""
    u1, u2 = np.random.default_rng(seed).random((2, n))
    return np.sqrt(-2.0 * np.log1p(-u1)) * np.cos(2.0 * np.pi * u2)


def model_curves(noise_seed: int = NOISE_SEED) -> dict:
    """The reference curve and the two model curves on twenty bins: ``{"ref", "unc_ref", "unc_model", "pattern", "noise"}`` (arrays)."""
    xc = np.arange(MODEL_BINS) + 0.5
    ref = 200.0 + 120.0 * np.sin(np.pi * xc / MODEL_BINS)
    unc_ref, unc_model = UNC_REFERENCE * ref, UNC_MODEL * ref
    pattern = ref * (1.0 + PATTERN_SLOPE * (xc - MODEL_BINS / 2.0))
    noise = ref + normal_sample(noise_seed, MODEL_BINS) * np.sqrt(unc_ref ** 2 + unc_model ** 2)
    return {"ref": ref, "unc_ref": unc_ref, "unc_model": unc_model, "pattern": pattern, "noise": noise}


def write_json(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, sort_keys=True, indent=1) + "\n", encoding="utf-8")


def write_csv(path: Path, header, rows) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def load_config(path: str, overrides=()) -> dict:
    """The config of one iteration, with ``key=value`` overrides applied (the value is read as YAML: ``1.2``, ``true``, ``[1, 2]``)."""
    cfg = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    known = set(REQUIRED) | set(OPTIONAL)
    for item in overrides:
        key, equals, text = item.partition("=")
        if not equals or key not in known:
            sys.exit(f"--set {item!r}: expected key=value, the key one of {sorted(known)}")
        cfg[key] = yaml.safe_load(text)
    missing = [k for k in REQUIRED if k not in cfg]
    extra = sorted(set(cfg) - known)
    if missing or extra:
        sys.exit(f"{path}: missing keys {missing}, unknown keys {extra}")
    for key, default in OPTIONAL.items():
        cfg.setdefault(key, default)
    return cfg


def generate(cfg: dict, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for name in PRODUCT_FILES:  # nothing from an earlier iteration may linger
        (out / name).unlink(missing_ok=True)

    # ---- the inputs as acquired: constant in every iteration -----------------------------------------------
    n = int(cfg["n_events"])
    pt = exp_sample(int(cfg["raw_seed"]), n)
    events = [(101 + (i * 10) // n, i + 1, f"{pt[i]:.6f}") for i in range(n)]
    write_csv(out / "raw_events.csv", ["run", "event", "pt"], events)

    # ---- selection: the lowest-pt events are removed; the skim holds the rest ---------------------------------
    efficiency = float(cfg["selection_efficiency"]) - CUT_SLOPE * (float(cfg["cut"]) - 1.0)  # the knob ``cut`` tightens the selection
    if not 0.0 < efficiency <= 1.0:
        sys.exit(f"cut = {cfg['cut']} gives a selection efficiency of {efficiency:g}, outside (0, 1]")
    removed = int(round((1.0 - efficiency) * n))
    order = np.argsort(pt, kind="stable")
    gone = np.zeros(n, dtype=bool)
    gone[order[:removed]] = True
    kept = [e for e, g in zip(events, gone) if not g]
    write_json(out / "cutflow.json", {"stage": "selection", "events_in": n, "removed": removed, "events_out": n - removed})
    lost = int(cfg["drop_bug_events"])  # the planted bug: events vanish after the cutflow was written
    write_csv(out / "skim.csv", ["run", "event", "pt"], kept[: len(kept) - lost] if lost else kept)

    # ---- the pT sample and the scalars ---------------------------------------------------------------------
    sample = exp_sample(int(cfg["sample_seed"]), N_SAMPLE)
    np.savez(out / "pt_sample.npz", pt=sample)
    scalars = {
        "calib_offset": dict(cfg["calib_offset"]),
        "sel_eff": {"value": (n - removed) / n, "unc": float(cfg["sel_eff_unc"])},
        "peak_width": dict(cfg["peak_width"]),
        "noise_level": dict(cfg["noise_level"], value=float("nan")) if cfg["nan_noise"] else dict(cfg["noise_level"]),  # NaN: a corrupted product
        "cost_per_event": dict(cfg["cost_per_event"]),
        "mean_pt": {"value": float(sample.mean()), "unc": float(sample.std(ddof=1) / math.sqrt(N_SAMPLE))},
        "bkg_ratio": dict(cfg["bkg_ratio"]),
    }
    write_json(out / "scalars.json", scalars)

    # ---- the spectrum: nominal x (1 + small deterministic jitter), plus an optional bump in one bin ----------
    sp = cfg["spectrum"]
    nominal = nominal_spectrum()
    jitter = float(sp["jitter"]) * np.sin(float(sp["jitter_seed"]) * (np.arange(N_BINS) + 1) * 1.7 + 0.3)
    y = nominal * (1.0 + jitter)
    if sp["bump_bin"] is not None:
        y[int(sp["bump_bin"])] *= float(sp["bump_factor"])
    unc = float(sp["rel_unc"]) * nominal
    write_csv(out / "spectrum.csv", ["x_lo", "x_hi", "y", "unc"], [(i, i + 1, f"{y[i]:.10g}", f"{unc[i]:.10g}") for i in range(N_BINS)])

    # ---- the fit ---------------------------------------------------------------------------------------------
    fit = cfg["fit"]
    r12 = float(fit["rho12"])
    corr = [[1.0, r12, 0.2], [r12, 1.0, -0.3], [0.2, -0.3, 1.0]]
    corr_unc = [[0.0, 0.01, 0.01], [0.01, 0.0, 0.01], [0.01, 0.01, 0.0]]  # rho12 = 0.95 +- 0.01 is 5 sigma above the bound 0.9
    write_json(out / "fit.json", {"model": fit["model"], "params": fit["params"], "errors": fit["errors"], "corr": corr, "corr_unc": corr_unc})

    # ---- the auxiliary product (missing in the iteration that does not write it), runs, probe ---------------
    if cfg["write_aux"]:
        write_json(out / "aux.json", {"ratio": dict(cfg["aux"])})
    write_json(out / "runs.json", {"flagged": sorted(int(r) for r in cfg["flagged_runs"])})
    probe = dict(cfg["probe"])
    if os.environ.get("SYNTH_HIDDEN_STATE") == "1":
        probe["value"] = probe["value"] + 0.2  # the hidden state: not in the config, not in the code, not in the inputs
    write_json(out / "probe.json", probe)

    # ---- the two model curves: the same in every iteration -------------------------------------------------------
    m = model_curves()
    for name, y in (("model_pattern.csv", m["pattern"]), ("model_noise.csv", m["noise"])):
        write_csv(out / name, ["x_lo", "x_hi", "y", "unc"], [(i, i + 1, f"{y[i]:.10g}", f"{m['unc_model'][i]:.10g}") for i in range(MODEL_BINS)])


def write_refs(directory: Path) -> None:
    """The committed references: the spectrum band (+-10 % of the nominal), the fit reference, a reference pT sample, the model curve."""
    directory.mkdir(parents=True, exist_ok=True)
    nominal = nominal_spectrum()
    write_csv(directory / "spectrum_band.csv", ["bin", "lo", "hi"], [(i, f"{0.9 * nominal[i]:.10g}", f"{1.1 * nominal[i]:.10g}") for i in range(N_BINS)])
    write_json(directory / "fit_reference.json", {"params": [1.02, 1.95, 0.51], "errors": [0.01, 0.02, 0.005]})
    ref = exp_sample(22, N_SAMPLE)
    write_csv(directory / "pt_reference.csv", ["pt"], [(f"{v:.8f}",) for v in ref])
    m = model_curves()
    write_csv(directory / "model_ref.csv", ["x_lo", "x_hi", "y", "unc"], [(i, i + 1, f"{m['ref'][i]:.10g}", f"{m['unc_ref'][i]:.10g}") for i in range(MODEL_BINS)])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config", help="the configuration of one iteration (YAML)")
    ap.add_argument("--out", help="the directory the products are written to")
    ap.add_argument("--set", dest="overrides", action="append", default=[], metavar="KEY=VALUE", help="override one config key (repeatable)")
    ap.add_argument("--write-refs", metavar="DIR", help="(re)write the committed reference files")
    args = ap.parse_args(argv)
    if args.write_refs:
        write_refs(Path(args.write_refs))
        return 0
    if not (args.config and args.out):
        ap.error("--config and --out are required (or --write-refs)")
    generate(load_config(args.config, args.overrides), Path(args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
