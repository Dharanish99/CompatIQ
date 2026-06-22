/**
 * ExportSyncPage — Replaces HandoffPage.
 *
 * Renamed from "Handoff" to "Export & Sync".
 * Answers: What outputs were produced? What systems were synced?
 * Can the assistant use this document now?
 *
 * Sections:
 *  1. Sync status overview (Search Index + Relationship Graph)
 *  2. Assistant readiness
 *  3. Export files
 *  4. Technical details (collapsible)
 */
import React, { useState } from "react";

const EXPECTED_EXPORTS = [
  ["chunks",                   "Evidence Chunks (JSON)"],
  ["chunks_csv",               "Evidence Chunks (CSV)"],
  ["raw_rule_candidates",      "Raw Rule Candidates"],
  ["normalized_rule_candidates","Structured Rule Candidates"],
  ["candidate_quality_report", "Candidate Quality Report"],
  ["pipeline_summary",         "Pipeline Summary"],
  ["llm_call_log",             "LLM Call Log"],
  ["processing_lane_report",   "Processing Lane Report"],
];

function numberOrDash(v) {
  return v === undefined || v === null ? "—" : v;
}

function formatConfidence(v) {
  return v == null ? "—" : `${Math.round(v * 100)}%`;
}

function SyncCard({ icon, title, subtitle, status, detail, warnings, poweredBy }) {
  const statusMap = {
    synced:          { bg: "#f0fdf4", border: "#86efac", color: "#15803d", label: "Synced",           badgeBg: "#dcfce7" },
    synced_warnings: { bg: "#fffbeb", border: "#fcd34d", color: "#92400e", label: "Synced with warnings", badgeBg: "#fef9c3" },
    not_synced:      { bg: "#f8fafc", border: "#e2e8f0", color: "#64748b", label: "Not synced",       badgeBg: "#f1f5f9" },
    not_configured:  { bg: "#f8fafc", border: "#e2e8f0", color: "#94a3b8", label: "Not configured",   badgeBg: "#f1f5f9" },
    error:           { bg: "#fef2f2", border: "#fca5a5", color: "#b91c1c", label: "Error",            badgeBg: "#fee2e2" },
  };
  const s = statusMap[status] || statusMap.not_synced;

  return (
    <div style={{
      background: s.bg, border: `1.5px solid ${s.border}`, borderRadius: 12,
      padding: "20px 22px", flex: 1, minWidth: 280,
    }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: 12 }}>
        <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
          <span style={{ fontSize: 24 }}>{icon}</span>
          <div>
            <div style={{ fontWeight: 800, fontSize: 15, color: "#1e293b" }}>{title}</div>
            <div style={{ fontSize: 12, color: "#64748b" }}>{subtitle}</div>
          </div>
        </div>
        <span style={{
          fontSize: 11, fontWeight: 700, padding: "3px 10px", borderRadius: 10,
          background: s.badgeBg, color: s.color, border: `1px solid ${s.border}`,
        }}>
          {s.label}
        </span>
      </div>
      {detail && (
        <div style={{ display: "flex", flexWrap: "wrap", gap: "6px 16px", marginBottom: warnings?.length ? 10 : 0 }}>
          {detail.map(([label, value]) => value !== undefined && value !== null && (
            <div key={label} style={{ fontSize: 12, color: "#475569" }}>
              <span style={{ color: "#94a3b8" }}>{label}: </span>
              <strong>{value}</strong>
            </div>
          ))}
        </div>
      )}
      {warnings?.length > 0 && (
        <div style={{ marginTop: 8 }}>
          {warnings.slice(0, 3).map((w, i) => (
            <div key={i} style={{
              fontSize: 11, color: "#92400e", background: "#fffbeb",
              border: "1px solid #fcd34d", borderRadius: 6, padding: "6px 10px", marginBottom: 4,
            }}>
              ⚠ {w}
            </div>
          ))}
        </div>
      )}
      {poweredBy && (
        <div style={{ marginTop: 10, fontSize: 10, color: "#94a3b8", fontStyle: "italic" }}>
          {poweredBy}
        </div>
      )}
    </div>
  );
}

