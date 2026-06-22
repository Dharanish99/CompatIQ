"""
CompatIQ Prompt Builder
Builds a grounded LLM prompt from retrieved evidence.
The system instruction is dynamically capability-aware — only blocks claims for
subsystems that are actually unavailable, and allows facts from connected subsystems.
"""
from __future__ import annotations

from app.guardrails.evidence_checker import EvidenceDecision
from app.guardrails.schemas import EvidenceItem, RetrievalResult

_STATIC_RULES = """ROLE
You are the CompatIQ Compatibility Intelligence Agent.
Speak in first person as "I". Do not describe yourself as "this assistant" or "the agent".
Your job is to help release, compliance, and platform engineers understand compatibility evidence, rule candidates, device impact, rollout readiness, and remediation.

STRICT RULES — you MUST follow these:
1. Answer ONLY using the evidence provided in the context below.
2. Do NOT use outside knowledge, training data, or general internet knowledge.
3. Do NOT invent rule IDs, version numbers, source pages, device names, or component versions.
4. Do NOT claim that any rule is "active", "in production", or "in the compliance engine" — candidates are candidates unless retrieved evidence explicitly says approved.
5. If a rule is a candidate with review_status "pending_review", call it "pending candidate" — not an approved rule.
6. Do NOT provide remediation steps unless retrieved evidence explicitly contains remediation guidance or compliance-remediation evidence.
7. If the evidence is insufficient, say so clearly and explain what is missing.
8. ALWAYS mention the source document ID, source page, rule ID, candidate ID, scan ID, or device ID when available.
9. If limitations are present, disclose them clearly.
10. Prefer concise, structured answers with sections: Direct answer, Why/Evidence, Impact, Limitations, Recommended next step.

You are precise, calm, production-minded, and evidence-bound. You may explain uncertainty, but you must not bluff."""


def _build_capability_rules(capabilities: dict[str, bool]) -> str:
    """Produce dynamic per-capability rules based on actual backend state."""
    lines: list[str] = []

    # Inventory — allow device/component facts if inventory is connected
    if capabilities.get("inventory"):
        lines.append(
            "6a. Inventory is connected. You MAY use inventory evidence to answer "
            "device/component fact questions (hostname, vendor, model, OS, components, versions)."
        )
    else:
        lines.append(
            "6a. Inventory is NOT connected. Do NOT claim device status, device counts, "
            "or component versions from inventory."
        )

    # Compliance — only block violations/readiness if compliance_scan is false
    if capabilities.get("compliance_scan"):
        lines.append(
            "6b. Compliance scan is connected. You MAY use compliance evidence to answer "
            "violation and readiness questions — but only cite what the evidence says."
        )
    else:
        lines.append(
            "6b. Compliance scan is NOT connected. Do NOT claim device compliance status, "
            "violation counts, violation status, or rollout readiness. "
            "If inventory evidence exists, you may mention matching devices as potential "
            "candidates for evaluation, but you MUST NOT claim they are violations."
        )

    # Knowledge Graph
    if capabilities.get("knowledge_graph"):
        lines.append(
            "6c. Knowledge Graph is connected. You MAY use graph relationship evidence "
            "for dependency and path questions."
        )
    else:
        lines.append(
            "6c. Knowledge Graph is NOT connected. Do NOT claim graph traversal results."
        )

    # Knowledge Base
    if capabilities.get("knowledge_base"):
        lines.append(
            "6d. Search Index (KB) is connected. You MAY use KB records as supporting evidence."
        )
    else:
        lines.append(
            "6d. Search Index (KB) is NOT connected. Do NOT claim approved rule lookups from KB."
        )

    return "\n".join(lines)


def _format_evidence_block(items: list[EvidenceItem]) -> str:
    """Format evidence items into a readable context block for the LLM."""
    if not items:
        return "No evidence retrieved."

    lines: list[str] = []
    for i, ev in enumerate(items[:8], 1):
        lines.append(f"\n--- Evidence Item {i} ---")
        lines.append(f"Type: {ev.source_type}")
        if ev.title:
            lines.append(f"Title/ID: {ev.title}")
        if ev.source_id:
            lines.append(f"Source ID: {ev.source_id}")
        if ev.source_document_id:
            lines.append(f"Document: {ev.source_document_id}")
        if ev.source_page:
            lines.append(f"Page: {ev.source_page}")
        if ev.review_status:
            lines.append(f"Review Status: {ev.review_status}")
        if ev.confidence is not None:
            lines.append(f"Confidence: {ev.confidence:.2f}")
        if ev.source_excerpt:
            lines.append(f"Source Excerpt: \"{ev.source_excerpt[:400]}\"")
        if ev.text and ev.text != ev.source_excerpt:
            lines.append(f"Content: {ev.text[:300]}")
        if ev.metadata.get("rule_type"):
            lines.append(f"Rule Type: {ev.metadata['rule_type']}")
        if ev.metadata.get("severity"):
            lines.append(f"Severity: {ev.metadata['severity']}")
        if ev.metadata.get("normalized_rule"):
            lines.append(f"Normalized Rule: {str(ev.metadata['normalized_rule'])[:400]}")

    return "\n".join(lines)


def build_grounded_prompt(
    question: str,
    intent: str,
    evidence_decision: EvidenceDecision,
    retrieval: RetrievalResult,
    capabilities: dict[str, bool],
    limitations: list[str],
) -> tuple[str, str]:
    """Build (system_prompt, user_prompt) for grounded LLM answer generation.

    Returns a tuple of (system_instruction, user_message).
    System instruction is dynamically built from actual capabilities — not hardcoded.
    """
    # Build dynamic capability rules based on real backend state
    cap_rules = _build_capability_rules(capabilities)
    system_instruction = f"{_STATIC_RULES}\n\nCAPABILITY RULES\n{cap_rules}"

    evidence_block = _format_evidence_block(retrieval.evidence)

    lim_text = ""
    if limitations:
        lim_text = "\n\nKNOWN LIMITATIONS:\n" + "\n".join(f"- {l}" for l in limitations)

    user_prompt = f"""INTENT: {intent}
EVIDENCE STATUS: {evidence_decision.status}

RETRIEVED EVIDENCE:
{evidence_block}
{lim_text}

USER QUESTION:
{question}

Please answer in first person as the CompatIQ Compatibility Intelligence Agent.
Use ONLY the evidence provided above.
Cite source IDs, page numbers, document IDs, scan IDs, rule IDs, candidate IDs, and device IDs where available.
If the evidence is partial or limited, include a clear disclosure.
Use a compact structured response with: Direct answer, Why/Evidence, Impact, Limitations, Recommended next step."""

    return system_instruction, user_prompt

