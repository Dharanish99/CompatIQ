import React, { useCallback, useEffect, useState } from "react";
import { documentApi } from "../../lib/api";

function numberOrDash(v) {
  return v === undefined || v === null ? "—" : v;
}

const STAGES = [
  {
    key: "profile",
    label: "Document Profile",
    description: "Detects document type, page layout, parser strategy, and extraction route per page.",
    doneKey: "profiled",
    outputKey: null,
    outputLabel: null,
    run: documentApi.profile,
  },
  {
    key: "extract",
    label: "Evidence Extraction",
    description: "Runs Docling / PyMuPDF / OCR extraction, creates semantic chunks, tables, and evidence objects.",
    doneKey: "extracted",
    outputKey: "chunks",
    outputLabel: "chunks extracted",
    run: documentApi.extract,
  },
  {
    key: "rules",
    label: "Rule Candidate Extraction",
    description: "Identifies compatibility constraints and requirements from tables and rule-bearing text.",
    doneKey: "rules_extracted",
    outputKey: "raw_candidates",
    outputLabel: "rule candidates found",
    run: documentApi.extractRules,
  },
  {
    key: "normalize",
    label: "Normalization & Quality",
    description: "Converts raw candidates into structured conditions, requirements, versions, and source evidence.",
    doneKey: "normalized",
    outputKey: "normalized_candidates",
    outputLabel: "normalized",
    run: documentApi.normalizeCandidates,
  },
  {
    key: "review",
    label: "Ready for Rule Review",
    description: "Pipeline complete. Rule candidates are ready for human review and approval.",
    doneKey: "review_started",
    outputKey: "pending_review",
    outputLabel: "pending your review",
    run: null,
  },
];

// ── Stage Row ─────────────────────────────────────────────────────────────

function StageRow({
  stage,
  index,
  isDone,
  isActive,
  isBusy,
  backendOnline,
  summary,
  onRunStage,
  onGoToReview,
}) {
  const counts = summary?.counts || {};
  const value = stage.outputKey ? counts[stage.outputKey] : null;
  const state = isActive ? "running" : isDone ? "done" : "pending";

  return (
    <div className={`pip-stage pip-stage--${state}`}>
      <div className="pip-stage-connector" />
      <div className="pip-stage-marker">
        {isActive ? (
          <span className="pip-stage-spinner" />
        ) : isDone ? (
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round">
            <polyline points="20 6 9 17 4 12" />
          </svg>
        ) : (
          <span className="pip-stage-num">{index + 1}</span>
        )}
      </div>

      <div className="pip-stage-content">
        <div className="pip-stage-header">
          <div className="pip-stage-title-block">
            <h3 className="pip-stage-title">{stage.label}</h3>
            {isActive && (
              <span className="pip-stage-processing-label">
                <span className="pip-stage-processing-dot" />
                Processing…
              </span>
            )}
          </div>

          <div className="pip-stage-right">
            {value != null && isDone && (
              <span className="pip-stage-output">
                {value} {stage.outputLabel}
              </span>
            )}

            {stage.key === "review" && isDone && (
              <button className="primary-button pip-go-review-btn" onClick={onGoToReview}>
                Go to Rule Review →
              </button>
            )}

            {stage.run && !isDone && !isActive && (
              <button
                className="secondary-button pip-run-btn"
                disabled={isBusy || !backendOnline}
                onClick={() => onRunStage(stage.key, stage.run)}
              >
                {isBusy ? "Busy…" : "Run Step"}
              </button>
            )}

            {stage.run && isDone && !isActive && (
              <button
                className="link-button pip-rerun-btn"
                disabled={isBusy || !backendOnline}
                onClick={() => onRunStage(stage.key, stage.run)}
              >
                Re-run
              </button>
            )}
          </div>
        </div>
        <p className="pip-stage-desc">{stage.description}</p>
      </div>
    </div>
  );
}

// ── KB/KG Sync Panel ──────────────────────────────────────────────────────

const SYNC_STATUS_LABELS = {
  idle:          { label: "Not synced",     color: "#64748b" },
  configured:    { label: "Configured",     color: "#64748b" },
  not_configured:{ label: "Not configured", color: "#94a3b8" },
  syncing:       { label: "Syncing…",       color: "#3b82f6" },
  success:       { label: "Synced ✓",       color: "#22c55e" },
  error:         { label: "Failed",         color: "#ef4444" },
};

