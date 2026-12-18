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
        conn.set_trace_callback(lambda sql: trace.append((sql, monotonic())))
        # A scheduler can stretch a SQLite busy wait beyond its nominal duration.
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
                assert 9 <= monotonic() - start < min(13, hold_seconds)
                assert not conn.in_transaction and db._tx_depth() == 0
                assert conn.total_changes == changes
                assert holder.execute('SELECT * FROM probe').fetchall() == []
            else:
                with db.transaction() as tx:
                    tx.execute('INSERT INTO probe VALUES (1)')
            starts = [t for sql, t in trace if sql == 'BEGIN IMMEDIATE']
            assert 1 <= len(starts) <= 40
            assert starts[-1] - starts[0] < 10
            assert sum(sql == 'COMMIT' for sql, _ in trace) == int(hold_seconds < 10)
            assert conn.execute('PRAGMA busy_timeout').fetchone()[0] == 10_000
        finally:
            release.cancel()
            release.join()
            holder.rollback()
            conn.set_trace_callback(None)

        if hold_seconds > 10:
            with db.transaction() as tx:
                tx.execute('INSERT INTO probe VALUES (1)')
        assert holder.execute('SELECT * FROM probe').fetchall() == [(1,)]


def test_late_begin_must_not_enter_or_leak_a_lock(tmp_path, monkeypatch):
    # Advance the clock after SQLite grants the lock, before the caller can write.
    import time

    path = tmp_path / 'late.db'
    with ResearchStateDB(path, root=tmp_path) as db, closing(
        sqlite3.connect(path, isolation_level=None, timeout=0)
    ) as peer:
        conn = db._get_conn()
        conn.execute('CREATE TABLE probe (value INTEGER)')
        real = time.monotonic
        offset = 0
        def trace(sql):
            nonlocal offset
            if sql == 'BEGIN IMMEDIATE':
                offset = 11

        conn.set_trace_callback(trace)
        with monkeypatch.context() as clock:
            clock.setattr(time, 'monotonic', lambda: real() + offset)
            with pytest.raises(sqlite3.OperationalError, match='database is locked'):
                with db.transaction():
                    pytest.fail('a late grant must be rolled back before entering the body')
        conn.set_trace_callback(None)
        assert not conn.in_transaction and db._tx_depth() == 0
        assert conn.execute('PRAGMA busy_timeout').fetchone()[0] == 10_000
        peer.execute('INSERT INTO probe VALUES (1)')
        with db.transaction() as tx:
            tx.execute('INSERT INTO probe VALUES (2)')
        assert peer.execute('SELECT value FROM probe ORDER BY value').fetchall() == [(1,), (2,)]


def test_uncontended_begin_is_single_and_does_not_retry_denials(tmp_path):
    with ResearchStateDB(tmp_path / 'single.db', root=tmp_path) as db:
        conn = db._get_conn()
        trace = []
        conn.set_trace_callback(trace.append)
        with db.transaction():
            with db.transaction():
                pass
        assert trace.count('BEGIN IMMEDIATE') == 1
        denials = []
        def deny(action, op, *_):
            if action == sqlite3.SQLITE_TRANSACTION and op == 'BEGIN':
                denials.append(op)
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        conn.set_authorizer(deny)
        with pytest.raises(sqlite3.DatabaseError):
            with db.transaction():
                pytest.fail('denied begin')
        assert denials == ['BEGIN'] and not conn.in_transaction
        assert conn.execute('PRAGMA busy_timeout').fetchone()[0] == 10_000


@pytest.mark.parametrize('timeout', [0, 375])
def test_static_rollback_denial_rejects_before_lock(tmp_path, timeout):
    path = tmp_path / 'fixed.db'
    with ResearchStateDB(path, root=tmp_path) as db, closing(
        sqlite3.connect(path, isolation_level=None, timeout=0)
    ) as peer:
        with db.transaction() as conn:
            conn.execute('CREATE TABLE sample(n INTEGER)')
        conn.execute(f'PRAGMA busy_timeout = {timeout}')
        actions = []

        def policy(code, op, *_):
            if code == sqlite3.SQLITE_TRANSACTION:
                actions.append(op)
                if op == 'ROLLBACK':
                    return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        conn.set_authorizer(policy)
        with pytest.raises(sqlite3.DatabaseError):
            with db.transaction():
                pytest.fail('the host forbids transaction cleanup')
        assert 'BEGIN' not in actions and 'ROLLBACK' in actions
        assert db._tx_depth() == 0 and not conn.in_transaction
        assert conn.execute('PRAGMA busy_timeout').fetchone()[0] == timeout
        peer.execute('INSERT INTO sample VALUES(1)')
        conn.set_authorizer(None)
        with db.transaction() as tx:
            tx.execute('INSERT INTO sample VALUES(2)')
        assert peer.execute('SELECT n FROM sample ORDER BY n').fetchall() == [(1,), (2,)]


