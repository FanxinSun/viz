"""The Project object: where a project's viz/ folder is, what its project.yaml says, its local modules."""

from __future__ import annotations

import contextlib
import glob
import hashlib
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List, Optional

from . import io, registry, schemas
from .errors import UsageError, ValidationError, VizError

DEFAULT_LOCAL_MODULES = ["viz/local/*.py"]
DEFAULT_HISTORY_FORMATS = ("png", "csv", "json", "txt")
UNVERSIONED = "unversioned"


class Project:
    """A project root (the directory that holds ``viz/``) and everything read from ``viz/project.yaml``.

    ``viz/project.yaml`` is optional; its fields are ``name``, ``products_root`` (default ".", relative to the
    project root), ``code_paths`` (globs relative to the project root), ``local_modules`` (globs relative to
    the project root, default ``viz/local/*.py``), ``stages`` (the ordered stage names of the data flow), ``history_formats``
    (the file types of a figure kept when an iteration closes) and ``plan_doc`` (the project's own plan document, read only).
    """

    def __init__(self, root):
        self.root = Path(os.path.abspath(root))
        self.viz_dir = self.root / "viz"
        cfg_path = self.viz_dir / "project.yaml"
        cfg = io.read_yaml(cfg_path) if cfg_path.is_file() else None
        cfg = {} if cfg is None else cfg
        schemas.validate("project", cfg, cfg_path)
        self.config = cfg
        self.name: str = cfg.get("name") or self.root.name
        self.products_root_default = Path(os.path.normpath(self.root / cfg.get("products_root", ".")))
        self.code_paths: Optional[List[str]] = cfg.get("code_paths")
        self.local_module_patterns: List[str] = cfg.get("local_modules", DEFAULT_LOCAL_MODULES)
        self.stages: List[str] = list(cfg.get("stages") or [])  # the ordered stage names of the data flow (F0-flow)
        self.history_formats = tuple(cfg.get("history_formats") or DEFAULT_HISTORY_FORMATS)  # what `viz iter close` keeps of every figure
        self.plan_doc: Optional[str] = cfg.get("plan_doc")  # read only: its open points become automatic blockers
        self._loaded = False
        self._git_index: Optional[str] = None  # while the code digest runs: the throw-away copy of the index that git works on (C28)

    # ---- discovery -------------------------------------------------------------------------------------

    @classmethod
    def discover(cls, project_arg: Optional[str] = None, start: Optional[str] = None) -> "Project":
        """``--project DIR`` if given; otherwise the first directory, walking up, that holds viz/watch.yaml."""
        if project_arg:
            root = Path(os.path.abspath(project_arg))
            if not (root / "viz" / "watch.yaml").is_file():
                raise UsageError(f"--project {project_arg}: there is no viz/watch.yaml in that directory")
            return cls(root)
        cur = Path(os.path.abspath(start or os.getcwd()))
        for d in [cur, *cur.parents]:
            if (d / "viz" / "watch.yaml").is_file():
                return cls(d)
        raise UsageError(f"no project found: no viz/watch.yaml in {cur} or any parent directory (use --project DIR)")

    # ---- paths -----------------------------------------------------------------------------------------

    @property
    def scope_key(self) -> str:
        return str(self.root)

    @property
    def watch_path(self) -> Path:
        return self.viz_dir / "watch.yaml"

    @property
    def products_path(self) -> Path:
        return self.viz_dir / "products.yaml"

    @property
    def ledger_dir(self) -> Path:
        return self.viz_dir / "ledger"

    @property
    def iterations_path(self) -> Path:
        return self.ledger_dir / "iterations.yaml"

    @property
    def eye_path(self) -> Path:
        return self.ledger_dir / "eye.yaml"

    @property
    def steps_path(self) -> Path:
        """``viz/ledger/steps.yaml``: the plan's steps and their states (D8); carries no ordering."""
        return self.ledger_dir / "steps.yaml"

    @property
    def questions_path(self) -> Path:
        return self.ledger_dir / "questions.yaml"

    @property
    def blockers_path(self) -> Path:
        return self.ledger_dir / "blockers.yaml"

    @property
    def process_dir(self) -> Path:
        """``viz/out/process/``: the F4 figures of the steps and blockers ledgers, drawn by every build."""
        return self.out_dir / "process"

    @property
    def out_dir(self) -> Path:
        return self.viz_dir / "out"

    @property
    def snapshots_dir(self) -> Path:
        return self.out_dir / "snapshots"

    @property
    def scorecards_dir(self) -> Path:
        return self.out_dir / "scorecards"

    @property
    def figures_dir(self) -> Path:
        return self.out_dir / "figures"

    @property
    def blind_dir(self) -> Path:
        return self.out_dir / "blind"

    @property
    def status_history_dir(self) -> Path:
        """``viz/out/status-history/<timestamp>.json``: what each build's status page saw (the next page's "previous status")."""
        return self.out_dir / "status-history"

    @property
    def probes_path(self) -> Path:
        """``viz/probes.yaml``: the scans the project declares (F3)."""
        return self.viz_dir / "probes.yaml"

    @property
    def probes_dir(self) -> Path:
        """``viz/out/probes/<id>/``: the products of every value of a scan, and its F3 figure."""
        return self.out_dir / "probes"

    @property
    def probe_ledger_dir(self) -> Path:
        """``viz/ledger/probes/<id>.yaml``: one record per run of a probe."""
        return self.ledger_dir / "probes"

    @property
    def history_dir(self) -> Path:
        """``viz/out/history/<iteration>/figures/``: the figures of each closed iteration, kept when it closed (C8)."""
        return self.out_dir / "history"

    def products_root(self, override: Optional[str] = None) -> Path:
        if override:
            return Path(os.path.abspath(override))
        return self.products_root_default

    def rel(self, path) -> str:
        """A path relative to the project root when it is inside it, else as given (for messages)."""
        try:
            return os.path.relpath(path, self.root)
        except ValueError:  # pragma: no cover - different drive
            return str(path)

    # ---- local modules ---------------------------------------------------------------------------------

    def local_module_paths(self) -> List[Path]:
        found: List[Path] = []
        for pattern in self.local_module_patterns:
            for hit in sorted(glob.glob(str(self.root / pattern), recursive=True)):
                p = Path(hit)
                if p.is_file() and p.suffix == ".py" and p not in found:
                    found.append(p)
        return sorted(found)

    def load(self) -> "Project":
        """Register the built-ins, then import this project's local modules inside its registry scope."""
        from . import expect, forms, readers  # noqa: F401  (importing registers the built-ins, outside any scope)
        from .figures import views  # noqa: F401

        registry.clear_scope(self.scope_key)
        with registry.scope(self.scope_key):
            for path in self.local_module_paths():
                self._import_local(path)
        self._loaded = True
        return self

    def _import_local(self, path: Path) -> None:
        digest = hashlib.sha1(str(path).encode("utf-8")).hexdigest()[:10]
        name = f"vizlocal_{digest}_{path.stem}"
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:  # pragma: no cover
            raise VizError(f"{path}: cannot import this local module")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        except Exception as exc:
            sys.modules.pop(name, None)
            raise VizError(f"{path}: cannot import this local module: {type(exc).__name__}: {exc}") from exc

    # ---- registry views --------------------------------------------------------------------------------

    def form(self, name: str):
        return registry.get_form(name, self.scope_key)

    def kind(self, name: str):
        return registry.get_kind(name, self.scope_key)

    def extractor(self, name: str):
        return registry.get_extractor(name, self.scope_key)

    def view(self, name: str):
        return registry.get_view(name, self.scope_key)

    def has_view(self, name: str) -> bool:
        return registry.has("view", name, self.scope_key)

    # ---- the code digest -------------------------------------------------------------------------------

    def code_digest(self, products=None) -> str:
        """Digest of the code that produces the results.

        With ``code_paths``: sha256 over the sorted lines ``<path relative to the root>\\t<sha256 of the file>``.
        Without it, inside a git work tree (limited to the project directory): a clean tree gives ``HEAD``; a dirty tree
        gives ``HEAD-dirty-<first 12 hex of a sha256>`` taken over ``git diff HEAD --binary`` and the sorted lines
        ``<path> TAB <sha256>`` of the untracked, not ignored files, so two iterations at the same HEAD with different
        uncommitted code get different digests. Otherwise "unversioned".

        What is not code is left out of the git digest: the tool's own ``viz/ledger`` and ``viz/out``, the products root
        (when it is a strict subdirectory of the project root) and every file that a ``path`` in ``viz/products.yaml``
        matches, so regenerating products never changes the digest. ``products`` (the loaded products) is read from
        ``viz/products.yaml`` when not given.
        """
        if self.code_paths is not None:
            lines = []
            for pattern in self.code_paths:
                hits = [h for h in sorted(glob.glob(str(self.root / pattern), recursive=True)) if os.path.isfile(h)]
                if not hits:
                    raise ValidationError(f"{self.viz_dir / 'project.yaml'}: field 'code_paths': '{pattern}' matches no file")
                for h in hits:
                    lines.append(f"{Path(os.path.relpath(h, self.root)).as_posix()}\t{io.sha256_file(h)}")
            return io.sha256_lines(sorted(set(lines)))
        return self._git_digest(products)

    #: the tool's own output, never part of "the code"
    _GIT_EXCLUDE = (":(exclude)viz/ledger", ":(exclude)viz/out")

    def _inside_root(self, path: Path) -> Optional[str]:
        """``path`` relative to the project root as posix text, or None when it is the root itself or outside it."""
        try:
            rel = Path(os.path.relpath(path, self.root))
        except ValueError:  # pragma: no cover - another drive
            return None
        if str(rel) == "." or (rel.parts and rel.parts[0] == ".."):
            return None
        return rel.as_posix()

    def digest_excludes(self, products=None) -> List[str]:
        """The git pathspecs left out of the digest of uncommitted work (see ``code_digest``)."""
        from .products import load_products

        specs = list(self._GIT_EXCLUDE)
        root_rel = self._inside_root(self.products_root_default)
        if root_rel is not None:  # a strict subdirectory of the project root
            specs.append(f":(exclude,literal){root_rel}")
        for product in (load_products(self) if products is None else products):
            p = Path(product.path)
            full = p if p.is_absolute() else self.products_root_default / p
            rel = self._inside_root(Path(os.path.normpath(full)))
            if rel is None:
                continue  # outside the project directory: git does not see it anyway
            magic = "glob" if glob.has_magic(product.path) else "literal"
            specs.append(f":(exclude,{magic}){rel}")
        return specs

    def _git_bytes(self, *args: str) -> Optional[bytes]:
        """One git command in the project's work tree, read only (C28): ``--no-optional-locks``, and, while the digest runs, on a throw-away copy of
        the index (``_index_copy``), because ``git diff`` refreshes and rewrites the index it works on even with that flag (git 2.53 does)."""
        env = None if self._git_index is None else {**os.environ, "GIT_INDEX_FILE": self._git_index}
        try:
            run = subprocess.run(["git", "--no-optional-locks", "-C", str(self.root), *args], capture_output=True, timeout=300, check=False, env=env)
        except (OSError, subprocess.SubprocessError):
            return None
        return run.stdout if run.returncode == 0 else None

    @contextlib.contextmanager
    def _index_copy(self):
        """The git commands of the digest work on a copy of ``.git/index`` in a temporary directory, so that nothing they refresh or rewrite is the
        project's own index: a build leaves ``.git/index`` byte for byte, with its mtime, as it found it (the project may be another session's
        working copy). With no index to copy, git is pointed at a file that does not exist, so that it creates nothing in the project.

        **The copy keeps the real index's mtime** (``copy2``, C41). git tells which index entries are racily clean (stamped in the second the
        index was written, so that a later same-size edit in that second leaves size and mtime as they were) by the mtime of the index file it
        reads. A copy made with a new mtime moves that second: git then trusts a stat it must not trust, and a dirty tree digests as a clean HEAD."""
        where = (self._git("rev-parse", "--git-path", "index") or "").strip()
        tmp = tempfile.mkdtemp(prefix="viz-git-index-")
        try:
            copy = os.path.join(tmp, "index")
            real = Path(self.root, where) if where else None  # (an absolute path stays absolute)
            if real is not None and real.is_file():
                shutil.copy2(real, copy)  # not copyfile: the mtime is part of what git reads (C41)
            self._git_index = copy
            yield
        finally:
            self._git_index = None
            shutil.rmtree(tmp, ignore_errors=True)

    def _git(self, *args: str) -> Optional[str]:
        out = self._git_bytes(*args)
        return None if out is None else out.decode("utf-8", "replace")

    def _untracked_hash(self, rel: str) -> str:
        path = self.root / rel
        if path.is_symlink():
            return "symlink:" + io.sha256_bytes(os.readlink(path).encode("utf-8", "surrogateescape"))
        if path.is_file():
            return io.sha256_file(path)
        return "not-a-file"  # a nested repository, a directory entry or a special file

    def _git_digest(self, products=None) -> str:
        if (self._git("rev-parse", "--is-inside-work-tree") or "").strip() != "true":
            return UNVERSIONED
        head = (self._git("rev-parse", "HEAD") or "").strip()
        if not head:
            return UNVERSIONED
        excludes = self.digest_excludes(products)
        with self._index_copy():
            diff = self._git_bytes("diff", "HEAD", "--binary", "--no-ext-diff", "--no-textconv", "--no-color", "--", ".", *excludes)
            listing = self._git_bytes("ls-files", "--others", "--exclude-standard", "-z", "--", ".", *excludes)
        if diff is None or listing is None:
            raise VizError(f"cannot compute the code digest of {self.root}: git diff or git ls-files failed (is it a git work tree you can read?)")
        untracked = sorted(os.fsdecode(name) for name in listing.split(b"\0") if name)
        lines = [f"{rel}\t{self._untracked_hash(rel)}" for rel in untracked]
        if not diff and not lines:
            return head
        h = hashlib.sha256()
        h.update(b"git diff HEAD --binary\n")
        h.update(diff)
        h.update(b"\nuntracked files\n")
        h.update("\n".join(lines).encode("utf-8", "surrogateescape"))
        return f"{head}-dirty-{h.hexdigest()[:12]}"
