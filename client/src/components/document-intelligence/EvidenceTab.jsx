/**
 * EvidenceTab — First-class evidence browser for a selected document.
 *
 * Shows extracted chunks and linked rule candidates.
 * Uses existing documentApi.chunks() with filter params.
 * Links candidates to their source chunks where possible.
 */
import React, { useCallback, useEffect, useState } from "react";
import { documentApi } from "../../lib/api";

const CHUNK_TYPE_COLORS = {
  rule_like: { bg: "#eff6ff", border: "#93c5fd", text: "#1e40af", label: "Rule-Like" },
  table:     { bg: "#f0fdf4", border: "#86efac", text: "#15803d", label: "Table"     },
  heading:   { bg: "#fafafa", border: "#d1d5db", text: "#374151", label: "Heading"   },
  paragraph: { bg: "#fafafa", border: "#e5e7eb", text: "#6b7280", label: "Text"      },
  default:   { bg: "#fafafa", border: "#e5e7eb", text: "#6b7280", label: "Chunk"     },
};

function chunkTypeStyle(type) {
  return CHUNK_TYPE_COLORS[type] || CHUNK_TYPE_COLORS.default;
}

function ReviewStatusBadge({ status }) {
  const map = {
    approved:            { bg: "#f0fdf4", color: "#15803d", border: "#86efac", label: "Approved"       },
    staged:              { bg: "#eff6ff", color: "#1d4ed8", border: "#93c5fd", label: "Staged"         },
    pending_review:      { bg: "#fffbeb", color: "#92400e", border: "#fcd34d", label: "Pending"        },
    needs_clarification: { bg: "#fff7ed", color: "#c2410c", border: "#fdba74", label: "Clarify"        },
    rejected:            { bg: "#fef2f2", color: "#b91c1c", border: "#fca5a5", label: "Rejected"       },
  };
  const s = map[status] || { bg: "#f1f5f9", color: "#64748b", border: "#cbd5e1", label: status };
  return (
    <span style={{
      fontSize: 10, fontWeight: 700, padding: "2px 8px", borderRadius: 10,
      background: s.bg, color: s.color, border: `1px solid ${s.border}`,
    }}>
      {s.label}
    </span>
  );
}

function SyncStatusPill({ synced, label }) {
  return (
    <span style={{
      fontSize: 10, fontWeight: 600, padding: "2px 8px", borderRadius: 10,
      background: synced ? "#f0fdf4" : "#f8fafc",
      color: synced ? "#15803d" : "#94a3b8",
      border: `1px solid ${synced ? "#86efac" : "#e2e8f0"}`,
    }}>
      {synced ? "✓" : "○"} {label}
    </span>
  );
}

