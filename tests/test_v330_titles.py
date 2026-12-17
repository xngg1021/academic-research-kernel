import hashlib
import json
import random

import pytest

from academic_research_kernel.deduplicate_works import deduplicate_works


def _mixed(seed):
    rng = random.Random(seed)
    rows = []
    for i in range(240):
        rows.append({
            'id': i, 'title': rng.choice(['甲-乙', '甲 乙!', 'Ａ', 'Ａ.', '?!', None]),
            'authors': rng.choice([[], ['LI'], [{'name': 'Li'}], ['LI', '王'],
                                   [{'family': 'A', 'given': 'B'}], ['a-b'], ['王'], ['?!']]),
            'year': rng.choice([0, None, '', '   ', ' 2020 ', 2021]),
            'publication_year': rng.choice([None, 2020, 2022]),
            'doi': rng.choice([None, '', '', 'doi:X', ' HTTPS://doi.org/x ', 'y']),
        })
    return rows


@pytest.mark.parametrize('seed,digest', [
    (1, 'f399053b8cffa754600d88c9e9e7078d9ad1f69293566aa3755359ac117bf521'),
    (42, '16e445419cd64df9234944e3e62bce41969807e8d060b4bcbbecb3a5656ae833'),
])
def test_complete_result_bytes(seed, digest):
    # Frozen from the original pair-scan implementation, without sorting keys.
    payload = json.dumps(deduplicate_works(_mixed(seed)), ensure_ascii=False).encode()
    assert hashlib.sha256(payload).hexdigest() == digest


def test_same_title_reads_evidence_at_most_once():
    class Counted(dict):
        reads: dict

        def get(self, key, default=None):
            if key in ('authors', 'year'):
                self.reads[key] = self.reads.get(key, 0) + 1
            return super().get(key, default)

    rows = [Counted(title='A' + '!' * i, authors=['X'], year=i + 1) for i in range(64)]
    rows += [Counted(title='a', authors=['x'], year=64) for _ in range(128)]
    for row in rows:
        row.reads = {}
    result = deduplicate_works(rows)
    assert result['kept'] == rows[:64]
    assert [r['duplicate_of'] for r in result['removed']] == [rows[63]['title']] * 128
    titles = [r['title'] for r in rows[:64]]
    assert [r['works'] for r in result['title_candidates']] == [titles[:i] for i in range(2, 65)]
    assert all(row.reads == {'authors': 1, 'year': 1} for row in rows)


def test_uncontested_title_does_not_require_author_metadata():
    row = {'title': 'solo', 'authors': 42}
    assert deduplicate_works([row])['kept'] == [row]


def test_preserve_historical_doi_prefix_spacing():
    first = {"doi": "doi: 10.1234/x", "title": "First"}
    bare = {"doi": "10.1234/x", "title": "Bare"}
    repeated = {**first, "title": "Repeated"}
    result = deduplicate_works([first, bare, repeated])
    assert result["kept"] == [first, bare]
    assert [(r["work"], r["duplicate_of"]) for r in result["removed"]] == [(repeated, "First")]
