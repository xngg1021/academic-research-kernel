"""File-backed SQLite may roll back the outer transaction on a nested write failure."""
from contextlib import closing
import sqlite3

import pytest

from academic_research_kernel import ResearchStateDB


def _ids(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as read:
        return [row[0] for row in read.execute("SELECT artifact_id FROM artifacts ORDER BY artifact_id")]


@pytest.mark.parametrize("route", ["register", "atomic", "best_effort"])
def test_lost_transaction_blocks_later_writes_and_preserves_full(tmp_path, route):
    path = tmp_path.resolve() / "quota.db"
    with ResearchStateDB(path, root=path.parent) as db:
        def put(key):
            db.register_artifact(key, "data_snapshot", {"value": key})

        put("seed")
        with db.transaction() as conn:
            limit = conn.execute("PRAGMA page_count").fetchone()[0] + 4
            page_size = conn.execute("PRAGMA page_size").fetchone()[0]
            assert conn.execute(f"PRAGMA max_page_count={limit}").fetchone()[0] == limit
        payload = {"value": "x" * (48 * page_size)}
        with pytest.raises(sqlite3.OperationalError) as outer:
            with db.transaction():
                put("before")
                with pytest.raises(sqlite3.OperationalError) as inner:
                    if route == "register":
                        db.register_artifact("large", "data_snapshot", payload)
                    else:
                        db.batch_ingest([dict(artifact_id="large", kind="data_snapshot", payload=payload)],
                                        atomic=route == "atomic")
                assert "full" in str(inner.value).lower()
                assert not conn.in_transaction
                with pytest.raises(sqlite3.OperationalError):
                    put("after")
                assert _ids(path) == ["seed"]
        assert "full" in str(outer.value).lower()
        assert not conn.in_transaction and db._tx_depth() == 0
        put("fresh")
    assert _ids(path) == ["fresh", "seed"]


def test_ordinary_nested_failure_is_recoverable(tmp_path):
    path = tmp_path.resolve() / "ordinary.db"
    with ResearchStateDB(path, root=path.parent) as db:
        with db.transaction() as conn:
            db.register_artifact("one", "data_snapshot", {"n": 1})
            with pytest.raises(ValueError, match="collision"):
                db.register_artifact("one", "data_snapshot", {"n": 2})
            assert conn.in_transaction
            db.register_artifact("two", "data_snapshot", {"n": 2})
            assert _ids(path) == []
    assert _ids(path) == ["one", "two"]


def test_nested_rollback_disables_raw_writes_until_outer_exit(tmp_path):
    path = tmp_path.resolve() / "raw.db"
    with ResearchStateDB(path, root=path.parent) as db:
        with pytest.raises(sqlite3.OperationalError, match="full"):
            with db.transaction() as conn:
                page = conn.execute("PRAGMA page_size").fetchone()[0]
                limit = conn.execute("PRAGMA page_count").fetchone()[0] + 4
                conn.execute(f"PRAGMA max_page_count={limit}")
                with pytest.raises(sqlite3.OperationalError, match="full"):
                    with db.transaction():
                        db.register_artifact("large", "data_snapshot", {"value": "x" * (48 * page)})
                with pytest.raises(sqlite3.DatabaseError):
                    conn.execute("CREATE TABLE must_not_commit(x)")
        assert conn.execute("PRAGMA query_only").fetchone()[0] == 0
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='must_not_commit'").fetchone()
        db.register_artifact("ok", "data_snapshot", {"n": 1})
    assert _ids(path) == ["ok"]
