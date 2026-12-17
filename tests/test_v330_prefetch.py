"""Count actual SQLite reads during a replay (not fixture setup or export)."""
import sqlite3

import pytest

from academic_research_kernel import ResearchStateDB


@pytest.mark.parametrize("n,variables,depth", [(8, 128, None), (130, 128, None),
                                                (130, 127, None), (130, 31, None), (130, 128, 16)])
def test_repeat_ceg_uses_batched_reads(n, variables, depth):
    if not hasattr(sqlite3.Connection, "setlimit") and (variables != 128 or depth):
        pytest.skip("connection limit controls require Python 3.11+")
    with ResearchStateDB(":memory:") as source:
        source.register_artifact("book", "source", {"edition": 1})
        for i in range(n):
            source.add_claim(f"claim-{i}", f"Observation {i}",
                             evidence=[("book", "supports", f"page {i}")])
        graph = source.export_ceg_dict()

    with ResearchStateDB(":memory:") as db:
        db.import_ceg_dict(graph)
        conn = db._get_conn()
        if hasattr(conn, "setlimit"):
            conn.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, variables)
            if depth:
                conn.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, depth)
        before = conn.total_changes
        trace = []
        conn.set_trace_callback(trace.append)
        try:
            replay = db.import_ceg_dict(graph)
        finally:
            conn.set_trace_callback(None)
        assert not any(sql.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE", "REPLACE")) for sql in trace)
        assert conn.total_changes == before
        assert replay["imported_claims"] == replay["imported_support_edges"] == 0
        assert db.export_ceg_dict() == graph
        selects = sum(sql.lstrip().upper().startswith(("SELECT", "WITH")) for sql in trace)
        print(f"N={n}, variables={variables}, depth={depth}: {selects} SELECTs")
        if variables == 128 and depth is None:
            assert selects <= 100


def test_legacy_connection_without_getlimit():
    from academic_research_kernel._state_portable_io import _ceg_keyed_rows

    class Legacy:
        def execute(self, sql, params):
            assert 0 < len(params) <= 64
            return conn.execute(sql, params)

    with ResearchStateDB(":memory:") as db:
        with db.transaction() as conn:
            conn.execute("CREATE TABLE pairs (a, b, PRIMARY KEY(a, b))")
            keys = [(i, 2 * i) for i in range(130)]
            conn.executemany("INSERT INTO pairs VALUES (?, ?)", keys)
            before = conn.total_changes
            rows = _ceg_keyed_rows(Legacy(), "SELECT a, b FROM pairs", ("a", "b"), keys)
            assert sorted(map(tuple, rows)) == keys
            assert conn.total_changes == before


def test_replay_native_history_after_opening_pre_sidecar_database(tmp_path):
    path = tmp_path / "old.sqlite"
    with ResearchStateDB(path, root=tmp_path) as db:
        db.register_artifact("book", "source", {"edition": 1})
        db.add_claim("a", "A", evidence=[("book", "supports", "leaf")])
        db.add_claim("b", "B", depends_on=["a"])
        graph = db.export_ceg_dict()
        # Reopening a native DB creates missing import tables, not metadata rows.
        for table in ("_imported_ceg_anchor_meta", "_imported_ceg_claim_meta", "_imported_ceg_edge_meta"):
            db._get_conn().execute(f"DROP TABLE {table}")

    with ResearchStateDB(path, root=tmp_path) as db:
        before = db._get_conn().total_changes
        db.import_ceg_dict(graph)
        assert db._get_conn().total_changes == before
        assert db.export_ceg_dict() == graph
