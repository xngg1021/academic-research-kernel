"""The host owns the request. A fresh calculation never mints an execution."""
import json

import pytest

from academic_research_kernel import mcp_server as mcp


def test_meta_replay_carries_detached_inputs_without_an_execution(monkeypatch):
    monkeypatch.setattr(mcp, "_SESSION_DB", None)
    args = {"studies": [{"yi": 0.1, "vi": 0.01}, {"yi": 0.3, "vi": 0.03}]}
    original = json.loads(json.dumps(args))
    result = mcp.replay_quantitative("run_meta_analysis", args)
    assert result["tool_name"] == "academic_meta_analyze"
    assert result["outputs"]["fixed_effect"]["estimate"] == pytest.approx(0.15)
    assert mcp.canonical_json(result["outputs"]) == mcp.canonical_json(mcp.handle_tool_call(result["tool_name"], original))
    assert set(result) == {"tool_name", "inputs", "outputs", "kernel_version"}
    assert result["kernel_version"] == mcp.__version__
    assert mcp._SESSION_DB is None
    args["studies"][0]["yi"] = 1.0
    assert mcp.canonical_json(result["inputs"]) == mcp.canonical_json(original)
    restored = json.loads(json.dumps(result, allow_nan=False))
    again = mcp.replay_quantitative(restored["tool_name"], restored["inputs"])
    assert mcp.canonical_json(again) == mcp.canonical_json(restored)
    assert type(restored["outputs"]["fixed_effect"]["df"]) is int
    restored["outputs"]["fixed_effect"]["df"] = True
    assert mcp.canonical_json(again) != mcp.canonical_json(restored)


@pytest.mark.parametrize("name, args", [
    ("academic_check_percentage", dict(count=1, percent="25.00", n=4)),
    ("academic_table_forensics", dict(partition=dict(total=4, parts=[1, 2]))),
    ("academic_recompute_stat", dict(t_stat=2.0, df=12, p_value_literal="p < .05")),
    ("verify_statistical_consistency", dict(kind="power", params=dict(d=0.5, n1=30))),
])
def test_replay_uses_complete_request_and_never_writes(name, args, monkeypatch):
    with mcp.ResearchStateDB(":memory:") as db:
        monkeypatch.setattr(mcp, "_SESSION_DB", db)
        actual = mcp.handle_tool_call(name, args)
        row = db.get_kernel_execution(actual["execution_id"])

    def no_write(*args, **kwargs):
        pytest.fail("replay used the authenticated execution path")

    monkeypatch.setattr(mcp, "_register_kernel_execution", no_write)
    monkeypatch.setattr(mcp, "_SESSION_DB", None)
    record = mcp.replay_quantitative(name, row["inputs"])
    assert record["tool_name"] == row["tool_name"]
    assert mcp.canonical_json(record["inputs"]) == mcp.canonical_json(args)
    assert mcp.canonical_json(record["outputs"]) == mcp.canonical_json(row["outputs"])
    assert mcp._SESSION_DB is None
    assert "execution_id" not in record and "execution_id" not in record["outputs"]


@pytest.mark.parametrize("name, args", [
    ("academic_recompute_statistics", dict(db_path="wrong.db", t_stat=1, df=1)),
    ("academic_recompute_statistics", dict(execution_id="other", t_stat=1, df=1)),
    ("academic_check_percentage", dict(count=True, percent=25, n=4)),
    ("academic_check_percentage", dict(count=1, percent=25, n=4, outputs={})),
    ("academic_meta_analyze", dict(studies=[dict(yi=float("nan"), vi=1)])),
    ("academic_meta_analyze", dict(studies=[dict(yi=1, vi=0)])),
    ("academic_meta_analyze", dict(studies=[])),
    ("research_artifact_ingest", {}),
    ("academic_verify_source", {"identifier": "unavailable"}),
    ("unknown", {}),
])
def test_replay_rejects_non_numeric_or_unusable_requests(name, args, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(mcp, "_SESSION_DB", None)
    with pytest.raises((ValueError, TypeError)):
        mcp.replay_quantitative(name, args)
    assert not list(tmp_path.iterdir()) and mcp._SESSION_DB is None


@pytest.mark.parametrize("n, expected", [(10, None), (99, False)])
def test_partial_replay_keeps_failure_and_never_reports_success(n, expected, monkeypatch):
    from academic_research_kernel import recompute

    monkeypatch.setattr(recompute, "_TTEST_POWER_CLS", False)
    args = dict(sample_df=8, reported_n=n, effect_size_d=0.5, power_n1=30)
    result = mcp.replay_quantitative("academic_recompute_statistics", args)["outputs"]
    assert "achieved_power" in result["partial_failure"]
    assert result.get("consistent") is expected
    assert ("consistent" in result) is (expected is False)


def test_replay_checks_array_types_before_normalizing():
    args = {"studies": ({"yi": 0.1, "vi": 0.01}, {"yi": 0.3, "vi": 0.03})}
    for call in (mcp.handle_tool_call, mcp.replay_quantitative):
        with pytest.raises(ValueError, match="studies:.*array"):
            call("academic_meta_analyze", args)


def test_replay_snapshot_rejects_circular_input():
    args = {"studies": []}
    args["studies"].append(args)
    with pytest.raises(ValueError, match="Circular"):
        mcp.replay_quantitative("academic_meta_analyze", args)
