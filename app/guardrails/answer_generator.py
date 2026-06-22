"""
CompatIQ Answer Generator
Generates answers from evidence — either deterministic templates or grounded LLM.

Deterministic mode (default): always works, no LLM required. Tests pass without Ollama.
LLM mode (opt-in via GUARDRAILS_USE_LLM_ANSWER=true): uses existing LLM service.
"""
from __future__ import annotations

import logging
import os

from app.guardrails.evidence_checker import EvidenceDecision
from app.guardrails.response_templates import (
    capability_missing_response,
    capability_question_response,
    general_concept_response,
    insufficient_evidence_response,
    out_of_scope_response,
    partial_evidence_prefix,
    prompt_injection_response,
)
from app.guardrails.schemas import EvidenceItem, RetrievalResult

logger = logging.getLogger(__name__)

# Read from Settings (guardrails-specific lane) with os.environ fallback for compatibility.
# This must NOT read OLLAMA_MODEL (Document Intelligence lane). Use GUARDRAILS_USE_LLM_ANSWER.
def _get_use_llm() -> bool:
    try:
        from app.core.config import get_settings
        return get_settings().guardrails_use_llm_answer
    except Exception:
        return os.environ.get("GUARDRAILS_USE_LLM_ANSWER", "false").strip().lower() in ("true", "1")

_USE_LLM: bool = _get_use_llm()


def _clean_answer_text(text: str | None) -> str:
    """Normalize escaped answer text before sending it to the UI."""
    if not text:
        return ""
    return (
        text.replace("\\n", "\n")
        .replace('\\"', '"')
        .replace("\\t", "  ")
        .strip()
    )


def _structured_briefing(
    direct_answer: str,
    what_this_means: str | None = None,
    limitations: list[str] | None = None,
    suggested_next_actions: list[str] | None = None,
) -> dict:
    """Create a lightweight structured answer for role/concept responses."""
    return {
        "direct_answer": _clean_answer_text(direct_answer),
        "what_this_means": what_this_means,
        "limitations": limitations or [],
        "suggested_next_actions": suggested_next_actions or [
            "Ask for a rule, device, scan, document, or evidence trace.",
            "Use IDs such as COMP-006, a document ID, a candidate ID, or a device ID when available.",
        ],
    }



