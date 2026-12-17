"""Recompute the ARK 3.3 planning baseline. No network, real ledgers or registry writes."""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PACKAGE = ROOT / 'src' / 'academic_research_kernel'
REVISIONS = {'3.1.0': '78da0cbbe355c50500809771c6e0e6ec429c7766',
             '3.2.0': 'fbac2a6b8d43a67bac6e809289b9b472e871df26'}
NUMERIC = ('numpy', 'scipy', 'statsmodels')


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def sizes(revision):
    def git(*args):
        return subprocess.check_output(['git', '--no-optional-locks', '--no-replace-objects', *args], cwd=ROOT)
    folder = 'src/academic_research_kernel/'
    paths = git('ls-tree', '-r', '--name-only', revision, '--', folder).decode().splitlines()
    counts = {'state': 0, 'mcp': 0, 'rest': 0}
    modules = 0
    for path in paths:
        if not path.endswith('.py'):
            continue
        name = path[len(folder):]
        group = ('state' if name == 'state_db.py' or name.startswith('_state_') else
                 'mcp' if name == 'mcp_server.py' or name.startswith('_mcp_') else 'rest')
        counts[group] += len(git('show', revision + ':' + path).splitlines())
        modules += 1
    return dict(commit=revision, modules=modules, lines=sum(counts.values()), groups=counts)


def ledger(db_type):
    from academic_research_kernel import cli, mcp_server
    with db_type(Path('source.db')) as db:
        db.register_artifact('a', 'data_snapshot', {'n': 42})
        db.add_claim('c', 'The count is 99', evidence=[('a', 'supports', 'field/n')])
        db.record_decision('d', 'Synthetic control', artifact_id='a')
        assert db.validate_decisions()['valid'] is True
        reports = [db.validate_ceg(strict_provenance=strict) for strict in (False, True)]
        documents = [db.export_ceg_dict(), db.export_decision_ledger_dict()]
    result = {'claim_status': documents[0]['claims'][0]['metadata']['status'], 'checks': []}
    for strict, report in zip((False, True), reports):
        stream = io.StringIO()
        with redirect_stdout(stream):
            rc = cli.main(['ledger', '--db', 'source.db', '--action', 'validate-ceg']
                          + (['--strict-provenance'] if strict else []))
        via_mcp = mcp_server.handle_tool_call('claim_evidence_validate',
                                             dict(db_path='source.db', strict_provenance=strict))
        via_cli = json.loads(stream.getvalue())
        for item in (report, via_cli, via_mcp):
            assert item['valid'] is (not strict) and bool(item['errors']) is strict
            assert canonical(item['provenance_summary']) == canonical(report['provenance_summary'])
            assert item['provenance_summary']['external_unverified_support_edges'] == 1
            assert item['provenance_summary']['kernel_executed_support_edges'] == 0
            if strict:
                assert any('strict_provenance' in e for e in item['errors'])
        assert rc == int(strict)
        result['checks'].append(dict(strict=strict, valid=report['valid'], cli_exit=rc,
                                     summary=report['provenance_summary']))
    for stem, doc in zip(('ceg', 'decision_ledger'), documents):
        target = Path(stem + '.db')
        load, save = 'import_' + stem + '_dict', 'export_' + stem + '_dict'
        with db_type(target) as dest:
            getattr(dest, load)(json.loads(canonical(doc)))
        with db_type(target) as dest:
            assert canonical(getattr(dest, save)()) == canonical(doc)
            conn = dest._get_conn()  # Measurement only; not a public API commitment.
            before = conn.total_changes
            getattr(dest, load)(json.loads(canonical(doc)))
            writes = conn.total_changes - before
            assert writes == 0 and canonical(getattr(dest, save)()) == canonical(doc)
            if stem == 'ceg':
                assert dest.validate_ceg(strict_provenance=True)['valid'] is False
            else:
                assert dest.validate_decisions()['valid'] is True
            result[stem] = dict(protocol=doc['protocol'], identical=True, repeat_writes=writes)
    return result


def reviews():
    from academic_research_kernel import cross_review as cr
    task = Path('question.md')
    task.write_text('Review the same synthetic count.', encoding='utf-8')
    rows = {}
    for case, votes in [('agreement', ['valid', 'valid']), ('conflict', ['valid', 'invalid']),
                        ('third_pending', ['valid', 'invalid', None])]:
        folder = Path(case)
        people = [cr.ParticipantSpec(k, executor='mock') for k in 'abc'[:len(votes)]]
        cr.stage_plan(folder, task, people)
        for person, vote in zip(people, votes):
            data = [] if vote is None else [dict(target='count.py', issue_key='validation',
                polarity=vote, claim=vote, severity='P1', evidence=['count.py:1'])]
            (folder / f'findings-{person.id}.json').write_text(canonical({'findings': data}), encoding='utf-8')
        plan = cr.stage_merge(folder, people)
        outcome = cr.stage_synthesize(folder)
        receipt = outcome['receipt']['convergence']
        assert outcome['convergence_status'] == receipt['status']
        rows[case] = dict(status=receipt['status'], planned=plan['planned_challenges'],
                          skipped=plan['skipped_challenges'], contradictions=plan['stats']['contradiction_count'],
                          unresolved_count=outcome['unresolved_count'],
                          unresolved_issues_count=receipt['unresolved_issues_count'])
    return rows


def inventory(ark):
    from academic_research_kernel import _mcp_catalog as catalog
    import tomllib  # Only the planning probe requires Python 3.11+.
    project = tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))['project']
    names = ['claim-evidence-graph', 'decision-ledger-receipt', 'review-run-receipt']
    digests = {}
    for name in names:
        filename = name + '.schema.json'
        raw = (ROOT / 'schemas' / filename).read_bytes()
        assert raw == (PACKAGE / 'schemas' / filename).read_bytes()
        digests[name] = hashlib.sha256(canonical(json.loads(raw)).encode()).hexdigest()
    return dict(exports=sorted(ark.__all__), aliases=dict(catalog.TOOL_ALIASES),
                tools=sorted(t['name'] for t in catalog.TOOLS), entrypoints=project['scripts'],
                direct=project['dependencies'], schema_sha256=digests)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--snapshot', action='store_true', help='Print measurements without updating the reference')
    mode.add_argument('--ledger-only', action='store_true', help='Check ledger calls without the numerical stack')
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError('Assertions must be enabled')
    sys.path.insert(0, str(PACKAGE.parent))
    import academic_research_kernel as ark
    assert Path(ark.__file__).resolve().parent == PACKAGE
    old = Path.cwd()
    with tempfile.TemporaryDirectory() as work:
        try:
            os.chdir(work)
            os.environ['ARK_WORKSPACE_ROOT'] = str(Path.cwd())
            result = {'ledger': ledger(ark.ResearchStateDB)}
            assert not any(k in sys.modules for k in NUMERIC)
            if not args.ledger_only:
                result.update(reviews=reviews(), interface=inventory(ark),
                              history={k: sizes(v) for k, v in REVISIONS.items()})
        finally:
            os.chdir(old)
    if args.snapshot:
        print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2))
        return
    baseline = json.loads((HERE / 'baseline.json').read_text(encoding='utf-8'))
    for key, value in result.items():
        assert canonical(value) == canonical(baseline[key]), f'Baseline drift: {key}'
    print('Baseline matches:', ', '.join(result))


if __name__ == '__main__':
    main()
