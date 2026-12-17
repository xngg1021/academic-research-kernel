"""Offline acceptance probe: python -IB wheel_exchange.py BASE_PYTHON CANDIDATE_PYTHON."""
import hashlib
import json
import os
import subprocess
import sys
import sysconfig
from importlib.metadata import distribution
from pathlib import Path
from tempfile import TemporaryDirectory


KINDS = ('ceg', 'decision_ledger')


def canonical(doc):
    return json.dumps(doc, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def wheel_id(ark):
    dist = distribution('academic-research-kernel')
    site = Path(sysconfig.get_path('purelib')).resolve()
    assert sys.prefix != sys.base_prefix and site.is_relative_to(Path(sys.prefix).resolve())
    module = Path(ark.__file__).resolve()
    assert module == site / 'academic_research_kernel/__init__.py' and dist.read_text('WHEEL')
    files = sorted(p for p in dist.files or () if p.parts[0] == 'academic_research_kernel' and p.suffix == '.py')
    assert any(Path(p.locate()).resolve() == module for p in files), 'ARK not owned by installed wheel'
    # Version labels can match. Compare the installed package contents instead.
    h = hashlib.sha256()
    for p in files:
        h.update(str(p).encode() + b'\0' + hashlib.sha256(Path(p.locate()).read_bytes()).digest())
    return h.hexdigest()


def produce(DB, fork):
    with DB() as db:
        if fork:  # A valid snapshot containing both fresh rows and incompatible history.
            db.add_claim('extra', 'Independent observation')
        db.register_artifact('sample', 'data_snapshot', {'n': 42})
        db.add_claim('count', 'n=100' if fork else 'n=99', evidence=[('sample', 'supports', 'row 1')])
        db.add_claim('pending', 'Replication pending')
        db.add_claim_relation('pending', 'count', 'cites')
        db.record_decision('review', 'Review count', artifact_id='sample', verdict='positive')
        db.transition_decision('review', 'pruned', 'contradicted')
        db.correct_decision_outcome('review', 'negative', 'alternate' if fork else 'recount', artifact_id='sample')
        db.correct_decision_outcome('review', 'inconclusive', 'sample incomplete')
        db.record_decision('followup', 'Await replication', basis_decision_id='review')
        if fork:
            db.record_decision('extra', 'Independent decision')
        graph, ledger = db.export_ceg_dict(), db.export_decision_ledger_dict()
        assert graph['support_edges'] and graph['claim_relations'] and graph['uncertainties']
        assert len(ledger['state_events']) >= 3
        assert [c['verdict'] for c in ledger['corrections']] == ['negative', 'inconclusive']
        for kind, doc in zip(KINDS, (graph, ledger)):
            Path(kind + ('.fork' if fork else '.json')).write_text(canonical(doc), encoding='utf-8')


def consume(DB, kind):
    expected = Path(kind + '.json').read_text(encoding='utf-8')
    fork = json.loads(Path(kind + '.fork').read_text(encoding='utf-8'))
    name = kind + '.sqlite'
    put, get = 'import_' + kind + '_dict', 'export_' + kind + '_dict'
    with DB(name) as db:
        getattr(db, put)(json.loads(expected))
    with DB(name) as db:
        assert canonical(getattr(db, get)()) == expected, kind + ': reopen mismatch'
        if kind == 'ceg':
            for strict in (False, True):
                result = db.validate_ceg(strict_provenance=strict)
                counts = result['provenance_summary']
                assert result['valid'] is (not strict), result
                assert counts['external_unverified_support_edges'] == 1 and counts['kernel_executed_support_edges'] == 0
                if strict:
                    assert any('strict_provenance' in msg for msg in result['errors'])
        else:
            assert db.validate_decisions()['valid']
        # Measure on ARK's writer connection without wrapping the imports in a test transaction.
        with db.transaction() as conn:
            before = conn.total_changes
        getattr(db, put)(json.loads(expected))
        assert conn.total_changes == before, kind + ': duplicate wrote rows'
        try:
            getattr(db, put)(fork)
        except ValueError as exc:
            assert 'collision' in str(exc).lower(), str(exc)
        else:
            raise AssertionError(kind + ': accepted incompatible snapshot')
        assert conn.total_changes == before, kind + ': conflict wrote rows'
    with DB(name, readonly=True) as db:
        assert canonical(getattr(db, get)()) == expected, kind + ': conflict changed durable state'


def worker(step):
    import academic_research_kernel as ark

    assert sys.flags.isolated and sys.dont_write_bytecode and __debug__
    identity = wheel_id(ark)
    if step == '--produce':
        for fork in (False, True):
            produce(ark.ResearchStateDB, fork)
    else:
        assert identity != Path('producer.id').read_text(), 'same installed ARK code on both sides'
        for kind in KINDS:
            consume(ark.ResearchStateDB, kind)
    return identity


def exchange(a, b):
    script = Path(__file__).resolve()
    for src, dst, label in ((a, b, 'base -> candidate'), (b, a, 'candidate -> base')):
        with TemporaryDirectory() as folder:
            env = {k: os.environ[k] for k in ('PATH', 'SYSTEMROOT', 'WINDIR') if k in os.environ}
            env.update(HOME=folder, TMPDIR=folder, ARK_WORKSPACE_ROOT=folder)
            def run(python, step):
                return subprocess.check_output([python, '-IB', script, step], cwd=folder, env=env, text=True, timeout=60).strip()

            source_id = run(src, '--produce')
            Path(folder, 'producer.id').write_text(source_id)
            dest_id = run(dst, '--consume')
            print(f'{label} ({source_id[:12]} -> {dest_id[:12]}): graph and ledger PASS; replay/conflict changes=0')


if __name__ == '__main__':
    if sys.argv[1:] in (['--produce'], ['--consume']):
        print(worker(sys.argv[1]))
    elif len(sys.argv) == 3:
        exchange(*(Path(p).absolute() for p in sys.argv[1:]))  # Keep venv interpreter symlinks.
    else:
        sys.exit(__doc__)
