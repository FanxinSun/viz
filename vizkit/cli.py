"""The ``viz`` command line.

Exit codes: 0 success; 1 usage or validation error, or a refused action; 2 a build that ended with ``unknown``
values; 3 a build in which a check failed (a figure that could not be drawn is one). (argparse's own usage error code 2 is
therefore remapped to 1.)
"""

from __future__ import annotations

import argparse
import sys
from typing import List, Optional

from . import __version__
from .errors import VizError


class _Parser(argparse.ArgumentParser):
    def error(self, message):  # argparse exits 2 here; 2 is reserved for builds with unknown values
        self.print_usage(sys.stderr)
        self.exit(1, f"{self.prog}: error: {message}\n")


def _add_project(parser: argparse.ArgumentParser, *, top: bool) -> None:
    parser.add_argument(
        "--project",
        metavar="DIR",
        default=None if top else argparse.SUPPRESS,
        help="the project root (default: walk up from the current directory to the first one with viz/watch.yaml)",
    )


def _load(args):
    """(project, products, watch) of the project the command runs in."""
    from .products import load_products
    from .project import Project
    from .watch import load_watch

    project = Project.discover(args.project).load()
    products = load_products(project)
    return project, products, load_watch(project, products)


# ---- viz watch list / viz products list ----------------------------------------------------------------------

def cmd_watch_list(args) -> int:
    from .text import significance_text, table

    _, _, watch = _load(args)
    rows = [
        (p.id, p.form_name, p.expectation["kind"], significance_text(p.significance), ", ".join(p.figures) or "—")
        for p in watch
    ]
    print(table(["id", "form", "kind", "significance", "figures"], rows))
    return 0


def cmd_products_list(args) -> int:
    from .errors import ProductError
    from .products import ProductSet
    from .text import table

    project, products, _ = _load(args)
    ps = ProductSet.for_project(project, products)
    rows = []
    for p in products:
        exists = ps.exists(p.id)
        nrows = "—"
        if exists and p.format in ("csv", "tsv") and not ps.is_sealed(p.id):
            try:
                nrows = str(ps.prop(p.id, "rows"))
            except ProductError:
                nrows = "error"
        rows.append((p.id, p.stage, p.role, p.path, ps.state_words(p.id), nrows))  # C31, C37: "not produced yet", "sealed until <step>"
    print(table(["id", "stage", "role", "path", "exists", "rows"], rows))
    return 0


def _project(args):
    from .project import Project

    return Project.discover(args.project).load()


def _names(names) -> str:
    """``a, b and c`` (the files a command wrote)."""
    names = list(names)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _refresh_pages(project, products, watch, card, status, *, with_pages: bool = True, stream=None) -> List[str]:
    """``index.refresh``, for the commands that follow a ledger, the status page or the PDF: a page that cannot be made is said and is never
    fatal, since what the command did (the ledger, STATUS.md, the PDF) is written already. Returns the names written."""
    from . import index as index_mod

    try:
        return index_mod.refresh(project, products, watch, card, status, with_pages=with_pages)
    except Exception as exc:  # noqa: BLE001 - whatever a page fails on, the command's own work stands
        print(f"note: the pages made from the status were not refreshed ({type(exc).__name__}: {exc}); viz build writes them", file=stream or sys.stdout)
        return []


def _refresh_status(args) -> None:
    """C21: a command that has written a ledger rebuilds ``STATUS.md`` and ``status.json`` as ``viz status`` does (no figures, no history
    record), and the pages made from them (``status.html``, ``index.html``, ``INDEX.md``, ``index.json``) once a build has written them, and
    says so in one line, so that a page is stale only after a change made outside viz."""
    from . import status as status_mod
    from .errors import VizError

    try:
        project, products, watch = _load(args)
        card = status_mod.load_card(project)
        status, _ = status_mod.build_status(project, products, watch, card, keep_history=False)
    except VizError as exc:  # the ledger is written; a page that cannot be rebuilt (a broken file elsewhere) is said, not hidden
        print(f"note: STATUS.md was not refreshed: {exc}")
        return
    written = _refresh_pages(project, products, watch, card, status)
    print(f"refreshed {_names(['viz/out/STATUS.md', 'status.json'] + written)} (a ledger changed)")


# ---- viz iter open / close / list / reproduce, viz lock-baseline ---------------------------------------------

def cmd_iter_open(args) -> int:
    from . import iterations
    from . import predictions as predictions_mod
    from . import questions as questions_mod

    project, _, watch = _load(args)
    configs = [c for group in (args.config or []) for c in group]
    targets = [t.strip() for t in (args.targets or "").split(",") if t.strip()]
    rec = iterations.open_iteration(
        project, args.hypothesis, iid=args.id, step=args.step, question=questions_mod.check_reference(project, args.question), targets=targets,
        config_files=configs, executor=args.executor, watch=watch, predictions=predictions_mod.parse(args.predict),
    )
    print(f"opened iteration {rec['id']}")
    moved = questions_mod.start_testing(project, rec["question"], rec["id"])  # C14: the question under test is the open iteration's
    if moved is not None:
        print(moved)
    _refresh_status(args)
    return 0


def cmd_iter_close(args) -> int:
    from . import history, iterations

    project, products, watch = _load(args)
    rec = iterations.close_iteration(project, args.reason, products=products, with_failing_checks=args.with_failing_checks)  # refuses if the products changed since the build, or a check failed
    print(f"closed iteration {rec['id']} (snapshot sha256 {rec['snapshot_sha256'][:12]})")
    if rec["failing_checks"]:
        from . import scorecard as scorecard_mod

        scorecard_mod.mark_closed_with_failing_checks(project, rec["id"], rec["failing_checks"])
        print(f"closed with failing checks: {iterations.failing_text(rec['failing_checks'])} (the close record, the scorecard and STATUS.md say so)")
    kept = history.keep_iteration(project, products, watch, rec)
    if kept.figures:
        print(f"kept {kept.figures} figure{'s' if kept.figures != 1 else ''} ({kept.files} files: {', '.join(project.history_formats)}) in {project.rel(kept.directory)}/")
    if kept.blind is not None:
        print(f"kept the blind sheet of {rec['id']} ({len(kept.blind.cards)} figures) in {project.rel(kept.blind.directory)}/")
    for note in kept.notes:
        print(f"note: {note}")
    _refresh_status(args)
    return 3 if kept.blind is not None and kept.blind.failures else 0


def cmd_iter_list(args) -> int:
    from . import iterations
    from .errors import SnapshotAltered, SnapshotError, SnapshotMissing
    from .text import table

    project = _project(args)
    rows, problems = [], []
    for r in iterations.load_iterations(project):
        counts = "—"
        if iterations.snapshot_path(project, r["id"]).is_file() or r["closed"] is not None:
            try:
                counts = iterations.counts_text(iterations.verdict_counts(iterations.load_snapshot(project, r)))
            except SnapshotError as exc:
                counts = "ALTERED" if isinstance(exc, SnapshotAltered) else ("MISSING" if isinstance(exc, SnapshotMissing) else "INVALID")
                problems.append(str(exc))
        rows.append((r["id"], r["opened"], r["closed"] or "(open)", r["step"] or "—", ",".join(r["targets"]) or "—",
                     "yes" if r["baseline"] else "—", counts))
    print(table(["id", "opened", "closed", "step", "targets", "baseline", "verdicts"], rows))
    for msg in problems:
        print(f"viz: error: {msg}", file=sys.stderr)
    return 1 if problems else 0


