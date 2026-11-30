"""Extractors: how a parameter's value is read from the data products (an open registry).

The built-ins are json, csv, tsv, npz, product, expr and residual (see ``basic``), process (``process``: statistics of the steps,
blockers and questions ledgers), the HEPData readers hepdata_json and
hepdata_csv (``hepdata``), yoda (``yoda``, pure python), root (``rootio``, PyROOT, imported when used), hdf5 (``hdf5``, h5py,
imported when used), pyhf_workspace (``pyhf``), manifest (``tabular``) and regex (``logs``). A project adds readers of its own
in ``viz/local/*.py``. There is no reader of a third-party analysis package's output: no project produces any (a project installed one but no step runs it),
so the reader planned for its adoption is dropped (C36); one is written when a project produces such output.
"""

from . import basic  # noqa: F401  (importing registers the built-ins)
from . import hdf5, hepdata, logs, process, pyhf, rootio, tabular, yoda  # noqa: F401
from .context import ReadCtx  # noqa: F401
