from datetime import UTC, datetime

from sqlalchemy import BigInteger, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy import JSON

from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


def utc_now() -> datetime:
    return datetime.now(UTC)


class Document(Base):
    __tablename__ = "documents"

    document_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    content_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_type: Mapped[str] = mapped_column(String(50), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="uploaded")
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)

    extraction_jobs: Mapped[list["ExtractionJob"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
    )
    profiles: Mapped[list["DocumentProfile"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
    )
    chunks: Mapped[list["DocumentChunk"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
    )
    rule_candidates: Mapped[list["RuleCandidate"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
    )

    @property
    def display_name(self) -> str:
        return self.original_filename or self.filename or self.document_id

    @property
    def file_type(self) -> str:
        if self.content_type:
            return self.content_type
        suffix = self.filename.rsplit(".", 1)[-1] if "." in self.filename else ""
        return suffix.lower() or self.source_type


class ExtractionJob(Base):
    __tablename__ = "extraction_jobs"

    job_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("documents.document_id"),
        nullable=False,
        index=True,
    )
    job_type: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="pending")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)

    document: Mapped[Document] = relationship(back_populates="extraction_jobs")


class DocumentProfile(Base):
    __tablename__ = "document_profiles"

    profile_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("documents.document_id"),
        nullable=False,
        index=True,
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    page_type: Mapped[str] = mapped_column(String(50), nullable=False)
    recommended_extractor: Mapped[str] = mapped_column(String(100), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    signals_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    document: Mapped[Document] = relationship(back_populates="profiles")


class DocumentChunk(Base):
    __tablename__ = "document_chunks"

    chunk_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("documents.document_id"),
        nullable=False,
        index=True,
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_type: Mapped[str] = mapped_column(String(50), nullable=False)
    section_title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    source_excerpt: Mapped[str] = mapped_column(Text, nullable=False)
    extraction_method: Mapped[str] = mapped_column(String(100), nullable=False)
    quality_score: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    rule_likelihood: Mapped[str] = mapped_column(String(20), nullable=False, default="low", index=True)
    send_to_llm: Mapped[bool] = mapped_column(default=False, nullable=False, index=True)
    source_parser: Mapped[str | None] = mapped_column(String(100), nullable=True)
    source_chunker: Mapped[str | None] = mapped_column(String(100), nullable=True)
    source_docling_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    section_path_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    semantic_zone: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    semantic_zone_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    classification_signals_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    llm_usage: Mapped[str] = mapped_column(String(50), nullable=False, default="ignore", index=True)
    rule_signal_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rule_signals_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    table_headers_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    table_row_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    context_before: Mapped[str | None] = mapped_column(Text, nullable=True)
    context_after: Mapped[str | None] = mapped_column(Text, nullable=True)
    deduplication_status: Mapped[str] = mapped_column(String(50), nullable=False, default="kept")
    token_estimate: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    character_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    bbox_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    document: Mapped[Document] = relationship(back_populates="chunks")
    rule_candidates: Mapped[list["RuleCandidate"]] = relationship(back_populates="source_chunk")


class RuleCandidate(Base):
    __tablename__ = "rule_candidates"

    candidate_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("documents.document_id"),
        nullable=False,
        index=True,
    )
    source_chunk_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("document_chunks.chunk_id"),
        nullable=False,
        index=True,
    )
    rule_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    rule_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    condition_logic: Mapped[str | None] = mapped_column(String(50), nullable=True)
    conditions_json: Mapped[dict | list | None] = mapped_column(JSON, nullable=True)
    requirement_json: Mapped[dict | list | None] = mapped_column(JSON, nullable=True)
    severity: Mapped[str | None] = mapped_column(String(50), nullable=True)
    confidence_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_excerpt: Mapped[str] = mapped_column(Text, nullable=False)
    review_status: Mapped[str] = mapped_column(String(50), nullable=False, default="pending_review", index=True)
    normalization_status: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="pending_normalization",
        index=True,
    )
    raw_llm_output_json: Mapped[dict | list] = mapped_column(JSON, nullable=False)
    normalized_rule_json: Mapped[dict | list | None] = mapped_column(JSON, nullable=True)
    validation_errors_json: Mapped[dict | list | None] = mapped_column(JSON, nullable=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )

    document: Mapped[Document] = relationship(back_populates="rule_candidates")
    source_chunk: Mapped[DocumentChunk] = relationship(back_populates="rule_candidates")


# ══════════════════════════════════════════════════════════════════════════════
# INVENTORY TABLES
# ══════════════════════════════════════════════════════════════════════════════

class InventorySnapshot(Base):
    """Represents a loaded inventory dataset (mock or real)."""
    __tablename__ = "inventory_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    snapshot_id: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_type: Mapped[str] = mapped_column(String(50), nullable=False, default="mock")
    source_filename: Mapped[str | None] = mapped_column(String(512), nullable=True)
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    devices: Mapped[list["InventoryDevice"]] = relationship(back_populates="snapshot", cascade="all, delete-orphan")


