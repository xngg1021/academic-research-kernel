"""An error caught directly on a yielded handle must not start a new autocommit unit."""
from contextlib import closing
import sqlite3

import pytest

from academic_research_kernel import ResearchStateDB


@pytest.mark.parametrize("method", ["execute", "cursor", "executemany", "existing_cursor", "returned_cursor"])
def test_raw_rollback_cannot_commit_a_suffix(tmp_path, method):
    path = tmp_path.resolve() / "transaction.db"
    with ResearchStateDB(path, root=path.parent) as db:
        with db.transaction() as conn:
            conn.execute("CREATE TABLE probe (k INTEGER PRIMARY KEY)")
            conn.execute("INSERT INTO probe VALUES (1)")
            prior = conn.cursor()
        with pytest.raises(sqlite3.DatabaseError):
            with db.transaction() as conn:
                returned = conn.execute("INSERT INTO probe VALUES (2)")
                with pytest.raises(sqlite3.IntegrityError):
                    conn.execute("INSERT OR ROLLBACK INTO probe VALUES (1)")
                assert not conn.in_transaction
                handle = {"existing_cursor": prior, "returned_cursor": returned}.get(method, conn)
                if method == "cursor":
                    handle = conn.cursor()
                with pytest.raises(sqlite3.DatabaseError):
                    if method == "executemany":
                        handle.executemany("INSERT INTO probe VALUES (?)", [(3,)])
                    else:
                        handle.execute("INSERT INTO probe VALUES (3)")
                with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as observer:
                    assert observer.execute("SELECT k FROM probe").fetchall() == [(1,)]
        with db.transaction() as conn:
            conn.execute("INSERT INTO probe VALUES (4)")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as observer:
        assert observer.execute("SELECT k FROM probe ORDER BY k").fetchall() == [(1,), (4,)]


@pytest.mark.parametrize("factory", [None, sqlite3.Cursor])
def test_explicit_default_cursor_cannot_commit_a_suffix(factory):
    with ResearchStateDB(":memory:") as db:
        with db.transaction() as conn:
            conn.execute("CREATE TABLE probe (k INTEGER PRIMARY KEY)")
            conn.execute("INSERT INTO probe VALUES (1)")
        with pytest.raises(sqlite3.OperationalError):
            with db.transaction() as conn:
                cursor = conn.cursor(factory) if factory else conn.cursor()
                with pytest.raises(sqlite3.IntegrityError):
                    cursor.execute("INSERT OR ROLLBACK INTO probe VALUES (1)")
                with pytest.raises(sqlite3.DatabaseError):
                    cursor.executemany("INSERT INTO probe VALUES (?)", [(3,)])
        assert [r[0] for r in conn.execute("SELECT k FROM probe")] == [1]


class TaggedCursor(sqlite3.Cursor):
    tag = "custom"


@pytest.mark.parametrize("factory", [TaggedCursor, lambda c: sqlite3.Cursor(c), lambda c: TaggedCursor(c)])
def test_factory_cursor_cannot_resume_after_auto_rollback(factory, tmp_path):
    path = tmp_path / "guarded.db"
    with ResearchStateDB(path, root=tmp_path) as db:
        with db.transaction() as conn:
            conn.execute("CREATE TABLE probe(k INTEGER PRIMARY KEY)")
            cur = conn.cursor(factory=factory)
            if factory is TaggedCursor:
                assert isinstance(cur, TaggedCursor) and cur.tag == "custom"
            assert cur.execute("INSERT INTO probe VALUES (?)", (1,)) is cur
        with pytest.raises(sqlite3.OperationalError):
            with db.transaction():
                with pytest.raises(sqlite3.IntegrityError):
                    cur.execute("INSERT OR ROLLBACK INTO probe VALUES (1)")
                with pytest.raises(sqlite3.DatabaseError):
                    cur.execute("INSERT INTO probe VALUES (?)", (2,))
                with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as observer:
                    assert observer.execute("SELECT k FROM probe").fetchall() == [(1,)]
        with db.transaction():
            cur.execute("INSERT INTO probe VALUES (?)", (3,))
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as observer:
        assert observer.execute("SELECT k FROM probe ORDER BY k").fetchall() == [(1,), (3,)]


@pytest.mark.parametrize("mode", ["script", "cursor_script", "commit", "sql_commit"])
def test_managed_scope_owns_commit(mode):
    with ResearchStateDB(":memory:") as db:
        with db.transaction() as conn:
            conn.execute("CREATE TABLE probe(k INTEGER PRIMARY KEY)")
        with pytest.raises(sqlite3.DatabaseError):
            with db.transaction() as conn:
                conn.execute("INSERT INTO probe VALUES (1)")
                if mode == "commit":
                    conn.commit()
                elif mode == "sql_commit":
                    conn.execute("END")
                else:
                    cur = conn if mode == "script" else conn.cursor(TaggedCursor)
                    cur.executescript("INSERT INTO probe VALUES (2);")
        assert not conn.execute("SELECT k FROM probe").fetchall()


