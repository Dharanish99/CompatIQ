"""
CompatIQ Knowledge Map API
Summarizes what CompatIQ learned from a document after processing + sync.

Endpoints:
    GET /api/documents/{document_id}/knowledge-map
    GET /api/documents/{document_id}/relationship-paths

Both endpoints use PostgreSQL as the source of truth.
Neither requires Neo4j or Qdrant to be configured.
"""
from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.errors import AppError, ErrorResponse
from app.db.models import (
    Document, KGNode, KGRelationship, KBRecord, KBSyncRun, KGSyncRun,
    InventorySnapshot, RuleCandidate, DocumentChunk,
)
from app.db.session import get_db
from app.repositories.document_repository import DocumentRepository
from app.repositories.rule_candidate_repository import RuleCandidateRepository
from app.repositories.chunk_repository import ChunkRepository
from app.repositories.kb_repository import KBRepository
from app.repositories.kg_repository import KGRepository
from app.repositories.inventory_repository import InventoryRepository
from app.services.compliance_repository import ComplianceRepository, scan_payload

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/documents", tags=["Knowledge Map"])

ERROR_RESPONSES = {
    404: {"model": ErrorResponse},
}


def _doc_not_found(document_id: str) -> AppError:
    return AppError(
        code="document_not_found",
        message="Document was not found.",
        status_code=404,
        details={"document_id": document_id},
    )


# ── Helper: extract product lines / applies_to from normalized rule JSON ────────

def _extract_applies_to(candidate: RuleCandidate) -> list[str]:
    """Pull applies_to list from normalized_rule_json or raw_llm_output_json."""
    for field in (candidate.normalized_rule_json, candidate.raw_llm_output_json):
        if not field:
            continue
        if isinstance(field, str):
            try:
                field = json.loads(field)
            except Exception:
                continue
        if isinstance(field, dict):
            val = field.get("applies_to") or field.get("product_lines") or []
            if isinstance(val, str) and val:
                return [val]
            if isinstance(val, list):
                return [v for v in val if v]
    return []


def _extract_requirement(candidate: RuleCandidate) -> str | None:
    """Pull requirement text from normalized_rule_json."""
    nr = candidate.normalized_rule_json
    if not nr:
        return candidate.explanation
    if isinstance(nr, str):
        try:
            nr = json.loads(nr)
        except Exception:
            return candidate.explanation
    if isinstance(nr, dict):
        r = nr.get("requirement") or nr.get("requirements_summary") or nr.get("condition") or ""
        return str(r)[:300] if r else candidate.explanation
    return candidate.explanation


def _readiness_status(
    has_chunks: bool,
    has_candidates: bool,
    kb_count: int,
    kg_count: int,
    has_inventory: bool,
) -> str:
    if has_chunks and has_candidates and kb_count > 0:
        return "ready_for_reasoning"
    if has_chunks and has_candidates:
        return "partial_ready"
    if has_chunks:
        return "evidence_only"
    return "not_ready"


# ── GET /api/documents/{document_id}/knowledge-map ─────────────────────────────

