from __future__ import annotations

import pytest

from app.db.models import Document, DocumentChunk, InventoryComponent, InventoryDevice, InventorySnapshot, RuleCandidate
from app.db.session import SessionLocal
from app.guardrails.retrievers import KnowledgeBaseRetriever, KnowledgeGraphRetriever, RetrievalRequest
from app.services.kb_sync_service import sync_document_to_kb
from app.services.kg_sync_service import sync_document_to_kg


@pytest.fixture
def db_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _seed_document_rule_and_inventory(db):
    doc = Document(
        document_id="DOC-PGKBKG001",
        filename="release.pdf",
        original_filename="release.pdf",
        file_path="storage/uploads/release.pdf",
        content_type="application/pdf",
        source_type="release_note",
        file_size_bytes=1234,
        status="rules_extracted",
        metadata_json={},
    )
    db.add(doc)
    db.flush()

    chunk = DocumentChunk(
        document_id=doc.document_id,
        page_number=1,
        chunk_index=1,
        chunk_type="requirement_rule",
        section_title="TPM requirement",
        text="Dell devices with TPM must use TPM firmware 7.2.4.1 or later.",
        source_excerpt="TPM firmware 7.2.4.1 or later.",
        extraction_method="llm",
        quality_score=0.95,
        rule_likelihood="high",
        send_to_llm=True,
        llm_usage="extract",
    )
    db.add(chunk)
    db.flush()

    candidate = RuleCandidate(
        document_id=doc.document_id,
        source_chunk_id=chunk.chunk_id,
        rule_id="COMP-TPM-001",
        rule_type="min_version_constraint",
        condition_logic="AND",
        conditions_json=[],
        requirement_json=[
            {
                "requirement_id": "REQ-001",
                "component_type": "tpm",
                "component_name": "TPM Firmware",
                "operator": ">=",
                "requirement_kind": "min_version",
                "version_raw": "7.2.4.1",
                "version_normalized": "7.2.4.1",
            }
        ],
        severity="critical",
        confidence_score=0.96,
        explanation="TPM firmware must be 7.2.4.1 or later.",
        source_excerpt="TPM firmware 7.2.4.1 or later.",
        review_status="approved",
        normalization_status="normalized",
        raw_llm_output_json={"rule_candidates": []},
        normalized_rule_json={
            "candidate_id": "RCAND-000001",
            "source_document_id": doc.document_id,
            "source_chunk_id": "CHUNK-000001",
            "source_excerpt": "TPM firmware 7.2.4.1 or later.",
            "candidate_kind": "compliance_rule",
            "rule_type": "min_version_constraint",
            "condition_logic": "AND",
            "conditions": [],
            "requirements": [
                {
                    "requirement_id": "REQ-001",
                    "component_type": "tpm",
                    "component_name": "TPM Firmware",
                    "operator": ">=",
                    "requirement_kind": "min_version",
                    "version_raw": "7.2.4.1",
                    "version_normalized": "7.2.4.1",
                }
            ],
            "severity": "critical",
            "confidence_score": 0.96,
            "review_status": "approved",
        },
        metadata_json={},
    )
    db.add(candidate)

    snapshot = InventorySnapshot(
        snapshot_id="PG-SNAP-001",
        name="Postgres test inventory",
        source_type="postgres",
        is_active=True,
        metadata_json={},
    )
    db.add(snapshot)
    device = InventoryDevice(
        device_id="DEV-PG-001",
        snapshot_id=snapshot.snapshot_id,
        hostname="pg-node-01",
        vendor="Dell",
        model="PowerEdge R760",
        device_type="server",
        os_name="Windows Server",
        os_version="2022",
        environment="prod",
        metadata_json={},
    )
    db.add(device)
    component = InventoryComponent(
        device_id=device.device_id,
        component_instance_id="COMP-PG-TPM-001",
        component_type="tpm",
        component_name="TPM Firmware",
        vendor="Nuvoton",
        version_raw="7.2.5.0",
        version_normalized="7.2.5.0",
        install_state="installed",
        metadata_json={},
    )
    db.add(component)
    db.commit()
    return doc


def test_kb_kg_sync_uses_postgres_inventory_and_retrievers(db_session):
    doc = _seed_document_rule_and_inventory(db_session)

    kb_result = sync_document_to_kb(doc.document_id, db_session)
    kg_result = sync_document_to_kg(doc.document_id, db_session)

    assert kb_result.status == "postgres_only"
    assert kb_result.inventory_snapshot_id == "PG-SNAP-001"
    assert kb_result.inventory_records_synced >= 2
    assert kb_result.mapping_records_synced == 1

    assert kg_result.status == "postgres_only"
    assert kg_result.inventory_snapshot_id == "PG-SNAP-001"
    assert kg_result.inventory_nodes >= 3
    assert kg_result.mapping_nodes == 1
    assert kg_result.mapping_relationships >= 3

    request = RetrievalRequest(
        question="Which Postgres inventory device is mapped to COMP-TPM-001?",
        intent="requires_kb",
        document_id=doc.document_id,
    )
    kb_evidence = KnowledgeBaseRetriever(db_session).retrieve(request).evidence
    kg_evidence = KnowledgeGraphRetriever(db_session).retrieve(request).evidence

    assert any(ev.metadata.get("record_kind") == "inventory_rule_mapping" for ev in kb_evidence)
    assert any(ev.metadata.get("node_type") == "ComplianceFinding" for ev in kg_evidence)
