from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.assistant_guarded import router as assistant_guarded_router
from app.api.chunks import router as chunks_router
from app.api.compliance import router as compliance_router
from app.api.debug import router as debug_router
from app.api.documents import router as documents_router
from app.api.export import router as export_router
from app.api.frontend_compat import router as frontend_compat_router
from app.api.health import router as health_router
from app.api.inventory import router as inventory_router
from app.api.knowledge_map import router as knowledge_map_router
from app.api.rule_candidates import router as rule_candidates_router
from app.api.sync import router as sync_router
from app.core.config import get_settings
from app.core.errors import AppError, app_error_handler
from app.core.logging import configure_logging
from app.db.session import Base, engine


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Create all database tables on startup (idempotent — skips existing tables)."""
    if engine is not None:
        import app.db.models  # noqa: F401 — ensure all models are imported before create_all
        Base.metadata.create_all(bind=engine)
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.app_debug)

    app = FastAPI(
        title=settings.app_name,
        version="0.2.0",
        debug=settings.app_debug,
        lifespan=lifespan,
        openapi_tags=[
            {"name": "Health", "description": "Service, database, and LLM health checks."},
            {"name": "Documents", "description": "Upload, profile, extract, and run document intelligence."},
            {"name": "Chunks", "description": "Read extracted document chunks."},
            {"name": "Rule Candidates", "description": "Read, normalize, and export rule candidates."},
            {"name": "Inventory", "description": "PostgreSQL-backed device inventory. Seed mock data or load enterprise inventory."},
            {"name": "Compliance", "description": "Deterministic advisory compatibility scans against reviewed/staged rules and inventory."},
            {"name": "Debug", "description": "Demo and diagnostics endpoints."},
            {"name": "Export", "description": "Integration export endpoints for teammate services."},
            {"name": "Assistant", "description": "Guarded assistant pipeline with scope, intent, evidence, and output validation."},
            {"name": "Sync", "description": "Per-document KB/KG sync: writes to PostgreSQL first, then optionally projects to Qdrant (Search Index) and Neo4j (Relationship Graph)."},
            {"name": "Knowledge Map", "description": "Per-document knowledge output: supported systems, components, requirements, and relationship paths from PostgreSQL."},
        ],
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.add_exception_handler(AppError, app_error_handler)
    app.include_router(health_router, prefix="/api")
    app.include_router(documents_router, prefix="/api")
    app.include_router(chunks_router, prefix="/api")
    app.include_router(debug_router, prefix="/api")
    app.include_router(export_router, prefix="/api")
    app.include_router(rule_candidates_router, prefix="/api")
    app.include_router(compliance_router, prefix="/api")
    app.include_router(frontend_compat_router, prefix="/api")
    app.include_router(assistant_guarded_router, prefix="/api")
    app.include_router(sync_router, prefix="/api")
    app.include_router(inventory_router, prefix="/api")
    app.include_router(knowledge_map_router, prefix="/api")

    return app


app = create_app()