function friendlyKgWarning(raw) {
  if (!raw) return raw;
  if (raw.includes("version_raw") || raw.includes("ComponentVersion")) {
    return "A candidate was synced without a version node — no explicit version was extracted from the source text.";
  }
  if (raw.includes("null property")) return "A node property was null and skipped during graph sync.";
  return raw;
}

export default function ExportSyncPage({
  document: doc, summary, candidates, exportsMap, qualityReport,
  syncStatus, onSyncAll, onAskDocument, backendOnline
}) {
  const [techOpen, setTechOpen] = useState(false);

  if (!doc) return null;

  const counts = summary?.counts || {};
  const approved = candidates.filter(c => ["approved", "staged"].includes(c.review_status));
  const pending  = candidates.filter(c => c.review_status === "pending_review");

  // Determine sync states
  const kb = syncStatus?.kb || {};
  const kg = syncStatus?.kg || {};

  const kbStatus = kb.status === "synced" ? "synced"
    : kb.status === "configured" ? "synced"
    : kb.status === "error" ? "error"
    : "not_synced";

  const kgHasWarnings = (kb.warnings?.length || 0) > 0 || (kg.warnings?.length || 0) > 0;
  const kgStatus = kg.status === "synced" ? (kgHasWarnings ? "synced_warnings" : "synced")
    : kg.status === "configured" ? "synced"
    : kg.status === "error" ? "error"
    : "not_synced";

  const assistantReady = kbStatus === "synced" || kgStatus === "synced" || kgStatus === "synced_warnings";

  // Summary card values
  const kbDetail = [
    ["Search Index Records",  kb.chunks_synced ?? kb.records ?? "—"],
    ["Indexed Candidates",    kb.candidates_synced ?? "—"],
    ["Evidence Chunks",       kb.chunks_synced ?? counts.chunks ?? "—"],
    ["Provider",              "PostgreSQL + Qdrant (optional)"],
  ];
  const kgDetail = [
    ["Graph Nodes",       kg.nodes_created ?? kg.nodes ?? "—"],
    ["Relationships",     kg.relationships_created ?? kg.relationships ?? "—"],
    ["Warnings",          kg.warning_count ?? kg.warnings?.length ?? 0],
    ["Provider",          "PostgreSQL + Neo4j (optional)"],
  ];

  return (
    <div className="exsync-page">
      {/* Header */}
      <div className="exsync-header">
        <div>
          <h2 className="exsync-title">Export & Sync</h2>
          <p className="exsync-sub">
            Review what was produced from this document, check sync status, and verify assistant readiness.
          </p>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          {onSyncAll && backendOnline && (
            <button
              className="secondary-button"
              onClick={onSyncAll}
              id="exsync-sync-all-btn"
            >
              ↻ Re-sync All
            </button>
          )}
          {onAskDocument && assistantReady && (
            <button
              className="primary-button"
              onClick={onAskDocument}
              id="exsync-ask-document-btn"
            >
              💬 Ask This Document
            </button>
          )}
        </div>
      </div>

      {/* Summary counts */}
      <div className="exsync-summary-grid">
        {[
          { label: "Candidates",          value: numberOrDash(counts.normalized_candidates ?? candidates.length) },
          { label: "Staged for Handoff",  value: approved.length,  tone: "success" },
          { label: "Pending Review",      value: pending.length,   tone: pending.length > 0 ? "warning" : "neutral" },
          { label: "Quality Warnings",    value: numberOrDash(counts.quality_warnings) },
        ].map(({ label, value, tone }) => (
          <div key={label} className={`exsync-count-card ${tone || ""}`}>
            <span className="exsync-count-label">{label}</span>
            <strong className="exsync-count-val">{value}</strong>
          </div>
        ))}
      </div>

      {/* Sync cards */}
      <section className="panel exsync-panel">
        <div className="panel-header">
          <div>
            <h2>Knowledge Sync</h2>
            <p>Evidence synced from this document into the Search Index and Relationship Graph</p>
          </div>
        </div>
        <div style={{ padding: "0 16px 20px", display: "flex", gap: 16, flexWrap: "wrap" }}>
          <SyncCard
            icon="🗂️"
            title="Search Index"
            subtitle="Makes this document's evidence searchable by the assistant"
            status={kbStatus}
            detail={kbDetail}
            poweredBy="Powered by PostgreSQL · Qdrant projection optional"
          />
          <SyncCard
            icon="🕸️"
            title="Relationship Graph"
            subtitle="Links rules, components, versions, and source evidence"
            status={kgStatus}
            detail={kgDetail}
            warnings={(kg.warnings || []).map(friendlyKgWarning)}
            poweredBy="Powered by PostgreSQL · Neo4j projection optional"
          />
        </div>
      </section>

      {/* Assistant readiness */}
      <section className="panel exsync-panel">
        <div className="panel-header">
          <div>
            <h2>Assistant Readiness</h2>
            <p>Is the guarded assistant ready to answer questions from this document?</p>
          </div>
          {assistantReady && onAskDocument && (
            <button className="primary-button" onClick={onAskDocument} id="exsync-ask-document-btn-2">
              💬 Ask This Document
            </button>
          )}
        </div>
        <div style={{ padding: "12px 16px 20px" }}>
          <div style={{
            background: assistantReady ? "#f0fdf4" : "#fffbeb",
            border: `1px solid ${assistantReady ? "#86efac" : "#fcd34d"}`,
            borderRadius: 10, padding: "16px 20px",
          }}>
            <div style={{ fontWeight: 700, fontSize: 14, color: assistantReady ? "#15803d" : "#92400e", marginBottom: 8 }}>
              {assistantReady ? "✓ Assistant Ready" : "⚠ Sync Required"}
            </div>
            <div style={{ fontSize: 13, color: "#475569", lineHeight: 1.6 }}>
              {assistantReady
                ? "The assistant can answer questions using this document's evidence, Search Index records, Relationship Graph paths, and inventory facts when available."
                : "Sync this document to the Search Index or Relationship Graph first. The assistant needs at least one index to retrieve grounded evidence."}
            </div>
            <div style={{ marginTop: 12, display: "flex", gap: 8, flexWrap: "wrap" }}>
              {[
                ["Document Evidence", true, "Always available"],
                ["Search Index", kbStatus === "synced", kbStatus === "synced" ? "Synced" : "Not synced"],
                ["Relationship Graph", kgStatus === "synced" || kgStatus === "synced_warnings", kgStatus.startsWith("synced") ? "Synced" : "Not synced"],
                ["Inventory", false, "Available if inventory loaded"],
                ["Compliance Scan", true, "Advisory engine ready"],
              ].map(([label, active, note]) => (
                <div key={label} style={{
                  display: "flex", flexDirection: "column", gap: 2,
                  padding: "8px 12px", borderRadius: 8, minWidth: 120,
                  background: active ? "#dcfce7" : "#f8fafc",
                  border: `1px solid ${active ? "#86efac" : "#e2e8f0"}`,
                }}>
                  <span style={{ fontSize: 10, fontWeight: 700, color: active ? "#15803d" : "#94a3b8" }}>
                    {active ? "✓" : "○"} {label}
                  </span>
                  <span style={{ fontSize: 10, color: "#94a3b8" }}>{note}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* Export files */}
      <section className="panel exsync-panel">
        <div className="panel-header">
          <div>
            <h2>Export Files</h2>
            <p>Generated output files from the document processing pipeline</p>
          </div>
        </div>
        <div className="exsync-export-grid">
          {EXPECTED_EXPORTS.map(([name, label]) => {
            const item = exportsMap?.[name];
            const exists = item?.exists;
            return (
              <div key={name} className={`exsync-export-card ${exists ? "exists" : "missing"}`}>
                <div className="exsync-export-head">
                  <span className="exsync-export-icon">
                    {exists ? (
                      <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5"><polyline points="20 6 9 17 4 12"/></svg>
                    ) : (
                      <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/></svg>
                    )}
                  </span>
                  <strong>{label}</strong>
                  <span className={`badge ${exists ? "success" : "neutral"}`}>{exists ? "Generated" : "Pending"}</span>
                </div>
                {exists && item?.path && <p className="exsync-export-path">{item.path}</p>}
              </div>
            );
          })}
        </div>
      </section>

      {/* Staged candidates table */}
      {approved.length > 0 && (
        <section className="panel exsync-panel">
          <div className="panel-header">
            <div>
              <h2>Staged Candidates</h2>
              <p>{approved.length} candidate{approved.length !== 1 ? "s" : ""} staged for handoff</p>
            </div>
          </div>
          <div className="hoff-table">
            <div className="hoff-table-head">
              <span>ID</span><span>Rule Type</span><span>Page</span>
              <span>Confidence</span><span>Severity</span><span>Status</span>
            </div>
            {approved.map(c => (
              <div key={c.candidate_id} className="hoff-table-row">
                <span className="hoff-mono">RCAND-{String(c.candidate_id).padStart(6, "0")}</span>
                <span>{c.rule_type || c.normalized_rule_json?.rule_type || "—"}</span>
                <span>{c.source_page ? `Page ${c.source_page}` : "—"}</span>
                <span>{formatConfidence(c.confidence_score)}</span>
                <span>{c.severity || "—"}</span>
                <span>
                  <span style={{
                    fontSize: 10, fontWeight: 700, padding: "2px 8px", borderRadius: 10,
                    background: "#eff6ff", color: "#1d4ed8", border: "1px solid #93c5fd",
                  }}>
                    {c.review_status}
                  </span>
                </span>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Technical details (collapsible) */}
      <section className="panel exsync-panel">
        <div
          className="panel-header"
          style={{ cursor: "pointer" }}
          onClick={() => setTechOpen(v => !v)}
          id="exsync-tech-toggle"
        >
          <div>
            <h2>Technical Details</h2>
            <p>Raw sync response, API endpoints, and advanced metadata</p>
          </div>
          <span style={{ fontSize: 12, color: "#64748b" }}>{techOpen ? "▲ Hide" : "▼ Show"}</span>
        </div>
        {techOpen && (
          <div style={{ padding: "0 16px 16px" }}>
            {/* Raw warnings */}
            {((kg.warnings || []).length > 0) && (
              <div style={{ marginBottom: 16 }}>
                <div style={{ fontWeight: 700, fontSize: 12, color: "#64748b", marginBottom: 8 }}>
                  RAW GRAPH SYNC WARNINGS
                </div>
                {(kg.warnings || []).map((w, i) => (
                  <div key={i} style={{
                    fontFamily: "monospace", fontSize: 11, background: "#f8fafc",
                    border: "1px solid #e2e8f0", borderRadius: 6, padding: "6px 10px", marginBottom: 4,
                  }}>{w}</div>
                ))}
              </div>
            )}
            {/* API endpoints */}
            <div style={{ fontWeight: 700, fontSize: 12, color: "#64748b", marginBottom: 8 }}>API ENDPOINTS</div>
            <div className="hoff-contract-list">
              {[
                ["GET",   "/api/documents/{id}/intelligence-summary", "Document counts, quality, pipeline, exports"],
                ["GET",   "/api/documents/{id}/chunks",               "Extracted evidence chunks"],
                ["GET",   "/api/documents/{id}/rule-candidates",      "Enriched rule candidates"],
                ["PATCH", "/api/rule-candidates/{id}/review",         "Update candidate review status"],
                ["GET",   "/api/documents/{id}/exports",              "Export file status"],
                ["POST",  "/api/documents/{id}/sync/kb",              "Sync to Search Index"],
                ["POST",  "/api/documents/{id}/sync/kg",              "Sync to Relationship Graph"],
                ["POST",  "/api/documents/{id}/sync/all",             "Sync to both"],
                ["GET",   "/api/documents/{id}/sync/status",          "Sync configuration status"],
                ["POST",  "/api/assistant/guarded-query",             "Ask document-scoped assistant question"],
              ].map(([method, path, desc]) => (
                <div key={path} className="hoff-contract-row">
                  <span className={`hoff-method hoff-method--${method.toLowerCase()}`}>{method}</span>
                  <code className="hoff-path">{path}</code>
                  <span className="hoff-desc">{desc}</span>
                </div>
              ))}
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
