"""
CompatIQ Knowledge Graph Sync Service
Syncs Document Intelligence outputs to:
  1. PostgreSQL kg_nodes / kg_relationships tables (always — source of truth)
  2. Neo4j property graph (optional — when KG_ENABLED + NEO4J credentials configured)

Design decisions (per approved plan):
- PostgreSQL is written first; Neo4j is a projection layer.
- Lazy-load Neo4j driver: only instantiate when actually called.
- Idempotent via MERGE (not CREATE) in Neo4j and upserts in Postgres.
- Rejected candidates are excluded from active KG nodes.
- Graceful not_configured if Neo4j credentials are absent — Postgres-only mode runs.
- Errors here must NOT propagate to review status updates.
"""
from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.repositories.chunk_repository import ChunkRepository
from app.repositories.document_repository import DocumentRepository
from app.repositories.kg_repository import KGRepository
from app.repositories.rule_candidate_repository import RuleCandidateRepository
from app.services.inventory_mapping_service import build_inventory_rule_mappings

logger = logging.getLogger(__name__)


# ── Result dataclass ───────────────────────────────────────────────────────────

@dataclass
class KGSyncResult:
    document_id: str
    status: str          # success | not_configured | error | postgres_only
    nodes_created: int = 0
    relationships_created: int = 0
    candidates_skipped: int = 0
    postgres_nodes: int = 0           # Nodes written to kg_nodes table
    postgres_relationships: int = 0   # Relationships written to kg_relationships table
    inventory_snapshot_id: str | None = None
    inventory_nodes: int = 0
    inventory_relationships: int = 0
    mapping_nodes: int = 0
    mapping_relationships: int = 0
    warnings: list[str] = field(default_factory=list)
    message: str = ""


# ── Configuration helpers ──────────────────────────────────────────────────────

def kg_is_configured() -> bool:
    """PostgreSQL KG is always available to the app when the API has a DB session."""
    return True


def neo4j_is_configured() -> bool:
    """Return True only when optional Neo4j projection is enabled and usable."""
    s = get_settings()
    if not (s.kg_enabled and s.neo4j_uri and s.neo4j_username and s.neo4j_password):
        return False
    # Also verify the driver package is available
    try:
        import neo4j  # type: ignore[import-not-found]  # noqa: F401
        return True
    except ImportError:
        return False


def _get_driver():
    """Lazy-load Neo4j driver — only imports and instantiates when called."""
    try:
        from neo4j import GraphDatabase  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "neo4j driver is not installed. "
            "Run: pip install -e '.[kb-kg]'"
        ) from exc
    s = get_settings()
    return GraphDatabase.driver(
        s.neo4j_uri,
        auth=(s.neo4j_username, s.neo4j_password),
    )


# ── Cypher query builders ──────────────────────────────────────────────────────

_MERGE_DOCUMENT = """
MERGE (d:Document {document_id: $document_id})
SET d.original_filename = $original_filename,
    d.source_type = $source_type,
    d.status = $status,
    d.file_size_bytes = $file_size_bytes,
    d.synced_at = datetime()
"""

_MERGE_CHUNK = """
MERGE (c:DocumentChunk {chunk_id: $chunk_id, document_id: $document_id})
SET c.chunk_type = $chunk_type,
    c.section_title = $section_title,
    c.page_number = $page_number,
    c.rule_likelihood = $rule_likelihood,
    c.semantic_zone = $semantic_zone,
    c.llm_usage = $llm_usage,
    c.text_preview = $text_preview,
    c.synced_at = datetime()
WITH c
MATCH (d:Document {document_id: $document_id})
MERGE (d)-[:HAS_CHUNK]->(c)
"""

_MERGE_CANDIDATE = """
MERGE (rc:RuleCandidate {candidate_id: $candidate_id, document_id: $document_id})
SET rc.rule_id = $rule_id,
    rc.rule_type = $rule_type,
    rc.severity = $severity,
    rc.review_status = $review_status,
    rc.normalization_status = $normalization_status,
    rc.confidence_score = $confidence_score,
    rc.source_excerpt = $source_excerpt,
    rc.conditions_summary = $conditions_summary,
    rc.requirements_summary = $requirements_summary,
    rc.synced_at = datetime()
WITH rc
MATCH (d:Document {document_id: $document_id})
MERGE (d)-[:PRODUCED_CANDIDATE]->(rc)
"""