class InventoryDevice(Base):
    """One device record within an inventory snapshot."""
    __tablename__ = "inventory_devices"
    __table_args__ = (
        # Each device_id is globally unique — allows FK reference from inventory_components
        UniqueConstraint("device_id", name="uq_inventory_devices_device_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(String(100), nullable=False, unique=True, index=True)
    snapshot_id: Mapped[str] = mapped_column(
        String(100),
        ForeignKey("inventory_snapshots.snapshot_id"),
        nullable=False,
        index=True,
    )
    hostname: Mapped[str | None] = mapped_column(String(255), nullable=True)
    product_line: Mapped[str | None] = mapped_column(String(100), nullable=True)
    device_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    vendor: Mapped[str | None] = mapped_column(String(100), nullable=True)
    model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    serial_number: Mapped[str | None] = mapped_column(String(100), nullable=True)
    os_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    os_version: Mapped[str | None] = mapped_column(String(100), nullable=True)
    location: Mapped[str | None] = mapped_column(String(100), nullable=True)
    owner_department: Mapped[str | None] = mapped_column(String(100), nullable=True)
    environment: Mapped[str | None] = mapped_column(String(50), nullable=True)
    criticality: Mapped[str | None] = mapped_column(String(50), nullable=True)
    tags_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    snapshot: Mapped[InventorySnapshot] = relationship(back_populates="devices")
    components: Mapped[list["InventoryComponent"]] = relationship(back_populates="device", cascade="all, delete-orphan")


class InventoryComponent(Base):
    """One software/firmware component installed on an inventory device."""
    __tablename__ = "inventory_components"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(
        String(100),
        ForeignKey("inventory_devices.device_id"),
        nullable=False,
        index=True,
    )
    component_instance_id: Mapped[str | None] = mapped_column(String(100), nullable=True, unique=True)
    component_type: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    component_name: Mapped[str] = mapped_column(String(255), nullable=False)
    component_family: Mapped[str | None] = mapped_column(String(100), nullable=True)
    vendor: Mapped[str | None] = mapped_column(String(100), nullable=True)
    version_raw: Mapped[str | None] = mapped_column(String(100), nullable=True)
    version_normalized: Mapped[str | None] = mapped_column(String(100), nullable=True)
    version_scheme: Mapped[str | None] = mapped_column(String(50), nullable=True)
    value_raw: Mapped[str | None] = mapped_column(String(255), nullable=True)
    value_normalized: Mapped[str | None] = mapped_column(String(255), nullable=True)
    install_state: Mapped[str] = mapped_column(String(50), nullable=False, default="installed")
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    device: Mapped[InventoryDevice] = relationship(back_populates="components")


# ══════════════════════════════════════════════════════════════════════════════
# KNOWLEDGE BASE TABLES
# ══════════════════════════════════════════════════════════════════════════════

class KBCollection(Base):
    """Named collection of KB records."""
    __tablename__ = "kb_collections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    collection_name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_type: Mapped[str] = mapped_column(String(50), nullable=False, default="document_intelligence")
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    records: Mapped[list["KBRecord"]] = relationship(back_populates="collection", cascade="all, delete-orphan")


class KBRecord(Base):
    """Single searchable KB record (chunk, candidate, or fact)."""
    __tablename__ = "kb_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kb_record_id: Mapped[str] = mapped_column(String(200), unique=True, nullable=False, index=True)
    collection_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("kb_collections.id"),
        nullable=True,
        index=True,
    )
    source_type: Mapped[str] = mapped_column(String(50), nullable=False)
    source_document_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    source_chunk_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_candidate_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    title: Mapped[str | None] = mapped_column(String(512), nullable=True)
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    record_kind: Mapped[str] = mapped_column(String(100), nullable=False, default="document_chunk")
    review_status: Mapped[str | None] = mapped_column(String(50), nullable=True)
    retrieval_priority: Mapped[str] = mapped_column(String(20), nullable=False, default="normal")
    active: Mapped[bool] = mapped_column(default=True, nullable=False)
    embedding_status: Mapped[str] = mapped_column(String(50), nullable=False, default="pending")
    qdrant_point_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    collection: Mapped["KBCollection | None"] = relationship(back_populates="records")


class KBSyncRun(Base):
    """Log of a KB sync run for a document."""
    __tablename__ = "kb_sync_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sync_run_id: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    document_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    sync_type: Mapped[str] = mapped_column(String(50), nullable=False, default="full")
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="running")
    records_upserted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    records_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    warnings_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


# ══════════════════════════════════════════════════════════════════════════════
# KNOWLEDGE GRAPH TABLES
# ══════════════════════════════════════════════════════════════════════════════