function SyncBadge({ status }) {
  const info = SYNC_STATUS_LABELS[status] || SYNC_STATUS_LABELS.idle;
  return (
    <span style={{
      fontSize: 11, fontWeight: 600, letterSpacing: "0.03em",
      color: info.color, background: info.color + "18",
      padding: "2px 8px", borderRadius: 12, display: "inline-block",
    }}>
      {info.label}
    </span>
  );
}

function KBKGSyncPanel({ document, backendOnline }) {
  const [kbStatus, setKbStatus]   = useState("idle");
  const [kgStatus, setKgStatus]   = useState("idle");
  const [kbResult, setKbResult]   = useState(null);
  const [kgResult, setKgResult]   = useState(null);
  const [kbEnabled, setKbEnabled] = useState(null);
  const [kgEnabled, setKgEnabled] = useState(null);
  const [loading, setLoading]     = useState(false);

  const documentId = document?.document_id;

  // Check sync configuration on mount
  useEffect(() => {
    if (!documentId || !backendOnline) return;
    documentApi.syncStatus(documentId)
      .then(data => {
        setKbEnabled(data.kb?.enabled ?? false);
        setKgEnabled(data.kg?.enabled ?? false);
        setKbStatus(data.kb?.enabled ? "configured" : "not_configured");
        setKgStatus(data.kg?.enabled ? "configured" : "not_configured");
      })
      .catch(() => {});
  }, [documentId, backendOnline]);

  const handleSync = useCallback(async (target) => {
    if (!documentId) return;
    setLoading(true);
    if (target === "kb" || target === "all") setKbStatus("syncing");
    if (target === "kg" || target === "all") setKgStatus("syncing");
    try {
      if (target === "all") {
        const res = await documentApi.syncAll(documentId);
        setKbResult(res.kb); setKbStatus(res.kb?.status || "error");
        setKgResult(res.kg); setKgStatus(res.kg?.status || "error");
      } else if (target === "kb") {
        const res = await documentApi.syncKb(documentId);
        setKbResult(res);    setKbStatus(res.status || "error");
      } else {
        const res = await documentApi.syncKg(documentId);
        setKgResult(res);    setKgStatus(res.status || "error");
      }
    } catch {
      if (target === "kb" || target === "all") setKbStatus("error");
      if (target === "kg" || target === "all") setKgStatus("error");
    } finally {
      setLoading(false);
    }
  }, [documentId]);

  const cardStyle = (enabled) => ({
    border: "1px solid #e2e8f0",
    borderRadius: 10,
    padding: "14px 16px",
    background: enabled === false ? "#f8fafc" : "#fff",
  });

  return (
    <div style={{ marginTop: 28, borderTop: "1px solid #e2e8f0", paddingTop: 22 }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 14 }}>
        <div>
          <h3 style={{ margin: 0, fontSize: 14, fontWeight: 700, color: "#0f172a" }}>
            Knowledge Sync
          </h3>
          <p style={{ margin: "3px 0 0", fontSize: 12, color: "#64748b" }}>
            Store document evidence, inventory facts, and rule mappings in the Postgres KB / KG.
          </p>
        </div>
        <button
          className="secondary-button"
          style={{ fontSize: 12, padding: "5px 14px" }}
          disabled={loading || !backendOnline}
          onClick={() => handleSync("all")}
          id="sync-all-btn"
        >
          {loading ? "Syncing…" : "Sync All"}
        </button>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
        {/* Knowledge Base Card */}
        <div style={cardStyle(kbEnabled)}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 8 }}>
            <span style={{ fontWeight: 700, fontSize: 13, color: "#0f172a" }}>Knowledge Base</span>
            <SyncBadge status={kbStatus} />
          </div>
          <p style={{ margin: "0 0 10px", fontSize: 11, color: "#64748b", lineHeight: 1.5 }}>
            {kbEnabled === false
              ? "Postgres KB is not available."
              : "Writes chunks, rule candidates, inventory facts, and rule-device mappings to Postgres."}
          </p>
          {(kbResult?.status === "success" || kbResult?.status === "postgres_only") && (
            <div style={{ fontSize: 11, color: "#16a34a", marginBottom: 8 }}>
              ✓ {kbResult.chunks_synced} chunks · {kbResult.candidates_synced} candidates synced
            </div>
          )}
          {(kbResult?.status === "success" || kbResult?.status === "postgres_only") && (
            <div style={{ fontSize: 11, color: "#166534", marginBottom: 8 }}>
              {kbResult.inventory_records_synced || 0} inventory facts, {kbResult.mapping_records_synced || 0} rule mappings stored in Postgres
            </div>
          )}
          {kbResult?.warnings?.length > 0 && (
            <div style={{ fontSize: 11, color: "#b45309" }}>⚠ {kbResult.warnings[0]}</div>
          )}
          <button
            className="secondary-button"
            style={{ fontSize: 11, padding: "4px 12px", marginTop: 4 }}
            disabled={loading || !backendOnline || kbEnabled === false}
            onClick={() => handleSync("kb")}
            id="sync-kb-btn"
          >
            {kbStatus === "syncing" ? "Syncing…" : "Sync to KB"}
          </button>
        </div>

        {/* Knowledge Graph Card */}
        <div style={cardStyle(kgEnabled)}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 8 }}>
            <span style={{ fontWeight: 700, fontSize: 13, color: "#0f172a" }}>Knowledge Graph</span>
            <SyncBadge status={kgStatus} />
          </div>
          <p style={{ margin: "0 0 10px", fontSize: 11, color: "#64748b", lineHeight: 1.5 }}>
            {kgEnabled === false
              ? "Postgres KG is not available."
              : "Writes document, rule, inventory, and compliance-finding graph data to Postgres."}
          </p>
          {(kgResult?.status === "success" || kgResult?.status === "postgres_only") && (
            <div style={{ fontSize: 11, color: "#16a34a", marginBottom: 8 }}>
              ✓ {kgResult.nodes_created} nodes · {kgResult.relationships_created} relationships created
            </div>
          )}
          {(kgResult?.status === "success" || kgResult?.status === "postgres_only") && (
            <div style={{ fontSize: 11, color: "#166534", marginBottom: 8 }}>
              {kgResult.mapping_nodes || 0} findings, {kgResult.mapping_relationships || 0} mapping links stored in Postgres
            </div>
          )}
          {kgResult?.warnings?.length > 0 && (
            <div style={{ fontSize: 11, color: "#b45309" }}>⚠ {kgResult.warnings[0]}</div>
          )}
          <button
            className="secondary-button"
            style={{ fontSize: 11, padding: "4px 12px", marginTop: 4 }}
            disabled={loading || !backendOnline || kgEnabled === false}
            onClick={() => handleSync("kg")}
            id="sync-kg-btn"
          >
            {kgStatus === "syncing" ? "Syncing…" : "Sync to KG"}
          </button>
        </div>
      </div>
    </div>
  );
}

