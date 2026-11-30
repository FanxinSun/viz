#!/usr/bin/env python3
"""Writes ``docs/toy-reference.pdf``: the one small reference PDF of the synthetic project (step 6-0-4, R4), so that the primer's cut-out and its tables have
something to be cut from and read. It is a toy: a page with a framed plot ("Figure 1"), two small tables ("Table I", "Table II") and a few lines. It is not a paper
and describes no real measurement. Deterministic: running it again writes the same bytes.

Step 6-0-5 (R10) grew the note, so that the target of the sample brief is like a real project's: a second page with "Figure 2" (the toy spectrum in each of the three
run periods, three panels) and "Table III" (the peak's position and width in each period), and the tables as HEPData-style CSV files in ``docs/hepdata/`` (the three
tables and the three spectra). Page 1 is unchanged. Every number of the second page and of the CSV files is computed here from the constants below, and written
to both: the sample brief copies them from the note.

Usage: python3 examples/synthetic/make_toy_reference.py [OUT.pdf [HEPDATA_DIR]]    (default: docs/toy-reference.pdf and docs/hepdata/ beside this file)
"""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402

HERE = Path(__file__).resolve().parent
# where the plot's frame is on the page, as fractions of the page (left, bottom, width, height): the primer sample cuts around it
PLOT = (0.15, 0.52, 0.70, 0.30)
# the toy's three run periods (step 6-0-5): the peak of each period, the constants of page 2 and of the CSV files
PERIODS = (1, 2, 3)
AMPLITUDE = (88.0, 95.0, 90.0)
POSITION = (5.00, 5.10, 4.95)
WIDTH = (1.00, 1.05, 0.98)
POSITION_ERR = ((0.04, 0.05), (0.05, 0.05), (0.04, 0.04))  # (low, high)
WIDTH_ERR = ((0.03, 0.03), (0.04, 0.05), (0.03, 0.04))
EFFICIENCY = (("period 1", 0.78, 0.76), ("period 2", 0.81, 0.80), ("period 3", 0.80, 0.82))  # (period, toy simulation, toy data): Table I
EVENTS = (("period 1", 10), ("period 2", 12), ("period 3", 11))  # Table II, thousands
BINS = np.linspace(0, 10, 11)


def spectrum(k: int):
    """The toy spectrum of period k (0, 1, 2): counts in the 11 bins, rounded, and their statistical errors, rounded to one decimal."""
    y = AMPLITUDE[k] * np.exp(-0.5 * ((BINS - POSITION[k]) / WIDTH[k]) ** 2) + 6.0 * np.exp(-BINS / 5.0)
    y = np.round(y).astype(int)
    return y, np.round(np.sqrt(y), 1)


