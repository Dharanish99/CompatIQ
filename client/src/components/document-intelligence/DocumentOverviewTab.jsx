/**
 * DocumentOverviewTab — Per-document state summary with stepper.
 *
 * Shows: what is ready, what is missing, what the user can do next.
 * Uses summary data already fetched by DocumentIntelligenceWorkbench.
 */
import React from "react";

function StepperItem({ label, done, active, pending, note }) {
  const color = done ? "#15803d" : active ? "#1d4ed8" : "#94a3b8";
  const bg = done ? "#f0fdf4" : active ? "#eff6ff" : "#f8fafc";
  const border = done ? "#86efac" : active ? "#93c5fd" : "#e2e8f0";
  const icon = done ? "✓" : active ? "→" : "○";

  return (
    <div style={{
      display: "flex", alignItems: "flex-start", gap: 12,
      padding: "10px 0", borderBottom: "1px solid #f1f5f9",
      opacity: pending ? 0.5 : 1,
    }}>
      <div style={{
        width: 28, height: 28, borderRadius: "50%", flexShrink: 0,
        display: "flex", alignItems: "center", justifyContent: "center",
        background: bg, border: `1.5px solid ${border}`,
        fontSize: 13, fontWeight: 700, color,
      }}>
        {icon}
      </div>
      <div style={{ flex: 1 }}>
        <div style={{ fontWeight: 600, fontSize: 13, color: done ? "#15803d" : active ? "#1e40af" : "#64748b" }}>
          {label}
        </div>
        {note && (
          <div style={{ fontSize: 11.5, color: "#94a3b8", marginTop: 2 }}>{note}</div>
        )}
      </div>
    </div>
  );
}