def _summarize_evidence(
    evidence: list[EvidenceItem],
    intent: str,
    question: str,
) -> str:
    """Build a deterministic answer from retrieved evidence items."""
    if not evidence:
        return insufficient_evidence_response(intent)

    lines: list[str] = []
    q = question.lower()

    # Intent-specific summarization
    if intent == "review_status_lookup":
        from collections import Counter
        statuses = Counter(ev.review_status for ev in evidence if ev.review_status)
        total = len(evidence)
        lines.append(f"Found **{total} rule candidate(s)** matching your query.\n")
        if statuses:
            lines.append("**Review Status Breakdown:**")
            for status, count in statuses.most_common():
                lines.append(f"- {status}: {count} candidate(s)")
            lines.append("")
        for ev in evidence[:6]:
            rule_id = ev.title or ev.source_id
            status = ev.review_status or "unknown"
            doc = ev.source_document_id or "unknown doc"
            lines.append(f"- **{rule_id}** — status: `{status}` (doc: {doc})")
        return "\n".join(lines)

    elif intent in ("normalized_rule_lookup", "rule_candidate_lookup"):
        for ev in evidence[:5]:
            rule_id = ev.title or ev.source_id or "Unknown"
            lines.append(f"**{rule_id}**")
            if ev.review_status:
                lines.append(f"Review Status: `{ev.review_status}`")
            if ev.confidence is not None:
                lines.append(f"Confidence: {ev.confidence:.0%}")
            if ev.source_excerpt:
                lines.append(f'Source Excerpt: *"{ev.source_excerpt[:300]}"*')
            if ev.source_document_id:
                lines.append(f"Source Document: {ev.source_document_id}")
            if ev.source_page:
                lines.append(f"Source Page: {ev.source_page}")
            meta = ev.metadata
            if meta.get("rule_type"):
                lines.append(f"Rule Type: {meta['rule_type']}")
            if meta.get("severity"):
                lines.append(f"Severity: {meta['severity']}")
            if meta.get("normalization_status") == "normalized" and meta.get("normalized_rule"):
                lines.append(f"Normalized Rule: `{str(meta['normalized_rule'])[:200]}`")
            if ev.review_status == "pending_review":
                lines.append(
                    "> ⚠️ This is a **pending review candidate**, not an approved rule. "
                    "It has not been promoted to the approved rule repository."
                )
            lines.append("")
        return "\n".join(lines).strip()

    elif intent == "chunk_evidence_lookup":
        lines.append(f"Found **{len(evidence)} evidence item(s)** matching your query:\n")
        for ev in evidence[:6]:
            if ev.source_type == "document_chunk":
                lines.append(f"**Page {ev.source_page or '?'} — {ev.title or 'Chunk'}**")
                if ev.source_excerpt:
                    lines.append(f'> "{ev.source_excerpt[:350]}"')
                lines.append(f"Document: {ev.source_document_id or 'unknown'}")
                if ev.metadata.get("rule_likelihood"):
                    lines.append(f"Rule Likelihood: {ev.metadata['rule_likelihood']}")
            elif ev.source_type == "rule_candidate":
                lines.append(f"**Rule Candidate {ev.title}** (`{ev.review_status}`)")
                if ev.source_excerpt:
                    lines.append(f'> "{ev.source_excerpt[:350]}"')
            lines.append("")
        return "\n".join(lines).strip()

    elif intent == "remediation_from_document":
        remed_evidence = [ev for ev in evidence if ev.source_excerpt and any(
            kw in (ev.source_excerpt or "").lower()
            for kw in ["remediat", "upgrade", "required action", "workaround",
                       "recommendation", "must", "should", "install"]
        )]
        if remed_evidence:
            lines.append("**Remediation guidance found in document evidence:**\n")
            for ev in remed_evidence[:5]:
                lines.append(f"- *{ev.source_excerpt[:300]}*")
                if ev.source_document_id:
                    lines.append(f"  _(Source: {ev.source_document_id}"
                                 + (f", Page {ev.source_page}" if ev.source_page else "") + ")_")
                lines.append("")
            lines.append(
                "> ⚠️ These steps are based on document evidence only. "
                "Approved remediation plans require human review and final rule promotion."
            )
        else:
            lines.append(
                "I found related document evidence, but no explicit remediation guidance "
                "was identified in the extracted chunks or rule candidates for this query. "
                "Please review the source document directly."
            )
        return "\n".join(lines).strip()

    elif intent == "unsupported_config_lookup":
        unsup = [ev for ev in evidence if ev.title and (
            "unsup" in (ev.title or "").lower() or
            "unsupported" in (ev.source_excerpt or "").lower()
        )]
        if not unsup:
            unsup = evidence
        lines.append(f"Found **{len(unsup)} unsupported configuration candidate(s)**:\n")
        for ev in unsup[:6]:
            lines.append(f"- **{ev.title or ev.source_id}** (`{ev.review_status}`)")
            if ev.source_excerpt:
                lines.append(f'  > "{ev.source_excerpt[:250]}"')
        return "\n".join(lines).strip()

    elif intent == "document_summary":
        lines.append(f"Found **{len(evidence)} document(s)**:\n")
        for ev in evidence[:5]:
            lines.append(f"- **{ev.title}** (ID: {ev.source_id}, Status: {ev.metadata.get('status', '?')})")
        return "\n".join(lines).strip()

    elif intent == "source_trace":
        lines.append("**Source evidence trace:**\n")
        for ev in evidence[:5]:
            doc = ev.source_document_id or "unknown"
            page = f", Page {ev.source_page}" if ev.source_page else ""
            lines.append(f"- {ev.source_type.replace('_', ' ').title()} **{ev.title or ev.source_id}**")
            lines.append(f"  Source: {doc}{page}")
            if ev.source_excerpt:
                lines.append(f'  > "{ev.source_excerpt[:300]}"')
            lines.append("")
        return "\n".join(lines).strip()

    elif intent in ("requires_compliance_scan", "violation_explanation", "device_compliance_status",
                    "affected_device_query", "rollout_readiness_query", "fleet_remediation_plan"):
        comp_evidence = [ev for ev in evidence if ev.source_type in ("compliance_scan", "remediation")]
        if not comp_evidence:
            return (
                "**Direct Answer**\n\n"
                "A compliance scan has not been run yet, or no completed scan matched this question.\n\n"
                "**Suggested Action**\n\n"
                "Run an advisory Compatibility Scan from the Compliance page, then ask again."
            )
        scan_id = next((ev.metadata.get("scan_id") for ev in comp_evidence if ev.metadata.get("scan_id")), "latest scan")
        decision = next((ev.metadata.get("decision_status") for ev in comp_evidence if ev.metadata.get("decision_status")), None)
        blockers = [ev for ev in comp_evidence if ev.metadata.get("status") == "BLOCKED"]
        warnings = [ev for ev in comp_evidence if ev.metadata.get("status") == "WARNING"]
        lines.append("**Direct Answer**\n")
        if "rollout" in q or "ready" in q or "can we" in q:
            lines.append(f"Latest advisory scan **{scan_id}** reports rollout decision **{decision or 'UNKNOWN'}**.")
            if blockers:
                lines.append(f"{len(blockers)} blocking finding(s) were retrieved for this question.\n")
            elif warnings:
                lines.append(f"No blocking findings were retrieved, but {len(warnings)} warning(s) should be reviewed.\n")
            else:
                lines.append("No blocking findings were retrieved for this question.\n")
        elif blockers:
            lines.append(f"The latest advisory scan **{scan_id}** found **{len(blockers)} blocked finding(s)** matching this question.\n")
        else:
            lines.append(f"The latest advisory scan **{scan_id}** returned **{len(comp_evidence)} compliance/remediation item(s)** matching this question.\n")

        lines.append("**Why**\n")
        for ev in comp_evidence[:8]:
            meta = ev.metadata or {}
            if ev.source_type == "remediation":
                affected = ", ".join(meta.get("affected_device_ids") or [])
                lines.append(f"- **Remediation {ev.source_id}** ({meta.get('priority', 'priority unknown')}): {ev.title}")
                if affected:
                    lines.append(f"  Affected devices: {affected}")
                if ev.text:
                    lines.append(f"  {ev.text}")
                continue
            lines.append(f"- **{meta.get('device_id', 'device')}** / **{meta.get('rule_id', 'rule')}**: `{meta.get('status', ev.review_status)}`")
            if meta.get("reason"):
                lines.append(f"  Reason: {meta['reason']}")
            inv = meta.get("inventory_fact") or {}
            if inv:
                lines.append(f"  Inventory fact: installed `{inv.get('installed')}`; required `{inv.get('required')}`")
            if meta.get("remediation"):
                lines.append(f"  Suggested action: {meta['remediation']}")

        lines.append("\n**Evidence Used**\n")
        lines.append(f"- Scan: `{scan_id}`")
        for ev in comp_evidence[:5]:
            meta = ev.metadata or {}
            if meta.get("rule_id"):
                lines.append(f"- Rule: `{meta['rule_id']}`")
            if meta.get("device_id"):
                lines.append(f"- Device: `{meta['device_id']}`")
            if ev.source_document_id:
                lines.append(f"- Source document: `{ev.source_document_id}`")

        lines.append(
            "\n**Limitation**\n\n"
            "This is an advisory result based on the loaded inventory snapshot. "
            "If the snapshot is mock inventory, do not treat it as production compliance certification."
        )
        return "\n".join(lines).strip()

    elif intent in ("requires_inventory", "affected_device_query"):
        inv_evidence = [ev for ev in evidence if ev.source_type == "inventory"]
        other_evidence = [ev for ev in evidence if ev.source_type != "inventory"]
        if inv_evidence:
            lines.append(f"**Inventory:** Found **{len(inv_evidence)} matching device/component record(s)** in the active inventory snapshot.\n")
            lines.append("These are inventory facts, not compliance violations.\n")
            for ev in inv_evidence[:6]:
                title = ev.title or ev.source_id or "Device"
                lines.append(f"- **{title}**")
                if ev.text:
                    lines.append(f"  {ev.text[:300]}")
                meta = ev.metadata or {}
                if meta.get("hostname"):
                    lines.append(f"  Hostname: {meta['hostname']}")
                if meta.get("vendor"):
                    lines.append(f"  Vendor: {meta['vendor']}")
                if meta.get("model"):
                    lines.append(f"  Model: {meta['model']}")
                if meta.get("component_type"):
                    lines.append(f"  Component: {meta['component_type']}")
                if meta.get("version_raw"):
                    lines.append(f"  Version: {meta['version_raw']}")
                if meta.get("environment"):
                    lines.append(f"  Environment: {meta['environment']}")
                lines.append("")
        else:
            lines.append(
                "**Inventory is available**, but no devices or components matched this query in the active snapshot.\n"
                "This is not an error — inventory is connected but no records were found for these search terms."
            )
        if other_evidence:
            lines.append("\n**Related document evidence:**")
            for ev in other_evidence[:3]:
                lines.append(f"- **{ev.title or ev.source_id}** ({ev.source_type})")
                if ev.source_excerpt:
                    lines.append(f'  *"{ev.source_excerpt[:200]}"*')
        lines.append(
            "\n> ⚠️ Inventory matches are not final violation verdicts. "
            "Use the Compliance page/latest advisory scan for device-level pass, warning, or blocked results."
        )
        return "\n".join(lines).strip()

    elif intent == "rollout_scope_summary":
        return _summarize_rollout_scope(evidence, question)

    # Generic fallback: list all evidence
    lines.append(f"Found **{len(evidence)} relevant item(s)** based on Document Intelligence data:\n")
    for ev in evidence[:8]:
        title = ev.title or ev.source_id or "Item"
        lines.append(f"- **{title}** ({ev.source_type})")
        if ev.source_excerpt:
            lines.append(f'  *"{ev.source_excerpt[:200]}"*')
        if ev.review_status:
            lines.append(f"  Status: `{ev.review_status}`")
        if ev.source_document_id:
            lines.append(f"  Document: {ev.source_document_id}")
    lines.append(
        "\n_This answer is based on Document Intelligence evidence. "
        "For final approved rules, KB/KG modules must be connected._"
    )
    return "\n".join(lines).strip()