def test_authorizer_respects_host_and_removal():
    def deny_delete(action, *args):
        return sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_DELETE else sqlite3.SQLITE_OK

    with ResearchStateDB(":memory:") as db:
        conn = db._get_conn()
        conn.set_authorizer(deny_delete)
        with db.transaction():
            conn.execute("CREATE TABLE probe(k INTEGER PRIMARY KEY)")
            conn.execute("INSERT INTO probe VALUES (1)")
            with pytest.raises(sqlite3.DatabaseError):
                conn.execute("DELETE FROM probe")
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute("DELETE FROM probe")
        with db.transaction():
            conn.set_authorizer(None)
            conn.execute("DELETE FROM probe")
            with pytest.raises(sqlite3.DatabaseError):
                conn.commit()
        assert not conn.execute("SELECT k FROM probe").fetchall()


@pytest.mark.parametrize("method", ["adapter", "generator"])
def test_rollback_during_binding_cannot_commit_a_prepared_write(method, tmp_path):
    path = tmp_path / "binding.db"
    with ResearchStateDB(path, root=tmp_path) as db:
        with db.transaction() as conn:
            conn.execute("CREATE TABLE probe(k INTEGER PRIMARY KEY)")
            conn.execute("INSERT INTO probe VALUES(1)")

        def lose_transaction():
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute("INSERT OR ROLLBACK INTO probe VALUES (1)")
            return 3

        class Adapter:
            def __conform__(self, protocol):
                return lose_transaction()

        def parameters():
            yield (2,)
            yield (lose_transaction(),)

        with pytest.raises(sqlite3.OperationalError):
            with db.transaction():
                trace = []
                conn.set_trace_callback(trace.append)
                with pytest.raises(sqlite3.DatabaseError):
                    if method == "adapter":
                        conn.execute("INSERT INTO probe VALUES (?)", (Adapter(),))
                    else:
                        conn.executemany("INSERT INTO probe VALUES (?)", parameters())
                assert any("OR ROLLBACK" in sql for sql in trace)
                conn.set_trace_callback(None)
                with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as observer:
                    assert observer.execute("SELECT k FROM probe").fetchall() == [(1,)]
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as observer:
        assert observer.execute("SELECT k FROM probe").fetchall() == [(1,)]


@pytest.mark.skipif(not hasattr(sqlite3.Connection, "blobopen"), reason="requires sqlite3.Blob")
@pytest.mark.parametrize("when", ["prior", "after", "during_argument"])
def test_incremental_blob_cannot_commit_after_rollback(tmp_path, when):
    path = tmp_path / "blob.db"

    def observed():
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as peer:
            return peer.execute("SELECT data FROM probe WHERE id=1").fetchone()[0]

    with ResearchStateDB(path, root=tmp_path) as db:
        with db.transaction() as conn:
            conn.execute("CREATE TABLE probe(id INTEGER PRIMARY KEY, data BLOB)")
            conn.execute("INSERT INTO probe VALUES(1, ?)", (b"seed",))

        def lose_transaction():
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute("INSERT OR ROLLBACK INTO probe VALUES (1, NULL)")
            assert not conn.in_transaction

        class RollbackOnFlag:
            def __bool__(self):
                lose_transaction()
                return False

            def __index__(self):  # CPython 3.11 uses an integer flag.
                lose_transaction()
                return 0

        with pytest.raises(sqlite3.OperationalError):
            with db.transaction():
                handle = conn.blobopen("probe", "data", 1) if when == "prior" else None
                if when != "during_argument":
                    lose_transaction()
                denied = False
                try:
                    if handle is None:
                        flag = RollbackOnFlag() if when == "during_argument" else False
                        handle = conn.blobopen("probe", "data", 1, readonly=flag)
                    with handle:
                        handle.write(b"leak")
                except sqlite3.DatabaseError:
                    denied = True
                assert not conn.in_transaction and observed() == b"seed"
                assert denied
        assert observed() == b"seed" and db._tx_depth() == 0
        with db.transaction():
            with conn.blobopen("probe", "data", 1, name="main") as handle:
                handle.write(b"good")
            assert observed() == b"seed"
        with conn.blobopen("probe", "data", 1, readonly=True) as handle:
            assert handle.read() == b"good"
    assert observed() == b"good"