export default function EvidenceTab({ document, chunks, candidates, syncStatus }) {
  const [search, setSearch] = useState("");
  const [pageFilter, setPageFilter] = useState("");
  const [typeFilter, setTypeFilter] = useState("all");
  const [ruleLinkedOnly, setRuleLinkedOnly] = useState(false);
  const [selectedChunk, setSelectedChunk] = useState(null);

  // Build candidate lookup by chunk reference
  const candidatesByChunk = React.useMemo(() => {
    const map = {};
    candidates.forEach(c => {
      const cid = c.source_chunk_id || c.metadata_json?.source_chunk_id;
      if (cid) {
        if (!map[cid]) map[cid] = [];
        map[cid].push(c);
      }
    });
    return map;
  }, [candidates]);

  // Unique pages and types
  const pages = React.useMemo(() =>
    [...new Set(chunks.map(c => c.page_number).filter(Boolean))].sort((a, b) => a - b),
    [chunks]
  );

  const types = React.useMemo(() =>
    [...new Set(chunks.map(c => c.chunk_type || c.zone_type).filter(Boolean))],
    [chunks]
  );

  // Filtered chunks
  const filtered = React.useMemo(() => {
    let list = chunks;
    if (search) {
      const q = search.toLowerCase();
      list = list.filter(c =>
        (c.text || c.content || "").toLowerCase().includes(q) ||
        (c.source_section || "").toLowerCase().includes(q)
      );
    }
    if (pageFilter) list = list.filter(c => String(c.page_number) === pageFilter);
    if (typeFilter !== "all") list = list.filter(c =>
      (c.chunk_type || c.zone_type) === typeFilter
    );
    if (ruleLinkedOnly) list = list.filter(c =>
      c.rule_likelihood === "high" ||
      c.rule_likelihood === "medium" ||
      candidatesByChunk[c.chunk_id]?.length > 0
    );
    return list;
  }, [chunks, search, pageFilter, typeFilter, ruleLinkedOnly, candidatesByChunk]);

  const kbSynced = syncStatus?.kb?.status === "synced" || syncStatus?.kb?.status === "configured";
  const kgSynced = syncStatus?.kg?.status === "synced" || syncStatus?.kg?.status === "configured";

  return (
    <div className="evidence-tab">
      {/* Header */}
      <div className="evidence-header">
        <div>
          <h2 className="evidence-title">Evidence</h2>
          <p className="evidence-sub">
            Extracted chunks from this document — source page, content type, linked rule candidates, and sync status.
          </p>
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <SyncStatusPill synced={kbSynced} label="Search Index" />
          <SyncStatusPill synced={kgSynced} label="Relationship Graph" />
          <span style={{ fontSize: 12, color: "#64748b" }}>
            {chunks.length} chunks · {candidates.length} candidates
          </span>
        </div>
      </div>

      {/* Filters */}
      <div className="evidence-filters">
        <input
          className="evidence-search"
          placeholder="Search evidence text or section…"
          value={search}
          onChange={e => setSearch(e.target.value)}
          id="evidence-search-input"
        />
        <select
          value={pageFilter}
          onChange={e => setPageFilter(e.target.value)}
          className="evidence-select"
          id="evidence-page-filter"
        >
          <option value="">All pages</option>
          {pages.map(p => <option key={p} value={String(p)}>Page {p}</option>)}
        </select>
        <select
          value={typeFilter}
          onChange={e => setTypeFilter(e.target.value)}
          className="evidence-select"
          id="evidence-type-filter"
        >
          <option value="all">All types</option>
          {types.map(t => <option key={t} value={t}>{t}</option>)}
        </select>
        <label className="evidence-toggle" id="evidence-rule-linked-toggle">
          <input
            type="checkbox"
            checked={ruleLinkedOnly}
            onChange={e => setRuleLinkedOnly(e.target.checked)}
          />
          Rule-linked only
        </label>
        {(search || pageFilter || typeFilter !== "all" || ruleLinkedOnly) && (
          <button
            className="evidence-clear-btn"
            onClick={() => { setSearch(""); setPageFilter(""); setTypeFilter("all"); setRuleLinkedOnly(false); }}
            id="evidence-clear-filters-btn"
          >
            Clear filters
          </button>
        )}
      </div>

      {/* Evidence list */}
      {chunks.length === 0 ? (
        <div className="evidence-empty">
          <div style={{ fontSize: 32, marginBottom: 12 }}>📄</div>
          <h3>No evidence extracted yet</h3>
          <p>Run the pipeline to extract evidence chunks from this document.</p>
        </div>
      ) : filtered.length === 0 ? (
        <div className="evidence-empty">
          <p>No chunks match the current filters.</p>
        </div>
      ) : (
        <div className="evidence-list">
          {filtered.map(chunk => {
            const chunkId = chunk.chunk_id;
            const type = chunk.chunk_type || chunk.zone_type || "default";
            const style = chunkTypeStyle(type === "rule_like" ? "rule_like" : type.toLowerCase());
            const linkedCandidates = candidatesByChunk[chunkId] || [];
            const isSelected = selectedChunk === chunkId;

            return (
              <div
                key={chunkId}
                className={`evidence-card ${isSelected ? "selected" : ""}`}
                style={{ borderLeft: `3px solid ${style.border}` }}
                onClick={() => setSelectedChunk(isSelected ? null : chunkId)}
                id={`evidence-card-${chunkId}`}
              >
                {/* Card header */}
                <div className="evidence-card-header">
                  <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                    {chunk.page_number && (
                      <span className="evidence-page-badge">Page {chunk.page_number}</span>
                    )}
                    <span style={{
                      fontSize: 10, fontWeight: 700, padding: "2px 8px", borderRadius: 10,
                      background: style.bg, color: style.text, border: `1px solid ${style.border}`,
                    }}>
                      {style.label}
                    </span>
                    {chunk.source_section && (
                      <span style={{ fontSize: 11, color: "#64748b" }}>§ {chunk.source_section}</span>
                    )}
                    {linkedCandidates.length > 0 && (
                      <span style={{
                        fontSize: 10, fontWeight: 700, padding: "2px 8px", borderRadius: 10,
                        background: "#f5f3ff", color: "#7c3aed", border: "1px solid #c4b5fd",
                      }}>
                        {linkedCandidates.length} candidate{linkedCandidates.length > 1 ? "s" : ""} linked
                      </span>
                    )}
                  </div>
                  <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                    {kbSynced && (
                      <span style={{ fontSize: 10, color: "#15803d", fontWeight: 600 }}>✓ Indexed</span>
                    )}
                    {kgSynced && (
                      <span style={{ fontSize: 10, color: "#1d4ed8", fontWeight: 600 }}>✓ Graph</span>
                    )}
                  </div>
                </div>

                {/* Excerpt */}
                <div className="evidence-excerpt">
                  {(chunk.text || chunk.content || "").slice(0, isSelected ? 800 : 280)}
                  {!isSelected && (chunk.text || chunk.content || "").length > 280 && (
                    <span style={{ color: "#94a3b8" }}> …</span>
                  )}
                </div>

                {/* Expanded: linked candidates */}
                {isSelected && linkedCandidates.length > 0 && (
                  <div className="evidence-linked-candidates">
                    <div style={{ fontSize: 11, fontWeight: 700, color: "#64748b", marginBottom: 8 }}>
                      LINKED RULE CANDIDATES
                    </div>
                    {linkedCandidates.map(c => (
                      <div key={c.candidate_id} className="evidence-candidate-link">
                        <span style={{ fontFamily: "monospace", fontSize: 11, fontWeight: 700 }}>
                          RCAND-{String(c.candidate_id).padStart(6, "0")}
                        </span>
                        <span style={{ fontSize: 11, color: "#475569", flex: 1 }}>
                          {c.rule_type || c.normalized_rule_json?.rule_type || "—"}
                        </span>
                        <ReviewStatusBadge status={c.review_status} />
                      </div>
                    ))}
                  </div>
                )}

                {/* Metadata */}
                {isSelected && (
                  <div className="evidence-meta">
                    {chunk.rule_likelihood && (
                      <span>Rule likelihood: <strong>{chunk.rule_likelihood}</strong></span>
                    )}
                    {chunk.confidence_score && (
                      <span>Confidence: <strong>{Math.round(chunk.confidence_score * 100)}%</strong></span>
                    )}
                    <span style={{ fontSize: 10, color: "#94a3b8" }}>ID: {chunkId}</span>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* Footer count */}
      {filtered.length > 0 && (
        <div className="evidence-footer">
          Showing {filtered.length} of {chunks.length} evidence chunks
        </div>
      )}
    </div>
  );
}
