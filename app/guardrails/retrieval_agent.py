"""
CompatIQ Retrieval Agent
app/guardrails/retrieval_agent.py

Orchestrates existing retrievers with intent-aware source selection, evidence
merging, deduplication, ranking, and clear source labelling.

Architecture:
  GuardrailService
    → RetrievalAgent.retrieve(RetrievalAgentRequest)
        → DocumentRetriever, RuleCandidateRetriever, KBRetriever, KGRetriever,
          InventoryRetriever, ComplianceRetriever
    → EvidenceChecker
    → PromptBuilder
    → AnswerGenerator
    → OutputValidator

The agent NEVER generates final answers and NEVER bypasses EvidenceChecker.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.guardrails.retrievers import (
    ComplianceRetriever,
    DocumentChunkRetriever,
    DocumentRetriever,
    ExportRetriever,
    InventoryRetriever,
    KnowledgeBaseRetriever,
    KnowledgeGraphRetriever,
    NormalizedCandidateRetriever,
    RetrievalRequest,
    ReviewStatusRetriever,
    RuleCandidateRetriever,
)
from app.guardrails.schemas import EvidenceItem, RetrievalResult

logger = logging.getLogger(__name__)


# ── Agent Request / Decision models ──────────────────────────────────────────

@dataclass
class RetrievalAgentRequest:
    """Input to the Retrieval Agent."""
    question: str
    intent: str
    document_id: str | None = None
    candidate_id: str | int | None = None
    device_id: str | None = None
    inventory_snapshot_id: str | None = None
    capabilities: dict = field(default_factory=dict)
    max_evidence: int = 8


@dataclass
class RetrievalAgentDecision:
    """Internal decision log (for trace/debug — not the final response)."""
    sources_selected: list[str] = field(default_factory=list)
    sources_queried: list[str] = field(default_factory=list)
    sources_unavailable: list[str] = field(default_factory=list)
    sources_empty: list[str] = field(default_factory=list)
    sources_no_match: list[str] = field(default_factory=list)
    sources_matched: list[str] = field(default_factory=list)
    dedup_removed: int = 0
    rank_reason: str = ""


# ── Intent → source categories ────────────────────────────────────────────────

_DOCUMENT_INTENTS = {
    "document_summary",
    "document_metadata_lookup",
}

_RULE_INTENTS = {
    "rule_candidate_lookup",
    "normalized_rule_lookup",
    "compatibility_explanation",
    "unsupported_config_lookup",
    "known_issue_lookup",
    "remediation_from_document",
}

_EVIDENCE_INTENTS = {
    "chunk_evidence_lookup",
    "source_trace",
}

_KG_INTENTS = {
    "kg_path_query",
    "root_cause_analysis",
    "requires_kg",
}

_INVENTORY_INTENTS = {
    "requires_inventory",
    "device_compliance_status",
    "affected_device_query",
    "rollout_readiness_query",
    "fleet_remediation_plan",
}

_COMPLIANCE_INTENTS = {
    "requires_compliance_scan",
    "violation_explanation",
    "device_compliance_status",
    "affected_device_query",
    "rollout_readiness_query",
    "fleet_remediation_plan",
}

_REVIEW_INTENTS = {"review_status_lookup"}
_HANDOFF_INTENTS = {"handoff_status"}

_ROLLOUT_INTENTS = {
    "rollout_scope_summary",
    "product_line_requirement_lookup",
    "compatibility_scope_summary",
    "document_compatibility_summary",
}

# Keywords that indicate evidence about rollout scope / compatibility
_SCOPE_KEYWORDS = {
    "supported", "applies to", "in scope", "product line", "series",
    "workstation", "server", "laptop", "requires", "unsupported",
    "certified", "configuration", "compatible", "platform",
}


def _has_relationship_terms(question: str) -> bool:
    """Check if the question contains dependency/relationship terms."""
    q = question.lower()
    patterns = [
        r"\bdepend", r"\brequire", r"\brelat", r"\bpath\b", r"\bgraph\b",
        r"\bconnect", r"\blink", r"\bimpact", r"\bparent", r"\bchild",
        r"\bupstream", r"\bdownstream",
    ]
    return any(re.search(p, q) for p in patterns)


# ── Deduplication key ─────────────────────────────────────────────────────────

def _dedup_key(ev: EvidenceItem) -> tuple:
    """Stronger dedup key that includes device and candidate context."""
    return (
        ev.source_type,
        ev.source_id,
        ev.source_document_id or "",
        str(ev.metadata.get("candidate_id", "")),
        str(ev.metadata.get("device_id", "")),
    )


# ── Evidence ranking ──────────────────────────────────────────────────────────

_STATUS_RANK = {
    "approved": 0,
    "staged": 1,
    "needs_clarification": 2,
    "pending_review": 3,
    "rejected": 9,
}

_SOURCE_TYPE_RANK = {
    "inventory": 1,
    "knowledge_graph": 2,
    "knowledge_base": 3,
    "rule_candidate": 4,
    "document_chunk": 5,
    "document": 6,
    "export": 9,
}


def _rank_evidence(evidence: list[EvidenceItem], intent: str, question: str) -> list[EvidenceItem]:
    """Rank evidence items by relevance, source type priority, and review status."""
    q_lower = question.lower()

    def _score(ev: EvidenceItem) -> tuple:
        # 0: reviewed/staged priority (lower = better)
        status_score = _STATUS_RANK.get(ev.review_status or "", 5)
        # 1: source type priority by intent
        if intent in _INVENTORY_INTENTS:
            source_score = _SOURCE_TYPE_RANK.get(ev.source_type, 7)
        elif intent in _KG_INTENTS:
            source_score = {
                "knowledge_graph": 1,
                "knowledge_base": 2,
                "rule_candidate": 3,
                "document_chunk": 4,
            }.get(ev.source_type, 7)
        elif intent in _RULE_INTENTS:
            source_score = {
                "rule_candidate": 1,
                "knowledge_base": 2,
                "knowledge_graph": 3,
                "document_chunk": 4,
            }.get(ev.source_type, 7)
        else:
            source_score = _SOURCE_TYPE_RANK.get(ev.source_type, 7)
        # 2: confidence (higher = better; negate for ascending sort)
        conf_score = -(ev.confidence or 0.0)
        # 3: text relevance — count keyword matches
        text = f"{ev.title or ''} {ev.text or ''} {ev.source_excerpt or ''}".lower()
        relevance = -sum(1 for token in q_lower.split() if len(token) > 2 and token in text)
        # 4: scope keyword bonus (for rollout/compatibility questions)
        scope_bonus = -sum(1 for kw in _SCOPE_KEYWORDS if kw in text) if intent in _ROLLOUT_INTENTS else 0
        return (source_score, status_score, conf_score, relevance, scope_bonus)

    return sorted(evidence, key=_score)


# ── Main Retrieval Agent ──────────────────────────────────────────────────────

class RetrievalAgent:
    """
    Orchestrates existing retrievers with intent-aware source selection.

    Responsibilities:
    1. Select sources based on intent and capabilities.
    2. Query existing retrievers.
    3. Merge + deduplicate evidence using a strong composite key.
    4. Rank evidence by relevance, status, and source priority.
    5. Label evidence source clearly.
    6. Distinguish unavailable / empty / no-match / matched.
    7. Return RetrievalResult — never generate final answers.
    """

    def __init__(self, db: Session) -> None:
        self._db = db

    def retrieve(self, agent_req: RetrievalAgentRequest) -> RetrievalResult:
        """Run the full agent retrieval and return a merged, ranked, deduped result."""
        intent = agent_req.intent
        capabilities = agent_req.capabilities
        decision = RetrievalAgentDecision()

        # Build retriever request from agent request
        rr = RetrievalRequest(
            question=agent_req.question,
            intent=intent,
            document_id=agent_req.document_id,
            candidate_id=str(agent_req.candidate_id) if agent_req.candidate_id else None,
            device_id=agent_req.device_id,
            filters={},
        )

        all_evidence: list[EvidenceItem] = []
        all_unavailable: list[str] = []
        all_warnings: list[str] = []
        all_retrievers: list[str] = []

        def _run(name: str, retriever_cls, *args, **kwargs) -> None:
            decision.sources_selected.append(name)
            try:
                result = retriever_cls(*args, **kwargs).retrieve(rr)
                all_evidence.extend(result.evidence)
                all_unavailable.extend(result.unavailable_sources)
                all_warnings.extend(result.warnings)
                all_retrievers.extend(result.retrievers_used)
                decision.sources_queried.append(name)
                # Track match state
                if result.unavailable_sources:
                    decision.sources_unavailable.extend(result.unavailable_sources)
                elif not result.evidence:
                    # Distinguish empty (no snapshot) from no-match (snapshot active, no hits)
                    has_no_match_msg = any(
                        "no matching" in w.lower() or "were found" in w.lower()
                        for w in result.warnings
                    )
                    if has_no_match_msg:
                        decision.sources_no_match.append(name)
                    else:
                        decision.sources_empty.append(name)
                else:
                    decision.sources_matched.append(name)
            except Exception as exc:
                logger.warning("RetrievalAgent: retriever %s failed: %s", name, exc)

        # ── Source selection by intent ────────────────────────────────────────

        if intent in _REVIEW_INTENTS:
            _run("review_status", ReviewStatusRetriever, self._db)

        elif intent in _DOCUMENT_INTENTS:
            _run("document", DocumentRetriever, self._db)

        elif intent in _HANDOFF_INTENTS:
            _run("document", DocumentRetriever, self._db)
            _run("export", ExportRetriever, self._db)

        elif intent in _ROLLOUT_INTENTS:
            # Broad rollout/compatibility scope: query all knowledge layers
            _run("document", DocumentRetriever, self._db)
            _run("document_chunk", DocumentChunkRetriever, self._db)
            _run("rule_candidate", RuleCandidateRetriever, self._db)
            _run("normalized_candidate", NormalizedCandidateRetriever, self._db)
            if capabilities.get("knowledge_base"):
                _run("knowledge_base", KnowledgeBaseRetriever, self._db)
            if capabilities.get("knowledge_graph"):
                _run("knowledge_graph", KnowledgeGraphRetriever, self._db)
            if capabilities.get("inventory"):
                _run("inventory", InventoryRetriever, self._db)

        elif intent in _EVIDENCE_INTENTS:
            _run("document_chunk", DocumentChunkRetriever, self._db)
            _run("rule_candidate", RuleCandidateRetriever, self._db)
            if capabilities.get("knowledge_base"):
                _run("knowledge_base", KnowledgeBaseRetriever, self._db)

        elif intent in _RULE_INTENTS:
            _run("rule_candidate", RuleCandidateRetriever, self._db)
            _run("normalized_candidate", NormalizedCandidateRetriever, self._db)
            if capabilities.get("knowledge_base"):
                _run("knowledge_base", KnowledgeBaseRetriever, self._db)
            if capabilities.get("knowledge_graph") and _has_relationship_terms(agent_req.question):
                _run("knowledge_graph", KnowledgeGraphRetriever, self._db)

        elif intent in _KG_INTENTS:
            # KG-primary: KG first, then DI evidence for source grounding
            if capabilities.get("knowledge_graph"):
                _run("knowledge_graph", KnowledgeGraphRetriever, self._db)
            _run("rule_candidate", RuleCandidateRetriever, self._db)
            if capabilities.get("knowledge_base"):
                _run("knowledge_base", KnowledgeBaseRetriever, self._db)

        elif intent in _INVENTORY_INTENTS:
            # Always run inventory — it clearly reports empty/no-match vs unavailable
            _run("inventory", InventoryRetriever, self._db)
            # Also pull KB/KG inventory facts if synced
            if capabilities.get("knowledge_base"):
                _run("knowledge_base", KnowledgeBaseRetriever, self._db)
            if capabilities.get("knowledge_graph"):
                _run("knowledge_graph", KnowledgeGraphRetriever, self._db)

        elif intent in _COMPLIANCE_INTENTS:
            # Compliance-primary: retrieve latest completed advisory scan findings.
            _run("compliance", ComplianceRetriever, self._db)
            # ALSO run inventory so we can show potential matching devices
            if capabilities.get("inventory"):
                _run("inventory", InventoryRetriever, self._db)
            if capabilities.get("knowledge_graph"):
                _run("knowledge_graph", KnowledgeGraphRetriever, self._db)

        elif intent in ("requires_kb",):
            _run("knowledge_base", KnowledgeBaseRetriever, self._db)

        elif intent in ("general_compatibility_concept", "capability_question", "out_of_scope"):
            pass  # No retrieval needed

        else:
            # Fallback: candidates + chunks, KB if available
            _run("rule_candidate", RuleCandidateRetriever, self._db)
            _run("document_chunk", DocumentChunkRetriever, self._db)
            if capabilities.get("knowledge_base"):
                _run("knowledge_base", KnowledgeBaseRetriever, self._db)

        # ── Deduplicate ───────────────────────────────────────────────────────
        seen: set[tuple] = set()
        deduped: list[EvidenceItem] = []
        for ev in all_evidence:
            key = _dedup_key(ev)
            if key not in seen:
                seen.add(key)
                deduped.append(ev)
        decision.dedup_removed = len(all_evidence) - len(deduped)

        # ── Rank ──────────────────────────────────────────────────────────────
        ranked = _rank_evidence(deduped, intent, agent_req.question)
        decision.rank_reason = f"Ranked by source priority for intent={intent}"

        # ── Add inventory-specific limitation for compliance questions ─────────
        if intent in _COMPLIANCE_INTENTS and "compliance_scan" in all_unavailable:
            # Remove compliance from unavailable — inventory evidence IS valid
            all_unavailable = [s for s in all_unavailable if s != "compliance_scan"]
            inv_evidence = [e for e in ranked if e.source_type == "inventory"]
            if inv_evidence:
                all_warnings.append(
                    "Inventory data is available and returned matching devices/components, "
                    "but the compliance scan engine is not connected yet. "
                    "I can show potential matching inventory, but I cannot confirm violation status "
                    "without scan results."
                )
            else:
                all_warnings.append(
                    "Compliance scan engine is not connected. "
                    "Inventory is available but no matching devices were found for this query."
                )

        return RetrievalResult(
            evidence=ranked[: agent_req.max_evidence],
            unavailable_sources=list(dict.fromkeys(all_unavailable)),
            warnings=list(dict.fromkeys(all_warnings)),
            retrievers_used=list(dict.fromkeys(all_retrievers)),
        )
