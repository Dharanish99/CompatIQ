"""
CompatIQ KB Repository
CRUD for kb_collections, kb_records, and kb_sync_runs.
All record upserts are idempotent (keyed on kb_record_id).
"""
from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db.models import KBCollection, KBRecord, KBSyncRun

logger = logging.getLogger(__name__)

# Default collection names
COLLECTION_CHUNKS = "di_document_chunks"
COLLECTION_CANDIDATES = "di_rule_candidates"
COLLECTION_INVENTORY_DEVICES = "inventory_devices"
COLLECTION_INVENTORY_COMPONENTS = "inventory_components"
COLLECTION_INVENTORY_RULE_MAPPINGS = "inventory_rule_mappings"


class KBRepository:

    def __init__(self, db: Session) -> None:
        self._db = db

    # ── Collections ────────────────────────────────────────────────────────────

    def get_or_create_collection(
        self,
        collection_name: str,
        description: str = "",
        source_type: str = "document_intelligence",
        metadata_json: dict | None = None,
    ) -> KBCollection:
        col = self._db.query(KBCollection).filter(
            KBCollection.collection_name == collection_name
        ).first()
        if col is None:
            col = KBCollection(
                collection_name=collection_name,
                description=description,
                source_type=source_type,
                metadata_json=metadata_json or {},
            )
            self._db.add(col)
            self._db.flush()
        return col

    # ── Records ────────────────────────────────────────────────────────────────

    def get_record(self, kb_record_id: str) -> KBRecord | None:
        return self._db.query(KBRecord).filter(
            KBRecord.kb_record_id == kb_record_id
        ).first()

    def upsert_record(self, kb_record_id: str, data: dict) -> KBRecord:
        record = self.get_record(kb_record_id)
        if record is None:
            record = KBRecord(kb_record_id=kb_record_id, **data)
            self._db.add(record)
        else:
            for key, value in data.items():
                if hasattr(record, key) and key != "kb_record_id":
                    setattr(record, key, value)
            record.updated_at = datetime.now(UTC)
            record.last_synced_at = datetime.now(UTC)
        self._db.flush()
        return record

    def list_records(
        self,
        source_document_id: str | None = None,
        collection_id: int | None = None,
        record_kind: str | None = None,
        active_only: bool = True,
        limit: int = 100,
    ) -> list[KBRecord]:
        q = self._db.query(KBRecord)
        if source_document_id:
            q = q.filter(KBRecord.source_document_id == source_document_id)
        if collection_id:
            q = q.filter(KBRecord.collection_id == collection_id)
        if record_kind:
            q = q.filter(KBRecord.record_kind == record_kind)
        if active_only:
            q = q.filter(KBRecord.active == True)  # noqa: E712
        return q.order_by(KBRecord.created_at.desc()).limit(limit).all()

    def search_records(self, query: str, limit: int = 20) -> list[KBRecord]:
        """Keyword text search across title and text."""
        q_lower = f"%{query.lower()}%"
        return self._db.query(KBRecord).filter(
            KBRecord.active == True,  # noqa: E712
            (KBRecord.title.ilike(q_lower) | KBRecord.text.ilike(q_lower) | KBRecord.source_excerpt.ilike(q_lower)),
        ).limit(limit).all()

    def count_records(self, source_document_id: str | None = None) -> int:
        q = self._db.query(func.count(KBRecord.id)).filter(KBRecord.active == True)  # noqa: E712
        if source_document_id:
            q = q.filter(KBRecord.source_document_id == source_document_id)
        return q.scalar() or 0

    def deactivate_records_for_document(self, document_id: str) -> int:
        """Mark all records for a document inactive (soft delete before re-sync)."""
        updated = self._db.query(KBRecord).filter(
            KBRecord.source_document_id == document_id
        ).update({"active": False, "updated_at": datetime.now(UTC)})
        self._db.flush()
        return updated

    # ── Sync Runs ──────────────────────────────────────────────────────────────

    def create_sync_run(self, document_id: str | None, sync_type: str = "full") -> KBSyncRun:
        run = KBSyncRun(
            sync_run_id=f"kb-run-{uuid.uuid4().hex[:12]}",
            document_id=document_id,
            sync_type=sync_type,
            status="running",
        )
        self._db.add(run)
        self._db.flush()
        return run

    def complete_sync_run(
        self,
        run: KBSyncRun,
        status: str,
        records_upserted: int = 0,
        records_failed: int = 0,
        warnings: list[str] | None = None,
    ) -> KBSyncRun:
        run.status = status
        run.records_upserted = records_upserted
        run.records_failed = records_failed
        run.warnings_json = warnings or []
        run.completed_at = datetime.now(UTC)
        self._db.flush()
        return run