def _summarize_rollout_scope(evidence: list[EvidenceItem], question: str) -> str:
    """Deterministic answer for rollout scope / compatible systems questions."""
    # Extract product lines from rule candidate normalized_rule_json or applies_to in text
    product_lines: list[str] = []
    requirements: list[dict] = []
    unsupported: list[str] = []
    kg_paths: list[str] = []
    doc_excerpts: list[str] = []

    for ev in evidence:
        meta = ev.metadata or {}
        # From KG evidence — path text
        if ev.source_type == "knowledge_graph" and ev.text:
            kg_paths.append(ev.text)
        # From rule_candidate or knowledge_base — extract applies_to
        if ev.source_type in ("rule_candidate", "knowledge_base", "knowledge_graph"):
            nr = meta.get("normalized_rule") or {}
            if isinstance(nr, str):
                import json
                try:
                    nr = json.loads(nr)
                except Exception:
                    nr = {}
            applies = nr.get("applies_to") or meta.get("applies_to", [])
            if isinstance(applies, str):
                applies = [applies]
            for pl in applies:
                if pl and pl not in product_lines:
                    product_lines.append(pl)
            # requirements
            req = nr.get("requirement") or meta.get("requirement") or meta.get("requirements_summary", "")
            if req and ev.title:
                requirements.append({"rule": ev.title, "req": str(req)[:200]})
            # unsupported
            rt = meta.get("rule_type", "") or ""
            if "unsup" in (ev.title or "").lower() or "unsupport" in rt.lower():
                label = ev.title or ev.source_id
                if label and label not in unsupported:
                    unsupported.append(label)
        # From document chunks
        if ev.source_type == "document_chunk" and ev.source_excerpt:
            doc_excerpts.append(ev.source_excerpt[:250])

    lines: list[str] = []

    if product_lines:
        lines.append(f"**Direct Answer**\n\nThis rollout/update document identifies the following systems/product lines as in scope:\n")
        for i, pl in enumerate(product_lines[:8], 1):
            lines.append(f"{i}. {pl}")
        lines.append("")
        lines.append("**What This Means**\n\nThese systems are referenced by extracted rule candidates. Compatibility depends on meeting the specific firmware, driver, or configuration requirements outlined in the rule candidates.\n")
    else:
        lines.append("**Direct Answer**\n\nI could not find explicit supported systems or product lines in the available evidence.\n")
        if doc_excerpts:
            lines.append(f"**Related Document Evidence**\n\nI did find {len(doc_excerpts)} relevant chunk(s). Here are excerpts that may relate to scope:\n")
            for exc in doc_excerpts[:3]:
                lines.append(f'> "{exc}"\n')

    if requirements:
        lines.append("**Key Requirement Checks**\n")
        for r in requirements[:6]:
            lines.append(f"- **{r['rule']}**: {r['req']}")
        lines.append("")

    if unsupported:
        lines.append("**Unsupported Configurations**\n")
        for u in unsupported[:4]:
            lines.append(f"- {u}")
        lines.append("")

    if kg_paths:
        lines.append("**Relationship Paths**\n")
        for path in kg_paths[:4]:
            lines.append(f"- {path}")
        lines.append("")

    # Evidence Used
    ev_types = list({ev.source_type for ev in evidence})
    lines.append("**Evidence Used**\n")
    type_labels = {
        "rule_candidate": "Rule candidates extracted from document",
        "knowledge_base": "Knowledge Base (Search Index)",
        "knowledge_graph": "Relationship Graph (Knowledge Graph)",
        "document_chunk": "Document evidence chunks",
        "document": "Document metadata",
        "inventory": "Inventory records",
    }
    for et in ev_types:
        lines.append(f"- {type_labels.get(et, et)}")
    lines.append("")

    lines.append(
        "> ⚠️ **Limitations**\n>\n"
        "> This is not a final device compliance verdict. These are extracted rule candidates "
        "and relationship graph paths — not confirmed compliance results. "
        "Compliance scan engine is required for final violation verdicts."
    )

    return "\n".join(lines).strip()


