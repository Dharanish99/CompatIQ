"""
CompatIQ Knowledge Base Sync Service
Syncs Document Intelligence outputs (chunks + rule candidates) to:
  1. PostgreSQL kb_records table (always — source of truth)
  2. Qdrant vector index (optional — when KB_ENABLED + QDRANT_URL configured)

Design decisions (per approved plan):
- PostgreSQL is written first; Qdrant is a projection/search layer.
- Lazy-load QdrantClient: only instantiate when actually called.
- Deterministic UUID5 point IDs derived from document_id + chunk_id / candidate_id.
- Deterministic kb_record_id strings for Postgres upserts.
- Sync ALL chunks with retrieval-priority metadata (rule_likelihood, llm_usage).
- Rejected candidates are NOT synced as active KB entries (active=False in Postgres).
- Review status updates that fail KB sync do NOT bubble up errors (fire-and-forget).
- If Qdrant is not configured, Postgres-only mode runs and returns success.
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.repositories.chunk_repository import ChunkRepository
from app.repositories.document_repository import DocumentRepository
from app.repositories.kb_repository import (
    COLLECTION_CANDIDATES,
    COLLECTION_CHUNKS,
    COLLECTION_INVENTORY_COMPONENTS,
    COLLECTION_INVENTORY_DEVICES,
    COLLECTION_INVENTORY_RULE_MAPPINGS,
    KBRepository,
)
from app.repositories.rule_candidate_repository import RuleCandidateRepository
from app.services.inventory_mapping_service import build_inventory_rule_mappings

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)

# ── Qdrant collection names (re-exported for KBRetriever compatibility) ──────────
CHUNK_COLLECTION = COLLECTION_CHUNKS
CANDIDATE_COLLECTION = COLLECTION_CANDIDATES

# UUID5 namespace for deterministic Qdrant point IDs
_COMPAT_NS = uuid.UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")


def _chunk_point_id(document_id: str, chunk_id: int) -> str:
    return str(uuid.uuid5(_COMPAT_NS, f"chunk:{document_id}:{chunk_id}"))


def _candidate_point_id(document_id: str, candidate_id: int) -> str:
    return str(uuid.uuid5(_COMPAT_NS, f"candidate:{document_id}:{candidate_id}"))


# ── Result dataclass ───────────────────────────────────────────────────────────

@dataclass
class KBSyncResult:
    document_id: str
    status: str          # success | not_configured | error | postgres_only
    chunks_synced: int = 0
    candidates_synced: int = 0
    candidates_skipped: int = 0
    postgres_records: int = 0    # Records written to kb_records table
    qdrant_points: int = 0       # Points projected to Qdrant (0 when not configured)
    inventory_snapshot_id: str | None = None
    inventory_records_synced: int = 0
    mapping_records_synced: int = 0
    warnings: list[str] = field(default_factory=list)
    message: str = ""


# ── Configuration helpers ──────────────────────────────────────────────────────

def kb_is_configured() -> bool:
    """PostgreSQL KB is always available to the app when the API has a DB session."""
    return True


def qdrant_is_configured() -> bool:
    """Return True only when optional Qdrant projection credentials are present."""
    s = get_settings()
    return bool(s.kb_enabled and s.qdrant_url and s.qdrant_api_key)


def _get_client():
    """Lazy-load QdrantClient — REST-only, Qdrant Cloud compatible.

    Critical: pass port=None so the port is taken from the URL (443 for HTTPS).
    Without this, qdrant-client defaults port=6333 which blocks on cloud endpoints.
    """
    try:
        from qdrant_client import QdrantClient  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "qdrant-client is not installed. "
            "Run: pip install -e '.[kb-kg]'"
        ) from exc
    s = get_settings()
    return QdrantClient(
        url=s.qdrant_url,
        api_key=s.qdrant_api_key,
        prefer_grpc=False,
        port=None,      # REQUIRED for cloud: let the URL dictate the port (443 HTTPS)
        timeout=60,     # Default is 6333 which blocks on Qdrant Cloud
    )



def _ensure_collection(client, collection_name: str, vector_size: int) -> None:
    """Create collection if it does not exist."""
    from qdrant_client.models import Distance, VectorParams  # type: ignore[import-not-found]
    existing = {c.name for c in client.get_collections().collections}
    if collection_name not in existing:
        client.create_collection(
            collection_name=collection_name,
            vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE),
        )


# Module-level model cache — loaded once per process
_embed_model = None
_embed_model_name = None


def _embed_text(text: str) -> list[float]:
    """Embed text using sentence-transformers. Model is cached after first load."""
    global _embed_model, _embed_model_name
    try:
        from sentence_transformers import SentenceTransformer  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "sentence-transformers is not installed. "
            "Run: pip install -e '.[kb-kg]'"
        ) from exc
    s = get_settings()
    if _embed_model is None or _embed_model_name != s.kb_embedding_model:
        logger.info("Loading embedding model: %s (first call only)", s.kb_embedding_model)
        _embed_model = SentenceTransformer(s.kb_embedding_model)
        _embed_model_name = s.kb_embedding_model
    return _embed_model.encode(text, normalize_embeddings=True).tolist()


# ── Main sync function ─────────────────────────────────────────────────────────

def sync_document_to_kb(document_id: str, db: Session) -> KBSyncResult:
    """
    Sync all chunks and non-rejected rule candidates for a document.

    Step 1: Write to PostgreSQL kb_records (always — source of truth).
    Step 2: Project to Qdrant (only when KB_ENABLED + QDRANT_URL configured).

    Idempotent: upserts keyed on kb_record_id, safe to run multiple times.
    """
    # Load document
    doc = DocumentRepository(db).get_document(document_id)
    if doc is None:
        return KBSyncResult(
            document_id=document_id,
            status="error",
            message=f"Document {document_id} not found.",
        )

    chunks = ChunkRepository(db).list_chunks_for_document(document_id)
    candidates = RuleCandidateRepository(db).list_by_document(document_id)

    kb_repo = KBRepository(db)
    warnings: list[str] = []
    postgres_records = 0
    chunks_synced = 0
    candidates_synced = 0
    candidates_skipped = 0
    qdrant_points = 0
    inventory_snapshot_id: str | None = None
    inventory_records_synced = 0
    mapping_records_synced = 0

    # ── STEP 1: Write to PostgreSQL ────────────────────────────────────────────
    now = datetime.now(UTC)
    chunk_col = kb_repo.get_or_create_collection(CHUNK_COLLECTION, "Document chunks search index")
    cand_col = kb_repo.get_or_create_collection(CANDIDATE_COLLECTION, "Rule candidates search index")

    for chunk in chunks:
        if not chunk.text:
            continue
        kb_record_id = f"kb:chunk:{document_id}:{chunk.chunk_id}"
        retrieval_priority = {"high": "high", "medium": "normal", "low": "low"}.get(
            chunk.rule_likelihood or "low", "low"
        )
        qdrant_point_id = _chunk_point_id(document_id, chunk.chunk_id)
        try:
            kb_repo.upsert_record(
                kb_record_id=kb_record_id,
                data={
                    "collection_id": chunk_col.id,
                    "source_type": "document_chunk",
                    "source_document_id": document_id,
                    "source_chunk_id": chunk.chunk_id,
                    "title": chunk.section_title or chunk.chunk_type,
                    "text": chunk.text[:2000],
                    "source_page": chunk.page_number,
                    "source_excerpt": chunk.source_excerpt[:500] if chunk.source_excerpt else None,
                    "record_kind": "document_chunk",
                    "review_status": None,
                    "retrieval_priority": retrieval_priority,
                    "active": True,
                    "embedding_status": "pending",
                    "qdrant_point_id": qdrant_point_id,
                    "last_synced_at": now,
                    "metadata_json": {
                        "rule_likelihood": chunk.rule_likelihood,
                        "llm_usage": chunk.llm_usage,
                        "semantic_zone": chunk.semantic_zone,
                        "original_filename": doc.original_filename,
                    },
                },
            )
            postgres_records += 1
            chunks_synced += 1
        except Exception as exc:
            warnings.append(f"Chunk {chunk.chunk_id} postgres write error: {exc}")

    for candidate in candidates:
        if candidate.review_status == "rejected":
            # Write as inactive so we can mark it deactivated in Qdrant too
            kb_record_id = f"kb:candidate:{document_id}:{candidate.candidate_id}"
            try:
                kb_repo.upsert_record(
                    kb_record_id=kb_record_id,
                    data={
                        "collection_id": cand_col.id,
                        "source_type": "rule_candidate",
                        "source_document_id": document_id,
                        "source_candidate_id": candidate.candidate_id,
                        "record_kind": "rule_candidate",
                        "active": False,
                        "review_status": candidate.review_status,
                        "embedding_status": "skipped",
                        "last_synced_at": now,
                        "metadata_json": {},
                    },
                )
                candidates_skipped += 1
            except Exception:
                candidates_skipped += 1
            continue

        if not candidate.source_excerpt and not candidate.explanation:
            candidates_skipped += 1
            continue

        kb_record_id = f"kb:candidate:{document_id}:{candidate.candidate_id}"
        qdrant_point_id = _candidate_point_id(document_id, candidate.candidate_id)
        text = candidate.explanation or candidate.source_excerpt or ""
        try:
            kb_repo.upsert_record(
                kb_record_id=kb_record_id,
                data={
                    "collection_id": cand_col.id,
                    "source_type": "rule_candidate",
                    "source_document_id": document_id,
                    "source_candidate_id": candidate.candidate_id,
                    "title": candidate.rule_id or f"Candidate #{candidate.candidate_id}",
                    "text": text[:2000],
                    "source_excerpt": candidate.source_excerpt[:500] if candidate.source_excerpt else None,
                    "record_kind": "rule_candidate",
                    "review_status": candidate.review_status,
                    "retrieval_priority": "high" if candidate.review_status in ("approved",) else "normal",
                    "active": True,
                    "embedding_status": "pending",
                    "qdrant_point_id": qdrant_point_id,
                    "last_synced_at": now,
                    "metadata_json": {
                        "rule_type": candidate.rule_type,
                        "severity": candidate.severity,
                        "confidence_score": candidate.confidence_score,
                        "is_approved": candidate.review_status in ("approved",),
                        "original_filename": doc.original_filename,
                    },
                },
            )
            postgres_records += 1
            candidates_synced += 1
        except Exception as exc:
            warnings.append(f"Candidate {candidate.candidate_id} postgres write error: {exc}")

    inventory_col = kb_repo.get_or_create_collection(
        COLLECTION_INVENTORY_DEVICES,
        "PostgreSQL inventory device facts",
        source_type="inventory",
    )
    component_col = kb_repo.get_or_create_collection(
        COLLECTION_INVENTORY_COMPONENTS,
        "PostgreSQL inventory component facts",
        source_type="inventory",
    )
    mapping_col = kb_repo.get_or_create_collection(
        COLLECTION_INVENTORY_RULE_MAPPINGS,
        "Rule-to-inventory compliance mappings derived from PostgreSQL inventory",
        source_type="inventory",
    )

    mapping_result = build_inventory_rule_mappings(candidates, db)
    warnings.extend(mapping_result.warnings)
    if mapping_result.snapshot is not None:
        inventory_snapshot_id = mapping_result.snapshot.snapshot_id
        is_mock = mapping_result.snapshot.source_type == "mock"

        for device in mapping_result.devices:
            kb_repo.upsert_record(
                kb_record_id=f"kb:inventory:device:{inventory_snapshot_id}:{device.device_id}",
                data={
                    "collection_id": inventory_col.id,
                    "source_type": "inventory",
                    "title": f"Device: {device.hostname or device.device_id}",
                    "text": (
                        f"{device.hostname or device.device_id} | {device.vendor or 'unknown vendor'} "
                        f"{device.model or ''} | {device.os_name or ''} {device.os_version or ''} | "
                        f"{device.environment or 'unknown environment'}"
                    ),
                    "record_kind": "inventory_device",
                    "retrieval_priority": "normal",
                    "active": True,
                    "embedding_status": "not_required",
                    "last_synced_at": now,
                    "metadata_json": {
                        "snapshot_id": inventory_snapshot_id,
                        "device_id": device.device_id,
                        "hostname": device.hostname,
                        "product_line": device.product_line,
                        "device_type": device.device_type,
                        "vendor": device.vendor,
                        "model": device.model,
                        "serial_number": device.serial_number,
                        "os_name": device.os_name,
                        "os_version": device.os_version,
                        "location": device.location,
                        "owner_department": device.owner_department,
                        "environment": device.environment,
                        "criticality": device.criticality,
                        "tags": device.tags_json or [],
                        "is_mock": is_mock,
                    },
                },
            )
            postgres_records += 1
            inventory_records_synced += 1

            for comp in mapping_result.components_by_device.get(device.device_id, []):
                comp_id = comp.component_instance_id or f"{device.device_id}:{comp.id}"
                kb_repo.upsert_record(
                    kb_record_id=f"kb:inventory:component:{inventory_snapshot_id}:{comp_id}",
                    data={
                        "collection_id": component_col.id,
                        "source_type": "inventory",
                        "title": f"{comp.component_name} ({comp.component_type})",
                        "text": (
                            f"{comp.component_type}: {comp.component_name} "
                            f"version {comp.version_raw or comp.value_raw or 'unknown'} "
                            f"on {device.hostname or device.device_id}"
                        ),
                        "record_kind": "inventory_component",
                        "retrieval_priority": "normal",
                        "active": True,
                        "embedding_status": "not_required",
                        "last_synced_at": now,
                        "metadata_json": {
                            "snapshot_id": inventory_snapshot_id,
                            "device_id": device.device_id,
                            "hostname": device.hostname,
                            "component_instance_id": comp.component_instance_id,
                            "component_type": comp.component_type,
                            "component_name": comp.component_name,
                            "component_family": comp.component_family,
                            "vendor": comp.vendor,
                            "version_raw": comp.version_raw,
                            "version_normalized": comp.version_normalized,
                            "version_scheme": comp.version_scheme,
                            "value_raw": comp.value_raw,
                            "value_normalized": comp.value_normalized,
                            "install_state": comp.install_state,
                            "is_mock": is_mock,
                        },
                    },
                )
                postgres_records += 1
                inventory_records_synced += 1

        for mapping in mapping_result.mappings:
            kb_repo.upsert_record(
                kb_record_id=f"kb:inventory:mapping:{mapping.snapshot_id}:{mapping.candidate_id}:{mapping.device_id}",
                data={
                    "collection_id": mapping_col.id,
                    "source_type": "inventory_mapping",
                    "source_document_id": mapping.document_id,
                    "source_candidate_id": mapping.candidate_id,
                    "title": f"{mapping.rule_id or mapping.candidate_id} -> {mapping.hostname or mapping.device_id}: {mapping.status}",
                    "text": (
                        f"Rule {mapping.rule_id or mapping.candidate_id} is {mapping.status} "
                        f"for device {mapping.hostname or mapping.device_id}."
                    ),
                    "record_kind": "inventory_rule_mapping",
                    "review_status": mapping.details.get("review_status"),
                    "retrieval_priority": "high" if mapping.status == "violates" else "normal",
                    "active": True,
                    "embedding_status": "not_required",
                    "last_synced_at": now,
                    "metadata_json": {
                        "snapshot_id": mapping.snapshot_id,
                        "device_id": mapping.device_id,
                        "hostname": mapping.hostname,
                        "rule_id": mapping.rule_id,
                        "mapping_status": mapping.status,
                        "condition_matched": mapping.condition_matched,
                        "matched_component_ids": mapping.matched_component_ids,
                        "missing_requirements": mapping.missing_requirements,
                        "details": mapping.details,
                        "is_mock": mapping.is_mock,
                    },
                },
            )
            postgres_records += 1
            mapping_records_synced += 1

    try:
        db.commit()
    except Exception as exc:
        db.rollback()
        return KBSyncResult(
            document_id=document_id,
            status="error",
            message=f"PostgreSQL KB commit failed: {exc}",
            warnings=warnings,
        )

    # ── STEP 2: Project to Qdrant (optional) ──────────────────────────────────
    if not qdrant_is_configured():
        return KBSyncResult(
            document_id=document_id,
            status="postgres_only",
            chunks_synced=chunks_synced,
            candidates_synced=candidates_synced,
            candidates_skipped=candidates_skipped,
            postgres_records=postgres_records,
            qdrant_points=0,
            inventory_snapshot_id=inventory_snapshot_id,
            inventory_records_synced=inventory_records_synced,
            mapping_records_synced=mapping_records_synced,
            warnings=warnings,
            message=(
                f"PostgreSQL: {postgres_records} records written. "
                "Qdrant not configured — set KB_ENABLED=true, QDRANT_URL, QDRANT_API_KEY to enable vector search."
            ),
        )

    try:
        client = _get_client()
    except RuntimeError as exc:
        warnings.append(f"Qdrant client error: {exc}")
        return KBSyncResult(
            document_id=document_id,
            status="postgres_only",
            postgres_records=postgres_records,
            chunks_synced=chunks_synced,
            candidates_synced=candidates_synced,
            candidates_skipped=candidates_skipped,
            qdrant_points=0,
            inventory_snapshot_id=inventory_snapshot_id,
            inventory_records_synced=inventory_records_synced,
            mapping_records_synced=mapping_records_synced,
            warnings=warnings,
            message=f"PostgreSQL: {postgres_records} records written. Qdrant unavailable: {exc}",
        )

    # Sync chunks to Qdrant
    try:
        from qdrant_client.models import PointStruct  # type: ignore[import-not-found]

        chunk_points = []
        for chunk in chunks:
            if not chunk.text:
                continue
            try:
                vector = _embed_text(chunk.text[:2000])
                point_id = _chunk_point_id(document_id, chunk.chunk_id)
                payload = {
                    "document_id": chunk.document_id,
                    "chunk_id": chunk.chunk_id,
                    "chunk_type": chunk.chunk_type,
                    "section_title": chunk.section_title,
                    "page_number": chunk.page_number,
                    "text": chunk.text[:1500],
                    "source_excerpt": chunk.source_excerpt[:500] if chunk.source_excerpt else None,
                    "rule_likelihood": chunk.rule_likelihood,
                    "llm_usage": chunk.llm_usage,
                    "semantic_zone": chunk.semantic_zone,
                    "send_to_llm": chunk.send_to_llm,
                    "quality_score": chunk.quality_score,
                    "retrieval_priority": {"high": 3, "medium": 2, "low": 1}.get(chunk.rule_likelihood or "low", 1),
                    "source_type": "document_chunk",
                    "original_filename": doc.original_filename,
                }
                chunk_points.append(PointStruct(id=point_id, vector=vector, payload=payload))
            except Exception as exc:
                warnings.append(f"Chunk {chunk.chunk_id} embed error: {exc}")

        if chunk_points:
            _ensure_collection(client, CHUNK_COLLECTION, len(chunk_points[0].vector))
            client.upsert(collection_name=CHUNK_COLLECTION, points=chunk_points)
            qdrant_points += len(chunk_points)
            # Mark embedding status in Postgres
            for chunk in chunks:
                if chunk.text:
                    kb_record_id = f"kb:chunk:{document_id}:{chunk.chunk_id}"
                    rec = kb_repo.get_record(kb_record_id)
                    if rec:
                        rec.embedding_status = "embedded"
            db.commit()
    except Exception as exc:
        warnings.append(f"Qdrant chunk sync error: {exc}")
        logger.warning("KB Qdrant chunk sync failed for %s: %s", document_id, exc)

    # Sync candidates to Qdrant
    try:
        from qdrant_client.models import PointStruct  # type: ignore[import-not-found]

        candidate_points = []
        for candidate in candidates:
            if candidate.review_status == "rejected":
                continue
            if not candidate.source_excerpt and not candidate.explanation:
                continue
            text = candidate.explanation or candidate.source_excerpt or ""
            try:
                vector = _embed_text(text[:2000])
                point_id = _candidate_point_id(document_id, candidate.candidate_id)
                payload = {
                    "document_id": candidate.document_id,
                    "candidate_id": candidate.candidate_id,
                    "rule_id": candidate.rule_id,
                    "rule_type": candidate.rule_type,
                    "severity": candidate.severity,
                    "review_status": candidate.review_status,
                    "normalization_status": candidate.normalization_status,
                    "confidence_score": candidate.confidence_score,
                    "source_excerpt": candidate.source_excerpt[:500] if candidate.source_excerpt else None,
                    "explanation": candidate.explanation[:500] if candidate.explanation else None,
                    "normalized_rule_json": candidate.normalized_rule_json,
                    "source_type": "rule_candidate",
                    "is_approved": candidate.review_status in ("approved",),
                    "original_filename": doc.original_filename,
                }
                candidate_points.append(PointStruct(id=point_id, vector=vector, payload=payload))
            except Exception as exc:
                warnings.append(f"Candidate {candidate.candidate_id} embed error: {exc}")

        if candidate_points:
            _ensure_collection(client, CANDIDATE_COLLECTION, len(candidate_points[0].vector))
            client.upsert(collection_name=CANDIDATE_COLLECTION, points=candidate_points)
            qdrant_points += len(candidate_points)
    except Exception as exc:
        warnings.append(f"Qdrant candidate sync error: {exc}")
        logger.warning("KB Qdrant candidate sync failed for %s: %s", document_id, exc)

    return KBSyncResult(
        document_id=document_id,
        status="success",
        chunks_synced=chunks_synced,
        candidates_synced=candidates_synced,
        candidates_skipped=candidates_skipped,
        postgres_records=postgres_records,
        qdrant_points=qdrant_points,
        inventory_snapshot_id=inventory_snapshot_id,
        inventory_records_synced=inventory_records_synced,
        mapping_records_synced=mapping_records_synced,
        warnings=warnings,
    )


    # Load data
    doc = DocumentRepository(db).get_document(document_id)
    if doc is None:
        return KBSyncResult(
            document_id=document_id,
            status="error",
            message=f"Document {document_id} not found.",
        )

    chunks = ChunkRepository(db).list_chunks_for_document(document_id)
    candidates = RuleCandidateRepository(db).list_by_document(document_id)

    try:
        client = _get_client()
    except RuntimeError as exc:
        return KBSyncResult(
            document_id=document_id,
            status="error",
            message=str(exc),
        )

    warnings: list[str] = []
    chunks_synced = 0
    candidates_synced = 0
    candidates_skipped = 0

    # ── Sync chunks ────────────────────────────────────────────────────────────
    try:
        from qdrant_client.models import PointStruct  # type: ignore[import-not-found]

        chunk_points = []
        for chunk in chunks:
            if not chunk.text:
                continue
            try:
                vector = _embed_text(chunk.text[:2000])
                point_id = _chunk_point_id(document_id, chunk.chunk_id)
                payload = {
                    "document_id": chunk.document_id,
                    "chunk_id": chunk.chunk_id,
                    "chunk_type": chunk.chunk_type,
                    "section_title": chunk.section_title,
                    "page_number": chunk.page_number,
                    "text": chunk.text[:1500],
                    "source_excerpt": chunk.source_excerpt[:500] if chunk.source_excerpt else None,
                    "rule_likelihood": chunk.rule_likelihood,
                    "llm_usage": chunk.llm_usage,
                    "semantic_zone": chunk.semantic_zone,
                    "send_to_llm": chunk.send_to_llm,
                    "quality_score": chunk.quality_score,
                    # Retrieval priority: high-likelihood chunks rank first
                    "retrieval_priority": {
                        "high": 3, "medium": 2, "low": 1
                    }.get(chunk.rule_likelihood or "low", 1),
                    "source_type": "document_chunk",
                    "original_filename": doc.original_filename,
                }
                chunk_points.append(PointStruct(id=point_id, vector=vector, payload=payload))
            except Exception as exc:
                warnings.append(f"Chunk {chunk.chunk_id} embed error: {exc}")

        if chunk_points:
            _ensure_collection(client, CHUNK_COLLECTION, len(chunk_points[0].vector))
            client.upsert(collection_name=CHUNK_COLLECTION, points=chunk_points)
            chunks_synced = len(chunk_points)
    except Exception as exc:
        warnings.append(f"Chunk sync error: {exc}")
        logger.warning("KB chunk sync failed for %s: %s", document_id, exc)

    # ── Sync rule candidates (exclude rejected) ────────────────────────────────
    try:
        from qdrant_client.models import PointStruct  # type: ignore[import-not-found]

        candidate_points = []
        for candidate in candidates:
            # Rejected candidates are NOT synced as active KB entries
            if candidate.review_status == "rejected":
                candidates_skipped += 1
                continue
            if not candidate.source_excerpt and not candidate.explanation:
                candidates_skipped += 1
                continue

            text = candidate.explanation or candidate.source_excerpt or ""
            try:
                vector = _embed_text(text[:2000])
                point_id = _candidate_point_id(document_id, candidate.candidate_id)
                payload = {
                    "document_id": candidate.document_id,
                    "candidate_id": candidate.candidate_id,
                    "rule_id": candidate.rule_id,
                    "rule_type": candidate.rule_type,
                    "severity": candidate.severity,
                    "review_status": candidate.review_status,
                    "normalization_status": candidate.normalization_status,
                    "confidence_score": candidate.confidence_score,
                    "source_excerpt": candidate.source_excerpt[:500] if candidate.source_excerpt else None,
                    "explanation": candidate.explanation[:500] if candidate.explanation else None,
                    "normalized_rule_json": candidate.normalized_rule_json,
                    "conditions_json": candidate.conditions_json,
                    "requirement_json": candidate.requirement_json,
                    "source_type": "rule_candidate",
                    "is_approved": candidate.review_status in ("approved", "staged"),
                    "original_filename": doc.original_filename,
                }
                candidate_points.append(PointStruct(id=point_id, vector=vector, payload=payload))
            except Exception as exc:
                warnings.append(f"Candidate {candidate.candidate_id} embed error: {exc}")

        if candidate_points:
            _ensure_collection(client, CANDIDATE_COLLECTION, len(candidate_points[0].vector))
            client.upsert(collection_name=CANDIDATE_COLLECTION, points=candidate_points)
            candidates_synced = len(candidate_points)
    except Exception as exc:
        warnings.append(f"Candidate sync error: {exc}")
        logger.warning("KB candidate sync failed for %s: %s", document_id, exc)

    return KBSyncResult(
        document_id=document_id,
        status="success",
        chunks_synced=chunks_synced,
        candidates_synced=candidates_synced,
        candidates_skipped=candidates_skipped,
        warnings=warnings,
    )
