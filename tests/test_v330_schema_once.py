"""Count actual schema walks, not calls to a preflight wrapper."""
from collections import Counter
from time import perf_counter

import pytest

from academic_research_kernel import _state_portable_io, _stdlib
from academic_research_kernel._state_validators import assess_decision_ledger_verification, canonical_evidence_claim_digest
from academic_research_kernel.state_db import ResearchStateDB


def _digest(value):
    return _stdlib.sha256_hex(_stdlib.canonical_json(value))


@pytest.fixture
def ledger():
    claim = dict(claim="Observed", evidence_type="metadata", source="Catalogue", locator="title", support_status="supported")
    receipt = dict(schema_version="1.0", query="Check title", identifiers={}, claims=[claim],
                   sources=[dict(source="Catalogue", queried_at="2025-01-01T00:00:00Z", status="ok")],
                   generated_at="2025-01-01T00:00:00Z")
    with ResearchStateDB(":memory:") as db:
        db.record_decision("retain", "Retain study")
        doc = db.export_decision_ledger_dict()
    claim_id, sha = canonical_evidence_claim_digest(claim), _digest(receipt)
    doc["state_events"][0]["receipt_ref"] = dict(kind="academic_evidence", schema_version="1.0", claim_digest=claim_id, payload_sha256=sha)
    doc["verification_manifest"] = {claim_id: sha}
    doc["verification_digest"] = _digest(doc["verification_manifest"])
    doc["ledger_digest"] = _digest({k: v for k, v in doc.items() if k not in ("ledger_digest", "ledger_id")})
    doc["ledger_id"] = "dl-" + doc["ledger_digest"][:16]
    return doc, receipt


def test_schema_once_per_import_including_physical_receipt(ledger, monkeypatch):
    doc, receipt = ledger
    counts = Counter()
    read = _stdlib.read_packaged_schema

    def counted(name):
        counts[name] += 1
        return read(name)

    samples = []
    with ResearchStateDB(":memory:") as db:
        db.register_artifact("catalogue", "evidence_receipt", receipt)
        monkeypatch.setattr(_stdlib, "read_packaged_schema", counted)
        for expected_new in (1, 0):
            counts.clear()
            start = perf_counter()
            assert db.import_decision_ledger_dict(doc)["imported_decisions"] == expected_new
            samples.append(dict(counts))
            print(f"import: {(perf_counter() - start)*1000:.3f} ms; {dict(counts)}")
    assert samples == [{"decision-ledger-receipt.schema.json": 1, "legacy-academic-evidence.schema.json": 1}] * 2


@pytest.mark.parametrize("field,bad,expected", [("sequence", True, "is not of type 'integer'"),
                                                 ("sequence", 2, "ledger_digest")])
def test_tampered_replay_rejected_before_write(ledger, field, bad, expected):
    doc, receipt = ledger
    with ResearchStateDB(":memory:") as db:
        db.register_artifact("catalogue", "evidence_receipt", receipt)
        db.import_decision_ledger_dict(doc)
        doc["state_events"][0][field] = bad
        changes = db._get_conn().total_changes
        with pytest.raises(ValueError, match=expected):
            db.import_decision_ledger_dict(doc)
        assert db._get_conn().total_changes == changes
        errors, status = assess_decision_ledger_verification(doc)
        assert status == "validation_failed" and any(expected in e for e in errors)


def test_inflight_change_invalidates_schema_evidence(ledger, monkeypatch):
    doc, receipt = ledger
    collect = _state_portable_io.collect_artifact_declarations

    def change_after_schema(snapshot, *, graph):
        # Same object and advertised digest; Python even considers True == 1.
        result = collect(snapshot, graph=graph)
        snapshot["state_events"][0]["sequence"] = True
        return result

    with ResearchStateDB(":memory:") as db:
        db.register_artifact("catalogue", "evidence_receipt", receipt)
        monkeypatch.setattr(_state_portable_io, "collect_artifact_declarations", change_after_schema)
        changes = db._get_conn().total_changes
        with pytest.raises(ValueError, match="is not of type 'integer'"):
            db.import_decision_ledger_dict(doc)
        assert db._get_conn().total_changes == changes
        assert type(doc["state_events"][0]["sequence"]) is int
