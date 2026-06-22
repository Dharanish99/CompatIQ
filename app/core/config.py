from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "CompatIQ Document Intelligence Service"
    app_env: str = "development"
    app_debug: bool = True

    database_url: str | None = None

    upload_dir: str = "storage/uploads"
    extracted_dir: str = "storage/extracted"
    export_dir: str = "storage/exports"

    llm_provider: str = "ollama"
    use_mock_llm: bool = True
    allow_mock_llm_rule_extraction: bool = False
    use_mock_ocr: bool = False
    enable_docling: bool = False
    docling_enabled: bool = False
    preferred_parser: str = "docling"
    docling_table_structure: bool = True
    docling_table_mode: str = "accurate"
    docling_ocr_enabled: bool = False
    enable_chandra_ocr: bool = False
    chandra_ocr_enabled: bool = False
    pymupdf_fallback_enabled: bool = True
    chandra_api_url: str = ""
    chandra_timeout_seconds: int = 120
    llm_json_repair_retry: bool = False
    debug_extractor_comparison: bool = False
    send_medium_likelihood_chunks: bool = True
    debug_store_rejected_chunks: bool = False
    chunker_mode: str = "docling_hybrid_plus_compatiq"
    hybrid_chunker_max_tokens: int = 800
    hybrid_chunker_merge_peers: bool = True
    hybrid_chunker_repeat_table_headers: bool = True
    docling_save_document_json: bool = True
    docling_save_markdown: bool = True
    docling_save_hybrid_chunks: bool = True
    enable_llm_zone_classification: bool = False
    extraction_pipeline_mode: str = "processing_lanes"
    enable_deterministic_table_extraction: bool = True
    enable_llm_prose_extraction: bool = True
    enable_llm_table_extraction: bool = False
    quality_gate_strict: bool = False
    export_pipeline_debug_files: bool = True

    ollama_base_url: str = "https://ollama.com"
    ollama_generate_path: str = "/api/generate"
    ollama_api_key: str = ""
    ollama_model: str = "gemma4:31b"
    ollama_timeout_seconds: int = 90

    # ── Guardrails / Retrieval Assistant LLM (Lane 2: local llama3.2:3b) ─────
    # Separate from Document Intelligence LLM -- do not mix these two lanes.
    guardrails_llm_provider: str = "ollama_local"
    guardrails_ollama_base_url: str = "http://127.0.0.1:11434"
    guardrails_ollama_generate_path: str = "/api/generate"
    guardrails_ollama_model: str = "llama3.2:3b"
    guardrails_ollama_timeout_seconds: int = 60
    guardrails_use_llm_answer: bool = False


    max_upload_mb: int = 25

    # ── Knowledge Base (Qdrant vector search) ─────────────────────────────────
    guardrails_kb_enabled: bool = False
    kb_enabled: bool = False
    qdrant_url: str = ""
    qdrant_api_key: str = ""
    kb_embedding_model: str = "BAAI/bge-base-en-v1.5"
    kb_vector_search_enabled: bool = False

    # ── Knowledge Graph (Neo4j) ────────────────────────────────────────────────
    guardrails_kg_enabled: bool = False
    kg_enabled: bool = False
    neo4j_uri: str = ""
    neo4j_username: str = "neo4j"
    neo4j_password: str = ""
    neo4j_database: str = "neo4j"

    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost",
            "http://localhost:3000",
            "http://localhost:5173",
            "http://127.0.0.1:3000",
            "http://127.0.0.1:5173",
        ]
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
