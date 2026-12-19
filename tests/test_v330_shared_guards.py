"""Fresh and migrated stores must enforce identical edge guards and lineage budgets."""
import sqlite3
from contextlib import closing

import pytest

from academic_research_kernel import ResearchStateDB


def test_migration_reinstalls_exact_fresh_guards(tmp_path):
    path = tmp_path / "legacy.db"
    def guards(conn):
        return dict(conn.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger' AND tbl_name='claim_edges'"))

    with ResearchStateDB(path, root=tmp_path) as db:
        with db.transaction() as conn:
            expected = guards(conn)
            assert len(expected) == 3
        db.add_claim("a", "parent")
        db.add_claim("b", "child", depends_on=["a"])
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA user_version=3")
    with ResearchStateDB(path, root=tmp_path) as db:
        with db.transaction() as conn:
            assert guards(conn) == expected
            with pytest.raises(sqlite3.IntegrityError, match="Cycle"):
                conn.execute("INSERT INTO claim_edges VALUES ('a','b','depends_on')")
            with pytest.raises(sqlite3.IntegrityError, match="append-only"):
                conn.execute("DELETE FROM claim_edges")
            with pytest.raises(sqlite3.IntegrityError, match="append-only"):
                conn.execute("UPDATE claim_edges SET relation='cites'")


def test_both_traces_obey_budget_and_reset_progress_handler():
    with ResearchStateDB(":memory:") as db:
        db.batch_ingest([dict(artifact_id=str(i), kind="data_snapshot", payload={"n": i},
                              parents=[str(i-1)] if i else []) for i in range(65)])
        for trace in (db.trace_lineage, db.trace_lineage_verified):
            with pytest.raises(RuntimeError, match="VM step budget"):
                trace("64", max_vm_steps=0)
        assert list(db.trace_lineage("64")) == db.trace_lineage_verified("64")["ancestors"]
