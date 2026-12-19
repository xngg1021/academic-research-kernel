"""Consumer contracts for 3.3: keep the 3.2 wire keys and distinguish their meanings."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from academic_research_kernel import cli, cross_review as cr, mcp_server as mcp
from academic_research_kernel import _state_execution_auth as auth, state_db


def test_generated_plan_example_is_a_valid_finding(tmp_path, monkeypatch):
    from jsonschema import Draft7Validator

    schema = Path(__file__).resolve().parents[1] / 'schemas' / 'review-finding.schema.json'
    validator = Draft7Validator(json.loads(schema.read_text(encoding='utf-8')))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('ARK_WORKSPACE_ROOT', str(tmp_path))
    task = tmp_path / 'task.md'
    task.write_text('Review an example.', encoding='utf-8')
    seats = [cr.ParticipantSpec(k, executor='mock') for k in ('a', 'b')]
    cr.stage_plan(tmp_path / 'stream', task, seats)
    for seat in seats:
        prompt = (tmp_path / 'stream' / f'prompt-{seat.id}.txt').read_text(encoding='utf-8')
        example, _ = json.JSONDecoder().raw_decode(prompt.split('Example:', 1)[1].lstrip())
        finding, = example['findings']
        validator.validate(finding)
        assert not validator.is_valid({k: v for k, v in finding.items() if k != 'kind'})


@pytest.mark.parametrize('minor, allowed', [(9, False), (10, True), (15, True), (16, False)])
def test_cli_version_boundaries(minor, allowed, monkeypatch, capsys):
    from types import SimpleNamespace

    monkeypatch.setattr(cli, 'sys', SimpleNamespace(
        version_info=(3, minor, 0), platform='linux', stderr=sys.stderr))
    if allowed:
        with pytest.raises(SystemExit) as exit_info:
            cli.main(['--version'])
        assert exit_info.value.code == 0
    else:
        assert cli.main(['--version']) == 2
        assert '3.10–3.15' in capsys.readouterr().err


def test_material_kinds_have_one_immutable_source():
    # Admission and transport must not maintain parallel copies of this vocabulary.
    assert state_db.ALLOWED_ARTIFACT_KINDS is auth.ALLOWED_PORTABLE_ARTIFACT_KINDS
    assert isinstance(state_db.ALLOWED_ARTIFACT_KINDS, frozenset)
    assert mcp.ALLOWED_ARTIFACT_KINDS is state_db.ALLOWED_ARTIFACT_KINDS


def test_discovery_names_the_safe_fields(capsys):
    for command in ('cross-review', 'review-panel', 'ledger'):
        with pytest.raises(SystemExit) as exc:
            cli.main([command, '--help'])
        assert exc.value.code == 0
        help_text = capsys.readouterr().out
        if command == 'ledger':
            assert 'provenance_summary' in help_text
            assert 'at least one authenticated support edge per supported claim' in ' '.join(help_text.split())
        else:
            assert 'unresolved_count' in help_text and 'convergence_status' in help_text
    descriptions = {tool['name']: tool['description'] for tool in mcp.TOOLS}
    assert 'provenance_summary' in descriptions['claim_evidence_validate']
    assert 'convergence_status' in descriptions['academic_cross_review']


@pytest.mark.parametrize('votes, status, planned, skipped, total', [
    (['valid', 'valid'], 'CONVERGED', 0, 0, 0),
    (['valid', 'invalid'], 'UNRESOLVED_CONTESTED', 0, 1, 1),
    (['valid', 'invalid', None], 'PARTIAL_PROGRESS', 1, 0, 1),
])
def test_review_counts_survive_synthesis(tmp_path, monkeypatch, capsys, votes, status, planned, skipped, total):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('ARK_WORKSPACE_ROOT', str(tmp_path))
    task = tmp_path / 'task.md'
    task.write_text('Check the same recorded value.', encoding='utf-8')
    stream = tmp_path / 'stream'
    findings = {}
    for key, value in zip('abc', votes):
        findings[key] = [] if value is None else [dict(
            target='count.py', issue_key='validation', polarity=value,
            claim=value, severity='P1', evidence=['count.py:1'])]
    seats = [cr.ParticipantSpec(k, executor='mock') for k in findings]
    cr.stage_plan(stream, task, seats)
    for k, rows in findings.items():
        (stream / f'findings-{k}.json').write_text(json.dumps({'findings': rows}), encoding='utf-8')
    plan = cr.stage_merge(stream, seats)
    assert (plan['planned_challenges'], plan['skipped_challenges']) == (planned, skipped)
    capsys.readouterr()
    assert cli.main(['cross-review', str(stream), '--stage', 'synthesize']) == 0
    result = json.loads(capsys.readouterr().out)
    receipt = json.loads((stream / 'review-run-receipt.json').read_text(encoding='utf-8'))
    assert result['receipt'] == receipt
    assert result['unresolved_count'] == receipt['phases']['synthesize']['unresolved_ledger_count'] == 0
    assert result['convergence_status'] == status
    assert receipt['convergence'] == {'status': status, 'unresolved_issues_count': total}
    inline = mcp.handle_tool_call('academic_cross_review', dict(findings_by_model=findings, challenge_replies={}))
    assert inline['synthesis']['receipt']['convergence'] == receipt['convergence']
    assert inline['synthesis']['convergence_status'] == status


def test_stdio_reads_the_same_graph_without_confusing_validity_with_origin(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('ARK_WORKSPACE_ROOT', str(tmp_path))
    with state_db.ResearchStateDB('external.db') as db:
        db.register_artifact('a', 'data_snapshot', {'n': 42})
        db.add_claim('c', 'n is 99', evidence=[('a', 'supports', 'field/n')])
        document = db.export_ceg_dict()
        expected = [db.validate_ceg(strict_provenance=flag) for flag in (False, True)]
    assert document['claims'][0]['metadata']['status'] == 'supported'
    assert [r['valid'] for r in expected] == [True, False]
    reqs = [dict(id=1, method='initialize', params={'protocolVersion': '2025-06-18'}),
            dict(method='notifications/initialized'), dict(id=2, method='tools/list')]
    for arg in ({'db_path': 'external.db'}, {'ceg': document}):
        for strict in (False, True):
            params = dict(name='claim_evidence_validate', arguments=dict(arg, strict_provenance=strict))
            reqs.append(dict(id=len(reqs), method='tools/call', params=params))
    raw = ''.join(json.dumps(dict(q, jsonrpc='2.0')) + '\n' for q in reqs).encode()
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / 'src'))
    run = subprocess.run([sys.executable, '-B', '-m', 'academic_research_kernel.mcp_server'],
                         input=raw, env=env, capture_output=True, timeout=30, check=True)
    answers = [json.loads(line) for line in run.stdout.splitlines()]
    assert [a['id'] for a in answers] == [1, 2, 3, 4, 5, 6]
    assert answers[1]['result']['tools'] == mcp.TOOLS
    for row, original in zip(answers[2:], expected * 2):
        assert row['result']['isError'] is False  # Transport succeeded even if the graph failed.
        body = json.loads(row['result']['content'][0]['text'])
        assert body['valid'] is original['valid']
        assert body['provenance_summary'] == original['provenance_summary']
        if not body['valid']:
            assert any('strict_provenance' in msg for msg in body['errors'])


def test_mixed_support_needs_an_authentic_binding(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('ARK_WORKSPACE_ROOT', str(tmp_path))
    mcp.reset_session_db()
    try:
        call = mcp.handle_tool_call
        run = call('academic_check_percentage', dict(count=18, sample_size=20, percent=90.0, decimals=1))
        call('research_artifact_ingest', dict(artifact_id='calc', kind='quantitative_audit',
                                             execution_id=run['execution_id'], require_kernel_execution=True))
        db = mcp.get_session_db()
        db.register_artifact('external', 'data_snapshot', {'n': 42})
        db.add_claim('c', 'A separate assertion', evidence=[('external', 'supports', 'field/n'),
                                                           ('calc', 'supports', 'table')])
        doc = db.export_ceg_dict()
        verified = db.validate_ceg(doc, strict_provenance=True)
        assert verified['valid'] and verified['provenance_summary'] == {
            'external_unverified_support_edges': 1, 'kernel_executed_support_edges': 1,
            'unverified_support_claim_ids': []}
        with state_db.ResearchStateDB('other.db') as other:
            unbound = other.validate_ceg(doc, strict_provenance=True)
            assert not unbound['valid']
            assert unbound['provenance_summary']['kernel_executed_support_edges'] == 0
        assert doc == db.export_ceg_dict()
    finally:
        mcp.reset_session_db()


def test_unlinked_and_edge_profiles_use_the_preflight_builders():
    from academic_research_kernel import _state_portable_io as portable
    assert portable._unlinked_anchor_profile is auth._unlinked_anchor_profile
    assert portable._ceg_edge_profile is auth._ceg_edge_profile
