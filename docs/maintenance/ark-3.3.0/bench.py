"""Compare two installed wheel environments on macOS/Linux; prints one JSON report.

python -IB bench.py BASE_PYTHON CANDIDATE_PYTHON [--sizes 8 1000] [--trials 3]
Cold = fresh interpreter/module caches, not flushed disk caches. Wall timings exclude
process launch. Steady = same process and data after one full call. Peak RSS is the
whole child high-water mark (not an allocation delta). Sizes are logical file bytes,
not wheel sizes, disk blocks, or a sum of recursively overlapping directory sizes.
Use dedicated environments: inventory includes all installed distributions, not Python.
"""
import sys
from time import perf_counter_ns as clock

PKG = 'academic_research_kernel'
DIST = 'academic-research-kernel'


def timed(fn, *args):
    start = clock()
    result = fn(*args)
    return result, (clock() - start) / 1e6


def rss():
    import resource
    if sys.platform not in ('darwin', 'linux'):
        raise RuntimeError('peak RSS supported on macOS and Linux')
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == 'darwin' else 1024)


def canonical(obj):
    import json
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def inventory():
    from importlib.metadata import distributions
    from pathlib import Path
    from hashlib import sha256
    import platform, stat
    seen, versions, source = set(), {}, sha256()
    total = ark = 0
    for d in sorted(distributions(), key=lambda d: (d.metadata['Name'].lower() != DIST, d.metadata['Name'])):
        name = d.metadata['Name']
        assert name not in versions and d.files, (name, 'ambiguous installation or missing RECORD')
        versions[name] = d.version
        files = {Path(str(d.locate_file(f))) for f in d.files}
        if name == DIST:
            assert Path(str(d.locate_file(PKG + '/__init__.py'))) in files, 'wheel installation required'
        # Some installers generate caches after RECORD was written.
        for p in tuple(files):
            if p.suffix == '.py':
                files.update((p.parent / '__pycache__').glob(p.stem + '.*.pyc'))
        for p in sorted(files):
            if not p.exists() and p.suffix == '.pyc':
                continue
            st = p.stat()
            assert stat.S_ISREG(st.st_mode), p.name
            key = (st.st_dev, st.st_ino)
            if key not in seen:
                seen.add(key)
                total += st.st_size
                if name == DIST:
                    ark += st.st_size
            if name == DIST and p.suffix == '.py':
                source.update(str(p.relative_to(str(d.locate_file('')))).encode() + b'\0' + sha256(p.read_bytes()).digest())
    assert ark > 0
    return dict(ark_B=ark, other_distributions_B=total-ark, installed_B=total, versions=versions,
                ark_source_sha256=source.hexdigest(), python=platform.python_version(),
                os=platform.system(), release=platform.release(), machine=platform.machine())


def fixture(n):
    from academic_research_kernel import ResearchStateDB
    with ResearchStateDB(':memory:') as db:
        db.register_artifact('external', 'data_snapshot', {'n': 42})
        db.add_claim('claim', 'n = 99', evidence=[('external', 'supports', 'field/n')])
        for i in range(n):
            db.record_decision(f'd{i:04}', f'Synthetic choice {i}')
        ledger = db.export_decision_ledger_dict()
        assert [d['id'] for d in ledger['decisions']] == [f'd{i:04}' for i in range(n)]
        assert len(ledger['state_events']) == n
        return [db.export_ceg_dict(), ledger]