def cmd_iter_reproduce(args) -> int:
    from . import iterations

    project, products, watch = _load(args)
    rec = iterations.find_record(iterations.load_iterations(project), args.id)
    written_by = iterations.load_snapshot(project, rec).data.get("tools_version")
    if written_by != __version__:  # C23: say so; a difference below may come from the tool and not from the products
        print(f"note: the snapshot of {rec['id']} was written by vizkit {written_by}; this is vizkit {__version__}: a difference below may come from the tool, not from the products")
    results = iterations.reproduce(project, watch, products, rec, args.products_root)
    for pid, _, text in results:
        print(f"{pid}: {text}")
    return 0 if all(ok for _, ok, _ in results) else 1


def cmd_lock_baseline(args) -> int:
    from . import iterations

    rec = iterations.lock_baseline(_project(args), args.id)
    previous = f" (replacing {rec['baseline_history'][-1]})" if rec["baseline_history"] else ""
    print(f"iteration {rec['id']} is now the locked baseline{previous}")
    _refresh_status(args)
    return 0


def _plan(project, watch, products, items) -> list:
    """The figures a build of this iteration plans (a parameter has an F1 when it has a previous value)."""
    from .figures.inventory import plan_from_items

    return plan_from_items(project, watch, products, items)


def _print_checks(found: list, limit: int = 12) -> None:
    from . import checks as checks_mod

    for c in found[:limit]:
        print(checks_mod.line(c))
    if len(found) > limit:
        print(f"... and {len(found) - limit} more (see the Checks block of the scorecard)")


def cmd_build(args) -> int:
    from . import blockers as blockers_mod
    from . import build, checks as checks_mod, iterations, questions as questions_mod, scorecard
    from . import index as index_mod
    from . import status as status_mod
    from .figures.context import build_context
    from .figures.f4_process import draw_process
    from .figures.render import RenderReport, render_figures

    project, products, watch = _load(args)
    blockers_mod.check_plan_doc(project)
    res = build.run_build(project, products, watch, args.iteration)
    specs = _plan(project, watch, products, res.gathered.items)
    found = checks_mod.collect(res.gathered, res.snapshot["inputs"])
    orphan_names = checks_mod.orphans(project, specs)
    pruned = []
    if args.prune:
        pruned = checks_mod.prune(project, orphan_names)
        orphan_names = [n for n in orphan_names if n not in pruned]
    orphan = checks_mod.orphan_check(project, orphan_names)
    if orphan:
        found.append(orphan)
    report = RenderReport()
    process_report = RenderReport()
    if not args.no_figures:
        ctx = build_context(res.gathered, res.record, blind=False, results=res.results, code_digest=res.code_digest, checks=found)
        report = render_figures(ctx, specs, project.figures_dir)
        found += checks_mod.figure_failures(report.failures)
    card = scorecard.write_scorecard(res, scorecard.figure_index(report, specs, skipped=args.no_figures), found)
    raised, resolved = blockers_mod.refresh(project, card, found, res.products, watch, res.sealed_before)  # the automatic blockers: raised and resolved by every build
    if not args.no_figures:
        process_report = draw_process(project, products, watch, blockers=blockers_mod.load_blockers(project), questions=questions_mod.load_questions(project))
        found += checks_mod.figure_failures(process_report.failures)
    h = card["header"]
    print(f"built {h['iteration']}: {h['parameters']} parameter{'s' if h['parameters'] != 1 else ''}; {iterations.counts_text(h['verdict_counts'])}; "
          f"eye disagreements {h['disagreements']}")
    print(f"wrote {project.rel(project.out_dir / 'SCORECARD.md')}, {h['scorecard_json']}, {h['snapshot']}")
    if not args.no_figures:
        print(f"drew {len(report.cards)} figure{'s' if len(report.cards) != 1 else ''} in {project.rel(project.figures_dir)}/")
        if process_report.cards:
            print(f"drew {len(process_report.cards)} process figure{'s' if len(process_report.cards) != 1 else ''} in {project.rel(project.process_dir)}/")
    if raised or resolved:
        print(f"blockers: {len(raised)} raised, {len(resolved)} resolved (viz block list)")
    status, _ = status_mod.build_status(project, products, watch, card, keep_history=True)  # STATUS.md and status.json, and what this build saw
    print(f"wrote {project.rel(project.out_dir / 'STATUS.md')} and {project.rel(project.out_dir / 'status.json')}")
    index_mod.build_index(project, products, watch, card, status)  # what an agent reads first: written last, so that its links point at files that exist
    print(f"wrote {project.rel(project.out_dir / 'INDEX.md')} and {project.rel(project.out_dir / 'index.json')}")
    if pruned:
        print(f"pruned {len(pruned)} orphan figure file{'s' if len(pruned) != 1 else ''}: {', '.join(pruned)}")
    for fid, why in report.failures + process_report.failures:
        print(f"viz: error: figure {fid} could not be drawn: {why}", file=sys.stderr)
    if found:
        n = checks_mod.counts(found)
        print(f"checks: {n['fail']} failed, {n['warn']} warned")
        _print_checks(found)
    code = checks_mod.exit_code(found, res.exit_code == 2)
    if code == 3:
        print("a check failed (exit 3): see the Checks block of the scorecard")
    elif code == 2:
        print("some values are unknown (exit 2): see the Attention list of the scorecard")
    return code


def cmd_check(args) -> int:
    """Run the extraction and the checks for the open iteration; writes nothing."""
    from . import build, checks as checks_mod, iterations
    from .errors import Refused
    from .products import ProductSet

    project, products, watch = _load(args)
    records = iterations.load_iterations(project)
    rec = iterations.open_record(records)
    if rec is None:
        raise Refused("no iteration is open; viz check checks the open iteration (open one with viz iter open)")
    _, history, baseline = build.load_history(project, records, rec["id"])
    ps = ProductSet.for_project(project, products)
    g = build.gather(project, watch, ps, history, baseline)
    found = checks_mod.collect(g, ps.input_hashes())
    orphan = checks_mod.orphan_check(project, checks_mod.orphans(project, _plan(project, watch, products, g.items)))
    if orphan:
        found.append(orphan)
    from . import status as status_mod

    why = status_mod.staleness(project, products)
    if why:
        found.append(checks_mod.record("status_stale", checks_mod.WARN, f"{status_mod.STALE}: {'; '.join(why)} (viz status rebuilds it)", project.rel(project.out_dir / "STATUS.md")))
    print(f"checks of iteration {rec['id']} (extraction only; nothing is written):")
    unknown = g.extraction.errors
    for pid, why in unknown.items():
        print(f"unknown  {pid}: {why}")
    if found:
        for c in found:
            print(checks_mod.line(c))
        n = checks_mod.counts(found)
        print(f"{n['fail']} failed, {n['warn']} warned; {len(unknown)} value{'s' if len(unknown) != 1 else ''} unknown")
    else:
        print(f"no check failed or warned; {len(unknown)} value{'s' if len(unknown) != 1 else ''} unknown")
    return checks_mod.exit_code(found, bool(unknown))


