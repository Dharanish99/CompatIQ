"""
CompatIQ Guardrail Retrievers
All retrievers follow the same interface: retrieve(request) -> RetrievalResult.

Retrievers backed by PostgreSQL (source of truth):
- DocumentRetriever, DocumentChunkRetriever — SQLAlchemy
- RuleCandidateRetriever, NormalizedCandidateRetriever, ReviewStatusRetriever — SQLAlchemy
- InventoryRetriever — PostgreSQL inventory_devices + inventory_components
- KnowledgeBaseRetriever — Qdrant (with Postgres text fallback)
- KnowledgeGraphRetriever — Neo4j
- ComplianceRetriever — Stub (pending compliance scan engine)
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.guardrails.schemas import EvidenceItem, RetrievalResult
from app.repositories.chunk_repository import ChunkRepository
from app.repositories.document_repository import DocumentRepository
from app.db.models import ComplianceDeviceResult, ComplianceFinding, KGNode, KGRelationship, RemediationAction
from app.repositories.inventory_repository import InventoryRepository
from app.repositories.kb_repository import KBRepository
from app.repositories.kg_repository import KGRepository
from app.repositories.rule_candidate_repository import RuleCandidateRepository

logger = logging.getLogger(__name__)

# ── Request dataclass (avoids circular import with schemas) ───────────────────

@dataclass
class RetrievalRequest:
    question: str
    intent: str
    document_id: str | None = None
    candidate_id: str | None = None
    device_id: str | None = None
    filters: dict | None = None


# ── Helpers ───────────────────────────────────────────────────────────────────

def _text_matches(text: str | None, q: str) -> bool:
    """Case-insensitive substring match — used when semantic search unavailable."""
    if not text:
        return False
    return q.lower() in text.lower()


def _score_candidate_match(candidate, q_lower: str) -> bool:
    """Return True if this rule candidate is relevant to the question."""
    # Match on rule_id
    if candidate.rule_id and candidate.rule_id.lower() in q_lower:
        return True
    # Match on any COMP-/UNSUP-/REC- token in question
    import re
    id_tokens = re.findall(r"(?:comp|unsup|rec|rcand)-\d+", q_lower, re.I)
    if candidate.rule_id and any(t in candidate.rule_id.lower() for t in id_tokens):
        return True
    # Match on source excerpt text
    if candidate.source_excerpt and _text_matches(candidate.source_excerpt, q_lower):
        return True
    # Match on component keywords in normalized rule JSON
    if candidate.normalized_rule_json:
        nrj = str(candidate.normalized_rule_json).lower()
        for kw in ["bios", "tpm", "firmware", "nic", "nvidia", "crowdstrike",
                   "intune", "secure boot", "driver", "os", "windows"]:
            if kw in q_lower and kw in nrj:
                return True
    # Match on explanation text
    if candidate.explanation and _text_matches(candidate.explanation, q_lower):
        return True
    return False


def _candidate_to_evidence(candidate) -> EvidenceItem:
    meta = dict(candidate.metadata_json or {})
    return EvidenceItem(
        source_type="rule_candidate",
        source_id=str(candidate.candidate_id),
        title=candidate.rule_id or f"Candidate #{candidate.candidate_id}",
        text=candidate.explanation or candidate.source_excerpt or "",
        source_document_id=candidate.document_id,
        source_page=None,               # page not stored on candidate directly
        source_excerpt=candidate.source_excerpt or None,
        confidence=candidate.confidence_score,
        review_status=candidate.review_status,
        metadata={
            "rule_type": candidate.rule_type,
            "severity": candidate.severity,
            "normalization_status": candidate.normalization_status,
            "confidence_reason": candidate.confidence_reason,
            "tier": meta.get("review_tier"),
            "auto_approved": meta.get("auto_approved"),
        },
    )


def _chunk_to_evidence(chunk) -> EvidenceItem:
    return EvidenceItem(
        source_type="document_chunk",
        source_id=str(chunk.chunk_id),
        title=chunk.section_title or chunk.chunk_type,
        text=chunk.text[:500] if chunk.text else "",
        source_document_id=chunk.document_id,
        source_page=chunk.page_number,
        source_excerpt=chunk.source_excerpt[:400] if chunk.source_excerpt else None,
        confidence=chunk.quality_score,
        review_status=None,
        metadata={
            "chunk_type": chunk.chunk_type,
            "rule_likelihood": chunk.rule_likelihood,
            "semantic_zone": chunk.semantic_zone,
        },
    )


# ── Current Retrievers ────────────────────────────────────────────────────────

class DocumentRetriever:
    """Retrieve metadata for one or all documents."""

    def __init__(self, db: Session) -> None:
        self._repo = DocumentRepository(db)

    def retrieve(self, request: RetrievalRequest) -> RetrievalResult:
        evidence: list[EvidenceItem] = []
        try:
            if request.document_id:
                doc = self._repo.get_document(request.document_id)
                if doc:
                    evidence.append(EvidenceItem(
                        source_type="document",
                        source_id=doc.document_id,
                        title=doc.original_filename or doc.filename,
                        text=f"Document '{doc.original_filename}' — status: {doc.status}",
                        source_document_id=doc.document_id,
                        metadata={
                            "status": doc.status,
                            "source_type": doc.source_type,
                            "file_size_bytes": doc.file_size_bytes,
                            "uploaded_at": doc.uploaded_at.isoformat() if doc.uploaded_at else None,
                        },
                    ))
            else:
                docs = self._repo.list_documents()
                for doc in docs[:10]:
                    evidence.append(EvidenceItem(
                        source_type="document",
                        source_id=doc.document_id,
                        title=doc.original_filename or doc.filename,
                        text=f"Document '{doc.original_filename}' — status: {doc.status}",
                        source_document_id=doc.document_id,
                        metadata={"status": doc.status},
                    ))
        except Exception as exc:
            logger.warning("DocumentRetriever error: %s", exc)
        return RetrievalResult(evidence=evidence, retrievers_used=["document"])


class DocumentChunkRetriever:
    """Retrieve document chunks matching the question keywords."""

    def __init__(self, db: Session) -> None:
        self._repo = ChunkRepository(db)

    def retrieve(self, request: RetrievalRequest) -> RetrievalResult:
        evidence: list[EvidenceItem] = []
        try:
            q = request.question.lower()
            if request.document_id:
                chunks = self._repo.list_chunks_for_document(request.document_id)
            else:
                # Without document context we can't enumerate all chunks easily;
                # return empty and let the candidate retriever cover cross-doc search.
                return RetrievalResult(
                    evidence=[],
                    warnings=["No document_id provided; chunk search requires a document context."],
                    retrievers_used=["document_chunk"],
                )

            matched = [c for c in chunks if _text_matches(c.text, q)
                       or _text_matches(c.source_excerpt, q)
                       or _text_matches(c.section_title, q)]
            for chunk in matched[:8]:
                evidence.append(_chunk_to_evidence(chunk))
        except Exception as exc:
            logger.warning("DocumentChunkRetriever error: %s", exc)
        return RetrievalResult(evidence=evidence, retrievers_used=["document_chunk"])


class RuleCandidateRetriever:
    """Retrieve rule candidates matching the question."""

    def __init__(self, db: Session) -> None:
        self._repo = RuleCandidateRepository(db)

    def retrieve(self, request: RetrievalRequest) -> RetrievalResult:
        evidence: list[EvidenceItem] = []
        try:
            q = request.question.lower()
            if request.document_id:
                candidates = self._repo.list_by_document(request.document_id)
            else:
                candidates = self._repo.list_all()

            for candidate in candidates:
                if _score_candidate_match(candidate, q):
                    evidence.append(_candidate_to_evidence(candidate))
                    if len(evidence) >= 10:
                        break
        except Exception as exc:
            logger.warning("RuleCandidateRetriever error: %s", exc)
        return RetrievalResult(evidence=evidence, retrievers_used=["rule_candidate"])


class NormalizedCandidateRetriever:
    """Retrieve normalized rule candidates (those that have been normalized)."""

    def __init__(self, db: Session) -> None:
        self._repo = RuleCandidateRepository(db)

    def retrieve(self, request: RetrievalRequest) -> RetrievalResult:
        evidence: list[EvidenceItem] = []
        try:
            q = request.question.lower()
            if request.document_id:
                candidates = self._repo.list_by_document(request.document_id)
            else:
                candidates = self._repo.list_all()

            for c in candidates:
                if c.normalization_status != "normalized":
                    continue
                if _score_candidate_match(c, q):
                    ev = _candidate_to_evidence(c)
                    if c.normalized_rule_json:
                        ev.metadata["normalized_rule"] = c.normalized_rule_json
                    evidence.append(ev)
                    if len(evidence) >= 10:
                        break
        except Exception as exc:
            logger.warning("NormalizedCandidateRetriever error: %s", exc)
        return RetrievalResult(evidence=evidence, retrievers_used=["normalized_candidate"])


class ReviewStatusRetriever:
    """Retrieve candidates grouped by review status."""

    def __init__(self, db: Session) -> None:
        self._repo = RuleCandidateRepository(db)

    def retrieve(self, request: RetrievalRequest) -> RetrievalResult:
        evidence: list[EvidenceItem] = []
        try:
            if request.document_id:
                candidates = self._repo.list_by_document(request.document_id)
            else:
                candidates = self._repo.list_all()

            # Determine which status is being asked about
            q = request.question.lower()
            status_filter: str | None = None
            for status in ["pending_review", "approved", "rejected",
                           "needs_clarification", "staged"]:
                if status.replace("_", " ") in q or status in q:
                    status_filter = status
                    break
            if "pending" in q:
                status_filter = "pending_review"

            for c in candidates:
                if status_filter and c.review_status != status_filter:
                    continue
                evidence.append(_candidate_to_evidence(c))
                if len(evidence) >= 15:
                    break
        except Exception as exc:
            logger.warning("ReviewStatusRetriever error: %s", exc)
        return RetrievalResult(evidence=evidence, retrievers_used=["review_status"])


class ExportRetriever:
    """Placeholder — returns document export metadata when document_id given."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def retrieve(self, request: RetrievalRequest) -> RetrievalResult:
        if not request.document_id:
            return RetrievalResult(
                evidence=[],
                warnings=["Export retriever requires a document_id."],
                retrievers_used=["export"],
            )
        return RetrievalResult(
            evidence=[EvidenceItem(
                source_type="export",
                source_id=request.document_id,
                title=f"Exports for {request.document_id}",
                text=f"Local exports available under storage/exports/{request.document_id}/",
                source_document_id=request.document_id,
                metadata={"export_path": f"storage/exports/{request.document_id}/"},
            )],
            retrievers_used=["export"],
        )


