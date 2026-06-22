from fastapi import APIRouter

from app.core.config import get_settings
from app.core.database import check_database_connection
from app.db.session import SessionLocal
from app.services.llm_service import LLMServiceFactory

router = APIRouter(prefix="/health", tags=["Health"])


@router.get("")
def health_check() -> dict:
    return {
        "status": "ok",
        "service": get_settings().app_name,
        "version": "0.1.0",
    }


@router.get("/db")
def database_health_check() -> dict:
    return check_database_connection(SessionLocal)


@router.get("/llm")
def llm_health_check(deep: bool = False) -> dict:
    """Report LLM health for both lanes separately.

    Lane 1: Document Intelligence (gemma4:31b via Ollama Cloud) — unchanged.
    Lane 2: Guardrails / Retrieval Assistant (llama3.2:3b via local Ollama).
    """
    settings = get_settings()

    # ── Lane 1: Document Intelligence LLM ────────────────────────────────────
    docintel_status = "ok" if settings.use_mock_llm else "configured"
    docintel_info: dict = {
        "provider": settings.llm_provider,
        "model": settings.ollama_model,
        "base_url": settings.ollama_base_url,
        "generate_path": settings.ollama_generate_path,
        "use_mock_llm": settings.use_mock_llm,
        "api_key_present": bool(settings.ollama_api_key),
        "status": docintel_status,
    }
    if deep and not settings.use_mock_llm:
        try:
            service = LLMServiceFactory.create(settings)
            service.generate_json('Return JSON: {"ok": true}')
            docintel_info["status"] = "ok"
        except Exception as exc:
            docintel_info["status"] = "error"
            docintel_info["error"] = str(exc)

    # ── Lane 2: Guardrails / Retrieval Assistant LLM ─────────────────────────
    guardrails_status = "configured"
    guardrails_error: str | None = None
    if deep or True:   # always probe local Ollama status (non-crashing)
        try:
            import httpx
            tags_url = f"{settings.guardrails_ollama_base_url.rstrip('/')}/api/tags"
            resp = httpx.get(tags_url, timeout=3.0)
            models = [m.get("name", "") for m in (resp.json() or {}).get("models", [])]
            model_available = settings.guardrails_ollama_model in models or any(
                settings.guardrails_ollama_model in m for m in models
            )
            guardrails_status = "available" if model_available else "local_ollama_running_model_not_found"
        except Exception as exc:
            guardrails_status = "unavailable"
            guardrails_error = f"Local Ollama not reachable: {exc}"

    guardrails_info: dict = {
        "provider": settings.guardrails_llm_provider,
        "model": settings.guardrails_ollama_model,
        "base_url": settings.guardrails_ollama_base_url,
        "generate_path": settings.guardrails_ollama_generate_path,
        "use_llm_answer": settings.guardrails_use_llm_answer,
        "status": guardrails_status,
    }
    if guardrails_error:
        guardrails_info["error"] = guardrails_error

    return {
        "document_intelligence_llm": docintel_info,
        "guardrails_llm": guardrails_info,
        # Legacy flat fields for backward compat with existing callers
        "provider": settings.llm_provider,
        "model": settings.ollama_model,
        "status": docintel_status,
    }