class KGNode(Base):
    """PostgreSQL mirror of a Neo4j graph node."""
    __tablename__ = "kg_nodes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kg_node_id: Mapped[str] = mapped_column(String(200), unique=True, nullable=False, index=True)
    node_type: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    label: Mapped[str | None] = mapped_column(String(512), nullable=True)
    source_type: Mapped[str] = mapped_column(String(50), nullable=False, default="document_intelligence")
    source_document_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    source_chunk_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_candidate_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    active: Mapped[bool] = mapped_column(default=True, nullable=False)
    review_status: Mapped[str | None] = mapped_column(String(50), nullable=True)
    properties_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    neo4j_node_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class KGRelationship(Base):
    """PostgreSQL mirror of a Neo4j graph relationship."""
    __tablename__ = "kg_relationships"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kg_relationship_id: Mapped[str] = mapped_column(String(200), unique=True, nullable=False, index=True)
    relationship_type: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    from_node_id: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    to_node_id: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    source_document_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    source_candidate_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    active: Mapped[bool] = mapped_column(default=True, nullable=False)
    properties_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    neo4j_relationship_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class KGSyncRun(Base):
    """Log of a KG sync run for a document."""
    __tablename__ = "kg_sync_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sync_run_id: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    document_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    inventory_snapshot_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    sync_type: Mapped[str] = mapped_column(String(50), nullable=False, default="full")
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="running")
    nodes_upserted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    relationships_upserted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    nodes_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    relationships_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    warnings_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


# Deterministic advisory compliance scan tables. These rows are generated from
# reviewed/staged rule candidates and inventory facts; no LLM is used to decide
# pass/fail status.

class ComplianceScanRun(Base):
    __tablename__ = "compliance_scan_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scan_id: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    document_id: Mapped[str] = mapped_column(String(64), ForeignKey("documents.document_id"), nullable=False, index=True)
    inventory_snapshot_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="running", index=True)
    decision_status: Mapped[str | None] = mapped_column(String(50), nullable=True)
    decision_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    total_devices: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pass_devices: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    warning_devices: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    blocked_devices: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unknown_devices: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    not_applicable_devices: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    needs_review_devices: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_findings: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    blocking_findings: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    warning_findings: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unknown_findings: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    limitations_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)


class ComplianceDeviceResult(Base):
    __tablename__ = "compliance_device_results"
    __table_args__ = (UniqueConstraint("scan_id", "device_id", name="uq_compliance_device_scan_device"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scan_id: Mapped[str] = mapped_column(String(100), ForeignKey("compliance_scan_runs.scan_id"), nullable=False, index=True)
    device_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    inventory_device_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    hostname: Mapped[str | None] = mapped_column(String(255), nullable=True)
    product_line: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    device_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    environment: Mapped[str | None] = mapped_column(String(50), nullable=True)
    criticality: Mapped[str | None] = mapped_column(String(50), nullable=True)
    status: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    blocking_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    warning_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unknown_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    passed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    not_applicable_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    needs_review_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    recommended_action: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class ComplianceRuleEvaluation(Base):
    __tablename__ = "compliance_rule_evaluations"
    __table_args__ = (UniqueConstraint("scan_id", "rule_candidate_id", name="uq_compliance_rule_scan_candidate"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scan_id: Mapped[str] = mapped_column(String(100), ForeignKey("compliance_scan_runs.scan_id"), nullable=False, index=True)
    rule_candidate_id: Mapped[int] = mapped_column(Integer, nullable=False)
    rule_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    rule_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    rule_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    review_status: Mapped[str | None] = mapped_column(String(50), nullable=True)
    severity: Mapped[str | None] = mapped_column(String(50), nullable=True)
    status: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    applicable_devices: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pass_devices: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    warning_devices: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    blocked_devices: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unknown_devices: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    not_applicable_devices: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    needs_review_devices: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    source_document_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    source_page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class ComplianceFinding(Base):
    __tablename__ = "compliance_findings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    finding_id: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    scan_id: Mapped[str] = mapped_column(String(100), ForeignKey("compliance_scan_runs.scan_id"), nullable=False, index=True)
    device_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    inventory_device_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rule_candidate_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rule_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    severity: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)
    finding_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    component_type: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    component_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    component_family: Mapped[str | None] = mapped_column(String(100), nullable=True)
    installed_version_raw: Mapped[str | None] = mapped_column(String(100), nullable=True)
    installed_version_normalized: Mapped[str | None] = mapped_column(String(100), nullable=True)
    required_version_raw: Mapped[str | None] = mapped_column(String(100), nullable=True)
    required_version_normalized: Mapped[str | None] = mapped_column(String(100), nullable=True)
    operator: Mapped[str | None] = mapped_column(String(50), nullable=True)
    expected_value: Mapped[str | None] = mapped_column(String(255), nullable=True)
    actual_value: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_document_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_chunk_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kg_path_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    kb_record_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    remediation: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class RemediationAction(Base):
    __tablename__ = "remediation_actions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    remediation_id: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    scan_id: Mapped[str] = mapped_column(String(100), ForeignKey("compliance_scan_runs.scan_id"), nullable=False, index=True)
    rule_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    finding_ids_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    priority: Mapped[str] = mapped_column(String(50), nullable=False)
    affected_devices_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    affected_device_ids_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    component_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    target_version: Mapped[str | None] = mapped_column(String(100), nullable=True)
    action_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    source: Mapped[str] = mapped_column(String(100), nullable=False, default="deterministic_compliance_engine")
    evidence_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="open")
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