# ── Live KB/KG Retrievers (replace stubs) ─────────────────────────────────────

class KnowledgeBaseRetriever:
    """
    Knowledge Base retriever backed by Qdrant vector search.

    When KB is configured (KB_ENABLED=true + QDRANT_URL + QDRANT_API_KEY):
        - Embeds the question and searches the di_document_chunks collection
        - Also searches di_rule_candidates collection
        - Returns EvidenceItem objects compatible with guardrail evidence schema

    When not configured:
        - Returns unavailable_sources=["knowledge_base"] (same as old stub)
    """

    def retrieve(self, request: RetrievalRequest) -> RetrievalResult:
        from app.services.kb_sync_service import CANDIDATE_COLLECTION, CHUNK_COLLECTION, kb_is_configured

        if not kb_is_configured():
            return RetrievalResult(
                evidence=[],
                unavailable_sources=["knowledge_base"],
                warnings=[
                    "Knowledge Base (Qdrant) is not configured. "
                    "Set KB_ENABLED=true, QDRANT_URL, and QDRANT_API_KEY in .env to enable KB retrieval."
                ],
                retrievers_used=["knowledge_base"],
            )

        evidence: list[EvidenceItem] = []
        warnings: list[str] = []

        try:
            from app.services.kb_sync_service import _embed_text, _get_client  # noqa: PLC0415
            client = _get_client()
            query_vector = _embed_text(request.question[:500])

            # Search chunks collection
            try:
                chunk_results = client.query_points(
                    collection_name=CHUNK_COLLECTION,
                    query=query_vector,
                    limit=5,
                    with_payload=True,
                    with_vectors=False,
                )
                for point in chunk_results.points:
                    p = point.payload or {}
                    evidence.append(EvidenceItem(
                        source_type="knowledge_base",
                        source_id=str(point.id),
                        title=p.get("section_title") or p.get("chunk_type", "KB Chunk"),
                        text=p.get("text", ""),
                        source_document_id=p.get("document_id"),
                        source_page=p.get("page_number"),
                        source_excerpt=p.get("source_excerpt"),
                        confidence=float(point.score),
                        review_status=None,
                        metadata={
                            "kb_collection": CHUNK_COLLECTION,
                            "rule_likelihood": p.get("rule_likelihood"),
                            "retrieval_priority": p.get("retrieval_priority"),
                            "semantic_zone": p.get("semantic_zone"),
                            "original_filename": p.get("original_filename"),
                            "source_subtype": "chunk",
                        },
                    ))
            except Exception as exc:
                warnings.append(f"KB chunk search error: {exc}")

            # Search rule candidates collection
            try:
                cand_results = client.query_points(
                    collection_name=CANDIDATE_COLLECTION,
                    query=query_vector,
                    limit=5,
                    with_payload=True,
                    with_vectors=False,
                )
                for point in cand_results.points:
                    p = point.payload or {}
                    # Only surface non-rejected candidates
                    if p.get("review_status") == "rejected":
                        continue
                    evidence.append(EvidenceItem(
                        source_type="knowledge_base",
                        source_id=str(point.id),
                        title=p.get("rule_id") or f"KB Candidate #{p.get('candidate_id')}",
                        text=p.get("explanation") or p.get("source_excerpt", ""),
                        source_document_id=p.get("document_id"),
                        source_page=None,
                        source_excerpt=p.get("source_excerpt"),
                        confidence=float(point.score),
                        review_status=p.get("review_status"),
                        metadata={
                            "kb_collection": CANDIDATE_COLLECTION,
                            "rule_type": p.get("rule_type"),
                            "severity": p.get("severity"),
                            "normalization_status": p.get("normalization_status"),
                            "is_approved": p.get("is_approved", False),
                            "original_filename": p.get("original_filename"),
                            "source_subtype": "rule_candidate",
                        },
                    ))
            except Exception as exc:
                warnings.append(f"KB candidate search error: {exc}")

        except Exception as exc:
            logger.warning("KnowledgeBaseRetriever failed: %s", exc)
            warnings.append(f"Knowledge Base retrieval error: {exc}")

        return RetrievalResult(
            evidence=evidence,
            unavailable_sources=[],
            warnings=warnings,
            retrievers_used=["knowledge_base"],
        )