_LINK_CANDIDATE_TO_CHUNK = """
MATCH (rc:RuleCandidate {candidate_id: $candidate_id, document_id: $document_id})
MATCH (c:DocumentChunk {chunk_id: $chunk_id, document_id: $document_id})
MERGE (rc)-[:SOURCED_FROM]->(c)
"""

_MERGE_COMPONENT_VERSION = """
MERGE (cv:ComponentVersion {
  component_type: $component_type,
  component_name: $component_name,
  operator: $operator,
  version_raw: $version_raw
})
SET cv.version_normalized = $version_normalized,
    cv.synced_at = datetime()
WITH cv
MATCH (rc:RuleCandidate {candidate_id: $candidate_id, document_id: $document_id})
MERGE (rc)-[:REQUIRES]->(cv)
"""


def _safe_json_summary(obj) -> str:
    """Compact JSON string for storing in Neo4j as a string property."""
    if obj is None:
        return ""
    try:
        return json.dumps(obj, ensure_ascii=False)[:500]
    except Exception:
        return str(obj)[:500]


def _kg_key(prefix: str, *parts: object) -> str:
    key = ":".join([prefix, *[str(part) for part in parts if part is not None]])
    if len(key) <= 190:
        return key
    digest = uuid.uuid5(uuid.NAMESPACE_URL, key).hex
    return f"{prefix}:{digest}"


# ── Main sync function ─────────────────────────────────────────────────────────

