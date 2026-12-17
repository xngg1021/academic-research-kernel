"""Decision-event lookup plans and compatibility across writable/readonly opens."""
from contextlib import closing
import sqlite3

from academic_research_kernel import ResearchStateDB
from academic_research_kernel.mcp_server import handle_tool_call


INDEX = 'idx_decision_events_decision_seq'
TRACE = 'SELECT * FROM decision_events WHERE decision_id = ? ORDER BY seq ASC'
LATEST = 'SELECT new_state FROM decision_events WHERE decision_id = ? ORDER BY seq DESC LIMIT 1'


def _check_plans(conn, indexed):
    for sql in (TRACE, LATEST):
        details = [row[3] for row in conn.execute('EXPLAIN QUERY PLAN ' + sql, ('target',))]
        if indexed:
            assert any('SEARCH' in step and INDEX in step for step in details), details
            assert not any('TEMP B-TREE' in step for step in details), details
        else:
            assert any('SCAN decision_events' in step for step in details), details


def _trace(path):
    return handle_tool_call('decision_trace', {'db_path': str(path), 'decision_id': 'target'})


def test_new_database_uses_composite_index(tmp_path):
    with ResearchStateDB(tmp_path / 'new.db', root=tmp_path) as db, db._read_snapshot() as conn:
        assert [r[2] for r in conn.execute(f'PRAGMA index_info({INDEX})')] == ['decision_id', 'seq']
        _check_plans(conn, indexed=True)


def test_legacy_readonly_then_writable_reopen(tmp_path, monkeypatch):
    monkeypatch.setenv('ARK_WORKSPACE_ROOT', str(tmp_path))
    control, legacy = tmp_path / 'control.db', tmp_path / 'legacy.db'
    with ResearchStateDB(control, root=tmp_path) as db:
        with db.transaction() as conn:
            conn.execute(f'DROP INDEX IF EXISTS {INDEX}')
        db.record_decision('target', 'Target')
        db.record_decision('other', 'Other')
        db.transition_decision('target', 'pruned', 'out_of_scope')
        with db._read_snapshot() as conn, closing(sqlite3.connect(legacy)) as copy:
            _check_plans(conn, indexed=False)
            conn.backup(copy)
        before = _trace(control)
        receipt = db.transition_decision('target', 'reopened', 'new_evidence')
        after = _trace(control)

    original = legacy.read_bytes()
    assert _trace(legacy) == before
    with ResearchStateDB(legacy, root=tmp_path, readonly=True) as db, db._read_snapshot() as conn:
        assert not conn.execute(f'PRAGMA index_info({INDEX})').fetchall()
        _check_plans(conn, indexed=False)
    assert legacy.read_bytes() == original

    with ResearchStateDB(legacy, root=tmp_path) as db:
        with db._read_snapshot() as conn:
            _check_plans(conn, indexed=True)
            version = conn.execute('PRAGMA schema_version').fetchone()[0]
        assert _trace(legacy) == before
        assert db.transition_decision('target', 'reopened', 'new_evidence') == receipt
    assert _trace(legacy) == after
    with ResearchStateDB(legacy, root=tmp_path) as db, db._read_snapshot() as conn:
        assert conn.execute('PRAGMA schema_version').fetchone()[0] == version
        _check_plans(conn, indexed=True)
