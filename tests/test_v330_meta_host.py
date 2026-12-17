"""Host delivery modes compared with the ordinary MCP result."""
import runpy
import sys
from pathlib import Path
from types import ModuleType

import pytest

import academic_research_kernel as ark
from academic_research_kernel import mcp_server as mcp, meta_core


HELPER = Path(__file__).resolve().parents[1] / 'docs/maintenance/ark-3.3.0/meta_host.py'
analyze = runpy.run_path(str(HELPER))['analyze']
STUDIES = [dict(yi=y, vi=v, subgroup=g, moderator=x) for y, v, g, x in (
    (0.1, 0.02, 'A', 1), (0.6, 0.03, 'B', 2), (-0.2, 0.04, 'A', 3), (0.3, 0.01, 'B', 1))]


def test_default_is_the_full_result():
    full = mcp.handle_tool_call('academic_meta_analyze', {'studies': STUDIES})
    assert mcp.canonical_json(analyze(STUDIES)) == mcp.canonical_json(full)


def test_full_uses_public_dispatch(monkeypatch):
    dispatch = mcp.handle_tool_call
    calls = []

    def counted(name, args):
        calls.append((name, args))
        return dispatch(name, args)

    monkeypatch.setattr(mcp, 'handle_tool_call', counted)
    host = runpy.run_path(str(HELPER))['analyze']
    host(STUDIES)
    assert calls == [('academic_meta_analyze', {'studies': STUDIES})]


def host_with_helper(monkeypatch, compute=None):
    # Only change what the example imports; leave the real dispatcher intact.
    module = ModuleType('academic_research_kernel._mcp_quant_handlers')
    if compute is not None:
        setattr(module, '_compute_meta', compute)
    monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setattr(ark, '_mcp_quant_handlers', module)
    return runpy.run_path(str(HELPER))['analyze']


@pytest.mark.parametrize('missing', [True, False], ids=['no-helper', 'no-loo-rows'])
def test_legacy_modes_match_public_dispatch(missing, monkeypatch):
    def old_compute(a, mc):
        pytest.fail('unsupported helper called directly')

    full = mcp.handle_tool_call('academic_meta_analyze', {'studies': STUDIES})
    host = host_with_helper(monkeypatch, None if missing else old_compute)
    assert host(STUDIES) == full
    summary = host(STUDIES, detail='summary')
    stream = host(STUDIES, detail='stream')
    rows = stream.pop('leave_one_out')
    assert iter(rows) is rows
    assert summary == stream == {k: v for k, v in full.items() if k != 'leave_one_out'}
    assert list(rows) == full['leave_one_out']


@pytest.mark.parametrize('mode', ['summary', 'stream'])
def test_compatible_helper_errors_are_not_retried(mode, monkeypatch):
    def compute(a, mc, *, loo_rows):
        raise TypeError('calculation failed')

    host = host_with_helper(monkeypatch, compute)
    with pytest.raises(TypeError, match='calculation failed'):
        host(STUDIES, detail=mode)


@pytest.mark.parametrize('k', [1, 2, 4])
def test_compact_resynthesis(k, monkeypatch):
    studies = [dict(s) for s in STUDIES[:k]]
    full = mcp.handle_tool_call('academic_meta_analyze', {'studies': studies})
    if k == 4:
        assert {'subgroup_analysis', 'meta_regression'} <= full.keys()
    monkeypatch.setattr(meta_core, 'leave_one_out', lambda *_: pytest.fail('eager LOO'))
    summary = analyze(studies, detail='summary')
    stream = analyze(studies, detail='stream')
    rows = stream.pop('leave_one_out')
    assert iter(rows) is rows
    assert mcp.canonical_json(summary) == mcp.canonical_json(stream)
    studies[0]['yi'] = 1000  # Lazy refits belong to the original request.
    assert mcp.canonical_json(dict(summary, leave_one_out=list(rows))) == mcp.canonical_json(full)


def test_stream_refits_only_on_demand(monkeypatch):
    studies = [dict(yi=0.2, vi=0.4), dict(yi=0.1, vi=0.2)]
    fit = meta_core.pool_random
    sizes = []

    def counted(y, v):
        sizes.append(len(y))
        return fit(y, v)

    monkeypatch.setattr(meta_core, 'pool_random', counted)
    analyze(studies, detail='summary')
    rows = analyze(studies, detail='stream')['leave_one_out']
    assert sizes == [2, 2]
    assert next(rows)['estimate'] == 0.1
    assert sizes == [2, 2, 1]


@pytest.mark.parametrize('studies', [[], tuple(STUDIES), [{'yi': 1}],
    [{'yi': True, 'vi': 1}], [{'yi': '1', 'vi': 1}], [{'yi': 1, 'vi': 0}],
    [{'yi': float('nan'), 'vi': 1}], [{'yi': 1, 'vi': float('inf')}],
    [dict(STUDIES[0], moderator=False)], [dict(STUDIES[0], subgroup=3)]])
def test_all_modes_reject_bad_studies_before_delivery(studies):
    with pytest.raises((TypeError, ValueError)):
        mcp.handle_tool_call('academic_meta_analyze', {'studies': studies})
    for mode in ('full', 'summary', 'stream'):
        with pytest.raises((TypeError, ValueError)):
            analyze(studies, detail=mode)


def test_delivery_switch_is_host_only():
    with pytest.raises(ValueError, match='detail'):
        analyze(STUDIES, detail='stram')
    with pytest.raises(ValueError, match='detail'):
        mcp.handle_tool_call('academic_meta_analyze', {'studies': STUDIES, 'detail': 'stream'})
