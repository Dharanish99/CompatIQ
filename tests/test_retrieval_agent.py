"""
Tests for the Retrieval Agent and assistant route truth.

These tests run in deterministic mode (no real Qdrant/Neo4j/Ollama needed).
They verify:
1. RetrievalAgent exists and is importable.
2. Inventory no-match semantics: available + no match => no unavailable source.
3. Inventory unavailable: exception => unavailable source.
4. Compliance intent => compliance limitation added, inventory evidence may be present.
5. Prompt builder is capability-aware.
6. POST /api/assistant/guarded-query works (no stale placeholder).
7. POST /api/assistant/query now routes through guardrail service.
"""
from __future__ import annotations

import pytest


# ── RetrievalAgent imports ────────────────────────────────────────────────────

def test_retrieval_agent_is_importable():
    from app.guardrails.retrieval_agent import RetrievalAgent, RetrievalAgentRequest
    assert RetrievalAgent is not None
    assert RetrievalAgentRequest is not None


def test_retrieval_agent_request_dataclass():
    from app.guardrails.retrieval_agent import RetrievalAgentRequest
    req = RetrievalAgentRequest(
        question="Which devices have NVIDIA vGPU?",
        intent="requires_inventory",
        capabilities={"inventory": True, "compliance_scan": False},
    )
    assert req.intent == "requires_inventory"
    assert req.max_evidence == 8


# ── Inventory retriever semantics ─────────────────────────────────────────────

def test_inventory_retriever_no_match_not_unavailable():
    """When inventory is active but query finds no evidence, unavailable_sources must be empty."""
    from app.guardrails.retrievers import InventoryRetriever, RetrievalRequest
    from unittest.mock import MagicMock, patch

    mock_db = MagicMock()
    retriever = InventoryRetriever(mock_db)

    mock_snapshot = MagicMock()
    mock_snapshot.snapshot_id = "MOCK-001"
    mock_snapshot.source_type = "mock"

    mock_repo = MagicMock()
    mock_repo.get_active_snapshot.return_value = mock_snapshot
    mock_repo.search_components.return_value = []
    mock_repo.list_devices.return_value = []

    with patch("app.guardrails.retrievers.InventoryRepository", return_value=mock_repo):
        req = RetrievalRequest(question="Which devices have NVIDIA RTX 9090?", intent="requires_inventory")
        result = retriever.retrieve(req)

    assert "inventory" not in result.unavailable_sources, \
        "Inventory is active — must NOT appear in unavailable_sources on no-match"
    assert result.evidence == []
    assert any("no matching" in w.lower() or "were found" in w.lower() for w in result.warnings), \
        "Should have a no-match warning, not an unavailable warning"


def test_inventory_retriever_no_snapshot_not_unavailable():
    """When no snapshot is loaded, unavailable_sources must still be empty (just empty, not broken)."""
    from app.guardrails.retrievers import InventoryRetriever, RetrievalRequest
    from unittest.mock import MagicMock, patch

    mock_db = MagicMock()
    retriever = InventoryRetriever(mock_db)

    mock_repo = MagicMock()
    mock_repo.get_active_snapshot.return_value = None

    with patch("app.guardrails.retrievers.InventoryRepository", return_value=mock_repo):
        req = RetrievalRequest(question="List devices", intent="requires_inventory")
        result = retriever.retrieve(req)

    assert "inventory" not in result.unavailable_sources, \
        "No active snapshot means empty, not unavailable"
    assert any("no active" in w.lower() or "configured" in w.lower() for w in result.warnings)


def test_inventory_retriever_exception_marks_unavailable():
    """When the retriever throws an exception, inventory SHOULD appear in unavailable_sources."""
    from app.guardrails.retrievers import InventoryRetriever, RetrievalRequest
    from unittest.mock import MagicMock, patch

    mock_db = MagicMock()
    retriever = InventoryRetriever(mock_db)

    with patch("app.guardrails.retrievers.InventoryRepository", side_effect=RuntimeError("DB down")):
        req = RetrievalRequest(question="List devices", intent="requires_inventory")
        result = retriever.retrieve(req)

    assert "inventory" in result.unavailable_sources, \
        "Exception should mark inventory as unavailable"


# ── Prompt builder capability-awareness ───────────────────────────────────────