@pytest.mark.parametrize('mode', ['body', 'restore', 'memory'])
def test_revoked_rollback_quarantines_until_host_recovery(tmp_path, mode):
    path = ':memory:' if mode == 'memory' else tmp_path / 'revoked.db'
    with ResearchStateDB(path, root=tmp_path) as db, closing(
        sqlite3.connect(path, isolation_level=None, timeout=0)
    ) as peer:
        with db.transaction() as conn:
            conn.execute('CREATE TABLE sample(n INTEGER PRIMARY KEY)')
            conn.executemany('INSERT INTO sample VALUES(?)', [(1,), (2,)])
        conn.execute('PRAGMA busy_timeout = 375')
        cursor = conn.execute('SELECT n FROM sample ORDER BY n')
        denied = []
        revoked = True

        def policy(code, op, value, *_):
            if revoked and conn.in_transaction:
                if code == sqlite3.SQLITE_TRANSACTION and op == 'ROLLBACK':
                    denied.append('rollback')
                    return sqlite3.SQLITE_DENY
                if mode == 'restore' and code == sqlite3.SQLITE_PRAGMA and op == 'busy_timeout' and value == '375':
                    denied.append('restore')
                    return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        conn.set_authorizer(policy)
        primary = ValueError('body failed')
        with pytest.raises(sqlite3.DatabaseError if mode == 'restore' else ValueError) as err:
            with db.transaction() as tx:
                assert mode != 'restore'
                tx.execute('INSERT INTO sample VALUES(3)')
                raise primary
        if mode != 'restore':
            assert err.value is primary
        assert isinstance(err.value.__cause__, sqlite3.DatabaseError)
        assert denied == (['restore', 'rollback'] if mode == 'restore' else ['rollback'])
        assert conn.in_transaction and db._tx_depth() == 0
        with pytest.raises(sqlite3.OperationalError, match='quarantined'):
            db._get_conn()
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute('COMMIT')
        with pytest.raises(sqlite3.DatabaseError):
            cursor.execute('INSERT INTO sample VALUES(4)')
        if mode != 'memory':
            assert peer.execute('SELECT n FROM sample ORDER BY n').fetchall() == [(1,), (2,)]
            with pytest.raises(sqlite3.OperationalError, match='locked'):
                peer.execute('BEGIN IMMEDIATE')
        revoked = False
        conn.rollback()
        assert not conn.in_transaction
        if mode != 'memory':
            peer.execute('BEGIN IMMEDIATE')
            peer.rollback()
        with db.transaction() as recovered:
            assert recovered is conn
            assert recovered.execute('PRAGMA busy_timeout').fetchone()[0] == 375
            recovered.execute('INSERT INTO sample VALUES(5)')
        assert [r[0] for r in conn.execute('SELECT n FROM sample ORDER BY n')] == [1, 2, 5]
        cursor.close()


@pytest.mark.parametrize('action', ['BEGIN', 'COMMIT', 'ROLLBACK'])
def test_ignored_transaction_control_never_reports_success(tmp_path, action):
    path = tmp_path / 'ignored.db'
    with ResearchStateDB(path, root=tmp_path) as db, closing(
        sqlite3.connect(path, isolation_level=None, timeout=0)
    ) as peer:
        with db.transaction() as conn:
            conn.execute('CREATE TABLE sample(n INTEGER)')
        conn.set_authorizer(lambda code, op, *_: sqlite3.SQLITE_IGNORE
                            if code == sqlite3.SQLITE_TRANSACTION and op == action else sqlite3.SQLITE_OK)
        with pytest.raises(sqlite3.DatabaseError):
            with db.transaction() as tx:
                assert action == 'COMMIT'
                tx.execute('INSERT INTO sample VALUES(1)')
        assert not conn.in_transaction
        peer.execute('INSERT INTO sample VALUES(2)')
        assert peer.execute('SELECT n FROM sample').fetchall() == [(2,)]