def write_csv(path: Path, name: str, description: str, header: str, rows) -> None:
    lines = [f"#: name: {name}", f"#: description: {description}", "#: keyword: toy example, made for the viz synthetic example", header]
    lines += [",".join(str(c) for c in r) for r in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_tables(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    write_csv(out / "table1_efficiency.csv", "Table I", "Selection efficiency of the toy detector in three run periods, in the simulation and in the data.",
              "period,toy_simulation,toy_data", [(r[0].split()[1], r[1], r[2]) for r in EFFICIENCY])
    write_csv(out / "table2_events.csv", "Table II", "Events collected by the toy detector in the three run periods, in thousands.", "period,events_thousands",
              [(r[0].split()[1], r[1]) for r in EVENTS])
    write_csv(out / "table3_peak.csv", "Table III", "Position and width of the toy peak in each run period, with their errors (low, high).",
              "period,position,position_dlow,position_dhigh,width,width_dlow,width_dhigh",
              [(PERIODS[k], POSITION[k], *POSITION_ERR[k], WIDTH[k], *WIDTH_ERR[k]) for k in range(3)])
    for k in range(3):
        y, dy = spectrum(k)
        write_csv(out / f"fig2_period{k + 1}.csv", f"Fig. 2, panel {k + 1}", f"The toy spectrum in run period {k + 1}, in arbitrary units: counts in each bin.",
                  "x,y,dy", [(int(x), int(c), float(e)) for x, c, e in zip(BINS, y, dy)])


def page_two() -> plt.Figure:
    fig = plt.figure(figsize=(8.5, 11))
    fig.text(0.5, 0.94, "A toy reference note (continued)", ha="center", fontsize=16, fontweight="bold")
    for k in range(3):
        ax = fig.add_axes((0.10 + 0.29 * k, 0.66, 0.25, 0.20))
        y, dy = spectrum(k)
        ax.errorbar(BINS, y, yerr=dy, fmt="o", color="#333333", markersize=3, elinewidth=0.8)
        ax.set_xlim(-0.5, 10.5)
        ax.set_ylim(0, 110)
        ax.set_xlabel("toy pT bin", fontsize=8)
        if k == 0:
            ax.set_ylabel("toy events", fontsize=8)
        ax.set_title(f"period {k + 1}", fontsize=9)
        ax.tick_params(labelsize=7)
    fig.text(0.10, 0.60, "FIG. 2: The toy spectrum in each of the three run periods, in arbitrary units.", fontsize=9)
    fig.text(0.15, 0.53, "Peak position and width per run period", fontsize=9, fontweight="bold")
    rows = [("period", "position", "width")] + [(f"period {k + 1}", f"{POSITION[k]:.2f} (+{POSITION_ERR[k][1]:.2f} -{POSITION_ERR[k][0]:.2f})",
                                               f"{WIDTH[k]:.2f} (+{WIDTH_ERR[k][1]:.2f} -{WIDTH_ERR[k][0]:.2f})") for k in range(3)]
    for i, row in enumerate(rows):
        for j, cell in enumerate(row):
            fig.text(0.15 + 0.22 * j, 0.505 - 0.022 * i, cell, fontsize=9)
    fig.text(0.15, 0.40, "TABLE III: Position and width of the toy peak in each run period, in toy pT bins.", fontsize=9)
    return fig


def main(out: Path, hepdata: Path) -> None:
    fig = plt.figure(figsize=(8.5, 11))  # a letter page, 612 x 792 pt
    fig.text(0.5, 0.94, "A toy reference note", ha="center", fontsize=16, fontweight="bold")
    fig.text(0.5, 0.91, "Made for the viz synthetic example. It is not a paper and describes no real measurement.", ha="center", fontsize=9)
    ax = fig.add_axes(PLOT)
    x = np.linspace(0, 10, 11)
    y = np.array([4, 7, 12, 25, 55, 90, 62, 28, 14, 8, 5], dtype=float)
    ax.bar(x, y, width=0.8, color="#cfd8ea", edgecolor="#555555")
    ax.set_xlim(-0.5, 10.5)
    ax.set_ylim(0, 100)
    ax.set_xlabel("toy pT bin")
    ax.set_ylabel("toy events")
    for sp in ax.spines.values():
        sp.set_linewidth(1.2)
    fig.text(0.15, 0.46, "FIG. 1: The toy spectrum: a single peak on a falling background, in arbitrary units.", fontsize=9)
    fig.text(0.15, 0.40, "Selection efficiency per run period", fontsize=9, fontweight="bold")
    rows = [("period", "toy simulation", "toy data"), ("period 1", "0.78", "0.76"), ("period 2", "0.81", "0.80"), ("period 3", "0.80", "0.82")]
    for i, row in enumerate(rows):
        for j, cell in enumerate(row):
            fig.text(0.15 + 0.22 * j, 0.375 - 0.022 * i, cell, fontsize=9)
    fig.text(0.15, 0.275, "TABLE I: Selection efficiency of the toy detector in three run periods, in the simulation and in the data.", fontsize=9)
    fig.text(0.15, 0.23, "Events per run period (thousands)", fontsize=9, fontweight="bold")
    rows = [("period", "events"), ("period 1", "10"), ("period 2", "12"), ("period 3", "11")]
    for i, row in enumerate(rows):
        for j, cell in enumerate(row):
            fig.text(0.15 + 0.22 * j, 0.205 - 0.022 * i, cell, fontsize=9)
    fig.text(0.15, 0.105, "TABLE II: Events collected by the toy detector in the three run periods.", fontsize=9)
    with PdfPages(out, metadata={"Creator": None, "Producer": None, "CreationDate": None, "ModDate": None}) as pdf:
        pdf.savefig(fig)
        plt.close(fig)
        two = page_two()
        pdf.savefig(two)
        plt.close(two)
    write_tables(hepdata)


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "docs" / "toy-reference.pdf", Path(sys.argv[2]) if len(sys.argv) > 2 else HERE / "docs" / "hepdata")