class KnowledgeGraphRetriever:
    """
    Knowledge Graph retriever backed by Neo4j.

    When KG is configured (KG_ENABLED=true + NEO4J_URI + credentials):
        - Queries Neo4j for RuleCandidate nodes and their REQUIRES relationships
        - Finds ComponentVersion nodes connected to matching candidates
        - Returns graph path evidence items

    When not configured:
        - Returns unavailable_sources=["knowledge_graph"] (same as old stub)
    """

    def retrieve(self, request: RetrievalRequest) -> RetrievalResult:
        from app.services.kg_sync_service import kg_is_configured

        if not kg_is_configured():
            return RetrievalResult(
                evidence=[],
                unavailable_sources=["knowledge_graph"],
                warnings=[
                    "Knowledge Graph (Neo4j) is not configured. "
                    "Set KG_ENABLED=true, NEO4J_URI, NEO4J_USERNAME, and NEO4J_PASSWORD in .env."
                ],
                retrievers_used=["knowledge_graph"],
            )

        evidence: list[EvidenceItem] = []
        warnings: list[str] = []

        try:
            from app.services.kg_sync_service import _get_driver  # noqa: PLC0415
            from app.core.config import get_settings
            settings = get_settings()
            driver = _get_driver()
            q = request.question.lower()

            try:
                with driver.session(database=settings.neo4j_database) as session:
                    # Find rule candidates related to the question using keyword search
                    cypher = """
                    MATCH (rc:RuleCandidate)
                    WHERE (
                        toLower(rc.source_excerpt) CONTAINS $keyword
                        OR toLower(rc.conditions_summary) CONTAINS $keyword
                        OR toLower(rc.requirements_summary) CONTAINS $keyword
                        OR toLower(rc.rule_id) CONTAINS $keyword
                    )
                    AND rc.review_status <> 'rejected'
                    OPTIONAL MATCH (rc)-[:SOURCED_FROM]->(chunk:DocumentChunk)
                    OPTIONAL MATCH (d:Document)-[:PRODUCED_CANDIDATE]->(rc)
                    OPTIONAL MATCH (rc)-[:REQUIRES]->(cv:ComponentVersion)
                    RETURN rc, chunk, d, collect(cv) AS component_versions
                    LIMIT 8
                    """
                    # Use first significant word from question as keyword
                    import re
                    keywords = re.findall(r"\b[a-z]{4,}\b", q)
                    keyword = keywords[0] if keywords else q[:20]

                    result = session.run(cypher, {"keyword": keyword})
                    for record in result:
                        rc_node = record["rc"]
                        doc_node = record.get("d")
                        comp_versions = record.get("component_versions", [])

                        # Build graph path text
                        path_parts = []
                        if rc_node:
                            rule_label = rc_node.get("rule_id") or f"Candidate #{rc_node.get('candidate_id')}"
                            path_parts.append(f"[{rule_label}]")
                        for cv in comp_versions:
                            if cv:
                                cv_label = (
                                    f"{cv.get('component_name', '')} "
                                    f"{cv.get('operator', '')} "
                                    f"{cv.get('version_raw', '')}".strip()
                                )
                                path_parts.append(f"REQUIRES → {cv_label}")

                        graph_text = " | ".join(path_parts) if path_parts else rc_node.get("source_excerpt", "")

                        evidence.append(EvidenceItem(
                            source_type="knowledge_graph",
                            source_id=f"kg-rc-{rc_node.get('candidate_id')}" if rc_node else "kg-unknown",
                            title=rc_node.get("rule_id") or "KG Rule Path",
                            text=graph_text,
                            source_document_id=doc_node.get("document_id") if doc_node else None,
                            source_page=None,
                            source_excerpt=rc_node.get("source_excerpt") if rc_node else None,
                            confidence=rc_node.get("confidence_score") if rc_node else None,
                            review_status=rc_node.get("review_status") if rc_node else None,
                            metadata={
                                "kg_nodes": ["RuleCandidate", "ComponentVersion"],
                                "kg_relationships": ["PRODUCED_CANDIDATE", "SOURCED_FROM", "REQUIRES"],
                                "component_versions": [
                                    {
                                        "component_name": cv.get("component_name"),
                                        "operator": cv.get("operator"),
                                        "version_raw": cv.get("version_raw"),
                                    }
                                    for cv in comp_versions if cv
                                ],
                                "original_filename": doc_node.get("original_filename") if doc_node else None,
                            },
                        ))
            except Exception as exc:
                warnings.append(f"Neo4j query error: {exc}")
            finally:
                driver.close()

        except RuntimeError as exc:
            # RuntimeError = driver not installed or not configured
            logger.warning("KnowledgeGraphRetriever not available: %s", exc)
            return RetrievalResult(
                evidence=[],
                unavailable_sources=["knowledge_graph"],
                warnings=[f"Knowledge Graph retrieval error: {exc}"],
                retrievers_used=["knowledge_graph"],
            )
        except Exception as exc:
            logger.warning("KnowledgeGraphRetriever failed: %s", exc)
            warnings.append(f"Knowledge Graph retrieval error: {exc}")

        return RetrievalResult(
            evidence=evidence,
            unavailable_sources=[],
            warnings=warnings,
            retrievers_used=["knowledge_graph"],
        )


