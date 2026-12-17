"""A graph preflight need not serialize independent native decisions."""
from unittest.mock import patch

import pytest

from academic_research_kernel import ResearchStateDB
from academic_research_kernel._state_execution_auth import _TIMELINE_KEY


def graph(text='one observation'):
    with ResearchStateDB(':memory:') as source:
        source.register_artifact('sample', 'data_snapshot', {'value': 1})
        source.add_claim('claim', text, evidence=[('sample', 'supports', 'p1')])
        return source.export_ceg_dict()


def seed(db):
    db.register_artifact('sample', 'data_snapshot', {'value': 1})
    for i in range(6):
        db.record_decision(f'd-{i}', 'independent observation')


def exercise(db, doc):
    valid = db.validate_ceg(doc)
    assert valid['valid'], valid
    strict = db.validate_ceg(doc, strict_provenance=True)
    assert not strict['valid']
    result = db.import_ceg_dict(doc)
    conflict = graph('different text')
    invalid = db.validate_ceg(conflict)
    assert not invalid['valid']
    with pytest.raises(ValueError, match='collision') as caught:
        db.import_ceg_dict(conflict)
    return valid, strict, result, invalid, str(caught.value), db.export_ceg_dict()


def test_native_decisions_do_not_require_ledger_export():
    doc = graph()
    with ResearchStateDB(':memory:') as db:
        seed(db)
        full = db._portable_authority
        with patch.object(db, '_portable_authority', side_effect=lambda **_: full(ceg_only=False)):
            expected = exercise(db, doc)
    with ResearchStateDB(':memory:') as db:
        seed(db)
        assert _TIMELINE_KEY in db.extract_authoritative_artifacts()
        with patch.object(db, 'export_decision_ledger_dict', side_effect=AssertionError('full ledger')):
            assert exercise(db, doc) == expected


@pytest.mark.parametrize('override', ['subclass', 'instance'])
@pytest.mark.parametrize('operation', ['validate', 'import'])
def test_ceg_preflight_respects_authority_override(override, operation):
    doc = graph()
    with ResearchStateDB(':memory:') as peer:
        peer.register_artifact('sample', 'data_snapshot', {'value': 2})

        class PeerAuthorityDB(ResearchStateDB):
            def extract_authoritative_artifacts(self):
                return peer.extract_authoritative_artifacts()

        db_type = PeerAuthorityDB if override == 'subclass' else ResearchStateDB
        with db_type(':memory:') as db:
            seed(db)
            if override == 'instance':
                db.extract_authoritative_artifacts = peer.extract_authoritative_artifacts
            conn = db._get_conn()
            before = conn.total_changes
            conflict = "Artifact collision for 'sample': conflicting payload digests"
            if operation == 'validate':
                result = db.validate_ceg(doc)
                assert not result['valid']
                assert conflict in result['errors']
            else:
                with pytest.raises(ValueError, match=conflict):
                    db.import_ceg_dict(doc)
            assert conn.total_changes == before


@pytest.mark.parametrize('history', ['imported_ledger', 'artifact_link', 'event', 'undigested', 'missing_genesis'])
def test_ambiguous_history_preserves_full_authority(history):
    with ResearchStateDB(':memory:') as db:
        seed(db)
        if history == 'imported_ledger':
            with ResearchStateDB(':memory:') as peer:
                for i in range(7):
                    peer.record_decision(f'd-{i}', 'independent observation')
                db.import_decision_ledger_dict(peer.export_decision_ledger_dict())
        elif history == 'artifact_link':
            db.record_decision('linked', 'based on sample', artifact_id='sample')
        elif history == 'event':
            db.transition_decision('d-0', 'pruned', 'other')
        elif history == 'undigested':
            with db.transaction() as conn:
                conn.execute("INSERT INTO _imported_artifact_meta (artifact_id) VALUES ('sample')")
        else:
            with db.transaction() as conn:
                conn.execute("INSERT INTO decisions (decision_id, entry_kind, action, title) "
                             "VALUES ('legacy', 'decision', 'explore', 'without event')")
        expected = db.extract_authoritative_artifacts()
        with patch.object(db, 'export_decision_ledger_dict', wraps=db.export_decision_ledger_dict) as export:
            assert db._portable_authority(ceg_only=True) == expected
            export.assert_called_once_with()
