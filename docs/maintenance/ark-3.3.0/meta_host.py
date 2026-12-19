"""Host-side delivery for academic_meta_analyze; no MCP transport or receipt."""
from dataclasses import asdict
from inspect import Parameter, signature
from typing import Callable

from academic_research_kernel import mcp_server, meta_core


def _rows(yi, vi):
    if len(yi) >= 2:
        for i in range(len(yi)):
            yield asdict(meta_core.pool_random(yi[:i] + yi[i+1:], vi[:i] + vi[i+1:]))


def _accepts_rows(compute):
    hook = signature(compute).parameters.get('loo_rows')
    return hook is not None and hook.kind in (Parameter.KEYWORD_ONLY, Parameter.POSITIONAL_OR_KEYWORD)


def analyze(studies, *, detail='full'):
    """Return legacy output, omit leave_one_out ('summary'), or iterate it ('stream').

    Stream rows omit study i in input order; consume once. With the loo_rows
    hook, stream refits occur on demand and summary skips them. Without it,
    both modes compute the public full result first: even summary has quadratic
    peak memory, and stream iterates an existing list. Refits can then fail
    before delivery. Collecting all stream rows also costs quadratic space.
    """
    if detail not in ('full', 'summary', 'stream'):
        raise ValueError('detail must be full, summary, or stream')
    args = {'studies': studies}
    if detail == 'full':
        return mcp_server.handle_tool_call('academic_meta_analyze', args)

    from academic_research_kernel import _mcp_quant_handlers

    compute: Callable[..., dict] | None = getattr(_mcp_quant_handlers, '_compute_meta', None)
    if compute is None or not _accepts_rows(compute):
        result = mcp_server.handle_tool_call('academic_meta_analyze', args)
        rows = result.pop('leave_one_out')
        if detail == 'stream':
            result['leave_one_out'] = iter(rows)
        return result

    from academic_research_kernel._mcp_catalog import _validate_tool_arguments
    from academic_research_kernel._stdlib import freeze

    snapshot = freeze(args)  # Reject cycles before recursive schema validation.
    errors = _validate_tool_arguments('academic_meta_analyze', args)
    if errors:
        raise ValueError('; '.join(errors[:5]))
    result = compute(snapshot, meta_core, loo_rows=_rows)
    if detail == 'summary':
        del result['leave_one_out']  # Discard the unstarted iterator; no refits.
    return result