def cmd_layout_check(args) -> int:
    """Render planned figures in memory and check bounding boxes for text/legend overlaps, clipping, and tick crowding,
    and each figure's conventions: no panel named by its position, letters in reading order, one colour per legend label."""
    import matplotlib
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    from . import build, iterations, style
    from .errors import Refused
    from .figures import craft, setcheck
    from .figures.context import build_context
    from .products import ProductSet

    project, products, watch = _load(args)
    records = iterations.load_iterations(project)
    rec = iterations.find_record(records, args.iteration) if args.iteration else (iterations.open_record(records) or (records[-1] if records else None))
    if rec is None:
        raise Refused("no iteration exists yet; open one with viz iter open")
    _, history, baseline = build.load_history(project, records, rec["id"])
    ps = ProductSet.for_project(project, products)
    g = build.gather(project, watch, ps, history, baseline)
    specs = _plan(project, watch, products, g.items)
    ctx = build_context(g, rec, blind=False, results=None, code_digest=project.code_digest(products), checks=[])
    total_warns = 0
    checked = 0
    with matplotlib.rc_context(style.rc()):
        for spec in specs:
            info = project.view(spec.view)
            rendered = info.func(ctx, spec)
            if rendered.draw is None:
                continue
            checked += 1
            fig = Figure(figsize=rendered.figsize)
            FigureCanvasAgg(fig)
            rendered.draw(fig)
            issues = craft.check_layout(fig) + [c for c in setcheck.check_conventions(fig) if c["severity"] == "warn"]
            if not issues:
                print(f"OK    {spec.id}")
            else:
                for iss in issues:
                    total_warns += 1
                    print(f"WARN  {spec.id}  {iss['kind']}  {iss['where']}: {iss['what']}")
    print(f"layout-check ({rec['id']}): {checked} figure{'s' if checked != 1 else ''} checked, {total_warns} warning{'s' if total_warns != 1 else ''}")
    return 1 if total_warns else 0


def cmd_set_check(args) -> int:
    """Render the figures of each set that viz/figures.yaml declares for a reader, in memory, and check what the set declared."""
    import matplotlib
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    from . import build, iterations, style
    from .errors import Refused
    from .figures import setcheck
    from .figures.context import build_context
    from .figures.inventory import load_figures_config
    from .products import ProductSet

    project, products, watch = _load(args)
    sets = load_figures_config(project).get("sets") or []
    if args.set:
        sets = [s for s in sets if s["id"] == args.set]
        if not sets:
            raise Refused(f"viz/figures.yaml declares no figure set '{args.set}' (sets:)")
    if not sets:
        print("set-check: viz/figures.yaml declares no figure set (sets:); a set is a group of figures made for one reader")
        return 0
    records = iterations.load_iterations(project)
    rec = iterations.find_record(records, args.iteration) if args.iteration else (iterations.open_record(records) or (records[-1] if records else None))
    if rec is None:
        raise Refused("no iteration exists yet; open one with viz iter open")
    _, history, baseline = build.load_history(project, records, rec["id"])
    ps = ProductSet.for_project(project, products)
    g = build.gather(project, watch, ps, history, baseline)
    specs = {spec.id: spec for spec in _plan(project, watch, products, g.items)}
    ctx = build_context(g, rec, blind=False, results=None, code_digest=project.code_digest(products), checks=[])
    total = {"fail": 0, "warn": 0, "note": 0}
    with matplotlib.rc_context(style.rc()):
        for st in sets:
            unknown = [entry["id"] for entry in st["figures"] if entry["id"] not in specs]
            if unknown:
                raise Refused(f"figure set '{st['id']}': {', '.join(unknown)} {'is' if len(unknown) == 1 else 'are'} not in the figure inventory (viz/figures.yaml, extra)")
            figs, exposed, found = {}, {}, []
            for entry in st["figures"]:
                spec = specs[entry["id"]]
                rendered = project.view(spec.view).func(ctx, spec)
                if rendered.draw is None:
                    found.append({"kind": "figure_not_drawn", "severity": "warn", "figure": spec.id, "where": "figure",
                                  "what": "; ".join(rendered.notes) or "the view drew nothing"})
                    continue
                fig = Figure(figsize=rendered.figsize)
                FigureCanvasAgg(fig)
                rendered.draw(fig)
                figs[spec.id] = fig
                exposed[spec.id] = [rendered.title, rendered.caption, rendered.what_to_look_for, *rendered.columns, *rendered.inputs, *rendered.notes,
                                    *setcheck.strings_of(rendered.rows), *setcheck.strings_of(spec.options)]
            found += setcheck.check_set(
                figs,
                focus=[f["case"] for f in st.get("focus") or []],
                no_focus={entry["id"]: entry["no_focus"] for entry in st["figures"] if entry.get("no_focus")},
                hidden=[h["term"] for h in st.get("hidden") or []],
                must_show=[{"term": m["term"], "in": m.get("in")} for m in st.get("must_show") or []],
                exposed=exposed,
            )
            n = setcheck.counts(found)
            print(f"set {st['id']} (reader: {st['reader']}): {len(figs)} of {len(st['figures'])} figure{'s' if len(st['figures']) != 1 else ''} drawn")
            for f in found:
                print(setcheck.line(f))
            if not (n["fail"] or n["warn"]):
                print(f"OK    {st['id']}")
            for sev in total:
                total[sev] += n[sev]
    print(f"set-check ({rec['id']}): {len(sets)} set{'s' if len(sets) != 1 else ''} checked, {total['fail']} failed, {total['warn']} warned, {total['note']} noted")
    return 1 if total["fail"] or total["warn"] else 0


def _figure_dir(project, figure: str):
    """Where the files of a figure are (see ``history.figure_dir``)."""
    from . import history

    return history.figure_dir(project, figure)


def cmd_scaffold(args) -> int:
    """An empty viz/ folder for a project, on request only; then viz/ becomes a git repository of its own and the project's repository is kept from seeing it."""
    from pathlib import Path

    from . import scaffold as scaffold_mod

    root = Path(args.project) if args.project else Path.cwd()
    created, left = scaffold_mod.scaffold(root, args.missing_only)
    print(f"scaffolded {root / 'viz'}: {len(created)} file{'s' if len(created) != 1 else ''} created" + (f", {len(left)} left as they were" if left else ""))
    for rel in created:
        print(f"  viz/{rel}")
    for rel in left:
        print(f"  viz/{rel} (there already: untouched)")
    for line in scaffold_mod.git_setup(root):
        print(line)
    return 0


def cmd_pin(args) -> int:
    """Keep a figure for committing: copy its data files to viz/out/pinned/<iteration>/; --list lists what is pinned."""
    from . import pin as pin_mod
    from .errors import Refused

    project = _project(args)
    if args.list:
        rows = pin_mod.listing(project)
        if not rows:
            print("nothing is pinned (viz pin <figure id> copies a figure's files to viz/out/pinned/<iteration>/)")
            return 0
        from .text import table

        print(table(["iteration", "figure", "files"], [(it, fid, " ".join(exts)) for it, fid, exts in rows]))
        return 0
    if not args.figure:
        raise Refused("viz pin needs a figure id (viz show lists them), or --list")
    iid, copied, absent = pin_mod.pin(project, args.figure, args.iteration)
    print(f"pinned {args.figure} of {iid}: {', '.join(copied)} -> {project.rel(pin_mod.pinned_dir(project) / iid)}/")
    if args.figure.startswith("F0-"):  # C37: the figure of a product that is sealed now says so; nothing of the product is in it
        from .products import ProductSet, load_products

        ps = ProductSet.for_project(project, load_products(project))
        if args.figure[3:] in ps.by_id and ps.is_sealed(args.figure[3:]):
            print(f"note: the product {args.figure[3:]} is sealed until step {ps.sealed_until(args.figure[3:])}; the figure says so and shows nothing of it")
    if absent:
        print(f"not there, so not pinned: {', '.join(absent)}" + (" (a closed iteration keeps the formats of history_formats in project.yaml)" if args.iteration else ""))
    return 0