def _query_tokens(question: str) -> list[str]:
    import re
    return [tok.lower() for tok in re.findall(r"[a-zA-Z0-9_.-]{3,}", question)]


def _token_score(question: str, text: str) -> int:
    haystack = text.lower()
    score = 0
    for token in _query_tokens(question):
        if token in haystack:
            score += 3 if "-" in token or any(ch.isdigit() for ch in token) else 1
    return score


def _kg_evidence_text(node: KGNode, relationships: list[KGRelationship]) -> str:
    props = node.properties_json or {}
    if node.node_type == "ComplianceFinding":
        return (
            f"Compliance finding {props.get('status', 'unknown')} for "
            f"{props.get('hostname') or props.get('device_id')} against "
            f"{props.get('rule_id') or node.source_candidate_id}."
        )
    if node.node_type == "InventoryDevice":
        return (
            f"Device {props.get('hostname') or props.get('device_id')} | "
            f"{props.get('vendor') or 'unknown vendor'} {props.get('model') or ''} | "
            f"{props.get('os_name') or ''} {props.get('os_version') or ''}"
        )
    if node.node_type == "InventoryComponent":
        return (
            f"Component {props.get('component_name')} ({props.get('component_type')}) "
            f"version {props.get('version_raw') or props.get('value_raw') or 'unknown'} "
            f"on {props.get('hostname') or props.get('device_id')}."
        )
    rel_types = ", ".join(sorted({rel.relationship_type for rel in relationships}))
    return f"{node.node_type}: {node.label or node.kg_node_id}. Relationships: {rel_types or 'none'}."


