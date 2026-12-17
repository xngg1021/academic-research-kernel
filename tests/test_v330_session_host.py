"""Synthetic host-only integration checks (no global MCP session injection)."""
from importlib.util import module_from_spec, spec_from_file_location
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import os
import secrets
import shutil
import sqlite3

import pytest
from academic_research_kernel import ResearchStateDB, mcp_server as mcp


@pytest.fixture
def host(tmp_path, monkeypatch):
    monkeypatch.setenv("ARK_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setenv("ARK_EXECUTION_KEY_HEX", secrets.token_hex(32))
    path = Path(__file__).resolve().parents[1] / "docs/maintenance/ark-3.3.0/session_host.py"
    assert path.is_file(), "host example is missing"
    spec = spec_from_file_location("session_host", path)
    assert spec is not None and spec.loader is not None
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.SessionHost


PERCENT = "academic_check_percentage"
ARGS = {"count": 1, "percent": 25, "n": 4}


def test_reopen_every_receipt(host, tmp_path):
    requests = [(PERCENT, ARGS, True),
                ("academic_table_forensics", {"partition": {"total": 4, "parts": [1, 2]}}, False),
                ("academic_recompute_statistics", {"kind": "t", "params": {"df": 1, "t": 1}}, None)]
    before = mcp._SESSION_DB
    with host("batch") as session:
        results = [session.call(name, args) for name, args, _ in requests]
    with ResearchStateDB(tmp_path / "batch/receipts.db", readonly=True, root=tmp_path) as db:
        for result, (name, args, verdict) in zip(results, requests):
            record = db.get_kernel_execution(result.pop("execution_id"))
            assert record["tool_name"] == name and record["inputs"] == args
            assert record["consistent"] is verdict
            assert result.pop("verification_scope") == record["verification_scope"]
            assert result == record["outputs"] == mcp.replay_quantitative(name, args)["outputs"]
    assert mcp._SESSION_DB is before


def test_rejects_untrusted_route_and_invalid_requests(host, tmp_path):
    with host("batch") as session:
        for name, args in [("research_state_ingest", {}), ("academic_meta_analyze", {}),
                           (PERCENT, dict(ARGS, db_path=":memory:")),
                           (PERCENT, dict(ARGS, db_path="other.db")),
                           (PERCENT, dict(ARGS, count=True)),
                           (PERCENT, dict(ARGS, execution_id="imported")),
                           (PERCENT, dict(ARGS, consistent=True)),
                           (PERCENT, [])]:
            with pytest.raises(ValueError):
                session.call(name, args)
    assert not (tmp_path / "other.db").exists()
    assert count_rows(tmp_path) == 0


def count_rows(root):
    uri = (root / "batch/receipts.db").as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        return conn.execute("SELECT count(*) FROM kernel_executions").fetchone()[0]


def test_thread_ownership_and_exception_shutdown(host, tmp_path):
    with pytest.raises(LookupError):
        with host("batch") as session, ThreadPoolExecutor(1) as worker:
            for fn, args in [(session.call, (PERCENT, ARGS)), (session.close, ())]:
                with pytest.raises(RuntimeError, match="thread"):
                    worker.submit(fn, *args).result()
            session.call(PERCENT, ARGS)
            raise LookupError("host cancelled")
    with pytest.raises(RuntimeError, match="closed"):
        session.call(PERCENT, ARGS)
    session.close()
    assert count_rows(tmp_path) == 1


def test_key_and_root_drift(host, tmp_path, monkeypatch):
    other = tmp_path / "other"
    other.mkdir()
    with host("batch") as session:
        for variable, value in [("ARK_WORKSPACE_ROOT", str(other)),
                                ("ARK_EXECUTION_KEY_HEX", secrets.token_hex(32)),
                                ("ARK_EXECUTION_KEY_HEX", ""), ("ARK_EXECUTION_KEY_HEX", "bad")]:
            with monkeypatch.context() as env:
                env.setenv(variable, value)
                with pytest.raises(ValueError):
                    session.call(PERCENT, ARGS)
        assert count_rows(tmp_path) == 0 and not list(other.iterdir())
        eid = session.call(PERCENT, ARGS)["execution_id"]
    with ResearchStateDB(tmp_path / "batch/receipts.db", readonly=True) as reader:
        monkeypatch.setenv("ARK_EXECUTION_KEY_HEX", secrets.token_hex(32))
        with pytest.raises(ValueError, match="HMAC"):
            reader.get_kernel_execution(eid)


def test_file_identity_not_just_path(host, tmp_path):
    _check_identity_swap(host, tmp_path, close_handles=os.name == "nt")


def test_file_identity_with_closed_handles(host, tmp_path):
    _check_identity_swap(host, tmp_path, close_handles=True)


def _check_identity_swap(host, tmp_path, *, close_handles):
    # Windows denies renaming a directory with open SQLite handles. Keep both
    # original identities and swap the real databases, even on that platform.
    batch = tmp_path / "batch"
    other = tmp_path / "other"
    with host("batch") as session, host("other") as independent:
        other_id = independent.call(PERCENT, ARGS)["execution_id"]
        if close_handles:
            session._db.close()
            independent._db.close()
        saved = tmp_path / "saved"
        batch.rename(saved)
        try:
            other.rename(batch)
            try:
                assert not os.path.samestat(session._stat, (batch / "receipts.db").stat())
                if close_handles:
                    session._db = ResearchStateDB(batch / "receipts.db", root=tmp_path)
                try:
                    with pytest.raises(ValueError, match="file identity"):
                        session.call(PERCENT, ARGS)
                    assert count_rows(tmp_path) == 1
                finally:
                    if close_handles:
                        session._db.close()
            finally:
                batch.rename(other)
        finally:
            saved.rename(batch)
        if close_handles:
            session._db = ResearchStateDB(batch / "receipts.db", root=tmp_path)
        own_id = session.call(PERCENT, ARGS)["execution_id"]
        assert count_rows(tmp_path) == 1
    with ResearchStateDB(batch / "receipts.db", readonly=True) as reader:
        assert reader.get_kernel_execution(other_id) is None
        assert reader.get_kernel_execution(own_id)["execution_id"] == own_id
    with ResearchStateDB(other / "receipts.db", readonly=True) as reader:
        assert reader.get_kernel_execution(own_id) is None
        assert reader.get_kernel_execution(other_id)["execution_id"] == other_id
    copy = tmp_path / "copy.db"
    shutil.copyfile(batch / "receipts.db", copy)
    with ResearchStateDB(copy, readonly=True) as reader:
        with pytest.raises(ValueError, match="HMAC"):
            reader.get_kernel_execution(own_id)


def test_never_migrates_existing_database(host, tmp_path):
    batch = tmp_path / "batch"
    batch.mkdir()
    path = batch / "receipts.db"
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA user_version = 1")
    original = path.read_bytes()
    with pytest.raises(FileExistsError):
        host("batch")
    assert path.read_bytes() == original and list(batch.iterdir()) == [path]
    with pytest.raises(ValueError, match="escapes"):
        host("../outside")


def test_write_failure_never_returns_receipt(host, tmp_path):
    with host("batch") as session:
        # TEMP is connection-local: a reopen-per-call implementation misses it.
        with session._db.transaction() as conn:
            conn.execute("CREATE TEMP TRIGGER reject BEFORE INSERT ON main.kernel_executions "
                         "BEGIN SELECT RAISE(ABORT, 'test write refusal'); END")
        with pytest.raises(sqlite3.IntegrityError, match="test write refusal"):
            session.call(PERCENT, ARGS)
        assert count_rows(tmp_path) == 0
        with session._db.transaction() as conn:
            conn.execute("DROP TRIGGER temp.reject")
        eid = session.call(PERCENT, ARGS)["execution_id"]
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        conn.execute("SELECT 1")
    with ResearchStateDB(tmp_path / "batch/receipts.db", readonly=True) as reader:
        assert reader.get_kernel_execution(eid)["consistent"] is True
