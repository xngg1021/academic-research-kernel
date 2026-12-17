from contextlib import closing
import sqlite3
from threading import Timer
from time import monotonic

import pytest

from academic_research_kernel import ResearchStateDB


@pytest.mark.parametrize('hold_seconds', [1.5, 18], ids=['released-during-wait', 'timeout-and-retry'])
def test_begin_lock_budget(tmp_path, hold_seconds):
    path = tmp_path / 'lock.db'
    with ResearchStateDB(path, root=tmp_path) as db, closing(
        sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    ) as holder:
        conn = db._get_conn()
        conn.execute('CREATE TABLE probe (value INTEGER)')
        changes = conn.total_changes
        holder.execute('BEGIN IMMEDIATE')
        trace = []
        conn.set_trace_callback(trace.append)
        # Release even on regression, rather than waiting through 16 full timeouts.
        release = Timer(hold_seconds, holder.rollback)
        start = monotonic()
        release.start()
        try:
            if hold_seconds > 10:
                with pytest.raises(sqlite3.OperationalError, match='database is locked') as error:
                    with db.transaction():
                        pytest.fail('transaction body entered after the lock budget expired')
                if hasattr(error.value, 'sqlite_errorcode'):  # Python 3.11+
                    assert error.value.sqlite_errorcode == sqlite3.SQLITE_BUSY
                assert 9 <= monotonic() - start < hold_seconds
                assert not conn.in_transaction and db._tx_depth() == 0
                assert conn.total_changes == changes
                assert holder.execute('SELECT * FROM probe').fetchall() == []
            else:
                with db.transaction() as tx:
                    tx.execute('INSERT INTO probe VALUES (1)')
            assert trace.count('BEGIN IMMEDIATE') == 1
        finally:
            release.cancel()
            release.join()
            holder.rollback()
            conn.set_trace_callback(None)

        if hold_seconds > 10:
            with db.transaction() as tx:
                tx.execute('INSERT INTO probe VALUES (1)')
        assert holder.execute('SELECT * FROM probe').fetchall() == [(1,)]