class KnowledgeBaseRetriever:
    """Knowledge Base retriever backed by PostgreSQL kb_records."""

    def __init__(self, db: Session | None = None) -> None:
        self._db = db

    def retrieve(self, request: RetrievalRequest) -> RetrievalResult:
        if self._db is None:
            return RetrievalResult(
                evidence=[],
                unavailable_sources=["knowledge_base"],
                warnings=["Knowledge Base retrieval requires a database session."],
                retrievers_used=["knowledge_base"],
            )

        evidence: list[EvidenceItem] = []
        warnings: list[str] = []
        try:
            repo = KBRepository(self._db)
            records = repo.list_records(
                source_document_id=request.document_id,
                active_only=True,
                limit=300,
            )
            scored = []
            for record in records:
                score = _token_score(request.question, " ".join([
                    record.kb_record_id or "",
                    record.title or "",
                    record.text or "",
                    record.source_excerpt or "",
                    str(record.metadata_json or {}),
                ]))
                if score > 0 or request.document_id:
                    scored.append((score, record))

            if not scored:
                for record in repo.search_records(request.question[:120], limit=20):
                    scored.append((1, record))

            for score, record in sorted(scored, key=lambda item: item[0], reverse=True)[:12]:
                metadata = dict(record.metadata_json or {})
                evidence.append(EvidenceItem(
                    source_type="knowledge_base",
                    source_id=record.kb_record_id,
                    title=record.title,
                    text=record.text or record.source_excerpt or "",
                    source_document_id=record.source_document_id,
                    source_page=record.source_page,
                    source_excerpt=record.source_excerpt,
                    confidence=min(1.0, 0.45 + (score * 0.08)) if score else None,
                    review_status=record.review_status,
                    metadata={
                        **metadata,
                        "record_kind": record.record_kind,
                        "source_type": record.source_type,
                        "retrieval_priority": record.retrieval_priority,
                        "source_candidate_id": record.source_candidate_id,
                        "postgres_source_of_truth": True,
                    },
                ))

            if not evidence:
                warnings.append("No synced PostgreSQL KB records matched the query. Run document KB sync after approving rules.")
        except Exception as exc:
            logger.warning("KnowledgeBaseRetriever failed: %s", exc)
            warnings.append(f"Knowledge Base retrieval error: {exc}")

        return RetrievalResult(
            evidence=evidence,
            unavailable_sources=[] if evidence else ["knowledge_base"],
            warnings=warnings,
            retrievers_used=["knowledge_base"],
        )


