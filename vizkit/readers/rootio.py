"""``root``: values from a ROOT file, through PyROOT (imported when the reader is used).

    root  source; object (+ density for a TH1); or tree + branch                                  -> curve, matrix, sample

* **TH1** (not TH2/TH3) -> a curve of bins: the bin contents with ``GetBinError`` (``density`` is required: true divides
  contents and errors by the bin width, false leaves them). Under- and overflow bins are not read.
* **TH2** -> a matrix: ``value[i][j]`` is the content of x bin i+1 and y bin j+1 (rows are x), with ``GetBinError`` as ``unc``.
* **TGraph / TGraphErrors / TGraphAsymmErrors** -> a curve of points (x, y); the uncertainty is ``ey`` (``eyl`` and ``eyh`` for
  the asymmetric graph, kept as ``unc_lo`` and ``unc_hi``, ``unc`` their mean); a plain TGraph has none.
* **TTree** (``tree`` and ``branch``, no ``object``) -> a sample: the values of a scalar numeric branch.

Without PyROOT the parameter is unknown with "the ROOT reader needs PyROOT: name ROOT's Python folder in sys_path of the machine's config.yaml, and run viz from a shell with ROOT's environment (viz doctor shows both)".
"""

from __future__ import annotations

import math

import numpy as np

from ..errors import ReaderError, SpecError
from ..registry import register_extractor
from .basic import _check_how

NEEDS_ROOT = "the ROOT reader needs PyROOT: name ROOT's Python folder in sys_path of the machine's config.yaml, and run viz from a shell with ROOT's environment (viz doctor shows both)"


def _v_root(spec, form):
    _check_how(spec, "root", required=("source",), optional=("object", "density", "tree", "branch"))
    has_object, has_tree = "object" in spec, "tree" in spec or "branch" in spec
    if has_object == has_tree:
        raise SpecError("reader 'root' needs either object (a histogram or graph) or tree and branch (a sample), not both and not neither")
    if has_tree:
        if "tree" not in spec or "branch" not in spec:
            raise SpecError("reader 'root': a tree needs both tree and branch")
        if form.name != "sample":
            raise SpecError(f"reader 'root' reads a tree branch as a sample; the parameter's form is '{form.name}'")
    else:
        if form.name not in ("curve", "matrix"):
            raise SpecError(f"reader 'root' reads a histogram or graph as a curve or a matrix; the parameter's form is '{form.name}'")
    if "density" in spec and not isinstance(spec["density"], bool):
        raise SpecError("reader 'root': density is true or false")


def pyroot():
    """The ROOT module, or a ReaderError that says how to get it."""
    try:
        import ROOT
    except ImportError:
        raise ReaderError(NEEDS_ROOT) from None
    return ROOT


def _floats(ptr, n: int) -> np.ndarray:
    return np.array([ptr[i] for i in range(n)], dtype=float)


@register_extractor("root", validate=_v_root)
def read_root(spec, form, ctx):
    """A histogram, graph or tree branch from a ROOT file. See the module docstring."""
    path = ctx.path_for(spec)
    where = ctx.show(path)
    ROOT = pyroot()
    ROOT.gROOT.SetBatch(True)
    try:  # newer PyROOT raises OSError for a file it cannot open, older versions return a zombie or None
        f = ROOT.TFile.Open(str(path))
    except OSError:
        f = None
    if not f or f.IsZombie():
        raise ReaderError(f"{where}: cannot open as a ROOT file")
    try:
        if "tree" in spec:
            return _branch(ROOT, f, path, spec, where)
        obj = f.Get(spec["object"])
        if not obj:
            names = [k.GetName() for k in f.GetListOfKeys()][:8]
            raise ReaderError(f"{where}: no object '{spec['object']}' (keys: {', '.join(names) or 'none'})")
        at = f"{where}: object '{spec['object']}' ({obj.ClassName()})"
        if obj.InheritsFrom("TH2"):
            if form.name != "matrix":
                raise ReaderError(f"{at} is a TH2, which gives a matrix; the parameter's form is '{form.name}'")
            return _th2(obj)
        if obj.InheritsFrom("TH1") and not obj.InheritsFrom("TH3"):
            if form.name != "curve":
                raise ReaderError(f"{at} is a TH1, which gives a curve; the parameter's form is '{form.name}'")
            if "density" not in spec:
                raise ReaderError(f"{at}: a histogram needs density: true or false (divide by the bin width, or not)")
            return _th1(obj, spec["density"])
        if obj.InheritsFrom("TGraph"):
            if form.name != "curve":
                raise ReaderError(f"{at} is a graph, which gives a curve of points; the parameter's form is '{form.name}'")
            return _graph(obj)
        raise ReaderError(f"{at} is not a TH1, TH2, TGraph or TTree that the root reader can read")
    finally:
        f.Close()