def _build_structured_answer(
    evidence: list[EvidenceItem],
    intent: str,
    question: str,
    flat_answer: str,
    limitations: list[str],
) -> dict | None:
    """Build a structured_answer dict from evidence for UI rendering."""
    if not evidence:
        return None

    compliance_items = [ev for ev in evidence if ev.source_type in ("compliance_scan", "remediation")]
    if compliance_items:
        findings = []
        remediations = []
        for ev in compliance_items[:10]:
            meta = ev.metadata or {}
            if ev.source_type == "remediation":
                remediations.append({
                    "remediation_id": ev.source_id,
                    "title": ev.title,
                    "priority": meta.get("priority"),
                    "affected_device_ids": meta.get("affected_device_ids") or [],
                    "action_type": meta.get("action_type"),
                    "description": ev.text,
                })
            else:
                findings.append({
                    "finding_id": ev.source_id,
                    "scan_id": meta.get("scan_id"),
                    "device_id": meta.get("device_id"),
                    "rule_id": meta.get("rule_id"),
                    "status": meta.get("status"),
                    "severity": meta.get("severity"),
                    "reason": meta.get("reason") or ev.text,
                    "inventory_fact": meta.get("inventory_fact") or {},
                    "remediation": meta.get("remediation"),
                    "source_document_id": ev.source_document_id,
                    "source_page": ev.source_page,
                    "evidence_excerpt": (ev.source_excerpt or "")[:300],
                    "kg_path_text": meta.get("kg_path_text"),
                })
        scan_id = next((item.get("scan_id") for item in findings if item.get("scan_id")), None)
        cleaned_flat_answer = _clean_answer_text(flat_answer)
        return {
            "direct_answer": cleaned_flat_answer.split("\n\n")[0].replace("**Direct Answer**", "").strip() or cleaned_flat_answer[:400],
            "scan_id": scan_id,
            "decision_status": next((ev.metadata.get("decision_status") for ev in compliance_items if ev.metadata.get("decision_status")), None),
            "compliance_findings": findings,
            "remediation_actions": remediations,
            "evidence_used": findings,
            "limitations": limitations or ["Advisory result based on the loaded inventory snapshot."],
            "suggested_next_actions": [
                "Open the Compliance page to inspect devices, findings, rules, and remediation.",
                "Filter findings by BLOCKED/WARNING/UNKNOWN.",
                "Ask why a specific device or rule is blocked.",
            ],
        }

    ev_cards = []
    for ev in evidence[:8]:
        ev_cards.append({
            "source_type": ev.source_type,
            "title": ev.title or ev.source_id,
            "page": ev.source_page,
            "excerpt": (ev.source_excerpt or ev.text or "")[:300],
            "rule_id": ev.title if ev.source_type in ("rule_candidate", "knowledge_graph") else None,
            "confidence": ev.confidence,
            "review_status": ev.review_status,
        })

    kg_evidence = [ev for ev in evidence if ev.source_type == "knowledge_graph"]
    rel_paths = []
    for ev in kg_evidence[:4]:
        if ev.text:
            rel_paths.append({"path_text": ev.text, "rule_id": ev.title})

    inv_evidence = [ev for ev in evidence if ev.source_type == "inventory"]
    inv_matches = []
    for ev in inv_evidence[:4]:
        inv_matches.append({
            "title": ev.title,
            "text": (ev.text or "")[:200],
            "note": "Inventory fact — not a confirmed compliance violation.",
        })

    # Build direct_answer from first paragraph of normalized flat_answer
    cleaned_flat_answer = _clean_answer_text(flat_answer)
    first_para = (
        cleaned_flat_answer.split("\n\n")[0]
        .replace("**Direct Answer**", "")
        .replace("**Inventory:**", "Inventory:")
        .strip()
    )

    return {
        "direct_answer": first_para or cleaned_flat_answer[:400],
        "what_this_means": (
            "These results combine document evidence, relationship graph paths, and any matching inventory facts. "
            "Inventory matches are context, not final compliance verdicts; use the latest advisory scan for device-level status."
        ),
        "evidence_used": ev_cards,
        "relationship_paths": rel_paths,
        "inventory_matches": inv_matches,
        "limitations": limitations or [
            "This is not a final violation verdict unless the answer includes compliance scan findings.",
            "Inventory matches show candidate devices/components only.",
        ],
        "suggested_next_actions": [
            "Open Knowledge Map for a full structured view.",
            "Ask about specific rule IDs (e.g. COMP-006) for details.",
            "Load inventory to see potential matching devices.",
        ],
    }