class KnowledgeGraphRetriever:
    """Knowledge Graph retriever backed by PostgreSQL kg_nodes/kg_relationships."""

    def __init__(self, db: Session | None = None) -> None:
        self._db = db

    def retrieve(self, request: RetrievalRequest) -> RetrievalResult:
        if self._db is None:
            return RetrievalResult(
                evidence=[],
                unavailable_sources=["knowledge_graph"],
                warnings=["Knowledge Graph retrieval requires a database session."],
                retrievers_used=["knowledge_graph"],
            )

        evidence: list[EvidenceItem] = []
        warnings: list[str] = []
        try:
            repo = KGRepository(self._db)
            nodes = repo.list_nodes(
                source_document_id=request.document_id,
                active_only=True,
                limit=300,
            )
            if not request.document_id:
                nodes = (
                    self._db.query(KGNode)
                    .filter(KGNode.active == True)  # noqa: E712
                    .order_by(KGNode.updated_at.desc())
                    .limit(300)
                    .all()
                )

            scored = []
            for node in nodes:
                score = _token_score(request.question, " ".join([
                    node.kg_node_id,
                    node.node_type,
                    node.label or "",
                    str(node.properties_json or {}),
                ]))
                if score > 0 or request.document_id:
                    scored.append((score, node))

            for score, node in sorted(scored, key=lambda item: item[0], reverse=True)[:12]:
                rels = (
                    self._db.query(KGRelationship)
                    .filter(
                        KGRelationship.active == True,  # noqa: E712
                        (KGRelationship.from_node_id == node.kg_node_id)
                        | (KGRelationship.to_node_id == node.kg_node_id),
                    )
                    .limit(20)
                    .all()
                )
                props = dict(node.properties_json or {})
                evidence.append(EvidenceItem(
                    source_type="knowledge_graph",
                    source_id=node.kg_node_id,
                    title=node.label or node.node_type,
                    text=_kg_evidence_text(node, rels),
                    source_document_id=node.source_document_id,
                    source_page=None,
                    source_excerpt=props.get("source_excerpt"),
                    confidence=min(1.0, 0.45 + (score * 0.08)) if score else None,
                    review_status=node.review_status,
                    metadata={
                        **props,
                        "node_type": node.node_type,
                        "relationships": [
                            {
                                "relationship_type": rel.relationship_type,
                                "from_node_id": rel.from_node_id,
                                "to_node_id": rel.to_node_id,
                                "properties": rel.properties_json or {},
                            }
                            for rel in rels
                        ],
                        "postgres_source_of_truth": True,
                    },
                ))

            if not evidence:
                warnings.append(
                    "Relationship Graph is available, but no matching graph path was found for this query. "
                    "Run document KG sync after approving rules to populate the graph."
                )
        except Exception as exc:
            logger.warning("KnowledgeGraphRetriever failed: %s", exc)
            return RetrievalResult(
                evidence=[],
                unavailable_sources=["knowledge_graph"],
                warnings=[f"Relationship Graph retrieval error — service may be unavailable: {exc}"],
                retrievers_used=["knowledge_graph"],
            )

        return RetrievalResult(
            evidence=evidence,
            unavailable_sources=[],  # KG is available even if no path matched
            warnings=warnings,
            retrievers_used=["knowledge_graph"],
        )