def _th1(h, density: bool) -> dict:
    n = h.GetNbinsX()
    lo = np.array([h.GetBinLowEdge(i) for i in range(1, n + 1)])
    width = np.array([h.GetBinWidth(i) for i in range(1, n + 1)])
    val = np.array([h.GetBinContent(i) for i in range(1, n + 1)])
    unc = np.array([h.GetBinError(i) for i in range(1, n + 1)])
    if density:
        val, unc = val / width, unc / width
    return {"x_lo": lo.tolist(), "x_hi": (lo + width).tolist(), "value": val.tolist(), "unc": unc.tolist()}


def _th2(h) -> dict:
    nx, ny = h.GetNbinsX(), h.GetNbinsY()
    val = [[h.GetBinContent(i, j) for j in range(1, ny + 1)] for i in range(1, nx + 1)]
    unc = [[h.GetBinError(i, j) for j in range(1, ny + 1)] for i in range(1, nx + 1)]
    return {"value": val, "unc": unc}


def _graph(g) -> dict:
    n = g.GetN()
    if n == 0:
        raise ReaderError("the graph has no points")
    out = {"x": _floats(g.GetX(), n).tolist(), "value": _floats(g.GetY(), n).tolist(), "unc": None}
    if g.InheritsFrom("TGraphAsymmErrors"):
        lo, hi = _floats(g.GetEYlow(), n), _floats(g.GetEYhigh(), n)
        out["unc"] = ((lo + hi) / 2.0).tolist()
        if not np.array_equal(lo, hi):
            out["unc_lo"], out["unc_hi"] = lo.tolist(), hi.tolist()
    elif g.InheritsFrom("TGraphErrors"):
        out["unc"] = _floats(g.GetEY(), n).tolist()
    return out


def _branch(ROOT, f, path, spec, where) -> dict:
    tree = f.Get(spec["tree"])
    if not tree or not tree.InheritsFrom("TTree"):
        raise ReaderError(f"{where}: no TTree '{spec['tree']}'")
    names = [b.GetName() for b in tree.GetListOfBranches()]
    if spec["branch"] not in names:
        raise ReaderError(f"{where}: tree '{spec['tree']}' has no branch '{spec['branch']}' (branches: {', '.join(names[:12])})")
    arr = ROOT.RDataFrame(tree).AsNumpy([spec["branch"]])[spec["branch"]]
    try:
        values = np.asarray(arr, dtype=float)
    except (TypeError, ValueError):
        raise ReaderError(f"{where}: branch '{spec['branch']}' is not a scalar numeric branch") from None
    if values.ndim != 1:
        raise ReaderError(f"{where}: branch '{spec['branch']}' is not a scalar branch (got shape {values.shape})")
    if values.size == 0:
        raise ReaderError(f"{where}: branch '{spec['branch']}' has no entries")
    if not np.all(np.isfinite(values)):
        raise ReaderError(f"{where}: branch '{spec['branch']}' has NaN or infinite entries")
    return {"values": values}