// ── Main Pipeline Page ─────────────────────────────────────────────────────

export default function DocumentPipelinePage({
  document,
  summary,
  busyStage,
  backendOnline,
  onRunStage,
  onGoToReview,
  onStartPipeline,
  promotionSyncing,
}) {
  const pipeline = summary?.pipeline || {};
  const counts   = summary?.counts   || {};

  const stageDone = {
    profile:   !!(pipeline.profiled),
    extract:   !!(pipeline.extracted || pipeline.evidence_extracted),
    rules:     !!(pipeline.rules_extracted),
    normalize: !!(pipeline.normalized),
    review:    !!(counts.rule_candidates > 0),
  };

  const allDone     = STAGES.every(s => stageDone[s.key]);
  const noneStarted = !Object.values(stageDone).some(Boolean);

  const activeStageIndex = busyStage
    ? STAGES.findIndex(s => !stageDone[s.key])
    : -1;

  if (!document) return null;

  const displayName =
    document.display_name ||
    document.original_filename ||
    document.filename ||
    document.document_id;

  const fileType = (document.file_type || "FILE").split("/").pop().toUpperCase().slice(0, 4);

  return (
    <div className="pip-page">
      {/* ── Document header ─────────────────────────────────────────── */}
      <div className="pip-doc-header">
        <div className="pip-doc-header-left">
          <div className="pip-doc-file-badge">{fileType}</div>
          <div>
            <h2 className="pip-doc-name">{displayName}</h2>
            <span className="pip-doc-id">{document.document_id}</span>
          </div>
        </div>

        <div className="pip-doc-header-right">
          {noneStarted && !busyStage && (
            <button
              className="primary-button pip-start-btn"
              disabled={!backendOnline}
              onClick={onStartPipeline}
            >
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" style={{ marginRight: 7 }}>
                <circle cx="12" cy="12" r="10" />
                <polygon points="10 8 16 12 10 16 10 8" />
              </svg>
              Start Document Intelligence
            </button>
          )}

          {busyStage && (
            <button className="primary-button pip-start-btn pip-start-btn--running" disabled>
              <span className="btn-spinner" style={{ marginRight: 8 }} />
              Pipeline Running…
            </button>
          )}

          {!noneStarted && !allDone && !busyStage && (
            <button
              className="secondary-button pip-start-btn"
              disabled={!backendOnline}
              onClick={onStartPipeline}
            >
              Run Full Pipeline
            </button>
          )}

          {allDone && !busyStage && (
            <button className="primary-button pip-start-btn" onClick={onGoToReview}>
              Go to Rule Review →
            </button>
          )}
        </div>
      </div>

      {/* ── Live processing banner ──────────────────────────────────── */}
      {busyStage && (
        <div className="pip-running-banner">
          <span className="pip-running-dot" />
          <div>
            <strong>Pipeline is running</strong>
            <span style={{ opacity: .75, marginLeft: 8 }}>
              — This page auto-updates every few seconds. You can navigate away and come back — your progress is saved.
            </span>
          </div>
        </div>
      )}

      {/* ── Sequential stepper ─────────────────────────────────────── */}
      <div className="pip-stepper">
        {STAGES.map((stage, i) => (
          <StageRow
            key={stage.key}
            stage={stage}
            index={i}
            isDone={!!stageDone[stage.key]}
            isActive={i === activeStageIndex}
            isBusy={!!busyStage}
            backendOnline={backendOnline}
            summary={summary}
            onRunStage={onRunStage}
            onGoToReview={onGoToReview}
          />
        ))}
      </div>

      {/* ── Stats summary ────────────────────────────────────────────── */}
      {counts.chunks > 0 && (
        <div className="pip-stats-grid">
          {[
            ["Chunks / Evidence", counts.chunks],
            ["Rule Candidates",   counts.rule_candidates ?? counts.raw_candidates],
            ["Normalized",        counts.normalized_candidates],
            ["Pending Review",    counts.pending_review],
            ["Approved",          counts.approved_for_next_stage],
            ["Quality Warnings",  counts.quality_warnings],
          ].map(([label, value]) => (
            <div key={label} className="pip-stat-card">
              <span className="pip-stat-label">{label}</span>
              <strong className="pip-stat-value">{numberOrDash(value)}</strong>
            </div>
          ))}
        </div>
      )}

      {/* ── KB/KG Knowledge Sync section ─────────────────────────────── */}
      {promotionSyncing && (
        <div style={{
          display: "flex", alignItems: "center", gap: 10,
          padding: "13px 18px", marginTop: 20,
          background: "color-mix(in srgb, #16a34a 10%, #fff)",
          border: "1px solid color-mix(in srgb, #16a34a 30%, transparent)",
          borderRadius: 10, fontSize: 13, fontWeight: 600, color: "#15803d",
        }}>
          <span style={{
            width: 10, height: 10, borderRadius: "50%", background: "#16a34a",
            boxShadow: "0 0 0 3px rgba(22,163,74,.25)",
            animation: "pip-pulse 1.5s ease-in-out infinite", flexShrink: 0,
          }} />
          Promoting approved rules — syncing to Knowledge Base (Qdrant) and Knowledge Graph (Neo4j)…
        </div>
      )}
      <KBKGSyncPanel document={document} backendOnline={backendOnline} />
    </div>
  );
}
