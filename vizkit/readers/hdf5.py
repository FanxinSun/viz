"""``hdf5``: a dataset of an HDF5 file, through h5py (imported when the reader is used).

    hdf5  source, dataset (its path in the file)                                                  -> vector, matrix, sample

A one-dimensional dataset is a vector (or a sample), a two-dimensional one a matrix; a sample is the dataset flattened.
Without h5py the parameter is unknown and the message says what to do.
"""

from __future__ import annotations

import numpy as np

from ..errors import ReaderError, SpecError
from ..registry import register_extractor
from .basic import _check_how, _need_form

NEEDS_H5PY = "the HDF5 reader needs h5py, which this python does not have: use a python that has it, or convert the dataset to npz or csv"


def _v_hdf5(spec, form):
    _check_how(spec, "hdf5", required=("source", "dataset"))
    _need_form("hdf5", form, ("vector", "matrix", "sample"))


@register_extractor("hdf5", validate=_v_hdf5)
def read_hdf5(spec, form, ctx):
    """A dataset of an HDF5 file. See the module docstring."""
    path = ctx.path_for(spec)
    where = ctx.show(path)
    try:
        import h5py
    except ImportError:
        raise ReaderError(NEEDS_H5PY) from None
    try:
        with h5py.File(path, "r") as f:
            if spec["dataset"] not in f:
                raise ReaderError(f"{where}: no dataset '{spec['dataset']}' (members: {', '.join(list(f)[:8]) or 'none'})")
            data = np.array(f[spec["dataset"]][()], dtype=float)
    except OSError as exc:
        raise ReaderError(f"{where}: not a readable HDF5 file: {exc}") from None
    at = f"{where}: dataset '{spec['dataset']}'"
    if form.name == "sample":
        return {"values": data.ravel()}
    if form.name == "vector":
        if data.ndim != 1:
            raise ReaderError(f"{at} is {data.ndim}-dimensional; a vector needs a 1-d dataset")
        return {"value": data.tolist(), "unc": None}
    if data.ndim != 2:
        raise ReaderError(f"{at} is {data.ndim}-dimensional; a matrix needs a 2-d dataset")
    return {"value": data.tolist(), "unc": None}
