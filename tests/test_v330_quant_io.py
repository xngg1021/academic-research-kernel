"""Replay arithmetic without turning the replay into a new authenticated event."""
import json
import sqlite3
from contextlib import closing

import pytest

from academic_research_kernel import ResearchStateDB, _mcp_quant_handlers as quant, mcp_server as mcp, recompute
from academic_research_kernel._stdlib import canonical_json


def test_statistical_replay_needs_no_writer(monkeypatch):
    args = {"t_stat": 2.0, "df": 12, "p_value_literal": "p < .05"}
    with ResearchStateDB(":memory:") as db:
        monkeypatch.setattr(mcp, "_SESSION_DB", db)
        out = mcp.handle_tool_call("academic_recompute_stat", args)
        record = db.get_kernel_execution(out["execution_id"])
        assert record["tool_name"] == "academic_recompute_statistics"
        assert record["inputs"] == args and record["consistent"] is False
        assert record["outputs"]["recomputed_p"] == pytest.approx(0.06865501403808597)
        inputs = json.loads(canonical_json(record["inputs"]))

    def unexpected_write(*args, **kwargs):
        pytest.fail("a numeric replay must not register an execution")

    monkeypatch.setattr(mcp, "_register_kernel_execution", unexpected_write)
    replay = quant._compute_statistics(inputs, recompute)
    assert canonical_json(replay) == canonical_json(record["outputs"])
    assert inputs == args
    assert quant._compute_statistics(dict(inputs, t_stat=4.0), recompute)["consistent"] is True


@pytest.mark.parametrize("tool,helper,args,verdict,scope", [
    ("academic_check_percentage", "_compute_percentage", {"count": 1, "percent": 25, "n": 4},
     True, "statistical_numerical_consistency"),
    ("academic_table_forensics", "_compute_table", {"partition": {"total": 5, "parts": [1, 2]}},
     False, "table_arithmetic_conservation"),
    ("academic_recompute_statistics", "_compute_statistics", {"kind": "t", "params": {"t": 1, "df": 1}},
     None, "statistical_numerical_consistency"),
])
def test_authenticated_result_separate_from_replay(monkeypatch, tool, helper, args, verdict, scope):
    original = canonical_json(args)
    with ResearchStateDB(":memory:") as db:
        monkeypatch.setattr(mcp, "_SESSION_DB", db)
        out = mcp.handle_tool_call(tool, dict(args, db_path=":memory:"))
        record = db.get_kernel_execution(out.pop("execution_id"))
        assert out.pop("verification_scope") == record["verification_scope"] == scope
        assert record["consistent"] is verdict
        assert canonical_json(record["inputs"]) == original
        assert canonical_json(out) == canonical_json(record["outputs"])
    replay = getattr(quant, helper)(json.loads(original), recompute)
    assert canonical_json(replay) == canonical_json(out)
    assert canonical_json(args) == original


def test_partial_calculation_cannot_become_a_positive_verdict(monkeypatch):
    def failed_power(*args, **kwargs):
        raise RuntimeError("unavailable")

    monkeypatch.setattr(recompute, "achieved_power_ttest", failed_power)
    with ResearchStateDB(":memory:") as db:
        monkeypatch.setattr(mcp, "_SESSION_DB", db)
        for n, expected in [(10, None), (99, False)]:
            args = dict(sample_df=8, reported_n=n, effect_size_d=0.5, power_n1=30)
            out = mcp.handle_tool_call("academic_recompute_statistics", args)
            record = db.get_kernel_execution(out["execution_id"])
            assert record["consistent"] is expected
            assert out["partial_failure"] == {"achieved_power": "RuntimeError: unavailable"}
            assert ("consistent" in out) is (expected is False)
            assert record["outputs"] == quant._compute_statistics(args, recompute)


def test_rejected_requests_and_writer_errors_cannot_return_a_receipt(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ARK_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.delenv("ARK_EXECUTION_KEY_HEX", raising=False)
    name = "academic_recompute_statistics"
    args = dict(kind="t", params=dict(t=1, df=1), db_path="audit.db")
    with pytest.raises(ValueError, match="Cannot mix"):
        mcp.handle_tool_call(name, dict(args, df=2))
    assert not (tmp_path / "audit.db").exists()
    with pytest.raises(ValueError, match="ARK_EXECUTION_KEY_HEX"):
        mcp.handle_tool_call(name, args)
    if (tmp_path / "audit.db").exists():
        with closing(sqlite3.connect("file:audit.db?mode=ro", uri=True)) as conn:
            assert conn.execute("SELECT count(*) FROM kernel_executions").fetchone() == (0,)
