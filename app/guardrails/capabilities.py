"""
CompatIQ Guardrail Capability Matrix
Controls which backend subsystems are currently available.
Driven by env flags to allow future KG/KB/inventory plug-in without code changes.
"""
from __future__ import annotations

import os


DEFAULT_CAPABILITIES: dict[str, bool] = {
    "document_intelligence": True,
    "rule_candidates": True,
    "review_status": True,
    "approved_rules": False,
    "knowledge_base": True,
    "knowledge_graph": True,
    "inventory": True,
    "compliance_scan": True,
    "remediation_engine": True,
    "audit_log": True,
}

# Env-flag names → capability keys
_ENV_FLAGS: dict[str, str] = {
    "GUARDRAILS_KB_ENABLED": "knowledge_base",
    "GUARDRAILS_KG_ENABLED": "knowledge_graph",
    "GUARDRAILS_INVENTORY_ENABLED": "inventory",
    "GUARDRAILS_COMPLIANCE_ENABLED": "compliance_scan",
    "GUARDRAILS_REMEDIATION_ENABLED": "remediation_engine",
    "GUARDRAILS_APPROVED_RULES_ENABLED": "approved_rules",
}


def _kb_is_configured() -> bool:
    """Check real KB configuration: env flag + credentials present."""
    try:
        from app.services.kb_sync_service import kb_is_configured
        return kb_is_configured()
    except Exception:
        return False


def _kg_is_configured() -> bool:
    """Check real KG configuration: env flag + credentials present."""
    try:
        from app.services.kg_sync_service import kg_is_configured
        return kg_is_configured()
    except Exception:
        return False


def get_current_capabilities() -> dict[str, bool]:
    """Return the current capability state.

    KB, KG, and inventory are PostgreSQL-backed capabilities. Optional external
    projections like Qdrant and Neo4j do not control whether the Agent can use
    the Postgres source of truth.
    """
    caps = dict(DEFAULT_CAPABILITIES)

    # Explicit env flags can override defaults.
    for env_key, cap_key in _ENV_FLAGS.items():
        if cap_key in ("knowledge_base", "knowledge_graph"):
            continue  # handled below with credential check
        raw = os.environ.get(env_key, "").strip().lower()
        if raw in ("true", "1", "yes"):
            caps[cap_key] = True
        elif raw in ("false", "0", "no"):
            caps[cap_key] = False

    kb_flag = os.environ.get("GUARDRAILS_KB_ENABLED", "").strip().lower()
    if kb_flag in ("false", "0", "no"):
        caps["knowledge_base"] = False
    elif kb_flag in ("true", "1", "yes", ""):
        caps["knowledge_base"] = _kb_is_configured()

    kg_flag = os.environ.get("GUARDRAILS_KG_ENABLED", "").strip().lower()
    if kg_flag in ("false", "0", "no"):
        caps["knowledge_graph"] = False
    elif kg_flag in ("true", "1", "yes", ""):
        caps["knowledge_graph"] = _kg_is_configured()

    # Compliance is now PostgreSQL-backed and registered with the app. Stale
    # GUARDRAILS_COMPLIANCE_ENABLED=false values should not hide the engine;
    # latest_scan_available is tracked separately for "run a scan first" UX.
    caps["compliance_scan"] = True
    caps["remediation_engine"] = True
    caps["compliance_engine_available"] = True
    caps["latest_scan_available"] = False
    try:
        from app.db.session import SessionLocal
        from app.services.compliance_repository import ComplianceRepository
        if SessionLocal is not None:
            with SessionLocal() as db:
                caps["latest_scan_available"] = ComplianceRepository(db).latest_scan() is not None
    except Exception:
        caps["latest_scan_available"] = False

    return caps


# Intent → required capabilities mapping
INTENT_REQUIRED_CAPABILITIES: dict[str, list[str]] = {
    "document_summary": ["document_intelligence"],
    "document_metadata_lookup": ["document_intelligence"],
    "chunk_evidence_lookup": ["document_intelligence"],
    "rule_candidate_lookup": ["rule_candidates"],
    "normalized_rule_lookup": ["rule_candidates"],
    "source_trace": ["document_intelligence", "rule_candidates"],
    "review_status_lookup": ["review_status"],
    "remediation_from_document": ["document_intelligence"],
    "known_issue_lookup": ["document_intelligence"],
    "unsupported_config_lookup": ["document_intelligence", "rule_candidates"],
    "compatibility_explanation": ["document_intelligence"],
    "general_compatibility_concept": [],          # No retrieval needed
    "handoff_status": ["document_intelligence"],
    "capability_question": [],
    "requires_kb": ["knowledge_base"],
    "rollout_scope_summary": ["document_intelligence"],  # broad rollout/systems questions
    "requires_kg": ["knowledge_graph"],
    "requires_inventory": ["inventory"],
    "requires_compliance_scan": ["compliance_scan"],
    "out_of_scope": [],
    # Future intents — will become real when KB/KG are connected
    "approved_rule_lookup": ["approved_rules"],
    "device_compliance_status": ["inventory", "compliance_scan"],
    "violation_explanation": ["inventory", "compliance_scan", "knowledge_graph"],
    "root_cause_analysis": ["knowledge_graph"],
    "affected_device_query": ["inventory", "compliance_scan"],
    "rollout_readiness_query": ["inventory", "compliance_scan"],
    "fleet_remediation_plan": ["inventory", "compliance_scan", "remediation_engine"],
    "kg_path_query": ["knowledge_graph"],
}
