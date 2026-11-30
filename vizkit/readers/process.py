"""The ``process`` reader: a statistic of the project's own progress, promoted to a parameter (plan D8, F4; step 3-2).

A watch entry ``proc.<stat>`` with ``how: {reader: process}`` becomes a parameter like any other, with an expectation, a verdict and
a trend. ``<stat>`` (taken from the id, or given as ``stat``) is one of ``steps_total, steps_closed, steps_open, steps_blocked,
steps_sent_back, passes_total, compute_used_s, compute_over_approved_s, blockers_open, blockers_open_user, questions_open``. The
value is read from the ledgers (steps, blockers, questions) as they are when the build runs: a missing ledger has none, so every
count is 0. The blockers the build itself raises are written after the extraction, so ``blockers_*`` count those of the earlier build
and the manual ones. These ledgers are inputs the iteration's digests do not cover: the verdict engine therefore never calls a change
of a process statistic a result that did not reproduce (``same_context`` is false for it), and ``viz iter reproduce`` does not
re-derive it.
"""

from __future__ import annotations

from ..errors import ReaderError, SpecError
from ..registry import register_extractor
from .basic import _check_how, _need_form


def _v_process(spec, form):
    _check_how(spec, "process", optional=("stat",))
    _need_form("process", form, ("scalar",))
    if "stat" in spec and not isinstance(spec["stat"], str):
        raise SpecError("reader 'process': stat must be a string")


@register_extractor("process", validate=_v_process)
def read_process(spec, form, ctx):
    from .. import blockers, questions, steps

    stat = spec["stat"]
    if stat not in steps.STAT_NAMES:
        raise ReaderError(f"reader 'process': no statistic '{stat}' (statistics: {', '.join(steps.STAT_NAMES)})")
    project = ctx.project
    for path in (project.steps_path, project.blockers_path, project.questions_path):
        ctx.tracker.note(path)
    value = steps.process_stats(steps.load_steps(project), blockers.load_blockers(project), questions.load_questions(project))[stat]
    return {"value": value, "unc": 0.0}