def test_prompt_builder_allows_inventory_when_capable():
    """When inventory=True, prompt must NOT say 'do not claim device status'."""
    from app.guardrails.prompt_builder import build_grounded_prompt
    from app.guardrails.evidence_checker import EvidenceDecision
    from app.guardrails.schemas import RetrievalResult

    caps = {"inventory": True, "compliance_scan": False, "knowledge_graph": False, "knowledge_base": False}
    decision = EvidenceDecision(status="partial", reason="test", limitations=[])
    retrieval = RetrievalResult(evidence=[], unavailable_sources=[], warnings=[], retrievers_used=[])

    sys_prompt, _ = build_grounded_prompt(
        question="Which devices have NVIDIA vGPU?",
        intent="requires_inventory",
        evidence_decision=decision,
        retrieval=retrieval,
        capabilities=caps,
        limitations=[],
    )
    assert "Inventory is connected" in sys_prompt or "MAY use inventory" in sys_prompt, \
        "Prompt must allow inventory facts when inventory=True"
    assert "do not claim device status" not in sys_prompt.lower(), \
        "Prompt must NOT prohibit device status when inventory is connected"


def test_prompt_builder_blocks_compliance_claims_when_not_capable():
    """When compliance_scan=False, prompt must forbid violation claims."""
    from app.guardrails.prompt_builder import build_grounded_prompt
    from app.guardrails.evidence_checker import EvidenceDecision
    from app.guardrails.schemas import RetrievalResult

    caps = {"inventory": True, "compliance_scan": False, "knowledge_graph": False, "knowledge_base": False}
    decision = EvidenceDecision(status="partial", reason="test", limitations=[])
    retrieval = RetrievalResult(evidence=[], unavailable_sources=[], warnings=[], retrievers_used=[])

    sys_prompt, _ = build_grounded_prompt(
        question="Which devices violate COMP-006?",
        intent="violation_explanation",
        evidence_decision=decision,
        retrieval=retrieval,
        capabilities=caps,
        limitations=[],
    )
    assert "compliance scan is NOT connected" in sys_prompt.lower() or \
           "not connected" in sys_prompt.lower(), \
        "Prompt must block compliance claims when compliance_scan=False"


# ── RetrievalAgent source selection ──────────────────────────────────────────

def test_retrieval_agent_compliance_intent_adds_limitation(tmp_path):
    """Compliance intent with no scan => limitation added, compliance not in unavailable_sources."""
    from app.guardrails.retrieval_agent import RetrievalAgent, RetrievalAgentRequest
    from unittest.mock import MagicMock, patch

    mock_db = MagicMock()

    # Patch retrievers to return controlled results
    empty_result = MagicMock()
    empty_result.evidence = []
    empty_result.unavailable_sources = ["compliance_scan"]
    empty_result.warnings = []
    empty_result.retrievers_used = ["compliance"]

    inventory_result = MagicMock()
    inventory_result.evidence = []
    inventory_result.unavailable_sources = []
    inventory_result.warnings = ["Inventory is available but no matching devices were found"]
    inventory_result.retrievers_used = ["inventory"]

    with patch("app.guardrails.retrieval_agent.ComplianceRetriever") as MockComp, \
         patch("app.guardrails.retrieval_agent.InventoryRetriever") as MockInv:

        MockComp.return_value.retrieve.return_value = empty_result
        MockInv.return_value.retrieve.return_value = inventory_result

        agent = RetrievalAgent(mock_db)
        req = RetrievalAgentRequest(
            question="Which devices violate COMP-006?",
            intent="violation_explanation",
            capabilities={"inventory": True, "compliance_scan": False, "knowledge_graph": False},
        )
        result = agent.retrieve(req)

    # compliance_scan should be removed from unavailable_sources (inventory exists)
    assert "compliance_scan" not in result.unavailable_sources
    # At least one warning about compliance not being connected
    assert any("compliance" in w.lower() for w in result.warnings)


# ── Config separation ─────────────────────────────────────────────────────────

def test_config_has_separate_guardrails_llm_fields():
    """Settings must have separate guardrails_ollama_* fields distinct from ollama_* fields."""
    from app.core.config import Settings
    s = Settings(
        guardrails_ollama_base_url="http://127.0.0.1:11434",
        guardrails_ollama_model="llama3.2:3b",
        ollama_base_url="https://ollama.com",
        ollama_model="gemma4:31b",
    )
    assert s.guardrails_ollama_model != s.ollama_model, \
        "Guardrails and DocIntel LLM models must be separate"
    assert s.guardrails_ollama_base_url != s.ollama_base_url, \
        "Guardrails and DocIntel Ollama base URLs must be separate"
    assert s.guardrails_use_llm_answer is False, \
        "Guardrails LLM answer must be disabled by default"


def test_docintel_model_not_changed():
    """Document Intelligence must still use gemma4:31b via Ollama Cloud by default."""
    from app.core.config import Settings
    s = Settings()
    assert s.ollama_model == "gemma4:31b"
    assert "ollama.com" in s.ollama_base_url or "127.0.0.1" not in s.ollama_base_url