@router.get(
    "/{document_id}/knowledge-map",
    summary="Document Knowledge Map",
    description=(
        "Returns a structured summary of what CompatIQ learned from this document: "
        "supported systems, key components, requirements, unsupported configs, "
        "relationship paths, and assistant readiness. "
        "Uses PostgreSQL only — does not require Neo4j or Qdrant."
    ),
)
def get_knowledge_map(
    document_id: str,
    db: Session = Depends(get_db),
) -> dict:
    doc_repo = DocumentRepository(db)
    document = doc_repo.get_document(document_id)
    if document is None:
        raise _doc_not_found(document_id)

    candidates = RuleCandidateRepository(db).list_by_document(document_id)
    chunks = ChunkRepository(db).list_chunks_for_document(document_id)
    kb_repo = KBRepository(db)
    kg_repo = KGRepository(db)

    kb_count = kb_repo.count_records(source_document_id=document_id)
    kg_nodes = kg_repo.list_nodes(source_document_id=document_id, active_only=True, limit=200)
    kg_rels = db.query(KGRelationship).filter(
        KGRelationship.source_document_id == document_id,
        KGRelationship.active == True,  # noqa: E712
    ).all()

    # Active inventory
    inv_snapshot = db.query(InventorySnapshot).filter(
        InventorySnapshot.is_active == True  # noqa: E712
    ).first()
    has_inventory = inv_snapshot is not None

    # Last KB and KG sync
    last_kb = db.query(KBSyncRun).filter(
        KBSyncRun.document_id == document_id,
        KBSyncRun.status == "completed",
    ).order_by(KBSyncRun.completed_at.desc()).first()

    last_kg = db.query(KGSyncRun).filter(
        KGSyncRun.document_id == document_id,
        KGSyncRun.status == "completed",
    ).order_by(KGSyncRun.completed_at.desc()).first()

    # ── Build supported systems ──────────────────────────────────────────────
    supported_systems: list[dict] = []
    seen_systems: set[str] = set()

    for candidate in candidates:
        if candidate.review_status == "rejected":
            continue
        applies = _extract_applies_to(candidate)
        for system in applies:
            if system in seen_systems:
                continue
            seen_systems.add(system)
            supported_systems.append({
                "name": system,
                "source": "rule_candidate",
                "source_page": None,
                "evidence_excerpt": (candidate.source_excerpt or "")[:200],
                "related_rules": [candidate.rule_id] if candidate.rule_id else [],
                "review_status": candidate.review_status,
            })

    # Also check KG nodes for ProductLine type
    for node in kg_nodes:
        if node.node_type == "ProductLine":
            name = node.label or (node.properties_json or {}).get("name", "")
            if name and name not in seen_systems:
                seen_systems.add(name)
                supported_systems.append({
                    "name": name,
                    "source": "knowledge_graph",
                    "source_page": None,
                    "evidence_excerpt": "",
                    "related_rules": [],
                    "review_status": node.review_status,
                })

    # ── Build key components ─────────────────────────────────────────────────
    key_components: list[dict] = []
    seen_components: set[str] = set()

    for node in kg_nodes:
        if node.node_type == "ComponentVersion":
            props = node.properties_json or {}
            name = props.get("component_name") or node.label or ""
            version = props.get("version_raw") or props.get("operator", "")
            key = f"{name}:{version}"
            if key in seen_components or not name:
                continue
            seen_components.add(key)
            # Find related rule via relationships
            related_rules = []
            for rel in kg_rels:
                if rel.to_node_id == node.kg_node_id and rel.relationship_type == "REQUIRES":
                    from_node = next((n for n in kg_nodes if n.kg_node_id == rel.from_node_id), None)
                    if from_node:
                        rule_id = (from_node.properties_json or {}).get("rule_id") or from_node.label
                        if rule_id:
                            related_rules.append(rule_id)
            key_components.append({
                "component_type": props.get("component_type", "component"),
                "component_name": name,
                "required_version": f"{props.get('operator', '>=')} {version}".strip() if version else None,
                "related_rules": related_rules[:3],
                "source_page": None,
            })

    # ── Build requirements ───────────────────────────────────────────────────
    requirements: list[dict] = []
    for candidate in candidates:
        if candidate.review_status == "rejected":
            continue
        req_text = _extract_requirement(candidate)
        if not req_text:
            continue
        requirements.append({
            "rule_id": candidate.rule_id or f"Candidate #{candidate.candidate_id}",
            "summary": req_text[:300],
            "applies_to": _extract_applies_to(candidate),
            "requires": [],  # populated from KG if available
            "source_page": None,
            "review_status": candidate.review_status,
        })

    # Enrich requirements with KG REQUIRES targets
    node_by_id = {n.kg_node_id: n for n in kg_nodes}
    for req in requirements:
        rule_id = req["rule_id"]
        rule_node = next(
            (n for n in kg_nodes if (n.properties_json or {}).get("rule_id") == rule_id
             or n.label == rule_id),
            None,
        )
        if rule_node:
            for rel in kg_rels:
                if rel.from_node_id == rule_node.kg_node_id and rel.relationship_type == "REQUIRES":
                    target = node_by_id.get(rel.to_node_id)
                    if target:
                        label = target.label or (target.properties_json or {}).get("component_name", "")
                        if label:
                            req["requires"].append(label)

    # ── Unsupported configurations ───────────────────────────────────────────
    unsupported_configs: list[dict] = []
    for candidate in candidates:
        if candidate.review_status == "rejected":
            continue
        is_unsup = (
            "unsup" in (candidate.rule_id or "").lower()
            or "unsupport" in (candidate.rule_type or "").lower()
            or "unsupport" in (candidate.source_excerpt or "").lower()
        )
        if is_unsup:
            unsupported_configs.append({
                "name": candidate.rule_id or f"Candidate #{candidate.candidate_id}",
                "reason": (candidate.explanation or candidate.source_excerpt or "")[:200],
                "related_rules": [candidate.rule_id] if candidate.rule_id else [],
                "source_page": None,
            })

    # ── Relationship paths ───────────────────────────────────────────────────
    relationship_paths = _build_relationship_paths(
        document_id=document_id,
        document_name=document.original_filename or document.filename,
        kg_nodes=kg_nodes,
        kg_rels=kg_rels,
        candidates=candidates,
    )

    # ── Inventory matches preview ────────────────────────────────────────────
    inventory_matches: list[dict] = []
    if has_inventory and requirements:
        inventory_matches.append({
            "interpretation": (
                "Inventory is available. To see which devices match these requirements, "
                "use the assistant: 'Which devices have [component]?'"
            ),
            "availability": "available",
        })

    latest_scan = ComplianceRepository(db).latest_scan(document_id=document_id)
    compliance_overlay = scan_payload(latest_scan) if latest_scan else None

    # ── Readiness ────────────────────────────────────────────────────────────
    readiness = {
        "document_evidence": bool(chunks),
        "rules_extracted": bool(candidates),
        "search_index": kb_count > 0,
        "relationship_graph": len(kg_nodes) > 0,
        "inventory": has_inventory,
        "compliance_engine": True,
        "compliance_scan": bool(latest_scan),
        "assistant_ready": bool(chunks) and bool(candidates),
    }

    overall_status = _readiness_status(
        has_chunks=bool(chunks),
        has_candidates=bool(candidates),
        kb_count=kb_count,
        kg_count=len(kg_nodes),
        has_inventory=has_inventory,
    )

    # ── Suggested assistant questions ────────────────────────────────────────
    suggested_questions = _build_suggested_questions(
        supported_systems=supported_systems,
        requirements=requirements,
        candidates=candidates,
    )

    limitations: list[str] = []
    if latest_scan:
        limitations.append(
            f"Latest advisory compliance scan is available: {latest_scan.scan_id} "
            f"({latest_scan.decision_status}). Results are advisory, not production certification."
        )
    else:
        limitations.append(
            "Compliance scan engine is connected, but no advisory scan has been run for this document yet. "
            "Run Compatibility Scan to add device-level verdicts."
        )
    if not candidates:
        limitations.append("No rule candidates have been extracted yet. Run the pipeline first.")
    if not kg_nodes:
        limitations.append("Relationship Graph has no nodes for this document. Run KB/KG sync.")

    return {
        "document_id": document_id,
        "document_name": document.original_filename or document.filename,
        "status": overall_status,
        "supported_systems": supported_systems,
        "key_components": key_components,
        "requirements": requirements,
        "unsupported_configurations": unsupported_configs,
        "relationship_paths": relationship_paths,
        "inventory_matches": inventory_matches,
        "compliance_overlay": compliance_overlay,
        "readiness": readiness,
        "counts": {
            "supported_systems": len(supported_systems),
            "key_components": len(key_components),
            "requirements": len(requirements),
            "unsupported_configurations": len(unsupported_configs),
            "relationship_paths": len(relationship_paths),
            "kb_records": kb_count,
            "kg_nodes": len(kg_nodes),
            "kg_relationships": len(kg_rels),
        },
        "last_kb_sync": last_kb.completed_at.isoformat() if last_kb and last_kb.completed_at else None,
        "last_kg_sync": last_kg.completed_at.isoformat() if last_kg and last_kg.completed_at else None,
        "limitations": limitations,
        "suggested_questions": suggested_questions,
    }


