"""
CompatIQ KG Repository
CRUD for kg_nodes, kg_relationships, and kg_sync_runs.
All upserts are idempotent (keyed on kg_node_id / kg_relationship_id).
"""
from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db.models import KGNode, KGRelationship, KGSyncRun

logger = logging.getLogger(__name__)


class KGRepository:

    def __init__(self, db: Session) -> None:
        self._db = db

    # ── Nodes ──────────────────────────────────────────────────────────────────

    def get_node(self, kg_node_id: str) -> KGNode | None:
        return self._db.query(KGNode).filter(KGNode.kg_node_id == kg_node_id).first()

    def upsert_node(self, kg_node_id: str, node_type: str, data: dict) -> KGNode:
        node = self.get_node(kg_node_id)
        if node is None:
            node = KGNode(kg_node_id=kg_node_id, node_type=node_type, **data)
            self._db.add(node)
        else:
            for key, value in data.items():
                if hasattr(node, key) and key not in {"kg_node_id", "node_type"}:
                    setattr(node, key, value)
            node.updated_at = datetime.now(UTC)
            node.last_synced_at = datetime.now(UTC)
        self._db.flush()
        return node

    def list_nodes(
        self,
        node_type: str | None = None,
        source_document_id: str | None = None,
        active_only: bool = True,
        limit: int = 200,
    ) -> list[KGNode]:
        q = self._db.query(KGNode)
        if node_type:
            q = q.filter(KGNode.node_type == node_type)
        if source_document_id:
            q = q.filter(KGNode.source_document_id == source_document_id)
        if active_only:
            q = q.filter(KGNode.active == True)  # noqa: E712
        return q.order_by(KGNode.created_at.desc()).limit(limit).all()

    def count_nodes(self, source_document_id: str | None = None) -> int:
        q = self._db.query(func.count(KGNode.id)).filter(KGNode.active == True)  # noqa: E712
        if source_document_id:
            q = q.filter(KGNode.source_document_id == source_document_id)
        return q.scalar() or 0

    # ── Relationships ──────────────────────────────────────────────────────────

    def get_relationship(self, kg_relationship_id: str) -> KGRelationship | None:
        return self._db.query(KGRelationship).filter(
            KGRelationship.kg_relationship_id == kg_relationship_id
        ).first()

    def upsert_relationship(
        self, kg_relationship_id: str, relationship_type: str, from_node_id: str, to_node_id: str, data: dict
    ) -> KGRelationship:
        rel = self.get_relationship(kg_relationship_id)
        if rel is None:
            rel = KGRelationship(
                kg_relationship_id=kg_relationship_id,
                relationship_type=relationship_type,
                from_node_id=from_node_id,
                to_node_id=to_node_id,
                **data,
            )
            self._db.add(rel)
        else:
            for key, value in data.items():
                if hasattr(rel, key) and key not in {
                    "kg_relationship_id", "relationship_type", "from_node_id", "to_node_id"
                }:
                    setattr(rel, key, value)
            rel.updated_at = datetime.now(UTC)
            rel.last_synced_at = datetime.now(UTC)
        self._db.flush()
        return rel

    def count_relationships(self, source_document_id: str | None = None) -> int:
        q = self._db.query(func.count(KGRelationship.id)).filter(KGRelationship.active == True)  # noqa: E712
        if source_document_id:
            q = q.filter(KGRelationship.source_document_id == source_document_id)
        return q.scalar() or 0

    # ── Sync Runs ──────────────────────────────────────────────────────────────

    def create_sync_run(self, document_id: str | None, sync_type: str = "full") -> KGSyncRun:
        run = KGSyncRun(
            sync_run_id=f"kg-run-{uuid.uuid4().hex[:12]}",
            document_id=document_id,
            sync_type=sync_type,
            status="running",
        )
        self._db.add(run)
        self._db.flush()
        return run

    def complete_sync_run(
        self,
        run: KGSyncRun,
        status: str,
        nodes_upserted: int = 0,
        relationships_upserted: int = 0,
        nodes_failed: int = 0,
        relationships_failed: int = 0,
        warnings: list[str] | None = None,
    ) -> KGSyncRun:
        run.status = status
        run.nodes_upserted = nodes_upserted
        run.relationships_upserted = relationships_upserted
        run.nodes_failed = nodes_failed
        run.relationships_failed = relationships_failed
        run.warnings_json = warnings or []
        run.completed_at = datetime.now(UTC)
        self._db.flush()
        return run