def cmd_status(args) -> int:
    """Rebuild STATUS.md and status.json from the ledgers and the latest snapshot, without building, and print the page."""
    from . import status as status_mod

    project, products, watch = _load(args)
    why = status_mod.staleness(project, products)  # of the page on disk, before it is rebuilt
    card = status_mod.load_card(project)
    status, md = status_mod.build_status(project, products, watch, card, keep_history=False)
    _refresh_pages(project, products, watch, card, status, stream=sys.stderr)  # the pages made from the status follow it (status.html, index.html, INDEX.md)
    if why:
        print(f"note: {status_mod.STALE} ({'; '.join(why)}): rebuilt from the ledgers and the latest snapshot\n")
    print(md)
    return 0


def cmd_pdf(args) -> int:
    """Write viz/out/snapshot.pdf (and its sources in viz/out/snapshot/) with xelatex; a failure names the first LaTeX error and leaves the
    previous PDF where it was."""
    import json

    from . import io
    from . import pdf as pdf_mod
    from . import status as status_mod

    project, products, watch = _load(args)
    res = pdf_mod.build_pdf(project, products, args.iteration)
    status = json.loads(io.read_text_input(project.out_dir / "status.json"))  # the page the PDF was made from
    _refresh_pages(project, products, watch, status_mod.load_card(project), status, with_pages=False)  # INDEX.md links snapshot.pdf from now on
    pages = f"{res['pages']} pages, " if res["pages"] else ""
    print(f"wrote {project.rel(res['pdf'])} ({pages}iteration {res['iteration']}, {res['figures']} figures from {res['source']}); sources in {project.rel(project.out_dir / 'snapshot')}/")
    if res["stale"]:
        print(f"note: {status_mod.STALE} ({'; '.join(res['stale'])}): the status pages of the PDF are those on disk; viz status rebuilds them")
    return 0


def cmd_all(args) -> int:
    """Every registered project on one page, read only: prints it and writes ALL.md and all.html."""
    from . import overview

    registry = args.registry or overview.default_registry()
    out = args.out or overview.default_out()
    rows, md, written = overview.build_all(registry, out, absent_is_empty=not args.registry)  # the machine's registry: absent means empty
    print(md)
    print(f"wrote {_names(str(p) for p in written)} ({len(rows)} project{'s' if len(rows) != 1 else ''}; nothing was built, no git command was run, nothing was written in any project)")
    return 0


def cmd_register(args) -> int:
    """Write the project's entry into the machine's registry; --list lists the registry."""
    from . import overview
    from .project import Project

    if args.list:
        for line in overview.listing():
            print(line)
        return 0
    project = Project.discover(args.project)
    entry, path = overview.register(project.root, name=args.name, machine=args.machine)
    print(f"registered {entry['name']}: {entry['root']} ({entry['machine']}) in {path}")
    return 0


def cmd_guide(args) -> int:
    """The kit's instructions, in reading order (needs no project)."""
    from . import guide

    print(guide.text(paths_only=args.paths))
    return 0


def cmd_doctor(args) -> int:
    """What the machine has for viz and what is missing (needs no project)."""
    from . import doctor

    lines, code = doctor.report()
    print("\n".join(lines))
    return code


def cmd_show(args) -> int:
    from . import io
    from .errors import Refused

    project = _project(args)
    where = _figure_dir(project, args.figure)
    if where is None:
        known = sorted(p.stem for p in project.figures_dir.glob("*.json")) if project.figures_dir.is_dir() else []
        known += sorted(p.stem for p in project.probes_dir.glob("*/F3-*.json")) if project.probes_dir.is_dir() else []
        known += sorted(p.stem for p in project.process_dir.glob("F4-*.json")) if project.process_dir.is_dir() else []
        raise Refused(f"no figure '{args.figure}' (known: {', '.join(known) or 'none: run viz build'})")
    print((where / f"{args.figure}.txt").read_text(encoding="utf-8"), end="")
    print("files:")
    for ext in ("png", "pdf", "csv", "json", "txt"):
        print(f"  {project.rel(where / f'{args.figure}.{ext}')}")
    return 0


# ---- viz ledger open / close / set / note / list / seed / accept ----------------------------------------------

def cmd_ledger_open(args) -> int:
    from . import steps

    rec = steps.open_step(_project(args), args.id, title=args.title, parent=args.parent, executor=args.executor,
                          compute_approved=args.compute_approved)
    print(f"opened step {rec['id']}: {rec['title']}")
    _refresh_status(args)
    return 0


def cmd_ledger_close(args) -> int:
    from . import steps

    rec = steps.close_step(_project(args), args.id, compute_used=args.compute_used, passes=args.passes)
    print(f"closed step {rec['id']}: {rec['title']}")
    _refresh_status(args)
    return 0


def cmd_ledger_set(args) -> int:
    from . import steps

    rec = steps.set_fields(_project(args), args.id, steps.parse_assignments(args.assignments))
    print(f"step {rec['id']}: {', '.join(args.assignments)}")
    _refresh_status(args)
    return 0


def cmd_ledger_note(args) -> int:
    from . import steps

    rec = steps.add_note(_project(args), args.id, args.text)
    print(f"step {rec['id']}: note added ({len(rec['notes'])} in all)")
    _refresh_status(args)
    return 0


def cmd_ledger_list(args) -> int:
    from . import steps

    print(steps.list_text(steps.load_steps(_project(args))))
    return 0


def cmd_ledger_seed(args) -> int:
    """Read a project's plan document (and progress ledger) and write a proposal file; never the ledger. Needs no viz project."""
    from pathlib import Path

    from . import seed
    from .errors import UsageError

    proposal = seed.seed_proposal(Path(args.doc), Path(args.progress) if args.progress else None)
    try:
        project = _project(args)
    except UsageError:
        project = None  # the plan may belong to a project that has no viz folder (yet): nothing to protect there
    seed.write_proposal(proposal, Path(args.out), project)
    p = proposal["proposal"]
    by = ", ".join(f"{k} {v}" for k, v in sorted(p["by_status"].items()))
    sure = p["how_sure"]
    print(f"seeding proposal from {args.doc}: {p['steps_in_the_plan']} steps in the plan, {p['step_files']} step files, {p['records']} records ({by})")
    print(f"how sure: stated {sure['high']}, inferred {sure['inferred']}, not in the documents {sure['none']}")
    print(f"wrote {args.out}: a proposal; review it, then viz ledger accept; no ledger was written")
    return 0


def cmd_ledger_accept(args) -> int:
    from pathlib import Path

    from . import seed

    added, skipped = seed.accept(_project(args), Path(args.proposal), args.skip_existing)
    print(f"merged {len(added)} step{'s' if len(added) != 1 else ''} into the steps ledger" + (f"; skipped {len(skipped)} already there" if skipped else ""))
    _refresh_status(args)
    return 0


# ---- viz question add / set-state / evidence / list, viz block add / resolve / list ---------------------------

def cmd_question_add(args) -> int:
    from . import questions

    rec = questions.add_question(_project(args), args.id, args.text, state=args.state, note=args.note)
    print(f"added question {rec['id']} ({rec['state']}): {rec['question']}")
    _refresh_status(args)
    return 0


def cmd_question_set_state(args) -> int:
    from . import questions

    rec = questions.set_state(_project(args), args.id, args.state, args.note)
    print(f"question {rec['id']} is {rec['state']}")
    _refresh_status(args)
    return 0


def cmd_question_evidence(args) -> int:
    from . import questions

    rec = questions.add_evidence(_project(args), args.id, params=args.param or (), iterations=args.iteration or (), figures=args.figure or ())
    print(f"question {rec['id']} evidence: " + ", ".join(f"{len(v)} {k}" for k, v in rec["evidence"].items() if v))
    _refresh_status(args)
    return 0


def cmd_question_list(args) -> int:
    from . import questions

    print(questions.list_text(questions.load_questions(_project(args))))
    return 0