# ── GET /api/documents/{document_id}/relationship-paths ────────────────────────

@router.get(
    "/{document_id}/relationship-paths",
    summary="Document Relationship Paths",
    description=(
        "Returns graph relationship paths from the PostgreSQL KG mirror. "
        "If the graph is available but has no matching paths, returns an empty list "
        "with a descriptive warning — does not mark KG as unavailable."
    ),
)
def get_relationship_paths(
    document_id: str,
    rule_id: str | None = Query(default=None),
    component: str | None = Query(default=None),
    product_line: str | None = Query(default=None),
    limit: int = Query(default=20, le=50),
    db: Session = Depends(get_db),
) -> dict:
    if DocumentRepository(db).get_document(document_id) is None:
        raise _doc_not_found(document_id)

    kg_repo = KGRepository(db)
    kg_nodes = kg_repo.list_nodes(source_document_id=document_id, active_only=True, limit=500)
    kg_rels = db.query(KGRelationship).filter(
        KGRelationship.source_document_id == document_id,
        KGRelationship.active == True,  # noqa: E712
    ).all()

    if not kg_nodes:
        return {
            "document_id": document_id,
            "paths": [],
            "warnings": [
                "Relationship Graph has no nodes for this document. "
                "Run KB/KG sync first to build graph paths."
            ],
        }

    document = DocumentRepository(db).get_document(document_id)
    doc_name = document.original_filename if document else document_id

    candidates = RuleCandidateRepository(db).list_by_document(document_id)

    # Apply filters
    filtered_candidates = candidates
    if rule_id:
        filtered_candidates = [c for c in candidates if c.rule_id and rule_id.lower() in c.rule_id.lower()]
    if component:
        comp_lower = component.lower()
        filtered_candidates = [
            c for c in filtered_candidates
            if comp_lower in (c.source_excerpt or "").lower()
            or comp_lower in str(c.normalized_rule_json or {}).lower()
        ]

    paths = _build_relationship_paths(
        document_id=document_id,
        document_name=doc_name,
        kg_nodes=kg_nodes,
        kg_rels=kg_rels,
        candidates=filtered_candidates,
    )

    warnings: list[str] = []
    if not paths and kg_nodes:
        warnings.append(
            "Relationship Graph is available and synced, "
            "but no matching paths were found for the given filters."
        )

    return {
        "document_id": document_id,
        "paths": paths[:limit],
        "warnings": warnings,
    }