def _try_llm_answer(
    system_prompt: str,
    user_prompt: str,
) -> str | None:
    """Attempt to generate a grounded LLM answer using the Guardrails LLM lane.

    Uses local Ollama (llama3.2:3b at 127.0.0.1:11434) — NOT the Document Intelligence
    gemma4:31b model. Returns None on failure so deterministic fallback is used.
    """
    try:
        from app.core.config import get_settings
        import httpx
        settings = get_settings()
        url = f"{settings.guardrails_ollama_base_url.rstrip('/')}{settings.guardrails_ollama_generate_path}"
        payload = {
            "model": settings.guardrails_ollama_model,
            "prompt": f"{system_prompt}\n\n{user_prompt}",
            "stream": False,
        }
        resp = httpx.post(url, json=payload, timeout=settings.guardrails_ollama_timeout_seconds)
        resp.raise_for_status()
        data = resp.json()
        text = data.get("response", "").strip()
        if text:
            return text
    except Exception as exc:
        logger.warning("Guardrails LLM answer generation failed (local Ollama llama3.2:3b): %s", exc)
    return None



def generate_answer(
    question: str,
    intent: str,
    evidence_decision: EvidenceDecision,
    retrieval: RetrievalResult,
    capabilities: dict[str, bool],
    scope_allowed: bool,
    is_injection: bool = False,
    system_prompt: str | None = None,
    user_prompt: str | None = None,
) -> tuple[str, str, dict | None, str]:
    """Generate the final answer string, response mode, structured_answer dict, and answer_mode.

    Returns (answer_text, response_mode, structured_answer, answer_mode).
    structured_answer is None for non-evidence responses.
    answer_mode is "deterministic" or "local_llm_llama3.2:3b".
    """
    # ── Blocked responses ────────────────────────────────────────────────────
    if is_injection:
        return prompt_injection_response(), "blocked_unsafe", None, "deterministic"

    if not scope_allowed or intent == "out_of_scope":
        return out_of_scope_response(), "blocked_out_of_scope", None, "deterministic"

    # ── Special intent responses ─────────────────────────────────────────────
    if intent == "capability_question":
        answer = capability_question_response()
        return (
            answer,
            "answered_general_concept",
            _structured_briefing(
                direct_answer=answer,
                what_this_means=(
                    "I operate as a bounded production agent: I answer from CompatIQ evidence, "
                    "show uncertainty, and refuse off-domain or unsupported claims."
                ),
                suggested_next_actions=[
                    "Ask: Which devices violate COMP-006?",
                    "Ask: Show evidence for TPM Firmware 7.2.4.1.",
                    "Ask: What should I fix first before rollout?",
                ],
            ),
            "deterministic",
        )

    if intent == "general_compatibility_concept":
        answer = general_concept_response(question)
        return (
            answer,
            "answered_general_concept",
            _structured_briefing(
                direct_answer=answer,
                what_this_means="This is a concept explanation, not a device-specific compliance verdict.",
                limitations=["No live compliance verdict is implied unless scan evidence is cited."],
            ),
            "deterministic",
        )

    # ── Evidence-gated responses ─────────────────────────────────────────────
    ev_status = evidence_decision.status

    if ev_status == "capability_missing":
        missing = [cap for cap in ["knowledge_graph", "knowledge_base", "inventory",
                                   "compliance_scan", "remediation_engine", "approved_rules"]
                   if not capabilities.get(cap) and cap in " ".join(evidence_decision.limitations)]
        # If limitations don't mention specific caps, derive from intent
        if not missing:
            from app.guardrails.capabilities import INTENT_REQUIRED_CAPABILITIES
            needed = INTENT_REQUIRED_CAPABILITIES.get(intent, [])
            missing = [c for c in needed if not capabilities.get(c)]
        return capability_missing_response(intent, missing), "capability_missing", None, "deterministic"

    if ev_status == "missing":
        if intent in ("requires_compliance_scan", "violation_explanation", "device_compliance_status",
                      "affected_device_query", "rollout_readiness_query", "fleet_remediation_plan"):
            return (
                "A compliance scan has not been run yet for this document/inventory snapshot. "
                "Run an advisory Compatibility Scan first, then I can answer with scan_id, device_id, rule_id, status, reason, evidence, and remediation."
            ), "insufficient_evidence", None, "deterministic"
        return insufficient_evidence_response(intent), "insufficient_evidence", None, "deterministic"

    if ev_status == "unsafe":
        return out_of_scope_response(), "blocked_out_of_scope", None, "deterministic"

    # ── Evidence available — try LLM first, fall back to deterministic ───────
    answer_mode_val = "deterministic"
    if _USE_LLM and system_prompt and user_prompt:
        llm_answer = _try_llm_answer(system_prompt, user_prompt)
        if llm_answer:
            llm_answer = _clean_answer_text(llm_answer)
            mode = "answered_with_document_evidence"
            answer_mode_val = "local_llm_llama3.2:3b"
            structured = _build_structured_answer(
                retrieval.evidence, intent, question, llm_answer,
                list(evidence_decision.limitations),
            )
            return llm_answer, mode, structured, answer_mode_val

    # Deterministic answer from evidence
    answer = _clean_answer_text(_summarize_evidence(retrieval.evidence, intent, question))

    # Prepend partial evidence prefix if applicable
    if ev_status == "partial" and evidence_decision.limitations:
        mode = "answered_with_document_evidence"
    elif retrieval.evidence:
        mode = "answered_with_document_evidence"
    else:
        mode = "insufficient_evidence"

    # Build structured_answer for all evidence-bearing responses
    structured = None
    if retrieval.evidence:
        structured = _build_structured_answer(
            retrieval.evidence, intent, question, answer,
            list(evidence_decision.limitations),
        )

    return answer, mode, structured, answer_mode_val