class InventoryRetriever:
    """
    Real Inventory Retriever -- queries PostgreSQL inventory_devices + inventory_components.

    Distinguishes four states:
    - inventory_unavailable: exception / DB not reachable  => unavailable_sources=["inventory"]
    - inventory_empty: no active snapshot loaded           => warnings only, no unavailable
    - inventory_available_no_match: query found nothing    => warnings only, no unavailable
    - inventory_match_found: evidence returned             => evidence items

    Do NOT mark inventory as unavailable just because a query found no matches.
    """

    def __init__(self, db: "Session") -> None:
        self._db = db

    def retrieve(self, request: "RetrievalRequest") -> "RetrievalResult":
        try:
            repo = InventoryRepository(self._db)
            snapshot = repo.get_active_snapshot()
            if snapshot is None:
                # Inventory is configured but no snapshot loaded -- not unavailable, just empty
                return RetrievalResult(
                    evidence=[],
                    unavailable_sources=[],   # inventory IS configured and accessible
                    warnings=[
                        "Inventory is configured but no active inventory snapshot is loaded. "
                        "Call POST /api/inventory/seed-mock to load mock inventory data."
                    ],
                    retrievers_used=["inventory"],
                )

            question_lower = request.question.lower()
            keywords = [w for w in question_lower.split() if len(w) > 2]

            # Search components for relevant keyword matches
            components = repo.search_components(query=question_lower[:100], limit=30)

            # Also grab matching devices by hostname/model/vendor
            devices = repo.list_devices(snapshot_id=snapshot.snapshot_id, limit=200)
            matched_device_ids: set = set()
            evidence = []

            # Collect matching devices
            for device in devices:
                device_text = " ".join(filter(None, [
                    device.hostname, device.vendor, device.model,
                    device.device_type, device.os_name, device.os_version,
                ]))
                if any(kw in device_text.lower() for kw in keywords):
                    matched_device_ids.add(device.device_id)
                    evidence.append(EvidenceItem(
                        source_type="inventory",
                        source_id=device.device_id,
                        title=f"Device: {device.hostname or device.device_id}",
                        text=(
                            f"Hostname: {device.hostname} | Vendor: {device.vendor} | "
                            f"Model: {device.model} | OS: {device.os_name} {device.os_version or ''} | "
                            f"Environment: {device.environment}"
                        ),
                        metadata={
                            "device_id": device.device_id,
                            "snapshot_id": snapshot.snapshot_id,
                            "is_mock": snapshot.source_type == "mock",
                            "source_system": "postgres_inventory",
                            "source_table": "inventory_devices",
                        },
                    ))

            # Collect matching components
            for comp in components:
                if comp.device_id not in matched_device_ids:
                    matched_device_ids.add(comp.device_id)
                evidence.append(EvidenceItem(
                    source_type="inventory",
                    source_id=comp.component_instance_id or comp.device_id,
                    title=f"Component: {comp.component_name} ({comp.component_type})",
                    text=(
                        f"{comp.component_type}: {comp.component_name} "
                        f"v{comp.version_raw or 'unknown'} "
                        f"by {comp.vendor or 'unknown vendor'} | "
                        f"Status: {comp.install_state}"
                    ),
                    metadata={
                        "device_id": comp.device_id,
                        "component_type": comp.component_type,
                        "version_raw": comp.version_raw,
                        "is_mock": snapshot.source_type == "mock",
                        "source_system": "postgres_inventory",
                        "source_table": "inventory_components",
                    },
                ))

            warnings = []
            if snapshot.source_type == "mock":
                warnings.append(
                    "Inventory evidence is from mock data (MOCK-INVENTORY-001). "
                    "Load real inventory to get production device evidence."
                )
            if not evidence:
                warnings.append(
                    f"Inventory is available ({snapshot.snapshot_id}: {snapshot.source_type}), "
                    f"but no matching devices or components were found for this query."
                )

            return RetrievalResult(
                evidence=evidence[:20],
                unavailable_sources=[],   # inventory IS available -- never mark unavailable here
                warnings=warnings,
                retrievers_used=["inventory"],
            )

        except Exception as exc:
            logger.error("InventoryRetriever error: %s", exc)
            return RetrievalResult(
                evidence=[],
                unavailable_sources=["inventory"],   # true error -- genuinely unavailable
                warnings=[f"Inventory retriever error: {exc}"],
                retrievers_used=["inventory"],
            )


class ComplianceRetriever:
    """Retrieve completed advisory compliance scan results from PostgreSQL."""

    def __init__(self, db: Session | None = None) -> None:
        self._db = db

    def retrieve(self, request: "RetrievalRequest") -> "RetrievalResult":
        close = False
        db = self._db
        if db is None:
            from app.db.session import SessionLocal
            db = SessionLocal()
            close = True
        try:
            from app.services.compliance_repository import ComplianceRepository
            repo = ComplianceRepository(db)
            scan = repo.latest_scan(document_id=request.document_id)
            if scan is None:
                return RetrievalResult(
                    evidence=[],
                    unavailable_sources=[],
                    warnings=["Compliance engine is available, but no completed advisory scan exists for this document/inventory snapshot."],
                    retrievers_used=["compliance"],
                )

            q = (request.question or "").lower()
            evidence: list[EvidenceItem] = []
            findings = repo.list_findings(scan.scan_id)
            devices = repo.list_devices(scan.scan_id)
            remediations = repo.list_remediation(scan.scan_id)

            for row in findings:
                if _compliance_row_matches(row, q, request):
                    evidence.append(_finding_to_evidence(row, scan.scan_id, scan.decision_status))
            for row in devices:
                if _device_result_matches(row, q, request):
                    evidence.append(_device_result_to_evidence(row, scan.scan_id, scan.decision_status))
            if any(term in q for term in ("fix", "remediation", "remediate", "what should", "first")):
                for row in remediations[:8]:
                    evidence.append(_remediation_to_evidence(row, scan.scan_id))

            if not evidence:
                blocked = [f for f in findings if f.status == "BLOCKED"]
                for row in blocked[:8] or findings[:8]:
                    evidence.append(_finding_to_evidence(row, scan.scan_id, scan.decision_status))

            return RetrievalResult(
                evidence=evidence[:20],
                unavailable_sources=[],
                warnings=["Compliance results are advisory and reflect the latest completed scan, not production certification."],
                retrievers_used=["compliance"],
            )
        except Exception as exc:
            logger.error("ComplianceRetriever error: %s", exc)
            return RetrievalResult(
                evidence=[],
                unavailable_sources=["compliance_scan"],
                warnings=[f"Compliance retriever error: {exc}"],
                retrievers_used=["compliance"],
            )
        finally:
            if close and db is not None:
                db.close()