def sync_document_to_kg(document_id: str, db: Session) -> KGSyncResult:
    """
    Sync Document Intelligence data to the knowledge graph.

    Step 1: Write nodes and relationships to PostgreSQL kg_nodes / kg_relationships (always).
    Step 2: Project to Neo4j (only when KG_ENABLED + NEO4J credentials configured).

    Idempotent via upserts (Postgres) and MERGE (Neo4j).
    Rejected candidates become active=False nodes in Postgres.
    """
    # Load data
    doc = DocumentRepository(db).get_document(document_id)
    if doc is None:
        return KGSyncResult(
            document_id=document_id,
            status="error",
            message=f"Document {document_id} not found.",
        )

    chunks = ChunkRepository(db).list_chunks_for_document(document_id)
    candidates = RuleCandidateRepository(db).list_by_document(document_id)
    kg_repo = KGRepository(db)
    warnings: list[str] = []
    now = datetime.now(UTC)
    postgres_nodes = 0
    postgres_relationships = 0
    nodes_created = 0
    relationships_created = 0
    candidates_skipped = 0
    inventory_snapshot_id: str | None = None
    inventory_nodes = 0
    inventory_relationships = 0
    mapping_nodes = 0
    mapping_relationships = 0

    # ── STEP 1: Write to PostgreSQL ────────────────────────────────────────────

    # Document node
    doc_node_id = f"kg:doc:{document_id}"
    try:
        kg_repo.upsert_node(
            kg_node_id=doc_node_id,
            node_type="Document",
            data={
                "label": doc.original_filename or doc.filename,
                "source_type": "document_intelligence",
                "source_document_id": document_id,
                "active": True,
                "review_status": None,
                "last_synced_at": now,
                "properties_json": {
                    "original_filename": doc.original_filename,
                    "status": doc.status,
                    "file_size_bytes": doc.file_size_bytes,
                },
            },
        )
        postgres_nodes += 1
    except Exception as exc:
        warnings.append(f"Document node upsert failed: {exc}")

    # Chunk nodes
    for chunk in chunks:
        chunk_node_id = f"kg:chunk:{document_id}:{chunk.chunk_id}"
        try:
            kg_repo.upsert_node(
                kg_node_id=chunk_node_id,
                node_type="DocumentChunk",
                data={
                    "label": chunk.section_title or chunk.chunk_type,
                    "source_type": "document_intelligence",
                    "source_document_id": document_id,
                    "source_chunk_id": chunk.chunk_id,
                    "active": True,
                    "review_status": None,
                    "last_synced_at": now,
                    "properties_json": {
                        "chunk_type": chunk.chunk_type,
                        "page_number": chunk.page_number,
                        "rule_likelihood": chunk.rule_likelihood,
                        "semantic_zone": chunk.semantic_zone,
                    },
                },
            )
            postgres_nodes += 1
            # HAS_CHUNK relationship
            rel_id = f"kg:rel:has_chunk:{document_id}:{chunk.chunk_id}"
            kg_repo.upsert_relationship(
                kg_relationship_id=rel_id,
                relationship_type="HAS_CHUNK",
                from_node_id=doc_node_id,
                to_node_id=chunk_node_id,
                data={
                    "source_document_id": document_id,
                    "active": True,
                    "last_synced_at": now,
                    "properties_json": {},
                },
            )
            postgres_relationships += 1
        except Exception as exc:
            warnings.append(f"Chunk {chunk.chunk_id} node upsert failed: {exc}")

    # Candidate nodes
    for candidate in candidates:
        is_rejected = candidate.review_status == "rejected"
        cand_node_id = f"kg:candidate:{document_id}:{candidate.candidate_id}"
        conditions_summary = _safe_json_summary(candidate.conditions_json)
        requirements_summary = _safe_json_summary(candidate.requirement_json)

        try:
            kg_repo.upsert_node(
                kg_node_id=cand_node_id,
                node_type="RuleCandidate",
                data={
                    "label": candidate.rule_id or f"Candidate #{candidate.candidate_id}",
                    "source_type": "document_intelligence",
                    "source_document_id": document_id,
                    "source_candidate_id": candidate.candidate_id,
                    "active": not is_rejected,
                    "review_status": candidate.review_status,
                    "last_synced_at": now,
                    "properties_json": {
                        "rule_id": candidate.rule_id,
                        "rule_type": candidate.rule_type,
                        "severity": candidate.severity,
                        "confidence_score": candidate.confidence_score,
                        "normalization_status": candidate.normalization_status,
                        "conditions_summary": conditions_summary,
                        "requirements_summary": requirements_summary,
                        "source_excerpt": (candidate.source_excerpt or "")[:300],
                    },
                },
            )
            postgres_nodes += 1

            if not is_rejected:
                # PRODUCED_CANDIDATE relationship
                prod_rel_id = f"kg:rel:produced:{document_id}:{candidate.candidate_id}"
                kg_repo.upsert_relationship(
                    kg_relationship_id=prod_rel_id,
                    relationship_type="PRODUCED_CANDIDATE",
                    from_node_id=doc_node_id,
                    to_node_id=cand_node_id,
                    data={
                        "source_document_id": document_id,
                        "source_candidate_id": candidate.candidate_id,
                        "active": True,
                        "last_synced_at": now,
                        "properties_json": {},
                    },
                )
                postgres_relationships += 1

                # SOURCED_FROM relationship
                sourced_rel_id = f"kg:rel:sourced:{document_id}:{candidate.candidate_id}"
                chunk_node_id = f"kg:chunk:{document_id}:{candidate.source_chunk_id}"
                kg_repo.upsert_relationship(
                    kg_relationship_id=sourced_rel_id,
                    relationship_type="SOURCED_FROM",
                    from_node_id=cand_node_id,
                    to_node_id=chunk_node_id,
                    data={
                        "source_document_id": document_id,
                        "source_candidate_id": candidate.candidate_id,
                        "active": True,
                        "last_synced_at": now,
                        "properties_json": {},
                    },
                )
                postgres_relationships += 1

                # ComponentVersion nodes from normalized requirements
                req_json = candidate.requirement_json
                req_list = req_json if isinstance(req_json, list) else ([req_json] if req_json else [])
                for req_idx, req in enumerate(req_list):
                    if not isinstance(req, dict):
                        continue
                    version_raw = req.get("version_raw") or req.get("value_raw")
                    if not version_raw:
                        continue  # Skip null-version nodes (prevents Neo4j SemanticError)
                    comp_name = req.get("component_name", "")
                    comp_type = req.get("component_type", "")
                    operator = req.get("operator", "==")
                    cv_node_id = f"kg:cv:{comp_type}:{comp_name}:{operator}:{version_raw}"
                    try:
                        kg_repo.upsert_node(
                            kg_node_id=cv_node_id,
                            node_type="ComponentVersion",
                            data={
                                "label": f"{comp_name} {operator} {version_raw}",
                                "source_type": "document_intelligence",
                                "source_document_id": document_id,
                                "source_candidate_id": candidate.candidate_id,
                                "active": True,
                                "review_status": None,
                                "last_synced_at": now,
                                "properties_json": {
                                    "component_type": comp_type,
                                    "component_name": comp_name,
                                    "operator": operator,
                                    "version_raw": version_raw,
                                    "version_normalized": req.get("version_normalized"),
                                },
                            },
                        )
                        postgres_nodes += 1
                        req_rel_id = f"kg:rel:requires:{document_id}:{candidate.candidate_id}:{req_idx}"
                        kg_repo.upsert_relationship(
                            kg_relationship_id=req_rel_id,
                            relationship_type="REQUIRES",
                            from_node_id=cand_node_id,
                            to_node_id=cv_node_id,
                            data={
                                "source_document_id": document_id,
                                "source_candidate_id": candidate.candidate_id,
                                "active": True,
                                "last_synced_at": now,
                                "properties_json": {"operator": operator},
                            },
                        )
                        postgres_relationships += 1
                    except Exception as exc:
                        warnings.append(f"ComponentVersion node for candidate {candidate.candidate_id} req #{req_idx} failed: {exc}")
            else:
                candidates_skipped += 1

        except Exception as exc:
            warnings.append(f"Candidate {candidate.candidate_id} KG node upsert failed: {exc}")

    mapping_result = build_inventory_rule_mappings(candidates, db)
    warnings.extend(mapping_result.warnings)
    if mapping_result.snapshot is not None:
        inventory_snapshot_id = mapping_result.snapshot.snapshot_id
        is_mock = mapping_result.snapshot.source_type == "mock"
        snapshot_node_id = _kg_key("kg:inventory_snapshot", inventory_snapshot_id)
        try:
            kg_repo.upsert_node(
                kg_node_id=snapshot_node_id,
                node_type="InventorySnapshot",
                data={
                    "label": mapping_result.snapshot.name,
                    "source_type": "inventory",
                    "active": True,
                    "last_synced_at": now,
                    "properties_json": {
                        "snapshot_id": inventory_snapshot_id,
                        "source_type": mapping_result.snapshot.source_type,
                        "source_filename": mapping_result.snapshot.source_filename,
                        "is_active": mapping_result.snapshot.is_active,
                        "is_mock": is_mock,
                    },
                },
            )
            postgres_nodes += 1
            inventory_nodes += 1
        except Exception as exc:
            warnings.append(f"Inventory snapshot node upsert failed: {exc}")

        for device in mapping_result.devices:
            device_node_id = _kg_key("kg:device", device.device_id)
            try:
                kg_repo.upsert_node(
                    kg_node_id=device_node_id,
                    node_type="InventoryDevice",
                    data={
                        "label": device.hostname or device.device_id,
                        "source_type": "inventory",
                        "active": True,
                        "last_synced_at": now,
                        "properties_json": {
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
                postgres_nodes += 1
                inventory_nodes += 1

                kg_repo.upsert_relationship(
                    kg_relationship_id=_kg_key("kg:rel:inventory_has_device", inventory_snapshot_id, device.device_id),
                    relationship_type="INVENTORY_HAS_DEVICE",
                    from_node_id=snapshot_node_id,
                    to_node_id=device_node_id,
                    data={
                        "active": True,
                        "last_synced_at": now,
                        "properties_json": {"snapshot_id": inventory_snapshot_id},
                    },
                )
                postgres_relationships += 1
                inventory_relationships += 1
            except Exception as exc:
                warnings.append(f"Inventory device node upsert failed for {device.device_id}: {exc}")
                continue

            for comp in mapping_result.components_by_device.get(device.device_id, []):
                comp_id = comp.component_instance_id or f"{device.device_id}:{comp.id}"
                comp_node_id = _kg_key("kg:inventory_component", comp_id)
                try:
                    kg_repo.upsert_node(
                        kg_node_id=comp_node_id,
                        node_type="InventoryComponent",
                        data={
                            "label": comp.component_name,
                            "source_type": "inventory",
                            "active": True,
                            "last_synced_at": now,
                            "properties_json": {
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
                    postgres_nodes += 1
                    inventory_nodes += 1

                    kg_repo.upsert_relationship(
                        kg_relationship_id=_kg_key("kg:rel:has_component", device.device_id, comp_id),
                        relationship_type="HAS_COMPONENT",
                        from_node_id=device_node_id,
                        to_node_id=comp_node_id,
                        data={
                            "active": True,
                            "last_synced_at": now,
                            "properties_json": {
                                "snapshot_id": inventory_snapshot_id,
                                "component_type": comp.component_type,
                            },
                        },
                    )
                    postgres_relationships += 1
                    inventory_relationships += 1
                except Exception as exc:
                    warnings.append(f"Inventory component node upsert failed for {comp_id}: {exc}")

        for mapping in mapping_result.mappings:
            finding_node_id = _kg_key("kg:compliance_finding", mapping.snapshot_id, mapping.candidate_id, mapping.device_id)
            device_node_id = _kg_key("kg:device", mapping.device_id)
            cand_node_id = f"kg:candidate:{mapping.document_id}:{mapping.candidate_id}"
            try:
                kg_repo.upsert_node(
                    kg_node_id=finding_node_id,
                    node_type="ComplianceFinding",
                    data={
                        "label": f"{mapping.rule_id or mapping.candidate_id}: {mapping.status}",
                        "source_type": "inventory_mapping",
                        "source_document_id": mapping.document_id,
                        "source_candidate_id": mapping.candidate_id,
                        "active": True,
                        "review_status": mapping.details.get("review_status"),
                        "last_synced_at": now,
                        "properties_json": {
                            "snapshot_id": mapping.snapshot_id,
                            "device_id": mapping.device_id,
                            "hostname": mapping.hostname,
                            "rule_id": mapping.rule_id,
                            "status": mapping.status,
                            "condition_matched": mapping.condition_matched,
                            "matched_component_ids": mapping.matched_component_ids,
                            "missing_requirements": mapping.missing_requirements,
                            "details": mapping.details,
                            "is_mock": mapping.is_mock,
                        },
                    },
                )
                postgres_nodes += 1
                mapping_nodes += 1

                for rel_type, from_id, to_id in [
                    ("HAS_FINDING", device_node_id, finding_node_id),
                    ("EVALUATES_RULE", finding_node_id, cand_node_id),
                    ("APPLIES_TO_DEVICE", cand_node_id, device_node_id),
                ]:
                    kg_repo.upsert_relationship(
                        kg_relationship_id=_kg_key("kg:rel", rel_type.lower(), mapping.snapshot_id, mapping.candidate_id, mapping.device_id),
                        relationship_type=rel_type,
                        from_node_id=from_id,
                        to_node_id=to_id,
                        data={
                            "source_document_id": mapping.document_id,
                            "source_candidate_id": mapping.candidate_id,
                            "active": True,
                            "last_synced_at": now,
                            "properties_json": {
                                "snapshot_id": mapping.snapshot_id,
                                "device_id": mapping.device_id,
                                "status": mapping.status,
                            },
                        },
                    )
                    postgres_relationships += 1
                    mapping_relationships += 1

                for comp_id in mapping.matched_component_ids:
                    kg_repo.upsert_relationship(
                        kg_relationship_id=_kg_key("kg:rel:finding_observed_component", mapping.snapshot_id, mapping.candidate_id, mapping.device_id, comp_id),
                        relationship_type="OBSERVED_COMPONENT",
                        from_node_id=finding_node_id,
                        to_node_id=_kg_key("kg:inventory_component", comp_id),
                        data={
                            "source_document_id": mapping.document_id,
                            "source_candidate_id": mapping.candidate_id,
                            "active": True,
                            "last_synced_at": now,
                            "properties_json": {
                                "snapshot_id": mapping.snapshot_id,
                                "device_id": mapping.device_id,
                                "status": mapping.status,
                            },
                        },
                    )
                    postgres_relationships += 1
                    mapping_relationships += 1
            except Exception as exc:
                warnings.append(
                    f"Inventory mapping node upsert failed for candidate {mapping.candidate_id} device {mapping.device_id}: {exc}"
                )

    try:
        db.commit()
    except Exception as exc:
        db.rollback()
        return KGSyncResult(
            document_id=document_id,
            status="error",
            message=f"PostgreSQL KG commit failed: {exc}",
            postgres_nodes=postgres_nodes,
            postgres_relationships=postgres_relationships,
            warnings=warnings,
        )

    # ── STEP 2: Project to Neo4j (optional) ──────────────────────────────────
    if not neo4j_is_configured():
        return KGSyncResult(
            document_id=document_id,
            status="postgres_only",
            postgres_nodes=postgres_nodes,
            postgres_relationships=postgres_relationships,
            nodes_created=postgres_nodes,
            relationships_created=postgres_relationships,
            candidates_skipped=candidates_skipped,
            inventory_snapshot_id=inventory_snapshot_id,
            inventory_nodes=inventory_nodes,
            inventory_relationships=inventory_relationships,
            mapping_nodes=mapping_nodes,
            mapping_relationships=mapping_relationships,
            warnings=warnings,
            message=(
                f"PostgreSQL: {postgres_nodes} nodes, {postgres_relationships} relationships written. "
                "Neo4j not configured — set KG_ENABLED=true, NEO4J_URI, NEO4J_USERNAME, NEO4J_PASSWORD to enable graph projection."
            ),
        )

    try:
        driver = _get_driver()
    except RuntimeError as exc:
        warnings.append(f"Neo4j driver error: {exc}")
        return KGSyncResult(
            document_id=document_id,
            status="postgres_only",
            postgres_nodes=postgres_nodes,
            postgres_relationships=postgres_relationships,
            nodes_created=postgres_nodes,
            relationships_created=postgres_relationships,
            candidates_skipped=candidates_skipped,
            inventory_snapshot_id=inventory_snapshot_id,
            inventory_nodes=inventory_nodes,
            inventory_relationships=inventory_relationships,
            mapping_nodes=mapping_nodes,
            mapping_relationships=mapping_relationships,
            warnings=warnings,
            message=f"PostgreSQL: {postgres_nodes} nodes written. Neo4j unavailable: {exc}",
        )

    nodes_created = postgres_nodes   # base from Postgres write
    relationships_created = postgres_relationships
    s = get_settings()

    try:
        with driver.session(database=s.neo4j_database) as neo_session:

            # ── Document node ────────────────────────────────────────────────
            neo_session.run(_MERGE_DOCUMENT, {
                "document_id": doc.document_id,
                "original_filename": doc.original_filename or doc.filename,
                "source_type": doc.source_type,
                "status": doc.status,
                "file_size_bytes": doc.file_size_bytes,
            })

            # ── Chunk nodes + HAS_CHUNK relationships ────────────────────────
            for chunk in chunks:
                try:
                    neo_session.run(_MERGE_CHUNK, {
                        "chunk_id": chunk.chunk_id,
                        "document_id": chunk.document_id,
                        "chunk_type": chunk.chunk_type,
                        "section_title": chunk.section_title or "",
                        "page_number": chunk.page_number,
                        "rule_likelihood": chunk.rule_likelihood,
                        "semantic_zone": chunk.semantic_zone or "",
                        "llm_usage": chunk.llm_usage or "",
                        "text_preview": (chunk.text or "")[:300],
                    })
                except Exception as exc:
                    warnings.append(f"Chunk {chunk.chunk_id} KG error: {exc}")

            # ── Candidate nodes + relationships ──────────────────────────────
            for candidate in candidates:
                if candidate.review_status == "rejected":
                    continue

                try:
                    neo_session.run(_MERGE_CANDIDATE, {
                        "candidate_id": candidate.candidate_id,
                        "document_id": candidate.document_id,
                        "rule_id": candidate.rule_id or "",
                        "rule_type": candidate.rule_type or "",
                        "severity": candidate.severity or "",
                        "review_status": candidate.review_status,
                        "normalization_status": candidate.normalization_status,
                        "confidence_score": candidate.confidence_score or 0.0,
                        "source_excerpt": (candidate.source_excerpt or "")[:400],
                        "conditions_summary": _safe_json_summary(candidate.conditions_json),
                        "requirements_summary": _safe_json_summary(candidate.requirement_json),
                    })

                    if candidate.source_chunk_id:
                        neo_session.run(_LINK_CANDIDATE_TO_CHUNK, {
                            "candidate_id": candidate.candidate_id,
                            "document_id": candidate.document_id,
                            "chunk_id": candidate.source_chunk_id,
                        })

                    # REQUIRES component versions from normalized rule JSON
                    if candidate.normalized_rule_json and isinstance(candidate.normalized_rule_json, dict):
                        requirements = candidate.normalized_rule_json.get("requirements", []) or []
                        for req in requirements:
                            if not isinstance(req, dict):
                                continue
                            comp_type = req.get("component_type", "")
                            comp_name = req.get("component_name", "")
                            if not (comp_type or comp_name):
                                continue
                            version_raw = req.get("version_raw") or ""
                            if not version_raw:
                                warnings.append(
                                    f"Candidate {candidate.candidate_id}: requirement "
                                    f"for '{comp_name}' has no version_raw — "
                                    f"skipping ComponentVersion Neo4j sync."
                                )
                                continue
                            try:
                                neo_session.run(_MERGE_COMPONENT_VERSION, {
                                    "candidate_id": candidate.candidate_id,
                                    "document_id": candidate.document_id,
                                    "component_type": comp_type,
                                    "component_name": comp_name,
                                    "operator": req.get("operator", "") or "",
                                    "version_raw": version_raw,
                                    "version_normalized": req.get("version_normalized", "") or "",
                                })
                            except Exception as exc:
                                warnings.append(
                                    f"ComponentVersion Neo4j sync for candidate {candidate.candidate_id}: {exc}"
                                )

                except Exception as exc:
                    warnings.append(f"Candidate {candidate.candidate_id} Neo4j KG error: {exc}")

    except Exception as exc:
        logger.error("Neo4j KG projection failed for %s: %s", document_id, exc)
        warnings.append(f"Neo4j projection error: {exc}")
        return KGSyncResult(
            document_id=document_id,
            status="postgres_only",
            postgres_nodes=postgres_nodes,
            postgres_relationships=postgres_relationships,
            nodes_created=postgres_nodes,
            relationships_created=postgres_relationships,
            candidates_skipped=candidates_skipped,
            inventory_snapshot_id=inventory_snapshot_id,
            inventory_nodes=inventory_nodes,
            inventory_relationships=inventory_relationships,
            mapping_nodes=mapping_nodes,
            mapping_relationships=mapping_relationships,
            warnings=warnings,
            message=f"PostgreSQL KG written. Neo4j projection failed: {exc}",
        )
    finally:
        driver.close()

    return KGSyncResult(
        document_id=document_id,
        status="success",
        postgres_nodes=postgres_nodes,
        postgres_relationships=postgres_relationships,
        nodes_created=nodes_created,
        relationships_created=relationships_created,
        candidates_skipped=candidates_skipped,
        inventory_snapshot_id=inventory_snapshot_id,
        inventory_nodes=inventory_nodes,
        inventory_relationships=inventory_relationships,
        mapping_nodes=mapping_nodes,
        mapping_relationships=mapping_relationships,
        warnings=warnings,
    )
