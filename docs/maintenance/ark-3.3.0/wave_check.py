"""One fresh invocation per source tree: python -IB wave_check.py REPO."""
import hashlib
import json
import os
import sys
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory


def digest(obj):
    data = json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(data.encode('utf-8')).hexdigest()


def documents(DB, fork=False):
    with DB(':memory:') as db:
        db.register_artifact('sample', 'data_snapshot', {'n': 4})
        db.add_claim('count', 'Five' if fork else 'Four', evidence=[('sample', 'supports', 'cell')])
        db.add_claim('pending', 'Await replication')
        db.add_claim_relation('pending', 'count', 'cites')
        db.record_decision('review', 'Check count', artifact_id='sample', verdict='positive')
        db.transition_decision('review', 'pruned', 'contradicted')
        db.correct_decision_outcome('review', 'negative', 'other' if fork else 'recount', artifact_id='sample')
        db.record_decision('followup', 'Repeat', basis_decision_id='review')
        if fork:
            db.add_claim('extra', 'Fresh claim')
            db.record_decision('extra', 'Fresh decision')
        return db.export_ceg_dict(), db.export_decision_ledger_dict()


def portable(DB, call):
    docs, forks = documents(DB), documents(DB, True)
    out = {}
    for kind, doc, fork in zip(('ceg', 'decision_ledger'), docs, forks):
        original = digest(doc)
        name = kind + '.db'
        with DB(name) as db:
            put = getattr(db, 'import_' + kind + '_dict')
            first = put(deepcopy(doc))
            with db.transaction() as conn:
                before = conn.total_changes
            repeat = put(deepcopy(doc))
            assert conn.total_changes == before, kind + ' replay wrote rows'
            try:
                put(fork)
            except ValueError as exc:
                collision = str(exc)
                assert 'collision' in collision.lower(), collision
            else:
                raise AssertionError(kind + ' accepted conflicting history')
            assert conn.total_changes == before, kind + ' collision wrote rows'
        with DB(name, readonly=True) as db:
            exported = getattr(db, 'export_' + kind + '_dict')()
            assert digest(exported) == original, kind + ' changed after reopen'
            out[kind] = digest([exported, dict(first), dict(repeat), collision])
            if kind == 'ceg':
                normal = db.validate_ceg()
                strict = db.validate_ceg(strict_provenance=True)
                summary = dict(kernel_executed_support_edges=0, external_unverified_support_edges=1,
                               unverified_support_claim_ids=['count'])
                assert normal['valid'] and not strict['valid']
                assert normal['provenance_summary'] == strict['provenance_summary'] == summary
                assert any('strict_provenance' in e for e in strict['errors'])
                out['provenance'] = digest([normal, strict])
            else:
                valid = db.validate_decisions()
                assert valid['valid'] and valid['correction_count'] == 1
                args = {'decision_id': 'review'}
                inline = call('decision_trace', dict(args, ledger=exported))
                stored = call('decision_trace', dict(args, db_path=name))
                assert [e['to_state'] for e in inline['events']] == ['active', 'pruned']
                assert [c['verdict'] for c in inline['corrections']] == ['negative']
                assert stored['decision']['decision_id'] == 'review'
                assert [e['new_state'] for e in stored['events']] == ['active', 'pruned']
                out['trace'] = digest([valid, inline, stored])
    return out


def calculations(mcp):
    call = mcp.handle_tool_call
    db = mcp.get_session_db()
    args = dict(count=1, n=4, percent='25.00')
    tool = 'academic_check_percentage'
    live = call(tool, args)
    row = db.get_kernel_execution(live['execution_id'])
    with db.transaction() as conn:
        before = conn.total_changes
    replay = mcp.replay_quantitative(tool, args)
    assert conn.total_changes == before and replay['outputs'] == row['outputs']
    assert replay['inputs'] == args and 'execution_id' not in replay['outputs']
    # Identical graph bytes, but only the producer owns the execution binding.
    call('research_artifact_ingest', dict(artifact_id='calc', kind='quantitative_audit',
                                         execution_id=live['execution_id'], require_kernel_execution=True))
    db.add_claim('ratio', 'One quarter', evidence=[('calc', 'supports', 'cell')])
    graph = db.export_ceg_dict()
    bound = db.validate_ceg(graph, strict_provenance=True)
    with mcp.ResearchStateDB(':memory:') as peer:
        peer.import_ceg_dict(graph)
        with peer.transaction() as conn:
            before = conn.total_changes
        detached = peer.validate_ceg(strict_provenance=True)
        assert conn.total_changes == before
    assert bound['valid'] and bound['provenance_summary']['kernel_executed_support_edges'] == 1
    assert not detached['valid'] and detached['provenance_summary']['unverified_support_claim_ids'] == ['ratio']
    assert any('strict_provenance' in e for e in detached['errors'])
    meta = call('academic_meta_analyze', {'studies': [{'yi': 0, 'vi': 1}, {'yi': 1, 'vi': 1}]})
    assert set(meta) == {'study_count', 'fixed_effect', 'random_effects_dl', 'leave_one_out', 'publication_bias'}
    assert meta['study_count'] == len(meta['leave_one_out']) == 2 and meta['fixed_effect']['estimate'] == 0.5
    payload = {'n': 4}
    item = dict(artifact_id='r', kind='data_snapshot', payload=payload)
    accepted, = db.batch_ingest([item])
    repeated, = db.batch_ingest([item])
    assert accepted['replayed'] is False and repeated == dict(accepted, replayed=True)
    assert accepted['payload_sha256'] == digest(payload)
    checks = [call('research_receipt_verify', dict(payload=p, expected_sha256=accepted['payload_sha256']))
              for p in (payload, {'n': 5})]
    assert [c['valid'] for c in checks] == [True, False]
    return dict(binding=digest([bound, detached]), meta=digest(meta), replay=digest(replay),
                receipts=digest([dict(accepted), dict(repeated), checks]))


def check(src):
    sys.path.insert(0, str(src))
    import academic_research_kernel as ark
    from academic_research_kernel import mcp_server as mcp
    from academic_research_kernel.deduplicate_works import deduplicate_works

    assert Path(ark.__file__).resolve() == src / 'academic_research_kernel/__init__.py'
    out = portable(ark.ResearchStateDB, mcp.handle_tool_call)
    try:
        out.update(calculations(mcp))
    finally:
        mcp.reset_session_db()
    works = [dict(title=t, authors=[a], year=2020) for t, a in
             [('Red fox', 'A'), ('Red FOX', 'B'), ('Red-fox', 'C'), ('Red Fox', 'B')]]
    titles = deduplicate_works(works)
    assert titles['kept'] == works[:3] and titles['removed'][0]['duplicate_of'] == 'Red FOX'
    assert [c['works'] for c in titles['title_candidates']] == [[w['title'] for w in works[:n]] for n in (2, 3)]
    out['titles'] = digest(titles)
    return dict(sha256=digest(out), checks=out)


if __name__ == '__main__':
    if len(sys.argv) != 2 or not __debug__:
        sys.exit(__doc__)
    src = (Path(sys.argv[1]) / 'src').resolve(strict=True)
    sys.dont_write_bytecode = True
    cwd = Path.cwd()
    with TemporaryDirectory() as tmp:
        os.environ['ARK_WORKSPACE_ROOT'] = tmp
        os.chdir(tmp)
        try:
            result = check(src)
        finally:
            os.chdir(cwd)
    print(json.dumps(result, sort_keys=True, separators=(',', ':')))