def cmd_block_add(args) -> int:
    from . import blockers

    rec = blockers.add_blocker(_project(args), args.what, kind=args.kind, owner=args.owner, blocks=blockers.parse_blocks(args.blocks), since=args.since,
                               unblocks_by=args.unblocks_by, bid=args.id, plan_point=args.plan_point)
    print(f"added blocker {rec['id']} ({rec['kind']}, owner {rec['owner']}, since {rec['since']}): {rec['what']}"
          + (f" (tracks plan point {rec['plan_point']}: the build raises none of its own)" if rec["plan_point"] else ""))
    _refresh_status(args)
    return 0


def cmd_block_resolve(args) -> int:
    from . import blockers

    rec = blockers.resolve_blocker(_project(args), args.id, args.resolution)
    print(f"resolved blocker {rec['id']}: {rec['resolution']}")
    _refresh_status(args)
    return 0


def cmd_block_list(args) -> int:
    from . import blockers

    print(blockers.list_text(blockers.load_blockers(_project(args)), everything=args.all))
    return 0


# ---- viz probe list / run / show -----------------------------------------------------------------------------

def cmd_probe_list(args) -> int:
    from . import probes
    from .text import table

    project, _, watch = _load(args)
    rows = []
    for pr in probes.load_probes(project, watch):
        rows.append((pr.id, pr.knob, len(pr.values), ", ".join(pr.params), f"{pr.timeout_s:g} s", probes.summary_text(pr, probes.last_run(project, pr.id))))
    print(table(["id", "knob", "values", "params", "timeout", "last run"], rows) if rows else f"no probe is declared (viz/probes.yaml)")
    return 0


def cmd_probe_run(args) -> int:
    from . import probes
    from .figures.f3_probe import draw_probe

    project, products, watch = _load(args)
    probe = probes.find_probe(project, watch, args.id)
    n = len(probe.values)
    if not args.yes:
        print(f"probe {probe.id}: {n} run{'s' if n != 1 else ''} of: {probe.runner}")
        print(f"{probe.knob} = {', '.join(probes.value_text(v) for v in probe.values)}; at most {probe.timeout_s:g} s each, run from {project.root}, without a shell")
        print("nothing was run: running a command is a compute decision (the compute rules of the project apply); confirm with --yes")
        return 1
    record = probes.run_probe(project, products, watch, probe)
    report = draw_probe(project, products, watch, probe, record)
    print(f"probe {probe.id}: {n} run{'s' if n != 1 else ''}; {probes.summary_text(probe, record).split(': ', 1)[1]}")
    print(f"wrote {project.rel(probes.ledger_path(project, probe.id))} and {project.rel(project.probes_dir / probe.id)}/F3-{probe.id}.*")
    for value, why in probes.failed_values(record):
        print(f"viz: error: {probe.knob} = {probes.value_text(value)}: {why}", file=sys.stderr)
    for fid, why in report.failures:
        print(f"viz: error: figure {fid} could not be drawn: {why}", file=sys.stderr)
    _refresh_status(args)
    return probes.exit_code(record) or (3 if report.failures else 0)


def cmd_probe_show(args) -> int:
    from . import probes
    from .errors import Refused

    project, _, watch = _load(args)
    probe = probes.find_probe(project, watch, args.id)
    record = probes.last_run(project, probe.id)
    if record is None:
        raise Refused(f"probe '{probe.id}' has never run (viz probe run {probe.id} --yes)")
    print(probes.show_text(probe, record))
    return 0


def cmd_compare(args) -> int:
    from .compare import compare_text

    project, _, watch = _load(args)
    print(compare_text(project, watch, args.a, args.b))
    return 0


def cmd_why(args) -> int:
    from .why import why_text

    project, products, watch = _load(args)
    print(why_text(project, watch, args.param, products))
    return 0


def cmd_blind(args) -> int:
    from . import blind, history, iterations

    project, products, watch = _load(args)
    rec = blind.choose_record(iterations.load_iterations(project), args.iteration)
    kept = history.kept_sheet(project, rec["id"]) if rec["closed"] is not None else None
    if kept is not None:  # a closed iteration's sheet was written when it closed; it does not depend on the products now
        print(f"blind sheet of iteration {rec['id']}: {history.kept_sheet_figures(kept)} figures (kept when the iteration closed)")
        print(f"at {project.rel(kept)}/ ({blind.SHEET_PDF}, {blind.SHEET_MD}, and the figures)")
        print("look at the figures and record what you see with viz eye BEFORE you read the scorecard or any computed verdict")
        return 0
    res = blind.run_blind(project, products, watch, args.iteration)
    for fid, why in res.failures:
        print(f"viz: error: figure {fid} could not be drawn: {why}", file=sys.stderr)
    print(f"blind sheet of iteration {res.iteration}: {len(res.cards)} figure{'s' if len(res.cards) != 1 else ''}")
    print(f"wrote {project.rel(res.directory)}/ (the figures, {blind.SHEET_PDF}, {blind.SHEET_MD})")
    print("look at the figures and record what you see with viz eye BEFORE you read the scorecard or any computed verdict")
    return 3 if res.failures else 0


def cmd_eye(args) -> int:
    from . import eye
    from .errors import Refused

    project, _, watch = _load(args)
    if args.verdict is None:
        if args.param == "report":
            print(eye.report_text(eye.report_data(project, watch, args.iteration)))
            return 0
        raise Refused("viz eye needs a verdict: viz eye <param> <verdict> --by <who>; or viz eye report for the eye against the computed verdicts")
    rec = eye.add_eye(project, watch, args.param, args.verdict, args.by, iteration=args.iteration,
                      seen_computed=args.seen_computed, figure=args.figure, note=args.note)
    print(f"recorded: {rec['param']} {rec['verdict']} ({rec['iteration']}) by {rec['by']}")
    _refresh_status(args)
    return 0


# ---- viz primer / viz decisions (step 6-0-4) ---------------------------------------------------------------------

def _retired(old: str, new: str):
    """A command that step 6-0-5 replaced by ``viz brief``: it does nothing, says what replaces it (one line on stderr) and exits 1."""

    def run(args) -> int:
        print(f"viz: error: {old} is replaced by {new}", file=sys.stderr)
        return 1

    return run


cmd_primer_inventory = _retired("viz primer inventory", "viz brief inventory")
cmd_primer_draft = _retired("viz primer draft", "viz brief draft")
cmd_primer_check = _retired("viz primer check", "viz brief check")
cmd_primer_build = _retired("viz primer build", "viz brief build")
cmd_decisions_check = _retired("viz decisions check", "viz brief check")
cmd_decisions_build = _retired("viz decisions build", "viz brief build")


def cmd_decisions_answer(args) -> int:
    from . import decisions

    project = _project(args)
    recs = decisions.answer(project, args.answers, by=args.by)
    for r in recs:
        print(f"recorded: {r['decision']}: {r['answer']} ({r['date']}, by {r['by']})")
    print(f"appended to {project.rel(decisions.answers_path(project))}")
    return 0


def cmd_decisions_status(args) -> int:
    from . import decisions
    from .text import table

    project = _project(args)
    rows = decisions.status_rows(project)
    print(table(["id", "decision", "answered", "answer", "date"], [(r["id"], r["title"], "yes" if r["answered"] else "no", r["answer"] or "—", r["date"] or "—") for r in rows]))
    print(f"{sum(1 for r in rows if r['answered'])} of {len(rows)} answered")
    return 0


# ---- viz brief (step 6-0-5) ---------------------------------------------------------------------------------------

