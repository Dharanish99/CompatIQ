import { useState, useEffect, useCallback } from "react";
import { complianceApi, documentApi } from "../../lib/api";

// ── Status badge ───────────────────────────────────────────────────────────────
function StatusBadge({ status }) {
  const map = {
    ready_for_reasoning: { label: "Ready for Reasoning", color: "badge-success" },
    partial_ready:       { label: "Partially Ready",     color: "badge-warning" },
    evidence_only:       { label: "Evidence Only",       color: "badge-info" },
    not_ready:           { label: "Not Ready",           color: "badge-muted" },
    approved:            { label: "Approved",            color: "badge-success" },
    pending_review:      { label: "Pending Review",      color: "badge-warning" },
    rejected:            { label: "Rejected",            color: "badge-error" },
    rule_candidate:      { label: "Rule Candidate",      color: "badge-rule" },
    knowledge_base:      { label: "KB Record",           color: "badge-kb" },
    knowledge_graph:     { label: "KG Path",             color: "badge-kg" },
    document_chunk:      { label: "Evidence Chunk",      color: "badge-chunk" },
  };
  const { label, color } = map[status] || { label: status, color: "badge-muted" };
  return <span className={`km-badge ${color}`}>{label}</span>;
}

// ── Readiness row ──────────────────────────────────────────────────────────────
function ReadinessRow({ icon, label, active, note }) {
  return (
    <div className={`km-readiness-row ${active ? "km-readiness-active" : "km-readiness-inactive"}`}>
      <span className="km-readiness-icon">{active ? "✓" : "○"}</span>
      <span className="km-readiness-label">{icon} {label}</span>
      {note && <span className="km-readiness-note">{note}</span>}
    </div>
  );
}

// ── Relationship path chip row ─────────────────────────────────────────────────
function PathChips({ path }) {
  const parts = (path.text_path || "").split(" → ");
  return (
    <div className="km-path-card" id={`km-path-${path.path_id}`}>
      <div className="km-path-title">{path.title || path.rule_id}</div>
      {path.summary && <div className="km-path-summary">{path.summary}</div>}
      <div className="km-path-chips">
        {parts.map((part, i) => (
          <span key={i} className="km-path-chip-group">
            {i > 0 && <span className="km-path-arrow">→</span>}
            <span className="km-path-chip">{part}</span>
          </span>
        ))}
      </div>
      {path.evidence_excerpt && (
        <div className="km-path-excerpt">"{path.evidence_excerpt}"</div>
      )}
    </div>
  );
}

// ── System card ────────────────────────────────────────────────────────────────
function SystemCard({ system }) {
  return (
    <div className="km-system-card">
      <div className="km-system-name">{system.name}</div>
      {system.related_rules?.length > 0 && (
        <div className="km-system-rules">
          {system.related_rules.map(r => (
            <span key={r} className="km-rule-chip">{r}</span>
          ))}
        </div>
      )}
      {system.evidence_excerpt && (
        <div className="km-system-excerpt">"{system.evidence_excerpt}"</div>
      )}
      {system.review_status && <StatusBadge status={system.review_status} />}
    </div>
  );
}

// ── Component card ─────────────────────────────────────────────────────────────
function ComponentCard({ comp }) {
  return (
    <div className="km-component-card">
      <div className="km-component-name">{comp.component_name}</div>
      <div className="km-component-type">{comp.component_type}</div>
      {comp.required_version && (
        <div className="km-component-version">{comp.required_version}</div>
      )}
      {comp.related_rules?.length > 0 && (
        <div className="km-system-rules">
          {comp.related_rules.map(r => (
            <span key={r} className="km-rule-chip">{r}</span>
          ))}
        </div>
      )}
    </div>
  );
}