def test_failed_savepoint_rollback_aborts_outer_even_when_caught(tmp_path):
    path = tmp_path / 'nested.db'
    with ResearchStateDB(path, root=tmp_path) as db, closing(
        sqlite3.connect(path, isolation_level=None, timeout=0)
    ) as peer:
        with db.transaction() as conn:
            conn.execute('CREATE TABLE sample(n INTEGER)')
        conn.set_authorizer(lambda code, op, *_: sqlite3.SQLITE_DENY
                            if code == sqlite3.SQLITE_SAVEPOINT and op == 'ROLLBACK' else sqlite3.SQLITE_OK)
        primary = ValueError('nested')
        with pytest.raises(ValueError) as outer:
            with db.transaction() as tx:
                tx.execute('INSERT INTO sample VALUES(1)')
                with pytest.raises(ValueError) as inner:
                    with db.transaction():
                        tx.execute('INSERT INTO sample VALUES(2)')
                        raise primary
                assert inner.value is primary
                assert isinstance(inner.value.__cause__, sqlite3.DatabaseError)
        assert outer.value is primary and not conn.in_transaction
        assert peer.execute('SELECT n FROM sample').fetchall() == []


@pytest.mark.parametrize('pragma', ['busy_timeout', 'foreign_keys', 'recursive_triggers'])
def test_ignored_pragma_read_fails_before_begin_and_allows_reuse(tmp_path, pragma):
    path = tmp_path / 'ignored-read.db'
    with ResearchStateDB(path, root=tmp_path) as db, closing(
        sqlite3.connect(path, isolation_level=None, timeout=0)
    ) as peer:
        with db.transaction() as conn:
            conn.execute('CREATE TABLE sample(n INTEGER)')
        conn.execute('PRAGMA busy_timeout = 375')
        events = []

        def policy(code, key, value, *_):
            if code == sqlite3.SQLITE_TRANSACTION and key == 'BEGIN':
                events.append('begin')
            if code == sqlite3.SQLITE_PRAGMA and key == pragma and value is None:
                events.append(key)
                return sqlite3.SQLITE_IGNORE
            return sqlite3.SQLITE_OK

        conn.set_authorizer(policy)
        with pytest.raises(sqlite3.OperationalError, match=pragma):
            with db.transaction():
                pytest.fail('missing configuration must not admit a transaction')
        assert events == [pragma]
        assert not conn.in_transaction and db._tx_depth() == 0
        peer.execute('INSERT INTO sample VALUES(1)')
        conn.set_authorizer(None)
        assert conn.execute('PRAGMA busy_timeout').fetchone()[0] == 375
        with db.transaction() as tx:
            assert tx is conn
            tx.execute('INSERT INTO sample VALUES(2)')
        assert peer.execute('SELECT n FROM sample ORDER BY n').fetchall() == [(1,), (2,)]


def test_external_transaction_is_not_rolled_back(tmp_path):
    with ResearchStateDB(tmp_path / 'external.db', root=tmp_path) as db:
        conn = db._get_conn()
        conn.execute('BEGIN')
        with pytest.raises(sqlite3.OperationalError, match='within a transaction'):
            with db.transaction():
                pytest.fail('cannot own an external transaction')
        assert conn.in_transaction and db._tx_depth() == 0
        conn.rollback()


@pytest.mark.parametrize('timeout', [0, 731, 12_345])
def test_custom_busy_timeout_survives_reuse(tmp_path, timeout):
    with ResearchStateDB(tmp_path / 'custom.db', root=tmp_path) as db:
        conn = db._get_conn()
        conn.execute(f'PRAGMA busy_timeout = {timeout}')
        for _ in range(2):
            with db.transaction():
                with db.transaction():
                    assert conn.execute('PRAGMA busy_timeout').fetchone()[0] == timeout
            assert conn.execute('PRAGMA busy_timeout').fetchone()[0] == timeout