def _compliance_row_matches(row: ComplianceFinding, q: str, request: RetrievalRequest) -> bool:
    if request.device_id and request.device_id.lower() != (row.device_id or "").lower():
        return False
    text = " ".join(str(v or "") for v in [
        row.finding_id, row.device_id, row.rule_id, row.status, row.severity,
        row.component_type, row.component_name, row.reason, row.remediation,
    ]).lower()
    rule_tokens = re.findall(r"(?:comp|unsup|rec|rule)-\d+", q, re.I)
    if rule_tokens and row.rule_id:
        return any(tok.lower() in row.rule_id.lower() for tok in rule_tokens)
    if any(term in q for term in ("blocked", "violate", "violation", "fail")):
        return row.status == "BLOCKED"
    if any(term in q for term in ("warning", "warn")):
        return row.status == "WARNING"
    if any(term in q for term in ("unknown", "missing")):
        return row.status in {"UNKNOWN", "NEEDS_REVIEW"}
    tokens = [tok for tok in re.findall(r"[a-z0-9_.-]+", q) if len(tok) > 2]
    return not tokens or any(tok in text for tok in tokens)


def _device_result_matches(row: ComplianceDeviceResult, q: str, request: RetrievalRequest) -> bool:
    if request.device_id:
        return request.device_id.lower() == row.device_id.lower()
    text = " ".join(str(v or "") for v in [row.device_id, row.hostname, row.product_line, row.model, row.status]).lower()
    if any(term in q for term in ("blocked", "violate", "violation", "fail")):
        return row.status == "BLOCKED"
    if "compatible" in q or "pass" in q:
        return row.status == "PASS"
    return any(tok in text for tok in re.findall(r"[a-z0-9_.-]+", q) if len(tok) > 2)


def _finding_to_evidence(row: ComplianceFinding, scan_id: str, decision_status: str | None) -> EvidenceItem:
    return EvidenceItem(
        source_type="compliance_scan",
        source_id=row.finding_id,
        title=f"{row.rule_id or 'Rule'} on {row.device_id}: {row.status}",
        text=row.reason or "",
        source_document_id=row.source_document_id,
        source_page=row.source_page,
        source_excerpt=row.evidence_excerpt,
        confidence=row.confidence_score,
        review_status=row.status,
        metadata={
            "scan_id": scan_id,
            "decision_status": decision_status,
            "device_id": row.device_id,
            "rule_id": row.rule_id,
            "status": row.status,
            "severity": row.severity,
            "component_type": row.component_type,
            "component_name": row.component_name,
            "installed_version_raw": row.installed_version_raw,
            "required_version_raw": row.required_version_raw,
            "reason": row.reason,
            "inventory_fact": {
                "installed": row.installed_version_raw or row.actual_value,
                "required": row.required_version_raw or row.expected_value,
            },
            "remediation": row.remediation,
            "kg_path_text": row.kg_path_text,
            "advisory": True,
        },
    )


def _device_result_to_evidence(row: ComplianceDeviceResult, scan_id: str, decision_status: str | None) -> EvidenceItem:
    return EvidenceItem(
        source_type="compliance_scan",
        source_id=f"{scan_id}:{row.device_id}",
        title=f"{row.hostname or row.device_id}: {row.status}",
        text=row.summary or "",
        confidence=None,
        review_status=row.status,
        metadata={
            "scan_id": scan_id,
            "decision_status": decision_status,
            "device_id": row.device_id,
            "hostname": row.hostname,
            "product_line": row.product_line,
            "status": row.status,
            "recommended_action": row.recommended_action,
            "advisory": True,
        },
    )


def _remediation_to_evidence(row: RemediationAction, scan_id: str) -> EvidenceItem:
    return EvidenceItem(
        source_type="remediation",
        source_id=row.remediation_id,
        title=row.title,
        text=row.description or "",
        source_excerpt=row.evidence_excerpt,
        review_status=row.priority,
        metadata={
            "scan_id": scan_id,
            "rule_id": row.rule_id,
            "priority": row.priority,
            "affected_device_ids": row.affected_device_ids_json or [],
            "action_type": row.action_type,
            "advisory": True,
        },
    )