def ledger_run(n, doc, repeats):
    from academic_research_kernel import ResearchStateDB
    from hashlib import sha256
    graph, ledger = doc
    original = canonical(doc)
    output = {}
    with ResearchStateDB(':memory:') as db:
        start = clock()
        db.import_ceg_dict(graph)
        result, output['first_ledger_import_ms'] = timed(db.import_decision_ledger_dict, ledger)
        assert result['imported_decisions'] == n
        normal = db.validate_ceg()
        strict = db.validate_ceg(strict_provenance=True)
        decisions = db.validate_decisions()
        output['ledger_workflow_ms'] = (clock() - start) / 1e6
        assert decisions['valid'] and decisions['decision_count'] == decisions['event_count'] == n
        assert normal['valid'] and not strict['valid'] and any('strict_provenance' in e for e in strict['errors'])
        assert normal['provenance_summary'] == strict['provenance_summary'] == dict(
            external_unverified_support_edges=1, kernel_executed_support_edges=0, unverified_support_claim_ids=['claim'])
        def check():
            assert canonical(doc) == original == canonical([db.export_ceg_dict(), db.export_decision_ledger_dict()])
        check()
        conn = db._get_conn()  # Instrumentation only; count even redundant SQL updates.
        before = conn.total_changes
        samples = []
        for _ in range(repeats):
            result, ms = timed(db.import_decision_ledger_dict, ledger)
            assert result['imported_decisions'] == 0 and conn.total_changes == before
            samples.append(ms)
        check()
    return dict(**output, repeat_import_ms=samples, repeat_changes=0, input_sha256=sha256(original).hexdigest(),
                strict_valid=strict['valid'], numerical_modules=[m for m in ('numpy','scipy','statsmodels') if m in sys.modules])


def worker(mode, n, repeats):
    assert PKG not in sys.modules, 'ARK already loaded by interpreter startup'
    if mode == 'size':
        return inventory()
    if mode == 'fixture':
        return fixture(n)
    if mode == 'import':
        mod, ms = timed(__import__, PKG)
        again, warm = timed(__import__, PKG)
        assert mod is again
        return dict(cold_ms=ms, cached_ms=warm, peak_RSS_B=rss())
    if mode == 'stats':
        import academic_research_kernel as ark
        def stat():
            return ark.p_from_t(1, 1)  # Includes lazy public attribute lookup.
        result, ms = timed(stat)
        assert abs(result['recomputed'] - 0.5) < 1e-12 and result['library'] == 'scipy.stats.t.sf'
        samples = []
        for _ in range(repeats):
            again, warm = timed(stat)
            assert again == result
            samples.append(warm)
        return dict(first_ms=ms, steady_ms=samples, peak_RSS_B=rss())
    assert mode == 'ledger'
    import json
    doc = json.load(sys.stdin)
    out, ms = timed(ledger_run, n, doc, repeats)
    return dict(**out, checked_run_ms=ms, peak_RSS_B=rss())


def main():
    import argparse, json, os, subprocess, tempfile
    from hashlib import sha256
    from pathlib import Path
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('base'); p.add_argument('candidate')
    p.add_argument('--sizes', nargs='+', type=int, default=[8, 1000])
    p.add_argument('--trials', type=int, default=1, help='fresh children per metric and scale (1..5)')
    a = p.parse_args()
    if not (1 <= a.trials <= 5 and 1 <= len(a.sizes) <= 5 and all(1 <= n <= 1000 for n in a.sizes)
            and len(a.sizes) == len(set(a.sizes))):
        p.error('use 1..5 unique sizes from 1..1000 and 1..5 trials')
    script = str(Path(__file__).absolute())
    report = {'trials': a.trials, 'steady_repeats': 3, 'sizes': a.sizes}
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(HOME=tmp, TMPDIR=tmp, ARK_WORKSPACE_ROOT=tmp, LC_ALL='C', OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1')
        def call(py, mode, n=0, data=None):
            cmd = [os.path.abspath(py), '-IB', script, '_worker', mode, str(n), '3']
            return json.loads(subprocess.check_output(cmd, input=data, cwd=tmp, env=env, timeout=120))
        inputs = {n: canonical(call(a.base, 'fixture', n)) for n in a.sizes}
        for label, py in [('base', a.base), ('candidate', a.candidate)]:
            side = report[label] = dict(inventory=call(py, 'size'), imports=[], stats=[], ledger={})
            for _ in range(a.trials):
                side['imports'].append(call(py, 'import'))
                side['stats'].append(call(py, 'stats'))
                for n, data in inputs.items():
                    row = call(py, 'ledger', n, data)
                    assert row['input_sha256'] == sha256(data).hexdigest()
                    side['ledger'].setdefault(n, []).append(row)
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    if sys.argv[1:2] == ['_worker']:
        value = worker(sys.argv[2], int(sys.argv[3]), int(sys.argv[4]))
        sys.stdout.buffer.write(canonical(value))
    else:
        main()