def test_last_wait_uses_only_the_remaining_time(monkeypatch):
    from academic_research_kernel import _stdlib
    from types import SimpleNamespace

    now = [0.0]
    waits = []

    class Controlled(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql == 'BEGIN IMMEDIATE':
                waits.append(super().execute('PRAGMA busy_timeout').fetchone()[0])
                now[0] = 9.9985 if len(waits) == 1 else 10.0
                raise sqlite3.OperationalError('database is locked')
            return super().execute(sql, *args)

    monkeypatch.setattr(_stdlib, 'time', SimpleNamespace(monotonic=lambda: now[0]))
    with closing(sqlite3.connect(':memory:', timeout=10, factory=Controlled)) as conn:
        with pytest.raises(sqlite3.OperationalError, match='database is locked'):
            _stdlib.begin_immediate(conn)
        assert waits == [250, 1]
        assert conn.execute('PRAGMA busy_timeout').fetchone()[0] == 10_000


@pytest.mark.parametrize('deny_restore', [False, True])
def test_busy_identity_at_between_attempt_deadline(tmp_path, monkeypatch, deny_restore):
    from academic_research_kernel import _stdlib
    from types import SimpleNamespace

    path = tmp_path / 'busy.db'
    events = []
    errors = []

    class Observed(sqlite3.Connection):
        def execute(self, sql, *args):
            try:
                return super().execute(sql, *args)
            except sqlite3.Error as exc:
                errors.append(exc)
                raise

    def policy(code, key, value, *_):
        if code == sqlite3.SQLITE_TRANSACTION and key == 'BEGIN':
            events.append(key)
        if deny_restore and events and code == sqlite3.SQLITE_PRAGMA and key == 'busy_timeout' and value == '1000':
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    ticks = iter([0.0, 0.0, 0.998, 1.001])
    with closing(sqlite3.connect(path, timeout=1, factory=Observed)) as conn, closing(sqlite3.connect(path)) as peer:
        peer.execute('BEGIN IMMEDIATE')
        conn.set_authorizer(policy)
        monkeypatch.setattr(_stdlib, 'time', SimpleNamespace(monotonic=lambda: next(ticks, 1.002)))
        with pytest.raises(sqlite3.OperationalError) as raised:
            _stdlib.begin_immediate(conn)
        assert events == ['BEGIN'] and not conn.in_transaction
        assert raised.value is errors[0]
        assert getattr(raised.value, 'sqlite_errorname', 'SQLITE_BUSY') == 'SQLITE_BUSY'
        if deny_restore:
            assert len(errors) == 2 and raised.value.__cause__ is errors[1]
        else:
            assert conn.execute('PRAGMA busy_timeout').fetchone()[0] == 1000


def test_refused_restore_does_not_overwrite_the_original_setting():
    from academic_research_kernel._stdlib import begin_immediate

    with closing(sqlite3.connect(':memory:', timeout=10)) as conn:
        def policy(code, key, value, *_):
            if code == sqlite3.SQLITE_PRAGMA and key == 'busy_timeout' and value == '10000':
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        conn.set_authorizer(policy)
        with pytest.raises(sqlite3.DatabaseError):
            begin_immediate(conn)
        assert not conn.in_transaction
        assert conn.execute('PRAGMA busy_timeout').fetchone()[0] == 10_000


def test_busy_error_survives_midflight_restore_denial(tmp_path):
    path = tmp_path / 'denied.db'
    with ResearchStateDB(path, root=tmp_path) as db, closing(
        sqlite3.connect(path, isolation_level=None)
    ) as holder:
        conn = db._get_conn()
        conn.execute('PRAGMA busy_timeout = 375')
        holder.execute('BEGIN IMMEDIATE')
        attempted = []

        def policy(code, key, value, *_):
            if code == sqlite3.SQLITE_TRANSACTION and key == 'BEGIN':
                attempted.append(key)
            if attempted and code == sqlite3.SQLITE_PRAGMA and key == 'busy_timeout' and value == '375':
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        conn.set_authorizer(policy)
        with pytest.raises(sqlite3.OperationalError, match='database is locked') as exc:
            with db.transaction():
                pytest.fail('refused lock must not allow writes')
        assert isinstance(exc.value.__cause__, sqlite3.DatabaseError)
        assert not conn.in_transaction and db._tx_depth() == 0
        holder.rollback()
        with pytest.raises(sqlite3.DatabaseError):
            with db.transaction():
                pytest.fail('pending timeout must be restored before reuse')
        conn.set_authorizer(None)
        with db.transaction():
            assert conn.execute('PRAGMA busy_timeout').fetchone()[0] == 375
