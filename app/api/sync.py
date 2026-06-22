"""
CompatIQ KB/KG Sync API
Per-document sync endpoints for the Postgres-backed Knowledge Base and Knowledge Graph.

Endpoints:
    POST /api/documents/{document_id}/sync/kb      — sync to Qdrant
    POST /api/documents/{document_id}/sync/kg      — sync to Neo4j
    POST /api/documents/{document_id}/sync/all     — sync to both
    GET  /api/documents/{document_id}/sync/status  — report sync capability status
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services.kb_sync_service import KBSyncResult, kb_is_configured, qdrant_is_configured, sync_document_to_kb
from app.services.kg_sync_service import KGSyncResult, kg_is_configured, neo4j_is_configured, sync_document_to_kg

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/documents", tags=["Sync"])


# ── Response schemas ───────────────────────────────────────────────────────────

class KBSyncResponse(BaseModel):
    enabled: bool
    status: str
    postgres_records: int = 0
    chunks_synced: int = 0
    candidates_synced: int = 0
    candidates_skipped: int = 0
    qdrant_points: int = 0
    inventory_snapshot_id: str | None = None
    inventory_records_synced: int = 0
    mapping_records_synced: int = 0
    last_synced_at: str | None = None
    warnings: list[str] = Field(default_factory=list)
    message: str = ""


class KGSyncResponse(BaseModel):
    enabled: bool
    status: str
    postgres_nodes: int = 0
    postgres_relationships: int = 0
    nodes_created: int = 0
    relationships_created: int = 0
    candidates_skipped: int = 0
    inventory_snapshot_id: str | None = None
    inventory_nodes: int = 0
    inventory_relationships: int = 0
    mapping_nodes: int = 0
    mapping_relationships: int = 0
    last_synced_at: str | None = None
    warnings: list[str] = Field(default_factory=list)
    message: str = ""


class SyncAllResponse(BaseModel):
    document_id: str
    kb: KBSyncResponse
    kg: KGSyncResponse
    warnings: list[str] = Field(default_factory=list)
    synced_at: str


class SyncStatusResponse(BaseModel):
    document_id: str
    kb: dict
    kg: dict


# ── Helpers ────────────────────────────────────────────────────────────────────

def _kb_result_to_response(result: KBSyncResult) -> KBSyncResponse:
    synced = result.status in ("success", "postgres_only")
    return KBSyncResponse(
        enabled=kb_is_configured(),
        status=result.status,
        postgres_records=result.postgres_records,
        chunks_synced=result.chunks_synced,
        candidates_synced=result.candidates_synced,
        candidates_skipped=result.candidates_skipped,
        qdrant_points=result.qdrant_points,
        inventory_snapshot_id=result.inventory_snapshot_id,
        inventory_records_synced=result.inventory_records_synced,
        mapping_records_synced=result.mapping_records_synced,
        last_synced_at=datetime.now(UTC).isoformat() if synced else None,
        warnings=result.warnings,
        message=result.message,
    )


def _kg_result_to_response(result: KGSyncResult) -> KGSyncResponse:
    synced = result.status in ("success", "postgres_only")
    return KGSyncResponse(
        enabled=kg_is_configured(),
        status=result.status,
        postgres_nodes=result.postgres_nodes,
        postgres_relationships=result.postgres_relationships,
        nodes_created=result.nodes_created,
        relationships_created=result.relationships_created,
        candidates_skipped=result.candidates_skipped,
        inventory_snapshot_id=result.inventory_snapshot_id,
        inventory_nodes=result.inventory_nodes,
        inventory_relationships=result.inventory_relationships,
        mapping_nodes=result.mapping_nodes,
        mapping_relationships=result.mapping_relationships,
        last_synced_at=datetime.now(UTC).isoformat() if synced else None,
        warnings=result.warnings,
        message=result.message,
    )


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("/{document_id}/sync/kb", response_model=KBSyncResponse)
def sync_kb(document_id: str, db: Session = Depends(get_db)) -> KBSyncResponse:
    """Sync document chunks, rule candidates, inventory facts, and mappings to the Postgres KB."""
    logger.info("KB sync requested for %s", document_id)
    result = sync_document_to_kb(document_id, db)
    return _kb_result_to_response(result)


@router.post("/{document_id}/sync/kg", response_model=KGSyncResponse)
def sync_kg(document_id: str, db: Session = Depends(get_db)) -> KGSyncResponse:
    """Sync document graph, inventory graph, and compliance mappings to the Postgres KG."""
    logger.info("KG sync requested for %s", document_id)
    result = sync_document_to_kg(document_id, db)
    return _kg_result_to_response(result)


@router.post("/{document_id}/sync/all", response_model=SyncAllResponse)
def sync_all(document_id: str, db: Session = Depends(get_db)) -> SyncAllResponse:
    """Sync document to both Knowledge Base and Knowledge Graph."""
    logger.info("Full sync requested for %s", document_id)
    kb_result = sync_document_to_kb(document_id, db)
    kg_result = sync_document_to_kg(document_id, db)

    all_warnings = kb_result.warnings + kg_result.warnings

    return SyncAllResponse(
        document_id=document_id,
        kb=_kb_result_to_response(kb_result),
        kg=_kg_result_to_response(kg_result),
        warnings=all_warnings,
        synced_at=datetime.now(UTC).isoformat(),
    )


@router.get("/{document_id}/sync/status", response_model=SyncStatusResponse)
def sync_status(document_id: str) -> SyncStatusResponse:
    """
    Return the current sync capability status for this document.
    Does not query Qdrant or Neo4j — just checks configuration.
    """
    kb_configured = kb_is_configured()
    kg_configured = kg_is_configured()
    qdrant_configured = qdrant_is_configured()
    neo4j_configured = neo4j_is_configured()

    return SyncStatusResponse(
        document_id=document_id,
        kb={
            "enabled": kb_configured,
            "status": "configured" if kb_configured else "not_configured",
            "source_of_truth": "postgres",
            "qdrant_projection_enabled": qdrant_configured,
            "message": (
                "PostgreSQL KB is ready. Call POST /sync/kb to sync document rules, inventory facts, and rule-device mappings."
                if kb_configured
                else (
                    "Knowledge Base is not configured."
                )
            ),
        },
        kg={
            "enabled": kg_configured,
            "status": "configured" if kg_configured else "not_configured",
            "source_of_truth": "postgres",
            "neo4j_projection_enabled": neo4j_configured,
            "message": (
                "PostgreSQL KG is ready. Call POST /sync/kg to sync document graph, inventory graph, and compliance mappings."
                if kg_configured
                else (
                    "Knowledge Graph is not configured."
                )
            ),
        },
    )
