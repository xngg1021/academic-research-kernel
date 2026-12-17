"""File-backed WAL recovery and contention at the atomic batch_ingest boundary."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from threading import Barrier, Event

import pytest

from academic_research_kernel import ResearchStateDB, state_db


TIMEOUT = 15
CRASH = 73
SRC = Path(__file__).resolve().parents[1] / 'src'


def _item(key, value, parents=()):
    return dict(artifact_id=key, kind='data_snapshot', payload={'value': value}, parents=parents)


def _batch(tag):
    # A losing batch has already inserted a private row AND edge before the collision.
    prefix = 'prefix-' + tag
    return [_item(prefix, tag, ['seed']), _item('shared', tag, [prefix])]


def _seed(path):
    with ResearchStateDB(path, root=path.parent) as db:
        db.register_artifact('seed', 'data_snapshot', {'value': 'baseline'})


def _snapshot(path):
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as conn:
        assert conn.execute('PRAGMA journal_mode').fetchone() == ('wal',)
        assert conn.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
        assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
        return (conn.execute('SELECT * FROM artifacts ORDER BY artifact_id').fetchall(),
                conn.execute('SELECT * FROM lineage_edges ORDER BY child_id, parent_id, relation').fetchall())


def _expected(tag, *, replayed=False):
    rows, edges, receipts = [], [], []
    for item in [_item('seed', 'baseline'), *_batch(tag)]:
        key, kind = item['artifact_id'], item['kind']
        payload = json.dumps(item['payload'], separators=(',', ':'))
        digest = hashlib.sha256(payload.encode()).hexdigest()
        rows.append((key, kind, payload, digest))
        for parent in item['parents']:
            edges.append((key, parent, 'derived_from'))
        if key != 'seed':
            receipts.append(dict(artifact_id=key, kind=kind, payload_sha256=digest,
                                 status='accepted', replayed=replayed))
    return (sorted(rows), sorted(edges)), tuple(receipts)


class _ObservedBatch(ResearchStateDB):
    """One observation point; the production code still performs every write and commit."""

    def _admit_artifact_in_tx(self, conn, *args, **kwargs):
        receipt = super()._admit_artifact_in_tx(conn, *args, **kwargs)
        key = receipt['artifact_id']
        if key.startswith('prefix-'):
            assert conn.in_transaction
            assert conn.execute('SELECT parent_id FROM lineage_edges WHERE child_id=?',
                                (key,)).fetchone()[0] == 'seed'
            self.after_prefix(receipt)
        return receipt


def _crash_child(path):
    assert Path(state_db.__file__).resolve() == SRC / 'academic_research_kernel' / 'state_db.py'

    def interrupt(receipt):
        assert receipt['replayed'] is False
        print(receipt['artifact_id'], flush=True)
        os._exit(CRASH)  # No unwinding, rollback, connection close or interpreter cleanup.

    with _ObservedBatch(path, root=path.parent) as db:
        db.after_prefix = interrupt
        db.batch_ingest(_batch('a'), atomic=True)


def test_interrupted_batch_recovers_and_retries_like_clean_commit(tmp_path):
    path, control = (tmp_path.resolve() / name for name in ('crash.db', 'control.db'))
    for target in (path, control):
        _seed(target)
    before = _snapshot(path)
    assert before == _snapshot(control)
    expected_state, expected_receipts = _expected('a')
    with ResearchStateDB(control, root=control.parent) as db:
        clean = db.batch_ingest(_batch('a'), atomic=True)
    assert clean == expected_receipts
    assert _snapshot(control) == expected_state

    child = subprocess.run([sys.executable, '-B', str(Path(__file__).resolve()), str(path)],
                           cwd=path.parent, env=dict(os.environ, PYTHONPATH=str(SRC)),
                           capture_output=True, text=True, timeout=30)
    assert child.returncode == CRASH, child.stderr
    assert child.stdout.strip() == 'prefix-a'
    assert _snapshot(path) == before
    with ResearchStateDB(path, root=path.parent) as db:
        assert db.batch_ingest(_batch('a'), atomic=True) == clean
    assert _snapshot(path) == _snapshot(control)


@pytest.mark.parametrize('tags', [('a', 'a'), ('a', 'b')], ids=['equal', 'conflicting'])
def test_competing_atomic_batches(tmp_path, tags):
    path = tmp_path.resolve() / 'writers.db'
    _seed(path)
    ready = Barrier(2, timeout=TIMEOUT)
    began = [Event(), Event()]

    def writer(i):
        with _ObservedBatch(path, root=path.parent) as db:
            conn = db._get_conn()
            conn.set_trace_callback(lambda sql: began[i].set() if sql == 'BEGIN IMMEDIATE' else None)

            def wait_for_contender(receipt):
                # Keep the first writer's transaction open until the peer is inside BEGIN.
                assert began[1 - i].wait(TIMEOUT), 'peer never attempted its write transaction'

            db.after_prefix = wait_for_contender
            ready.wait()  # Both independent connections have finished schema initialization.
            return db.batch_ingest(_batch(tags[i]), atomic=True)

    successes, conflicts = [], []
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(writer, i) for i in range(2)]
        for tag, future in zip(tags, futures):
            try:
                receipts = future.result(timeout=3 * TIMEOUT)
            except ValueError as exc:
                assert str(exc).startswith("Artifact collision for 'shared':"), str(exc)
                conflicts.append(tag)
            else:
                successes.append((tag, receipts))

    if tags[0] == tags[1]:
        assert not conflicts
        assert sorted(r[0]['replayed'] for _, r in successes) == [False, True]
    else:
        assert len(successes) == len(conflicts) == 1
        assert successes[0][0] != conflicts[0]
        assert successes[0][1][0]['replayed'] is False
    for tag, receipts in successes:
        state, expected_receipts = _expected(tag, replayed=receipts[0]['replayed'])
        assert receipts == expected_receipts
        assert _snapshot(path) == state


if __name__ == '__main__':
    _crash_child(Path(sys.argv[1]))