def cmd_brief_inventory(args) -> int:
    from pathlib import Path

    from . import brief, primer

    project = _project(args)
    res = primer.inventory(project, Path(args.refs), Path(args.hepdata) if args.hepdata else None, out=brief.inventory_dir(project))
    print(f"{res['pdfs']} PDFs, {res['read']} read, {res['captions']} captions, {res['hepdata']} HEPData files, {len(res['problems'])} problems")
    print(f"wrote {', '.join(res['written'])} in {project.rel(res['dir'])}/")
    for line in res["problems"]:
        print(f"PROBLEM: {line}")
    return 1 if res["problems"] else 0


def cmd_brief_draft(args) -> int:
    from . import brief

    project, products, watch = _load(args)
    path = brief.draft(project, products, watch)
    print(f"wrote {project.rel(path)}: every TODO is for the project's viz session to replace (viz brief check lists them)")
    return 0


def cmd_brief_check(args) -> int:
    from . import brief

    project, products, watch = _load(args)
    probs = brief.problems(project, products, watch)
    for p in probs:
        print(f"PROBLEM: {p}")
    if probs:
        return 1
    spec = brief.load_spec(project)
    print(f"{project.rel(brief.spec_path(project))}: abstract {brief.abstract_words(spec['abstract'])} words, {len(brief.references_of(spec))} references, {len(brief.placed(spec))} figures, "
          f"{len(spec['key_quantities'])} key quantities, {len(spec['decisions'])} decisions, {len(spec['parameters'])} parameters; no problem")
    return 0