function StatusCard({ icon, label, value, tone }) {
  const tones = {
    success: { bg: "#f0fdf4", border: "#86efac", color: "#15803d" },
    warning: { bg: "#fffbeb", border: "#fcd34d", color: "#92400e" },
    info:    { bg: "#eff6ff", border: "#93c5fd", color: "#1e40af" },
    neutral: { bg: "#f8fafc", border: "#e2e8f0", color: "#64748b" },
    pending: { bg: "#fafafa", border: "#e5e7eb", color: "#94a3b8" },
  };
  const s = tones[tone] || tones.neutral;
  return (
    <div style={{
      background: s.bg, border: `1px solid ${s.border}`, borderRadius: 10,
      padding: "12px 16px", display: "flex", gap: 10, alignItems: "center",
    }}>
      <span style={{ fontSize: 20 }}>{icon}</span>
      <div>
        <div style={{ fontSize: 11, color: s.color, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.05em" }}>
          {label}
        </div>
        <div style={{ fontSize: 18, fontWeight: 800, color: s.color, lineHeight: 1.2 }}>
          {value}
        </div>
      </div>
    </div>
  );
}

export default function DocumentOverviewTab({ document: doc, summary, candidates, syncStatus, onNavigate }) {
  if (!doc) return null;

  const counts = summary?.counts || {};
  const pipeline = summary?.pipeline || {};
  const sync = syncStatus || {};

  const docName = doc.display_name || doc.original_filename || doc.filename || doc.document_id;
  const chunkCount = counts.chunks ?? 0;
  const candidateCount = counts.normalized_candidates ?? counts.raw_candidates ?? candidates.length;
  const approvedCount = candidates.filter(c => ["approved", "staged"].includes(c.review_status)).length;

  const kbSynced = sync.kb?.status === "synced" || sync.kb?.status === "configured";
  const kgSynced = sync.kg?.status === "synced" || sync.kg?.status === "configured";

  // Determine pipeline stages
  const isUploaded = !!doc.status;
  const isExtracted = pipeline.extracted || chunkCount > 0;
  const hasRules = pipeline.rules_extracted || candidateCount > 0;
  const hasNormalized = pipeline.normalized || candidateCount > 0;
  const hasReviewed = approvedCount > 0 || pipeline.ready_for_review;
  const assistantReady = kbSynced || kgSynced;

  // Next action
  let nextAction = null;
  if (!isExtracted) nextAction = { label: "Extract Evidence", tab: "pipeline" };
  else if (!hasRules) nextAction = { label: "Generate Rule Candidates", tab: "pipeline" };
  else if (!hasReviewed) nextAction = { label: "Review Candidates", tab: "review" };
  else if (!kbSynced && !kgSynced) nextAction = { label: "Sync to Search Index & Graph", tab: "pipeline" };
  else nextAction = { label: "Ask This Document", tab: "ask" };

  // Sync status text
  const kbText = kbSynced ? "Synced" : "Not synced";
  const kgText = kgSynced ? "Synced" : "Not synced";
  const assistantText = assistantReady ? "Ready" : "Sync required";

  return (
    <div className="doc-overview-tab">
      {/* Header */}
      <div className="doc-overview-header">
        <div>
          <h2 className="doc-overview-title">{docName}</h2>
          <div style={{ display: "flex", gap: 8, marginTop: 4, flexWrap: "wrap" }}>
            <span style={{ fontSize: 11, color: "#64748b", fontFamily: "monospace" }}>
              {doc.document_id}
            </span>
            {assistantReady ? (
              <span style={{
                fontSize: 11, fontWeight: 700, padding: "2px 10px", borderRadius: 10,
                background: "#f0fdf4", color: "#15803d", border: "1px solid #86efac",
              }}>
                Ready for Evidence Reasoning
              </span>
            ) : hasRules ? (
              <span style={{
                fontSize: 11, fontWeight: 700, padding: "2px 10px", borderRadius: 10,
                background: "#fffbeb", color: "#92400e", border: "1px solid #fcd34d",
              }}>
                Review & Sync Pending
              </span>
            ) : (
              <span style={{
                fontSize: 11, fontWeight: 700, padding: "2px 10px", borderRadius: 10,
                background: "#eff6ff", color: "#1e40af", border: "1px solid #93c5fd",
              }}>
                Processing
              </span>
            )}
          </div>
        </div>
        {nextAction && (
          <button
            className="primary-button"
            onClick={() => onNavigate?.(nextAction.tab)}
            id={`doc-overview-next-action-btn`}
          >
            {nextAction.label} →
          </button>
        )}
      </div>

      {/* Stats grid */}
      <div className="doc-overview-stats">
        <StatusCard icon="📄" label="Evidence Chunks" value={chunkCount || "—"} tone={chunkCount > 0 ? "success" : "neutral"} />
        <StatusCard icon="📋" label="Rule Candidates" value={candidateCount || "—"} tone={candidateCount > 0 ? "info" : "neutral"} />
        <StatusCard icon="✅" label="Reviewed / Staged" value={approvedCount || 0} tone={approvedCount > 0 ? "success" : "warning"} />
        <StatusCard icon="🗂️" label="Search Index" value={kbText} tone={kbSynced ? "success" : "neutral"} />
        <StatusCard icon="🕸️" label="Relationship Graph" value={kgText} tone={kgSynced ? "success" : "neutral"} />
        <StatusCard icon="🤖" label="Assistant" value={assistantText} tone={assistantReady ? "success" : "pending"} />
        <StatusCard icon="📦" label="Inventory Matching" value="Available if loaded" tone="info" />
        <StatusCard icon="🔍" label="Compliance Scan" value="Advisory ready" tone="success" />
      </div>

      {/* Two-column layout: stepper + quick links */}
      <div className="doc-overview-body">
        {/* Pipeline stepper */}
        <section className="doc-overview-stepper panel">
          <div className="panel-header">
            <div>
              <h2>Document Pipeline</h2>
              <p>Completed steps and what comes next</p>
            </div>
          </div>
          <div style={{ padding: "0 16px 16px" }}>
            <StepperItem label="Uploaded" done={isUploaded} note={`Status: ${doc.status || "unknown"}`} />
            <StepperItem label="Evidence Extracted" done={isExtracted} active={isUploaded && !isExtracted}
              note={chunkCount > 0 ? `${chunkCount} chunks extracted` : "Run pipeline to extract evidence"} />
            <StepperItem label="Rules Generated" done={hasRules} active={isExtracted && !hasRules}
              note={candidateCount > 0 ? `${candidateCount} candidates` : "Run rule extraction"} />
            <StepperItem label="Candidates Reviewed" done={hasReviewed} active={hasRules && !hasReviewed}
              note={approvedCount > 0 ? `${approvedCount} staged for handoff` : "Review candidates in Rule Review tab"} />
            <StepperItem label="Search Index Synced" done={kbSynced} active={hasReviewed && !kbSynced}
              note={kbSynced ? "Evidence available for assistant search" : "Sync to make evidence searchable"} />
            <StepperItem label="Relationship Graph Synced" done={kgSynced} active={hasReviewed && !kgSynced}
              note={kgSynced ? "Rules and dependencies linked" : "Sync to enable dependency reasoning"} />
            <StepperItem label="Assistant Ready" done={assistantReady} active={kbSynced || kgSynced}
              note={assistantReady ? "Ask evidence-grounded questions" : "Sync at least one index first"} />
            <StepperItem label="Inventory Loaded" done={false} pending note="Optional — load mock inventory for device questions" />
            <StepperItem label="Compliance Scan" done={false} pending note="Run advisory scan from Compliance page" />
          </div>
        </section>

        {/* Quick links */}
        <div className="doc-overview-quicklinks">
          <section className="panel" style={{ marginBottom: 16 }}>
            <div className="panel-header"><div><h2>Quick Navigation</h2></div></div>
            <div style={{ padding: "8px 16px 16px" }}>
              {[
                { label: "📊 Pipeline & Sync", tab: "pipeline", desc: "Run pipeline stages and sync to Search Index / Graph" },
                { label: "📄 Evidence", tab: "evidence", desc: `Browse ${chunkCount} extracted chunks` },
                { label: "📋 Rule Review", tab: "review", desc: `Review ${candidateCount} rule candidates` },
                { label: "📦 Export & Sync", tab: "export", desc: "Download exports and check sync status" },
                { label: "💬 Ask This Document", tab: "ask", desc: "Ask evidence-grounded questions" },
              ].map(({ label, tab, desc }) => (
                <button
                  key={tab}
                  onClick={() => onNavigate?.(tab)}
                  id={`doc-overview-nav-${tab}`}
                  style={{
                    width: "100%", textAlign: "left", padding: "10px 12px", borderRadius: 8,
                    border: "1px solid #e2e8f0", background: "#fafafa", marginBottom: 8,
                    cursor: "pointer", display: "flex", flexDirection: "column", gap: 2,
                    transition: "border-color 0.15s, background 0.15s",
                  }}
                  onMouseEnter={e => { e.currentTarget.style.background = "#f0f9ff"; e.currentTarget.style.borderColor = "#93c5fd"; }}
                  onMouseLeave={e => { e.currentTarget.style.background = "#fafafa"; e.currentTarget.style.borderColor = "#e2e8f0"; }}
                >
                  <span style={{ fontWeight: 700, fontSize: 13, color: "#1e293b" }}>{label}</span>
                  <span style={{ fontSize: 11, color: "#64748b" }}>{desc}</span>
                </button>
              ))}
            </div>
          </section>

          {/* Source info */}
          <section className="panel">
            <div className="panel-header"><div><h2>Document Info</h2></div></div>
            <div style={{ padding: "8px 16px 16px" }}>
              {[
                ["File", doc.original_filename || doc.filename || "—"],
                ["ID", doc.document_id],
                ["Status", doc.status || "—"],
                ["Source Type", doc.source_type || "—"],
                ["File Size", doc.file_size_bytes ? `${(doc.file_size_bytes / 1024).toFixed(1)} KB` : "—"],
              ].map(([label, value]) => (
                <div key={label} style={{
                  display: "flex", justifyContent: "space-between", padding: "6px 0",
                  borderBottom: "1px solid #f1f5f9", fontSize: 12,
                }}>
                  <span style={{ color: "#94a3b8", fontWeight: 600 }}>{label}</span>
                  <span style={{ color: "#1e293b", fontFamily: label === "ID" ? "monospace" : undefined }}>{value}</span>
                </div>
              ))}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