# ── Internal: build relationship paths ─────────────────────────────────────────

def _build_relationship_paths(
    document_id: str,
    document_name: str,
    kg_nodes: list[KGNode],
    kg_rels: list[KGRelationship],
    candidates: list[RuleCandidate],
) -> list[dict]:
    """Walk KG nodes/relationships and construct readable path objects."""
    node_by_id = {n.kg_node_id: n for n in kg_nodes}
    paths: list[dict] = []
    seen_rules: set[str] = set()

    # Find RuleCandidate nodes
    rc_nodes = [n for n in kg_nodes if n.node_type == "RuleCandidate"]

    for rc_node in rc_nodes:
        props = rc_node.properties_json or {}
        rule_id = props.get("rule_id") or rc_node.label or rc_node.kg_node_id
        if rule_id in seen_rules:
            continue
        seen_rules.add(rule_id)

        # Find outgoing relationships from this RuleCandidate
        outgoing = [r for r in kg_rels if r.from_node_id == rc_node.kg_node_id]
        incoming = [r for r in kg_rels if r.to_node_id == rc_node.kg_node_id]

        # Build path nodes list
        path_nodes: list[dict] = []
        path_rels: list[dict] = []

        # Document node (from incoming PRODUCED_CANDIDATE)
        doc_node = None
        for rel in incoming:
            if rel.relationship_type == "PRODUCED_CANDIDATE":
                doc_node = node_by_id.get(rel.from_node_id)
                if doc_node:
                    path_nodes.append({
                        "id": doc_node.kg_node_id,
                        "type": doc_node.node_type,
                        "label": doc_node.label or document_name,
                    })
                    path_rels.append({
                        "type": "PRODUCED_CANDIDATE",
                        "from": rel.from_node_id,
                        "to": rel.to_node_id,
                    })
                    break

        if not doc_node:
            path_nodes.append({
                "id": f"doc-{document_id}",
                "type": "Document",
                "label": document_name,
            })

        path_nodes.append({
            "id": rc_node.kg_node_id,
            "type": "RuleCandidate",
            "label": rule_id,
        })

        # Walk outgoing: APPLIES_TO, REQUIRES, SOURCED_FROM
        applies_to_labels: list[str] = []
        requires_labels: list[str] = []

        for rel in outgoing:
            target = node_by_id.get(rel.to_node_id)
            if not target:
                continue
            target_label = target.label or (target.properties_json or {}).get("name", "") or target.kg_node_id
            path_nodes.append({
                "id": target.kg_node_id,
                "type": target.node_type,
                "label": target_label,
            })
            path_rels.append({
                "type": rel.relationship_type,
                "from": rel.from_node_id,
                "to": rel.to_node_id,
            })
            if rel.relationship_type == "APPLIES_TO":
                applies_to_labels.append(target_label)
            elif rel.relationship_type == "REQUIRES":
                requires_labels.append(target_label)

        # Build text path
        path_parts = [document_name, rule_id]
        path_parts.extend(applies_to_labels)
        path_parts.extend(requires_labels)
        text_path = " → ".join(path_parts)

        # Summary text
        summary_parts = []
        if applies_to_labels:
            summary_parts.append(f"applies to {', '.join(applies_to_labels)}")
        if requires_labels:
            summary_parts.append(f"requires {', '.join(requires_labels)}")
        summary = f"{rule_id} {' and '.join(summary_parts)}." if summary_parts else f"{rule_id} graph path."

        # Source page from linked candidate
        source_page = None
        evidence_excerpt = props.get("source_excerpt", "")
        for cand in candidates:
            if cand.rule_id == rule_id:
                evidence_excerpt = cand.source_excerpt[:300] if cand.source_excerpt else ""
                break

        paths.append({
            "path_id": f"path-{rule_id}",
            "title": f"{rule_id} dependency path",
            "rule_id": rule_id,
            "summary": summary,
            "nodes": path_nodes,
            "relationships": path_rels,
            "text_path": text_path,
            "source_page": source_page,
            "evidence_excerpt": evidence_excerpt,
        })

    return paths


# ── Internal: suggested assistant questions ─────────────────────────────────────

def _build_suggested_questions(
    supported_systems: list[dict],
    requirements: list[dict],
    candidates: list[RuleCandidate],
) -> list[str]:
    questions: list[str] = [
        "What systems are in scope for this rollout?",
        "What components require version checks?",
    ]
    # Rule-specific questions from actual candidates
    for cand in candidates[:3]:
        if cand.rule_id:
            questions.append(f"What does {cand.rule_id} depend on?")
            questions.append(f"Show evidence for {cand.rule_id}.")
    # System-specific
    for sys in supported_systems[:2]:
        questions.append(f"Which devices run {sys['name']}?")
    # Limit
    return questions[:8]