// ── Requirement card ───────────────────────────────────────────────────────────
function RequirementCard({ req }) {
  const [expanded, setExpanded] = useState(false);
  return (
    <div className="km-req-card">
      <div className="km-req-header" onClick={() => setExpanded(e => !e)}>
        <span className="km-req-rule-id">{req.rule_id}</span>
        {req.applies_to?.length > 0 && (
          <span className="km-req-applies">
            applies to: {req.applies_to.slice(0, 2).join(", ")}
            {req.applies_to.length > 2 && ` +${req.applies_to.length - 2}`}
          </span>
        )}
        {req.review_status && <StatusBadge status={req.review_status} />}
        <span className="km-req-chevron">{expanded ? "▲" : "▼"}</span>
      </div>
      {expanded && (
        <div className="km-req-body">
          <div className="km-req-summary">{req.summary}</div>
          {req.requires?.length > 0 && (
            <div className="km-req-requires">
              <strong>Requires:</strong> {req.requires.join(", ")}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// ── Count pills ────────────────────────────────────────────────────────────────
function CountPill({ label, count, accent }) {
  return (
    <div className={`km-count-pill ${accent ? "km-count-accent" : ""}`}>
      <span className="km-count-number">{count ?? 0}</span>
      <span className="km-count-label">{label}</span>
    </div>
  );
}

// ── Suggested questions ────────────────────────────────────────────────────────
function SuggestedQuestions({ questions, onAskQuestion }) {
  if (!questions?.length) return null;
  return (
    <div className="km-section">
      <h3 className="km-section-title">💬 Suggested Questions</h3>
      <div className="km-questions-grid">
        {questions.map((q, i) => (
          <button
            key={i}
            className="km-question-chip"
            onClick={() => onAskQuestion?.(q)}
            id={`km-question-${i}`}
          >
            {q}
          </button>
        ))}
      </div>
    </div>
  );
}

// ── Limitations notice ─────────────────────────────────────────────────────────
function LimitationsNotice({ limitations }) {
  if (!limitations?.length) return null;
  return (
    <div className="km-limitations">
      <span className="km-limitations-icon">⚠️</span>
      <div>
        {limitations.map((l, i) => (
          <div key={i} className="km-limitation-item">{l}</div>
        ))}
      </div>
    </div>
  );
}

// ── Main Knowledge Map Tab ─────────────────────────────────────────────────────
export default function KnowledgeMapTab({ documentId, onSwitchTab, onAskQuestion }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [activeSection, setActiveSection] = useState("overview");
  const [complianceOverlay, setComplianceOverlay] = useState(null);

  const loadMap = useCallback(async () => {
    if (!documentId) return;
    setLoading(true);
    setError(null);
    try {
      const [result, latestScan] = await Promise.all([
        documentApi.knowledgeMap(documentId),
        complianceApi.getLatestScan({ document_id: documentId }).catch(() => null),
      ]);
      setData(result);
      setComplianceOverlay(latestScan?.scan_id ? latestScan : (result.compliance_overlay || null));
    } catch (err) {
      setError(err.message || "Failed to load knowledge map.");
    } finally {
      setLoading(false);
    }
  }, [documentId]);

  useEffect(() => {
    loadMap();
  }, [loadMap]);

  if (loading) {
    return (
      <div className="km-loading">
        <div className="km-spinner" />
        <div>Building knowledge map…</div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="km-error">
        <div className="km-error-icon">⚠️</div>
        <div className="km-error-msg">{error}</div>
        <button className="km-btn-primary" onClick={loadMap}>Retry</button>
      </div>
    );
  }

  if (!data) return null;

  const counts = data.counts || {};
  const readiness = data.readiness || {};

  const SECTIONS = [
    { id: "overview",        label: "Overview" },
    { id: "systems",         label: `Systems (${counts.supported_systems ?? 0})` },
    { id: "components",      label: `Components (${counts.key_components ?? 0})` },
    { id: "requirements",    label: `Requirements (${counts.requirements ?? 0})` },
    { id: "paths",           label: `Paths (${counts.relationship_paths ?? 0})` },
    { id: "unsupported",     label: `Unsupported (${counts.unsupported_configurations ?? 0})` },
  ];

  return (
    <div className="km-root">
      {/* Header */}
      <div className="km-header">
        <div className="km-header-left">
          <h2 className="km-title">🗺️ Knowledge Map</h2>
          <p className="km-subtitle">
            What CompatIQ learned from <strong>{data.document_name}</strong>
          </p>
        </div>
        <div className="km-header-right">
          <StatusBadge status={data.status} />
          <button
            className="km-btn-secondary"
            onClick={loadMap}
            id="km-refresh-btn"
          >
            ↺ Refresh
          </button>
          {onSwitchTab && (
            <button
              className="km-btn-primary"
              onClick={() => onSwitchTab("ask")}
              id="km-ask-btn"
            >
              💬 Ask This Document
            </button>
          )}
        </div>
      </div>

      {/* Count pills */}
      <div className="km-counts-row">
        <CountPill label="Systems" count={counts.supported_systems} accent />
        <CountPill label="Components" count={counts.key_components} accent />
        <CountPill label="Requirements" count={counts.requirements} accent />
        <CountPill label="Unsupported" count={counts.unsupported_configurations} />
        <CountPill label="Paths" count={counts.relationship_paths} />
        <CountPill label="KB Records" count={counts.kb_records} />
        <CountPill label="KG Nodes" count={counts.kg_nodes} />
      </div>

      {/* Limitations */}
      <LimitationsNotice limitations={data.limitations} />

      {/* Nav tabs */}
      <div className="km-nav">
        {SECTIONS.map(s => (
          <button
            key={s.id}
            className={`km-nav-tab ${activeSection === s.id ? "km-nav-tab-active" : ""}`}
            onClick={() => setActiveSection(s.id)}
            id={`km-nav-${s.id}`}
          >
            {s.label}
          </button>
        ))}
      </div>

      {/* Content */}
      <div className="km-content">

        {/* OVERVIEW */}
        {activeSection === "overview" && (
          <div className="km-overview">
            {/* Readiness */}
            <div className="km-section">
              <h3 className="km-section-title">🔌 Assistant Readiness</h3>
              <div className="km-readiness-grid">
                <ReadinessRow icon="📄" label="Document Evidence" active={readiness.document_evidence} />
                <ReadinessRow icon="📋" label="Rules Extracted"  active={readiness.rules_extracted} />
                <ReadinessRow icon="🔍" label="Search Index"     active={readiness.search_index}
                  note={readiness.search_index ? `${counts.kb_records} records indexed` : "Run KB sync"} />
                <ReadinessRow icon="🕸️" label="Relationship Graph" active={readiness.relationship_graph}
                  note={readiness.relationship_graph ? `${counts.kg_nodes} nodes, ${counts.kg_relationships} edges` : "Run KG sync"} />
                <ReadinessRow icon="📦" label="Inventory"        active={readiness.inventory}
                  note={readiness.inventory ? "Active snapshot loaded" : "No inventory loaded"} />
                <ReadinessRow icon="🛡️" label="Compliance Scan"  active={Boolean(complianceOverlay?.scan_id)}
                  note={complianceOverlay?.scan_id ? `${complianceOverlay.decision_status} · ${complianceOverlay.scan_id}` : "Run advisory scan"} />
              </div>
            </div>

            <div className="km-section">
              <h3 className="km-section-title">Compliance Overlay</h3>
              {complianceOverlay?.scan_id ? (
                <div className="km-counts-row">
                  <CountPill label="Decision" count={complianceOverlay.decision_status} accent />
                  <CountPill label="Devices" count={complianceOverlay.summary?.total_devices} />
                  <CountPill label="Blocked" count={complianceOverlay.summary?.blocked_devices} />
                  <CountPill label="Warnings" count={complianceOverlay.summary?.warning_devices} />
                  <CountPill label="Unknown" count={complianceOverlay.summary?.unknown_devices} />
                  <CountPill label="Findings" count={complianceOverlay.summary?.total_findings} />
                </div>
              ) : (
                <div className="km-empty-state" style={{ padding: 18 }}>
                  <div className="km-empty-title">No advisory scan overlay yet</div>
                  <div className="km-empty-sub">Run a Compatibility Scan to overlay evaluated requirements, affected devices, blockers, warnings, and unknowns.</div>
                </div>
              )}
            </div>

            {/* Top systems preview */}
            {data.supported_systems?.length > 0 && (
              <div className="km-section">
                <h3 className="km-section-title">🖥️ Supported Systems (preview)</h3>
                <div className="km-systems-grid">
                  {data.supported_systems.slice(0, 4).map((sys, i) => (
                    <SystemCard key={i} system={sys} />
                  ))}
                </div>
                {data.supported_systems.length > 4 && (
                  <button className="km-see-more" onClick={() => setActiveSection("systems")}>
                    See all {data.supported_systems.length} systems →
                  </button>
                )}
              </div>
            )}

            {/* Top paths preview */}
            {data.relationship_paths?.length > 0 && (
              <div className="km-section">
                <h3 className="km-section-title">🕸️ Relationship Paths (preview)</h3>
                {data.relationship_paths.slice(0, 3).map((path, i) => (
                  <PathChips key={i} path={path} />
                ))}
                {data.relationship_paths.length > 3 && (
                  <button className="km-see-more" onClick={() => setActiveSection("paths")}>
                    See all {data.relationship_paths.length} paths →
                  </button>
                )}
              </div>
            )}

            {/* No data yet */}
            {!readiness.rules_extracted && (
              <div className="km-empty-state">
                <div className="km-empty-icon">🔬</div>
                <div className="km-empty-title">No knowledge extracted yet</div>
                <div className="km-empty-sub">
                  Run the Document Intelligence pipeline first, then sync to KB/KG.
                </div>
                {onSwitchTab && (
                  <button className="km-btn-primary" onClick={() => onSwitchTab("pipeline")}>
                    Go to Pipeline →
                  </button>
                )}
              </div>
            )}

            {/* Suggested questions */}
            <SuggestedQuestions
              questions={data.suggested_questions}
              onAskQuestion={onAskQuestion}
            />
          </div>
        )}

        {/* SYSTEMS */}
        {activeSection === "systems" && (
          <div className="km-section">
            <h3 className="km-section-title">🖥️ Supported Systems / Product Lines</h3>
            {data.supported_systems?.length > 0 ? (
              <div className="km-systems-grid">
                {data.supported_systems.map((sys, i) => (
                  <SystemCard key={i} system={sys} />
                ))}
              </div>
            ) : (
              <div className="km-empty-state">
                <div className="km-empty-icon">🖥️</div>
                <div className="km-empty-title">No product lines found</div>
                <div className="km-empty-sub">
                  Supported systems are extracted from rule candidates' applies_to field.
                  Make sure rules are extracted and normalized.
                </div>
              </div>
            )}
          </div>
        )}

        {/* COMPONENTS */}
        {activeSection === "components" && (
          <div className="km-section">
            <h3 className="km-section-title">⚙️ Key Components</h3>
            {data.key_components?.length > 0 ? (
              <div className="km-components-grid">
                {data.key_components.map((comp, i) => (
                  <ComponentCard key={i} comp={comp} />
                ))}
              </div>
            ) : (
              <div className="km-empty-state">
                <div className="km-empty-icon">⚙️</div>
                <div className="km-empty-title">No components found in Knowledge Graph</div>
                <div className="km-empty-sub">
                  ComponentVersion nodes are created during KG sync from rule candidates.
                  Run KG sync to populate this section.
                </div>
              </div>
            )}
          </div>
        )}

        {/* REQUIREMENTS */}
        {activeSection === "requirements" && (
          <div className="km-section">
            <h3 className="km-section-title">📋 Requirements</h3>
            {data.requirements?.length > 0 ? (
              <div className="km-requirements-list">
                {data.requirements.map((req, i) => (
                  <RequirementCard key={i} req={req} />
                ))}
              </div>
            ) : (
              <div className="km-empty-state">
                <div className="km-empty-icon">📋</div>
                <div className="km-empty-title">No requirements found</div>
                <div className="km-empty-sub">
                  Requirements are extracted from rule candidates.
                  Run the pipeline with rule extraction + normalization.
                </div>
              </div>
            )}
          </div>
        )}

        {/* PATHS */}
        {activeSection === "paths" && (
          <div className="km-section">
            <h3 className="km-section-title">🕸️ Relationship Paths</h3>
            {data.relationship_paths?.length > 0 ? (
              data.relationship_paths.map((path, i) => (
                <PathChips key={i} path={path} />
              ))
            ) : (
              <div className="km-empty-state">
                <div className="km-empty-icon">🕸️</div>
                <div className="km-empty-title">No relationship paths</div>
                <div className="km-empty-sub">
                  Paths are built from KG nodes and relationships during KG sync.
                  Run KG sync to generate relationship paths.
                </div>
              </div>
            )}
          </div>
        )}

        {/* UNSUPPORTED */}
        {activeSection === "unsupported" && (
          <div className="km-section">
            <h3 className="km-section-title">🚫 Unsupported Configurations</h3>
            {data.unsupported_configurations?.length > 0 ? (
              <div className="km-requirements-list">
                {data.unsupported_configurations.map((u, i) => (
                  <div key={i} className="km-req-card km-unsupported-card">
                    <div className="km-req-header">
                      <span className="km-req-rule-id">{u.name}</span>
                      <span className="km-badge badge-error">Unsupported</span>
                    </div>
                    {u.reason && (
                      <div className="km-req-body">
                        <div className="km-req-summary">{u.reason}</div>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            ) : (
              <div className="km-empty-state">
                <div className="km-empty-icon">✅</div>
                <div className="km-empty-title">No unsupported configurations identified</div>
                <div className="km-empty-sub">
                  Unsupported configs are flagged from UNSUP-type rule candidates.
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
