"""Opt-in ARK host example. With ARK installed, a private ARK_WORKSPACE_ROOT
and a persistent ARK_EXECUTION_KEY_HEX set by the operator, run:

    python session_host.py NEW_BATCH_DIRECTORY

Only the three receipt-producing quantitative tools are supported. The host
owns its workspace and process configuration exclusively: do not concurrently
rename files, mutate the environment, fork or share a session between threads.
Identity checks detect drift; they are not a sandbox against another OS writer.
Always use a new directory: the runtime's writable opener may migrate old DBs.
Existing batches may be reopened read-only with the original path and key.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import os
from pathlib import Path
from threading import current_thread

from academic_research_kernel import ResearchStateDB, mcp_server as mcp
from academic_research_kernel._state_execution_auth import _get_kernel_exec_secret
from academic_research_kernel._stdlib import canonical_json, safe_path, sha256_hex
from academic_research_kernel.state_db import compute_kernel_execution_id


_TOOLS = frozenset({"academic_check_percentage", "academic_recompute_statistics",
                    "academic_table_forensics"})


def _key_id():
    return sha256(_get_kernel_exec_secret(require_persistent=True)).digest()


class _Request:
    """Only the dependencies used by ARK's validated quantitative handlers."""
    _validate_tool_arguments = staticmethod(mcp._validate_tool_arguments)
    _mod = staticmethod(mcp._mod)

    def __init__(self, host):
        self.host = host

    def _register_kernel_execution(self, name, args, result, *, verification_scope, consistent):
        # Scope and verdict come from the handler, never from request metadata.
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        fields = (name, mcp.__version__, verification_scope, consistent, stamp)
        eid = compute_kernel_execution_id(*fields, sha256_hex(canonical_json(args)),
                                          sha256_hex(canonical_json(result)))
        db = self.host._checked_db()
        db.record_kernel_execution(eid, *fields, args, result)
        return dict(result, execution_id=eid, verification_scope=verification_scope)


class SessionHost:
    def __init__(self, new_batch_directory):
        self._owner = current_thread()
        self._pid = os.getpid()
        self._root = mcp.authorized_workspace_root()
        self._root_stat = self._root.stat()
        self._key_id = _key_id()  # identity only; ARK itself loads the key at signing
        directory = safe_path(new_batch_directory, root=self._root)
        directory.mkdir(mode=0o700)  # exclusive; no pre-existing DB or journal
        self._path = directory / "receipts.db"
        self._db = ResearchStateDB(self._path, root=self._root)
        try:
            self._stat = self._path.stat()
            self._checked_db()
        except BaseException:
            self.close()
            raise

    def _check_owner(self):
        if current_thread() is not self._owner or os.getpid() != self._pid:
            raise RuntimeError("session belongs to another thread or process")

    def _checked_db(self):
        self._check_owner()
        if self._db is None:
            raise RuntimeError("session is closed")
        root = mcp.authorized_workspace_root()
        if root != self._root or not os.path.samestat(root.stat(), self._root_stat):
            raise ValueError("workspace root changed")
        if _key_id() != self._key_id:
            raise ValueError("execution key changed")
        current = safe_path(self._path, root=root, must_exist=True).stat()
        if not os.path.samestat(current, self._stat) or current.st_nlink != 1:
            raise ValueError("database file identity changed")
        return self._db

    def call(self, name, args):
        self._checked_db()
        if name not in _TOOLS:
            raise ValueError("expected a canonical quantitative receipt tool")
        if not isinstance(args, dict) or "db_path" in args:
            raise ValueError("expected a request object without db_path")
        return mcp.dispatch_mcp_tool(name, deepcopy(args), _Request(self))

    def __enter__(self):
        self._checked_db()
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        self._check_owner()
        if self._db is not None:
            self._db.close()
            self._db = None


if __name__ == "__main__":
    import argparse
    from time import perf_counter

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("new_batch_directory")
    batch = parser.parse_args().new_batch_directory
    root = mcp.authorized_workspace_root()
    with SessionHost(batch) as session:
        start = perf_counter()
        ids = [session.call("academic_check_percentage", {"count": n, "percent": n, "n": 100})
               ["execution_id"] for n in range(1, 21)]
        elapsed = perf_counter() - start
    with ResearchStateDB(Path(batch) / "receipts.db", root=root, readonly=True) as reader:
        for eid in ids:
            if reader.get_kernel_execution(eid) is None:
                raise RuntimeError("missing receipt after reopen")
    print(f"{len(ids)} receipts verified after reopen; batch calls: {1000 * elapsed:.1f} ms")
