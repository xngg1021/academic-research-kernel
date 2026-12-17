import sqlite3

import pytest
from academic_research_kernel import ResearchStateDB
from academic_research_kernel import _state_ceg_decisions as ledger


def test_edge_insertion_routes_share_cycle_check(monkeypatch):
    calls = []
    original = ledger._would_cycle

    def measured(conn, src, dst):
        calls.append((src, dst))
        return original(conn, src, dst)

    monkeypatch.setattr(ledger, "_would_cycle", measured)
    with ResearchStateDB(":memory:") as db:
        db.add_claim("a", "first")
        db.add_claim("b", "second", depends_on=["a"])
        with pytest.raises(ValueError, match="Cycle detected"):
            db.add_claim_relation("a", "b", "refines")
        assert calls == [("b", "a"), ("a", "b")]
        with db.transaction() as c:
            assert c.execute("SELECT COUNT(*) FROM claim_edges").fetchone()[0] == 1
            with pytest.raises(sqlite3.IntegrityError, match="Cycle detected"):
                c.execute("INSERT INTO claim_edges VALUES ('a','b','refines')")
