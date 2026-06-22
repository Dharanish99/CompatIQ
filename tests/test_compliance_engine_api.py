import httpx
import pytest

from app.db.models import Document, DocumentChunk, InventoryComponent, InventoryDevice, InventorySnapshot, RuleCandidate
from app.db.session import SessionLocal
from app.main import app
from app.services.compliance_versioning import compare_versions


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")


def _seed_compliance_fixture() -> str:
    with SessionLocal() as db:
        doc = Document(
            document_id="DOC-COMP-001",
            filename="release.txt",
            original_filename="release.txt",
            file_path="release.txt",
            content_type="text/plain",
            source_type="upload",
            file_size_bytes=100,
            status="rules_extracted",
            metadata_json={},
        )
        db.add(doc)
        chunk = DocumentChunk(
            document_id=doc.document_id,
            page_number=1,
            chunk_index=0,
            chunk_type="text",
            text="EdgeStation requires BIOS 2.0 or later.",
            source_excerpt="EdgeStation requires BIOS 2.0 or later.",
            extraction_method="test",
            quality_score=1.0,
        )
        db.add(chunk)
        db.flush()
        db.add(RuleCandidate(
            document_id=doc.document_id,
            source_chunk_id=chunk.chunk_id,
            rule_id="COMP-006",
            rule_type="minimum_version",
            condition_logic="AND",
            conditions_json=[{"component_type": "product_line", "value_raw": "EdgeStation"}],
            requirement_json=[{"component_type": "system_bios", "component_name": "BIOS", "operator": ">=", "version_raw": "2.0"}],
            severity="high",
            confidence_score=0.95,
            explanation="EdgeStation requires BIOS 2.0 or later.",
            source_excerpt="EdgeStation requires BIOS 2.0 or later.",
            review_status="staged",
            normalization_status="normalized",
            raw_llm_output_json={},
            normalized_rule_json={
                "conditions": [{"component_type": "product_line", "value_raw": "EdgeStation"}],
                "requirements": [{"component_type": "system_bios", "component_name": "BIOS", "operator": ">=", "version_raw": "2.0"}],
            },
            metadata_json={},
        ))
        db.add(InventorySnapshot(
            snapshot_id="MOCK-SCAN-001",
            name="Mock Scan Inventory",
            source_type="mock",
            is_active=True,
            metadata_json={},
        ))
        devices = [
            ("dev-blocked", "edge-old", "EdgeStation", "1.0"),
            ("dev-pass", "edge-new", "EdgeStation", "2.1"),
            ("dev-na", "compute-1", "ComputeNode", "1.0"),
        ]
        for device_id, hostname, product_line, bios in devices:
            db.add(InventoryDevice(
                device_id=device_id,
                snapshot_id="MOCK-SCAN-001",
                hostname=hostname,
                product_line=product_line,
                device_type="workstation",
                vendor="ACME",
                model=product_line,
                environment="test",
                criticality="mock",
                metadata_json={},
            ))
            db.add(InventoryComponent(
                device_id=device_id,
                component_instance_id=f"{device_id}:bios",
                component_type="system_bios",
                component_name="BIOS",
                version_raw=bios,
                version_normalized=bios,
                install_state="installed",
                metadata_json={},
            ))
        db.commit()
    return "DOC-COMP-001"


def test_version_comparison_common_versions():
    assert compare_versions("1.4.0", "1.6.1", ">=").status == "blocked"
    assert compare_versions("25H2 Build 26200.8655", "24H2 Build 26100", ">=").status == "pass"
    assert compare_versions("NVIDIA vGPU 18.x", "20.1", ">=").status == "blocked"


@pytest.mark.asyncio
async def test_run_scan_creates_persistent_results_and_latest_api():
    document_id = _seed_compliance_fixture()

    async with _client() as client:
        response = await client.post("/api/compliance/scans", json={"document_id": document_id, "inventory_snapshot_id": "MOCK-SCAN-001"})

        assert response.status_code == 200
        body = response.json()
        assert body["scan_id"].startswith("SCAN-")
        assert body["status"] in {"completed", "completed_with_warnings"}
        assert body["summary"]["total_devices"] == 3
        assert body["summary"]["blocked_devices"] >= 1
        assert body["summary"]["pass_devices"] >= 1

        scan_id = body["scan_id"]
        latest = await client.get("/api/compliance/scans/latest", params={"document_id": document_id})
        assert latest.json()["scan_id"] == scan_id
        assert (await client.get(f"/api/compliance/scans/{scan_id}/devices")).status_code == 200
        findings = (await client.get(f"/api/compliance/scans/{scan_id}/findings", params={"status": "BLOCKED"})).json()
        assert any(item["device_id"] == "dev-blocked" and item["rule_id"] == "COMP-006" for item in findings)
        assert (await client.get(f"/api/compliance/scans/{scan_id}/rules")).json()[0]["rule_id"] == "COMP-006"
        assert (await client.get(f"/api/compliance/scans/{scan_id}/remediation")).json()
        assert (await client.get(f"/api/compliance/scans/{scan_id}/readiness")).json()["decision_status"] in {"PARTIAL_ROLLOUT", "BLOCKED"}


@pytest.mark.asyncio
async def test_assistant_requires_scan_before_verdict_and_cites_scan_afterwards():
    document_id = _seed_compliance_fixture()

    async with _client() as client:
        before = await client.post("/api/assistant/guarded-query", json={
            "question": "Which devices violate COMP-006?",
            "document_id": document_id,
            "include_guardrail_trace": True,
        })
        assert before.status_code == 200
        assert "scan has not been run" in before.json()["answer"].lower()

        scan = (await client.post("/api/compliance/scans", json={"document_id": document_id, "inventory_snapshot_id": "MOCK-SCAN-001"})).json()
        after = await client.post("/api/assistant/guarded-query", json={
            "question": "Which devices violate COMP-006?",
            "document_id": document_id,
            "include_guardrail_trace": True,
        })
        assert after.status_code == 200
        body = after.json()
        assert scan["scan_id"] in body["answer"]
        assert "dev-blocked" in body["answer"]
        assert body["structured_answer"]["compliance_findings"]


@pytest.mark.asyncio
async def test_knowledge_map_reports_compliance_engine_available_not_disconnected():
    document_id = _seed_compliance_fixture()

    async with _client() as client:
        before = (await client.get(f"/api/documents/{document_id}/knowledge-map")).json()
        assert before["readiness"]["compliance_engine"] is True
        assert "not connected" not in " ".join(before["limitations"]).lower()
        assert "no advisory scan has been run" in " ".join(before["limitations"]).lower()

        await client.post("/api/compliance/scans", json={"document_id": document_id, "inventory_snapshot_id": "MOCK-SCAN-001"})
        after = (await client.get(f"/api/documents/{document_id}/knowledge-map")).json()
        assert after["readiness"]["compliance_scan"] is True
        assert after["compliance_overlay"]["scan_id"].startswith("SCAN-")