def cmd_brief_build(args) -> int:
    from . import brief
    from .errors import Refused

    project, products, watch = _load(args)
    try:
        res = brief.build(project, products, watch)
    except Refused as exc:
        text = str(exc)
        if text.startswith("the brief has problems:"):
            for line in text.split("\n")[1:]:
                print(f"PROBLEM: {line.strip()}")
            return 1
        raise
    print(f"wrote {project.rel(res['pdf'])} ({res['pages']} pages, {res['figures']} figures; {res['references']} references, {res['decisions']} decisions, {res['parameters']} parameters; "
          f"overfull boxes: {len(res['overfull'])}), {project.rel(res['tex'])} and {project.rel(res['pdf'].parent / 'brief')}/")
    _refresh_status(args)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="viz", description="parameters, expectations, iterations, verdicts and the scorecard")
    parser.add_argument("--version", action="version", version=__version__)
    _add_project(parser, top=True)
    sub = parser.add_subparsers(dest="command", metavar="COMMAND", parser_class=_Parser)

    watch = sub.add_parser("watch", help="the parameters of interest").add_subparsers(dest="watch_command", metavar="ACTION", parser_class=_Parser)
    p = watch.add_parser("list", help="id, form, kind, significance, figures")
    _add_project(p, top=False)
    p.set_defaults(func=cmd_watch_list)

    products = sub.add_parser("products", help="the data products of every stage").add_subparsers(dest="products_command", metavar="ACTION", parser_class=_Parser)
    p = products.add_parser("list", help="id, stage, role, path, exists, rows")
    _add_project(p, top=False)
    p.set_defaults(func=cmd_products_list)

    it = sub.add_parser("iter", help="iterations: runs that produced results").add_subparsers(dest="iter_command", metavar="ACTION", parser_class=_Parser)
    p = it.add_parser("open", help="open an iteration (at most one at a time)")
    _add_project(p, top=False)
    p.add_argument("hypothesis", help="what was changed and why")
    p.add_argument("--id", help="default: YYYY-MM-DD-<a..z>, the next free letter of the day")
    p.add_argument("--step", help="the step of the steps ledger this iteration serves (refused, listing the ids, when the project has a steps ledger that does not hold it)")
    p.add_argument("--question", help="the question under test: its id in the questions ledger (viz question add), or text")
    p.add_argument("--targets", help="comma-separated parameter ids the hypothesis is expected to move")
    p.add_argument("--predict", metavar="P:KIND,...", help="the direction each target is expected to move, e.g. \"a:higher,b:lower,c:closer,d:unchanged\" "
                   "(kinds: higher, lower [scalars only], closer, farther, unchanged, any); each parameter must be a target")
    p.add_argument("--config", action="append", nargs="+", metavar="FILE", help="config files of this run (their content hashes make the config digest)")
    p.add_argument("--executor", help="who runs it, e.g. 'claude / Opus'")
    p.set_defaults(func=cmd_iter_open)
    p = it.add_parser("close", help="close the open iteration (it must have been built)")
    _add_project(p, top=False)
    p.add_argument("--reason", required=True, help="why the verdicts came out as they did")
    p.add_argument("--with-failing-checks", action="store_true",
                   help="close although the iteration's newest build failed a check (exit 3); the close record, the scorecard and STATUS.md then say so")
    p.set_defaults(func=cmd_iter_close)
    p = it.add_parser("list", help="id, opened, closed, step, targets, baseline, verdict counts")
    _add_project(p, top=False)
    p.set_defaults(func=cmd_iter_list)
    p = it.add_parser("reproduce", help="recompute every parameter from the products and compare with the snapshot (writes nothing)")
    _add_project(p, top=False)
    p.add_argument("id")
    p.add_argument("--products-root", metavar="DIR", help="where the re-generated products are (default: the project's products root)")
    p.set_defaults(func=cmd_iter_reproduce)

    p = sub.add_parser("build", help="build the open iteration: values, verdicts, snapshot, scorecard (exit 2 if any value is unknown)")
    _add_project(p, top=False)
    p.add_argument("--iteration", metavar="ID", help="the open iteration (a closed one is refused)")
    p.add_argument("--no-figures", action="store_true", help="compute the verdicts and the scorecard only; draw no figure")
    p.add_argument("--prune", action="store_true", help="delete the files of viz/out/figures/ that no planned figure produces (only there, only those)")
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("check", help="run the extraction and the checks for the open iteration; writes nothing (exit 3 if a check fails, 2 if a value is unknown)")
    _add_project(p, top=False)
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("status", help="rebuild STATUS.md and status.json (and status.html, index.html and INDEX.md, which are made from them) from the ledgers and the latest snapshot, without building, and print the page (says if the old one was stale)")
    _add_project(p, top=False)
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("all", help="every registered project on one page, read only: its last build and whether that is stale, the counts of unexpected, worse, still outside "
                                   "and eye disagreements, the open blockers by owner, the blocked steps and the open questions; builds nothing and runs no git command")
    p.add_argument("--registry", metavar="FILE", help="the registry (default: projects.yaml in the machine's configuration folder, which viz register writes; absent means empty)")
    p.add_argument("--out", metavar="DIR", help="where ALL.md and all.html go (default: all/ in the machine's state folder; viz all prints both paths)")
    p.set_defaults(func=cmd_all)

    p = sub.add_parser("register", help="write this project's entry {name, root, machine} into the machine's registry, which viz all reads (an entry with the same root is replaced); "
                                         "--list lists the registry")
    _add_project(p, top=False)
    p.add_argument("--name", help="the project's name on the cross-project page (default: the project folder's name)")
    p.add_argument("--machine", metavar="NAME", help="the machine's name (default: its host name)")
    p.add_argument("--list", action="store_true", help="list the registry: name, root, machine, and whether the root is here (needs no project)")
    p.set_defaults(func=cmd_register)

    p = sub.add_parser("guide", help="the kit's instructions, in reading order, with their absolute paths (needs no project): read every file it lists, whole, before the first command")
    p.add_argument("--paths", action="store_true", help="print only the absolute paths, one per line")
    p.set_defaults(func=cmd_guide)

    p = sub.add_parser("doctor", help="what the machine has for viz and what is missing: Python and its modules, the programs, the configuration, the forbidden roots, "
                                      "the registry, whether viz is on the PATH (needs no project; exit 1 when something required is missing)")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("layout-check", help="render planned figures in memory and check for overlapping texts, legends, clipped labels, crowded ticks, panels named by "
                                            "their position, and a legend label in two colours (writes nothing)")
    _add_project(p, top=False)
    p.add_argument("--iteration", metavar="ID", help="default: the open iteration, else the newest closed one")
    p.set_defaults(func=cmd_layout_check)

    p = sub.add_parser("set-check", help="render the figures of each set that viz/figures.yaml declares for a reader (sets:) in memory and check them together: lettered panels, "
                                         "every case of interest marked in every figure, one colour per thing, the hidden terms and the terms that must show "
                                         "(writes nothing; exit 1 when a check failed or warned)")
    _add_project(p, top=False)
    p.add_argument("--set", metavar="ID", help="only this set (default: every declared set)")
    p.add_argument("--iteration", metavar="ID", help="default: the open iteration, else the newest closed one")
    p.set_defaults(func=cmd_set_check)

    p = sub.add_parser("scaffold", help="an empty viz/ folder for a project, on request only: --missing-only adds only the files that are missing to an existing one; "
                                         "prints the line for the project's reading order and writes nothing outside viz/")
    p.add_argument("--project", metavar="DIR", default=argparse.SUPPRESS, help="the project's directory (default: the current one)")
    p.add_argument("--missing-only", action="store_true", help="the folder exists: add only the files that are missing, and change none")
    p.set_defaults(func=cmd_scaffold)

    p = sub.add_parser("pin", help="keep a figure for committing: copy its data files (png, pdf, csv, json, txt) to viz/out/pinned/<iteration>/; --list lists them")
    _add_project(p, top=False)
    p.add_argument("figure", nargs="?", help="the figure id (viz show lists them)")
    p.add_argument("--iteration", metavar="ID", help="an earlier iteration's kept figure (default: the figure of the current build)")
    p.add_argument("--list", action="store_true", help="list what is pinned")
    p.set_defaults(func=cmd_pin)

    p = sub.add_parser("pdf", help="write viz/out/snapshot.pdf with xelatex: the status page, the scorecard, the instrument panel, the figures (sources in viz/out/snapshot/)")
    _add_project(p, top=False)
    p.add_argument("--iteration", metavar="ID", help="default: the iteration of the last build")
    p.set_defaults(func=cmd_pdf)

    p = sub.add_parser("show", help="print a figure's card: its caption, numbers, verdicts, inputs, and where its files are")
    _add_project(p, top=False)
    p.add_argument("figure", help="a figure id, e.g. F2-calib_offset")
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("compare", help="compare two iterations from their stored snapshots")
    _add_project(p, top=False)
    p.add_argument("a")
    p.add_argument("b")
    p.set_defaults(func=cmd_compare)

    p = sub.add_parser("why", help="a parameter's definition, expectation, history and figures")
    _add_project(p, top=False)
    p.add_argument("param")
    p.set_defaults(func=cmd_why)

    p = sub.add_parser("blind", help="the figures of an iteration without any computed verdict, as an eye sheet (pdf and markdown), to look at before reading the scorecard")
    _add_project(p, top=False)
    p.add_argument("--iteration", metavar="ID", help="default: the open iteration, else the newest closed one; a closed iteration's sheet is the one kept when it closed")
    p.set_defaults(func=cmd_blind)

    p = sub.add_parser("eye", help="record a verdict given by looking at a figure (the double check); viz eye report compares the eye with the computed verdicts")
    _add_project(p, top=False)
    p.add_argument("param", help="a parameter id, or `report` (with no verdict) for the eye report")
    p.add_argument("verdict", nargs="?", help="as_expected, improved, worse, unexpected, unchanged, watch or unknown (also: 'as expected', 'cannot tell')")
    p.add_argument("--by", default=None, help="who looked: the user, or an agent with its model (required to record a verdict)")
    p.add_argument("--iteration", help="default: the open iteration, else the newest closed one")
    p.add_argument("--seen-computed", action="store_true", help="the computed verdict was known when looking (default: it was not)")
    p.add_argument("--figure", help="the figure that was looked at")
    p.add_argument("--note", help="what was seen")
    p.set_defaults(func=cmd_eye)

    led = sub.add_parser("ledger", help="the steps ledger: states of the plan's steps, never an ordering (open, close, set, note, list, seed, accept)").add_subparsers(dest="ledger_command", metavar="ACTION", parser_class=_Parser)
    p = led.add_parser("open", help="open a step (a new one, or a planned one that starts now)")
    _add_project(p, top=False)
    p.add_argument("id")
    p.add_argument("--title")
    p.add_argument("--parent", help="the step this is a sub-step of")
    p.add_argument("--executor")
    p.add_argument("--compute-approved", type=float, metavar="SECONDS")
    p.set_defaults(func=cmd_ledger_open)
    p = led.add_parser("close", help="close a step")
    _add_project(p, top=False)
    p.add_argument("id")
    p.add_argument("--compute-used", type=float, metavar="SECONDS")
    p.add_argument("--passes", type=int, help="round-trips: how many times the step was done")
    p.set_defaults(func=cmd_ledger_close)
    p = led.add_parser("set", help="set fields of a step: key=value ... (status, title, parent, opened, closed, passes, executor, downloads_bytes, products_written, decisions, compute_s.approved, compute_s.used)")
    _add_project(p, top=False)
    p.add_argument("id")
    p.add_argument("assignments", nargs="+", metavar="key=value")
    p.set_defaults(func=cmd_ledger_set)
    p = led.add_parser("note", help="add a note to a step (kind=<k> owner=<o> in the note of a blocked step says what its automatic blocker is)")
    _add_project(p, top=False)
    p.add_argument("id")
    p.add_argument("text")
    p.set_defaults(func=cmd_ledger_note)
    p = led.add_parser("list", help="the steps: id, title, parent, status, dates, passes, compute")
    _add_project(p, top=False)
    p.set_defaults(func=cmd_ledger_list)
    p = led.add_parser("seed", help="propose step records from a project's plan document, its step files and its progress ledger; writes only the proposal file")
    _add_project(p, top=False)
    p.add_argument("--doc", required=True, metavar="PATH", help="the project's plan document (read only)")
    p.add_argument("--progress", metavar="PATH", help="the project's progress ledger (read only)")
    p.add_argument("--out", required=True, metavar="FILE", help="the proposal file to write (never the ledger)")
    p.set_defaults(func=cmd_ledger_seed)
    p = led.add_parser("accept", help="merge a reviewed proposal into the steps ledger (an id already there is a conflict)")
    _add_project(p, top=False)
    p.add_argument("proposal")
    p.add_argument("--skip-existing", action="store_true", help="merge the records whose id is not in the ledger yet and skip the others")
    p.set_defaults(func=cmd_ledger_accept)

    q = sub.add_parser("question", help="the investigation's questions and their states (add, set-state, evidence, list)").add_subparsers(dest="question_command", metavar="ACTION", parser_class=_Parser)
    p = q.add_parser("add", help="add a question")
    _add_project(p, top=False)
    p.add_argument("id")
    p.add_argument("text", help="the question")
    p.add_argument("--state", default="open", help="open (default), under_test, supported, refuted, parked or answered")
    p.add_argument("--note")
    p.set_defaults(func=cmd_question_add)
    p = q.add_parser("set-state", help="set a question's state (supported, refuted and answered close it)")
    _add_project(p, top=False)
    p.add_argument("id")
    p.add_argument("state", help="open, under_test, supported, refuted, parked or answered")
    p.add_argument("--note")
    p.set_defaults(func=cmd_question_set_state)
    p = q.add_parser("evidence", help="attach evidence to a question: parameters, iterations, figures")
    _add_project(p, top=False)
    p.add_argument("id")
    p.add_argument("--param", action="append", metavar="ID")
    p.add_argument("--iteration", action="append", metavar="ID")
    p.add_argument("--figure", action="append", metavar="ID")
    p.set_defaults(func=cmd_question_evidence)
    p = q.add_parser("list", help="the questions: id, state, text, evidence, dates")
    _add_project(p, top=False)
    p.set_defaults(func=cmd_question_list)

    b = sub.add_parser("block", help="what blocks a step, a question or a parameter (add, resolve, list); the build raises and resolves the automatic ones").add_subparsers(dest="block_command", metavar="ACTION", parser_class=_Parser)
    p = b.add_parser("add", help="add a blocker")
    _add_project(p, top=False)
    p.add_argument("what", help="what is blocked, and by what")
    p.add_argument("--kind", required=True, help="user_decision, approval_compute, approval_download, external_access, data_not_available, technical, waiting_on_session or other")
    p.add_argument("--owner", required=True, help="who can unblock it: user, agent or external")
    p.add_argument("--blocks", metavar="steps=s5,params=a", help="what it blocks: steps=, questions=, params= (comma-separated; a word with = starts a list)")
    p.add_argument("--since", metavar="DATE", help="the day it began (YYYY-MM-DD; default today)")
    p.add_argument("--unblocks-by", metavar="TEXT", help="what unblocks it")
    p.add_argument("--plan-point", metavar="U2", help="the open point of the project's plan document this blocker tracks: the build then raises none of its own for it")
    p.add_argument("--id", help="default: B<n>, the next free number")
    p.set_defaults(func=cmd_block_add)
    p = b.add_parser("resolve", help="resolve a blocker, with what was done")
    _add_project(p, top=False)
    p.add_argument("id")
    p.add_argument("resolution")
    p.set_defaults(func=cmd_block_resolve)
    p = b.add_parser("list", help="the open blockers in board order: the user's first, the oldest first")
    _add_project(p, top=False)
    p.add_argument("--all", action="store_true", help="the resolved ones too")
    p.set_defaults(func=cmd_block_list)

    probe = sub.add_parser("probe", help="scans: one knob varied over declared values, the response of parameters (F3)").add_subparsers(dest="probe_command", metavar="ACTION", parser_class=_Parser)
    p = probe.add_parser("list", help="the declared probes and their last run")
    _add_project(p, top=False)
    p.set_defaults(func=cmd_probe_list)
    p = probe.add_parser("run", help="run a probe: its command once per value (exit 2 if a run failed; without --yes it only says what it would run, exit 1)")
    _add_project(p, top=False)
    p.add_argument("id")
    p.add_argument("--yes", action="store_true", help="confirm that the commands may be run (a compute decision)")
    p.set_defaults(func=cmd_probe_run)
    p = probe.add_parser("show", help="the latest run of a probe as a table")
    _add_project(p, top=False)
    p.add_argument("id")
    p.set_defaults(func=cmd_probe_show)

    pr = sub.add_parser("primer", help="retired: replaced by viz brief").add_subparsers(dest="primer_command", metavar="ACTION", parser_class=_Parser)
    p = pr.add_parser("inventory", help="retired: replaced by viz brief inventory")
    _add_project(p, top=False)
    p.add_argument("--refs", metavar="DIR", help="(retired)")
    p.add_argument("--hepdata", metavar="DIR", help="(retired)")
    p.set_defaults(func=cmd_primer_inventory)
    p = pr.add_parser("draft", help="retired: replaced by viz brief draft")
    _add_project(p, top=False)
    p.set_defaults(func=cmd_primer_draft)
    p = pr.add_parser("check", help="retired: replaced by viz brief check")
    _add_project(p, top=False)
    p.set_defaults(func=cmd_primer_check)
    p = pr.add_parser("build", help="retired: replaced by viz brief build")
    _add_project(p, top=False)
    p.set_defaults(func=cmd_primer_build)

    dc = sub.add_parser("decisions", help="the user's answers to the decisions of the brief: answer, status (check and build are retired: viz brief check, viz brief build)").add_subparsers(dest="decisions_command", metavar="ACTION", parser_class=_Parser)
    p = dc.add_parser("check", help="retired: replaced by viz brief check")
    _add_project(p, top=False)
    p.set_defaults(func=cmd_decisions_check)
    p = dc.add_parser("build", help="retired: replaced by viz brief build")
    _add_project(p, top=False)
    p.set_defaults(func=cmd_decisions_build)
    p = dc.add_parser("answer", help="append the user's answers, verbatim and dated, to viz/ledger/decisions.jsonl: viz decisions answer \"D1: yes\" \"D4: no\"")
    _add_project(p, top=False)
    p.add_argument("answers", nargs="+", metavar="ANSWER", help="the decision's id, a colon, the answer")
    p.add_argument("--by", default="the user", help="who answered (default: the user)")
    p.set_defaults(func=cmd_decisions_answer)
    p = dc.add_parser("status", help="the decisions and which are answered")
    _add_project(p, top=False)
    p.set_defaults(func=cmd_decisions_status)

    br = sub.add_parser("brief", help="the brief: the one document the user reads before deciding (inventory, draft, check, build)").add_subparsers(dest="brief_command", metavar="ACTION", parser_class=_Parser)
    p = br.add_parser("inventory", help="list the reference PDFs (sha256, pages), every figure and table caption with its page, and the HEPData files, into viz/brief/inventory/ (the references are only read)")
    _add_project(p, top=False)
    p.add_argument("--refs", required=True, metavar="DIR", help="the folder of the reference PDFs")
    p.add_argument("--hepdata", metavar="DIR", help="a folder of HEPData files")
    p.set_defaults(func=cmd_brief_inventory)
    p = br.add_parser("draft", help="write a skeleton viz/brief.yaml (every word TODO, the road from the steps ledger, one row for each parameter of the watch list); never overwrites")
    _add_project(p, top=False)
    p.set_defaults(func=cmd_brief_draft)
    p = br.add_parser("check", help="check viz/brief.yaml (a TODO left, the abstract, the references, the figures, the key quantities, the decisions, the lengths); writes nothing")
    _add_project(p, top=False)
    p.set_defaults(func=cmd_brief_check)
    p = br.add_parser("build", help="check, then write viz/out/brief.pdf, brief.tex and the figures in viz/out/brief/")
    _add_project(p, top=False)
    p.set_defaults(func=cmd_brief_build)

    p = sub.add_parser("lock-baseline", help="designate a closed iteration as the locked baseline")
    _add_project(p, top=False)
    p.add_argument("id")
    p.set_defaults(func=cmd_lock_baseline)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):  # pragma: no cover
            pass
    parser = build_parser()
    args = parser.parse_args(argv)
    func = getattr(args, "func", None)
    if func is None:
        parser.print_usage(sys.stderr)
        return 1
    try:
        from . import config

        try:
            config.load()  # the machine's config.yaml: a wrong one ends every command here (exit 1), before anything is read
            config.apply_sys_path()  # its sys_path folders that exist, at the end of sys.path, before any reader is imported
        except (VizError, ImportError):
            if func is not cmd_doctor:  # viz doctor reports it instead (its config line says why the file was not read)
                raise
        return int(func(args) or 0)
    except VizError as exc:
        print(f"viz: error: {exc}", file=sys.stderr)
        return exc.exit_code
