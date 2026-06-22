import React, { useState, useEffect, useRef } from "react";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000";

// ── Mode & Intent display metadata ──────────────────────────────────────────

const MODE_META = {
  answered_with_document_evidence: { label: "Document Evidence",    color: "#16a34a", bg: "#f0fdf4", border: "#86efac" },
  answered_general_concept:        { label: "General Concept",      color: "#0369a1", bg: "#f0f9ff", border: "#7dd3fc" },
  blocked_out_of_scope:            { label: "Out of Scope",         color: "#b91c1c", bg: "#fef2f2", border: "#fca5a5" },
  blocked_unsafe:                  { label: "Blocked — Unsafe",     color: "#b91c1c", bg: "#fef2f2", border: "#fca5a5" },
  capability_missing:              { label: "Capability Missing",   color: "#92400e", bg: "#fffbeb", border: "#fcd34d" },
  insufficient_evidence:           { label: "Insufficient Evidence",color: "#7c3aed", bg: "#faf5ff", border: "#c4b5fd" },
  needs_human_review:              { label: "Needs Human Review",   color: "#b45309", bg: "#fffbeb", border: "#fbbf24" },
  error:                           { label: "Error",                color: "#6b7280", bg: "#f9fafb", border: "#d1d5db" },
};

const INTENT_LABEL = {
  normalized_rule_lookup: "Rule Lookup",
  rule_candidate_lookup: "Candidate Lookup",
  review_status_lookup: "Review Status",
  chunk_evidence_lookup: "Evidence Lookup",
  source_trace: "Source Trace",
  remediation_from_document: "Remediation",
  unsupported_config_lookup: "Unsupported Config",
  document_summary: "Document Summary",
  document_metadata_lookup: "Document Metadata",
  general_compatibility_concept: "General Concept",
  capability_question: "Capability Question",
  handoff_status: "Handoff Status",
  requires_kg: "Requires KG",
  requires_kb: "Requires KB",
  requires_inventory: "Requires Inventory",
  requires_compliance_scan: "Requires Compliance Scan",
  out_of_scope: "Out of Scope",
  known_issue_lookup: "Known Issue",
  compatibility_explanation: "Compatibility",
  rollout_scope_summary: "Rollout Scope",
};

const SAMPLE_QUESTIONS = [
  "What rules were extracted from this document?",
  "Show evidence for TPM Firmware 7.2.4.1",
  "What unsupported configurations were found?",
  "Which candidates are pending review?",
  "What is a minimum version rule?",
  "Which devices violate COMP-006?",
  "Tell me a joke",
];

// ── Sub-components ─────────────────────────────────────────────────────────

function GuardrailBadge({ mode }) {
  const meta = MODE_META[mode] || MODE_META.error;
  return (
    <span style={{
      display: "inline-flex", alignItems: "center", gap: 5,
      padding: "3px 10px", borderRadius: 20, fontSize: 11, fontWeight: 700,
      color: meta.color, background: meta.bg,
      border: `1px solid ${meta.border}`, letterSpacing: "0.03em"
    }}>
      <span style={{
        width: 6, height: 6, borderRadius: "50%",
        background: meta.color, display: "inline-block"
      }} />
      {meta.label}
    </span>
  );
}

function IntentBadge({ intent }) {
  const label = INTENT_LABEL[intent] || intent;
  return (
    <span style={{
      display: "inline-flex", alignItems: "center",
      padding: "2px 8px", borderRadius: 20, fontSize: 10.5, fontWeight: 600,
      color: "#374151", background: "#f3f4f6",
      border: "1px solid #e5e7eb", letterSpacing: "0.02em"
    }}>
      ◈ {label}
    </span>
  );
}

function normalizeAssistantText(value) {
  if (value == null) return "";
  return String(value)
    .replace(/\\n/g, "\n")
    .replace(/\\"/g, '"')
    .replace(/\\t/g, "  ")
    .trim();
}

function InlineMarkdown({ text }) {
  const parts = normalizeAssistantText(text).split(/(`[^`]+`|\*\*.*?\*\*)/g).filter(Boolean);
  return (
    <>
      {parts.map((part, i) => {
        if (part.startsWith("**") && part.endsWith("**")) {
          return <strong key={i} style={{ color: "#1e40af" }}>{part.slice(2, -2)}</strong>;
        }
        if (part.startsWith("`") && part.endsWith("`")) {
          return (
            <code key={i} style={{
              background: "#f1f5f9", border: "1px solid #e2e8f0",
              borderRadius: 5, padding: "1px 5px", color: "#334155",
              fontSize: "0.92em"
            }}>{part.slice(1, -1)}</code>
          );
        }
        return <React.Fragment key={i}>{part}</React.Fragment>;
      })}
    </>
  );
}

function MarkdownText({ text }) {
  const cleanText = normalizeAssistantText(text);
  if (!cleanText) return null;
  return (
    <>
      {cleanText.split("\n").map((line, i) => {
        if (!line.trim()) return <div key={i} style={{ height: 4 }} />;
        if (/^>\s/.test(line)) {
          return (
            <div key={i} style={{
              borderLeft: "3px solid #fbbf24", paddingLeft: 10,
              color: "#78350f", fontStyle: "italic", marginBottom: 4, fontSize: 12.5
            }}>
              {line.slice(2)}
            </div>
          );
        }
        if (line.startsWith("- ") || line.startsWith("* ")) {
          const content = line.slice(2);
          const parts = content.split(/\*\*(.*?)\*\*/g);
          return (
            <div key={i} style={{ display: "flex", gap: 6, marginBottom: 3, fontSize: 13 }}>
              <span style={{ color: "#6366f1", flexShrink: 0 }}>•</span>
              <span>
                {parts.map((p, j) => j % 2 === 1
                  ? <strong key={j} style={{ color: "#1e40af" }}>{p}</strong>
                  : p
                )}
              </span>
            </div>
          );
        }
        if (line.includes("**")) {
          const parts = line.split(/\*\*(.*?)\*\*/g);
          return (
            <p key={i} style={{ margin: "0 0 6px", fontSize: 13 }}>
              {parts.map((p, j) => j % 2 === 1
                ? <strong key={j} style={{ color: "#1e40af" }}>{p}</strong>
                : p
              )}
            </p>
          );
        }
        return <p key={i} style={{ margin: "0 0 6px", fontSize: 13 }}>{line}</p>;
      })}
    </>
  );
}

function EvidenceCard({ ev }) {
  return (
    <div style={{
      background: "#f8fafc", border: "1px solid #e2e8f0",
      borderRadius: 8, padding: "8px 11px", fontSize: 11.5
    }}>
      <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 4 }}>
        <span style={{ fontWeight: 700, color: "#1e40af" }}>
          {ev.title || ev.source_id || "Evidence"}
        </span>
        <div style={{ display: "flex", gap: 5 }}>
          {ev.review_status && (
            <span style={{
              padding: "1px 7px", borderRadius: 10, fontSize: 10, fontWeight: 600,
              background: ev.review_status === "approved" ? "#f0fdf4" : "#fef3c7",
              color: ev.review_status === "approved" ? "#15803d" : "#92400e",
              border: `1px solid ${ev.review_status === "approved" ? "#86efac" : "#fcd34d"}`
            }}>
              {ev.review_status}
            </span>
          )}
          <span style={{
            padding: "1px 6px", borderRadius: 10, fontSize: 10,
            background: "#f1f5f9", color: "#64748b", border: "1px solid #e2e8f0"
          }}>
            {(ev.source_type || "").replace(/_/g, " ")}
          </span>
        </div>
      </div>
      {ev.source_excerpt && (
        <div style={{
          fontStyle: "italic", color: "#475569",
          borderLeft: "2px solid #cbd5e1", paddingLeft: 8, marginTop: 4, fontSize: 11
        }}>
          &ldquo;{ev.source_excerpt.slice(0, 240)}{ev.source_excerpt.length > 240 ? "…" : ""}&rdquo;
        </div>
      )}
      <div style={{ display: "flex", gap: 10, marginTop: 5, color: "#94a3b8", fontSize: 10.5 }}>
        {ev.source_document_id && <span>Doc: {ev.source_document_id}</span>}
        {ev.source_page && <span>Page {ev.source_page}</span>}
        {ev.confidence != null && <span>Conf: {(ev.confidence * 100).toFixed(0)}%</span>}
      </div>
    </div>
  );
}

function RelationshipPathChips({ paths }) {
  if (!paths?.length) return null;
  return (
    <div style={{ marginTop: 10 }}>
      <div style={{
        fontSize: 10.5, fontWeight: 700, color: "#7c3aed",
        textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 6
      }}>🕸️ Relationship Paths ({paths.length})</div>
      {paths.map((p, i) => {
        const parts = (p.path_text || "").split(" → ");
        return (
          <div key={i} style={{
            display: "flex", flexWrap: "wrap", alignItems: "center", gap: 4,
            background: "#f5f3ff", border: "1px solid #ddd6fe",
            borderRadius: 8, padding: "6px 10px", marginBottom: 5
          }}>
            {p.rule_id && <span style={{ fontWeight: 700, color: "#4f46e5", fontSize: 11, marginRight: 4 }}>{p.rule_id}:</span>}
            {parts.map((part, j) => (
              <span key={j} style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                {j > 0 && <span style={{ color: "#7c3aed", fontSize: 12 }}>→</span>}
                <span style={{
                  background: "#ede9fe", color: "#4f46e5", fontSize: 11,
                  padding: "2px 8px", borderRadius: 12, fontWeight: 500
                }}>{part}</span>
              </span>
            ))}
          </div>
        );
      })}
    </div>
  );
}

function StructuredSection({ eyebrow, title, tone = "blue", children }) {
  const palette = {
    blue: { bg: "#eff6ff", border: "#bfdbfe", label: "#1d4ed8" },
    green: { bg: "#f0fdf4", border: "#86efac", label: "#15803d" },
    amber: { bg: "#fffbeb", border: "#fcd34d", label: "#92400e" },
    purple: { bg: "#f5f3ff", border: "#ddd6fe", label: "#6d28d9" },
    slate: { bg: "#f8fafc", border: "#e2e8f0", label: "#475569" },
    red: { bg: "#fef2f2", border: "#fca5a5", label: "#b91c1c" },
  }[tone] || {};
  return (
    <section style={{
      background: palette.bg, border: `1px solid ${palette.border}`,
      borderRadius: 12, padding: "11px 14px", marginBottom: 10
    }}>
      {(eyebrow || title) && (
        <div style={{ marginBottom: 7 }}>
          {eyebrow && (
            <div style={{
              fontSize: 10.5, fontWeight: 800, color: palette.label,
              textTransform: "uppercase", letterSpacing: "0.07em"
            }}>{eyebrow}</div>
          )}
          {title && <div style={{ fontSize: 14, fontWeight: 800, color: "#0f172a" }}>{title}</div>}
        </div>
      )}
      {children}
    </section>
  );
}

function StatusChip({ status }) {
  const raw = status || "UNKNOWN";
  const upper = String(raw).toUpperCase();
  const tone = upper === "BLOCKED" ? ["#fef2f2", "#b91c1c", "#fca5a5"]
    : upper === "WARNING" ? ["#fffbeb", "#92400e", "#fcd34d"]
    : upper === "PASS" || upper === "PASSED" ? ["#f0fdf4", "#15803d", "#86efac"]
    : ["#f8fafc", "#475569", "#cbd5e1"];
  return (
    <span style={{
      display: "inline-flex", alignItems: "center", padding: "2px 8px",
      borderRadius: 999, fontSize: 10, fontWeight: 800,
      background: tone[0], color: tone[1], border: `1px solid ${tone[2]}`
    }}>{upper}</span>
  );
}

function ComplianceFindingCards({ findings }) {
  if (!findings?.length) return null;
  return (
    <StructuredSection eyebrow="Compliance Findings" title={`${findings.length} device/rule finding${findings.length === 1 ? "" : "s"}`} tone="amber">
      <div style={{ display: "grid", gap: 8 }}>
        {findings.slice(0, 8).map((f, i) => {
          const fact = f.inventory_fact || {};
          return (
            <div key={f.finding_id || i} style={{
              background: "#fff", border: "1px solid #fde68a",
              borderRadius: 10, padding: "9px 11px"
            }}>
              <div style={{ display: "flex", justifyContent: "space-between", gap: 10, alignItems: "center", marginBottom: 5 }}>
                <strong style={{ fontSize: 12.5, color: "#0f172a" }}>
                  {f.device_id || "Device"} / {f.rule_id || "Rule"}
                </strong>
                <StatusChip status={f.status} />
              </div>
              {f.reason && <div style={{ fontSize: 12.5, color: "#475569", lineHeight: 1.55 }}>{f.reason}</div>}
              {(fact.installed || fact.required) && (
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 7 }}>
                  {fact.installed && <span style={{ fontSize: 11, color: "#64748b" }}>Installed: <code>{fact.installed}</code></span>}
                  {fact.required && <span style={{ fontSize: 11, color: "#64748b" }}>Required: <code>{fact.required}</code></span>}
                </div>
              )}
              {f.remediation && (
                <div style={{ marginTop: 7, fontSize: 12, color: "#92400e" }}>
                  <strong>Action:</strong> {f.remediation}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </StructuredSection>
  );
}

function EvidenceUsedList({ items }) {
  if (!items?.length) return null;
  return (
    <StructuredSection eyebrow="Evidence Used" tone="slate">
      <div style={{ display: "grid", gap: 6 }}>
        {items.slice(0, 6).map((ev, i) => (
          <div key={i} style={{
            background: "#fff", border: "1px solid #e2e8f0",
            borderRadius: 8, padding: "7px 9px", fontSize: 11.5
          }}>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
              <strong style={{ color: "#334155" }}>{ev.title || ev.rule_id || ev.rule_id || ev.finding_id || "Evidence"}</strong>
              <span style={{ color: "#94a3b8" }}>{ev.source_type || ev.status || ""}</span>
            </div>
            {(ev.excerpt || ev.evidence_excerpt || ev.reason) && (
              <div style={{ marginTop: 4, color: "#64748b", lineHeight: 1.45 }}>
                {String(ev.excerpt || ev.evidence_excerpt || ev.reason).slice(0, 220)}
              </div>
            )}
          </div>
        ))}
      </div>
    </StructuredSection>
  );
}

function StructuredAnswerBlock({ structured }) {
  if (!structured) return null;
  const {
    direct_answer, what_this_means, relationship_paths, inventory_matches,
    compliance_findings, remediation_actions, evidence_used, limitations,
    suggested_next_actions, scan_id, decision_status
  } = structured;
  return (
    <>
      {direct_answer && (
        <StructuredSection eyebrow="Direct Answer" tone="blue">
          <div style={{ color: "#1e293b", lineHeight: 1.65 }}>
            <MarkdownText text={direct_answer} />
          </div>
        </StructuredSection>
      )}
      {(scan_id || decision_status) && (
        <StructuredSection eyebrow="Scan Context" tone="green">
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            {scan_id && <span style={{ fontSize: 12.5 }}>Scan: <code>{scan_id}</code></span>}
            {decision_status && <StatusChip status={decision_status} />}
          </div>
        </StructuredSection>
      )}
      {what_this_means && (
        <div style={{ marginBottom: 10, color: "#475569", fontSize: 12.5, lineHeight: 1.55 }}>
          {what_this_means}
        </div>
      )}
      <ComplianceFindingCards findings={compliance_findings} />
      {remediation_actions?.length > 0 && (
        <StructuredSection eyebrow="Remediation Actions" tone="purple">
          <div style={{ display: "grid", gap: 7 }}>
            {remediation_actions.slice(0, 6).map((r, i) => (
              <div key={r.remediation_id || i} style={{
                background: "#fff", border: "1px solid #ddd6fe",
                borderRadius: 9, padding: "8px 10px"
              }}>
                <div style={{ fontWeight: 800, color: "#4c1d95", fontSize: 12.5 }}>
                  {r.title || r.remediation_id || "Remediation"}
                </div>
                {r.description && <div style={{ marginTop: 3, color: "#475569", fontSize: 12, lineHeight: 1.45 }}>{r.description}</div>}
                {r.affected_device_ids?.length > 0 && (
                  <div style={{ marginTop: 5, color: "#7c3aed", fontSize: 11 }}>
                    Devices: {r.affected_device_ids.join(", ")}
                  </div>
                )}
              </div>
            ))}
          </div>
        </StructuredSection>
      )}
      <RelationshipPathChips paths={relationship_paths} />
      {inventory_matches?.length > 0 && (
        <div style={{ marginTop: 10 }}>
          <div style={{
            fontSize: 10.5, fontWeight: 700, color: "#0369a1",
            textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 6
          }}>📦 Inventory Context ({inventory_matches.length})</div>
          {inventory_matches.map((m, i) => (
            <div key={i} style={{
              background: "#f0f9ff", border: "1px solid #bae6fd",
              borderRadius: 7, padding: "7px 10px", fontSize: 11.5, marginBottom: 4, color: "#0c4a6e"
            }}>
              <div style={{ fontWeight: 600 }}>{m.title}</div>
              {m.text && <div style={{ marginTop: 2, color: "#0369a1" }}>{m.text}</div>}
              {m.note && <div style={{ marginTop: 2, fontStyle: "italic", color: "#7dd3fc", fontSize: 10.5 }}>{m.note}</div>}
            </div>
          ))}
        </div>
      )}
      <EvidenceUsedList items={evidence_used} />
      {limitations?.length > 0 && (
        <StructuredSection eyebrow="Limitations" tone="amber">
          {limitations.slice(0, 4).map((lim, i) => (
            <div key={i} style={{ color: "#78350f", fontSize: 12.5, marginBottom: 3 }}>• {lim}</div>
          ))}
        </StructuredSection>
      )}
      {suggested_next_actions?.length > 0 && (
        <StructuredSection eyebrow="Recommended Next Steps" tone="slate">
          <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
            {suggested_next_actions.map((a, i) => (
              <span key={i} style={{
                padding: "4px 9px", borderRadius: 999,
                background: "#fff", border: "1px solid #e2e8f0",
                color: "#334155", fontSize: 11.5
              }}>{a}</span>
            ))}
          </div>
        </StructuredSection>
      )}
    </>
  );
}

function GuardedMessageBubble({ msg, showTrace = false }) {
  const [traceOpen, setTraceOpen] = useState(false);

  if (msg.sender === "user") {
    return (
      <div style={{ display: "flex", justifyContent: "flex-end", marginBottom: 16 }}>
        <div style={{
          maxWidth: "64%", background: "linear-gradient(135deg, #1d4ed8, #4338ca)", color: "#fff",
          borderRadius: "18px 18px 5px 18px", padding: "11px 15px",
          fontSize: 13.5, lineHeight: 1.5, boxShadow: "0 10px 24px rgba(29,78,216,0.18)"
        }}>
          {msg.content}
          <div style={{ fontSize: 10, color: "rgba(255,255,255,0.6)", marginTop: 4, textAlign: "right" }}>
            {msg.timestamp}
          </div>
        </div>
      </div>
    );
  }

  const { answer, mode, intent, allowed, evidence_used, limitations,
          suggested_next_actions, guardrail_trace, structured_answer, answer_mode, timestamp } = msg;
  const modeMeta = MODE_META[mode] || MODE_META.error;
  const isBlocked = !allowed;
  const hasStructured = structured_answer && Object.keys(structured_answer).length > 0;

  return (
    <div style={{ display: "flex", gap: 10, marginBottom: 20, alignItems: "flex-start" }}>
      {/* Avatar */}
      <div style={{
        width: 32, height: 32, borderRadius: "50%",
        background: isBlocked ? "#fef2f2" : "#eff6ff",
        border: `1.5px solid ${modeMeta.border}`,
        display: "flex", alignItems: "center", justifyContent: "center",
        flexShrink: 0, marginTop: 2
      }}>
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none"
          stroke={modeMeta.color} strokeWidth="2.5">
          <rect x="3" y="11" width="18" height="10" rx="2"/>
          <circle cx="12" cy="5" r="2"/><path d="M12 7v4"/>
        </svg>
      </div>

      <div style={{ flex: 1, minWidth: 0, maxWidth: 980 }}>
        {/* Header */}
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 8 }}>
          <span style={{ fontSize: 12, fontWeight: 700, color: "#0f172a" }}>CompatIQ Assistant</span>
          <GuardrailBadge mode={mode} />
          {intent && intent !== "out_of_scope" && <IntentBadge intent={intent} />}
          {answer_mode && answer_mode !== "deterministic" && (
            <span style={{
              padding: "2px 8px", borderRadius: 12, fontSize: 10, fontWeight: 600,
              background: "#faf5ff", color: "#7c3aed", border: "1px solid #ddd6fe"
            }}>{answer_mode}</span>
          )}
          <span style={{ fontSize: 11, color: "#94a3b8", marginLeft: "auto" }}>{timestamp}</span>
        </div>

        {/* Answer bubble — structured or flat */}
        <div style={{
          background: isBlocked ? "#fef2f2" : "#fff",
          border: `1px solid ${isBlocked ? "#fca5a5" : "#e2e8f0"}`,
          borderLeft: `3px solid ${modeMeta.color}`,
          borderRadius: "0 10px 10px 10px",
          padding: "13px 15px", lineHeight: 1.65, color: "#1e293b",
          boxShadow: "0 10px 28px rgba(15,23,42,0.05)"
        }}>
          {hasStructured
            ? <StructuredAnswerBlock structured={structured_answer} />
            : <MarkdownText text={answer} />}
        </div>

        {/* Flat answer shown below structured (if desired) for context */}
        {hasStructured && answer && (
          <details style={{ marginTop: 6 }}>
            <summary style={{ fontSize: 10.5, color: "#94a3b8", cursor: "pointer" }}>Show raw answer text</summary>
            <div style={{
              marginTop: 4, background: "#f8fafc", borderRadius: 6, padding: "8px 12px",
              fontSize: 12, color: "#475569", lineHeight: 1.6
            }}>
              <MarkdownText text={answer} />
            </div>
          </details>
        )}

        {/* Evidence */}
        {!hasStructured && evidence_used && evidence_used.length > 0 && (
          <div style={{ marginTop: 10 }}>
            <div style={{
              fontSize: 10.5, fontWeight: 700, color: "#475569",
              textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 6
            }}>
              📄 Evidence Used ({evidence_used.length})
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              {evidence_used.slice(0, 4).map((ev, i) => <EvidenceCard key={i} ev={ev} />)}
            </div>
          </div>
        )}

        {/* Limitations */}
        {!hasStructured && limitations && limitations.length > 0 && (
          <div style={{
            marginTop: 10, padding: "8px 12px",
            background: "#fffbeb", border: "1px solid #fcd34d", borderRadius: 8
          }}>
            <div style={{ fontWeight: 700, color: "#92400e", marginBottom: 4, fontSize: 11 }}>
              ⚠️ Limitations
            </div>
            {limitations.slice(0, 3).map((lim, i) => (
              <div key={i} style={{ color: "#78350f", fontSize: 11.5, marginBottom: 2 }}>• {lim}</div>
            ))}
          </div>
        )}

        {/* Suggested next actions */}
        {!hasStructured && suggested_next_actions && suggested_next_actions.length > 0 && (
          <div style={{ marginTop: 10 }}>
            <div style={{
              fontSize: 10.5, fontWeight: 700, color: "#475569",
              textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 5
            }}>Next Steps</div>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 5 }}>
              {suggested_next_actions.map((a, i) => (
                <span key={i} style={{
                  padding: "3px 10px", borderRadius: 20, fontSize: 11,
                  background: "#f1f5f9", color: "#374151", border: "1px solid #e2e8f0"
                }}>→ {a}</span>
              ))}
            </div>
          </div>
        )}

        {/* Guardrail trace */}
        {showTrace && guardrail_trace && Object.keys(guardrail_trace).length > 0 && (
          <div style={{ marginTop: 10 }}>
            <button
              onClick={() => setTraceOpen(v => !v)}
              style={{
                background: "none", border: "1px solid #e2e8f0", borderRadius: 6,
                padding: "3px 10px", fontSize: 10.5, color: "#64748b",
                cursor: "pointer", display: "inline-flex", alignItems: "center", gap: 5
              }}
            >
              <span style={{ fontSize: 9 }}>{traceOpen ? "▲" : "▼"}</span>
              Guardrail Trace {traceOpen ? "(hide)" : "(debug)"}
            </button>
            {traceOpen && (
              <div style={{
                marginTop: 6, background: "#0f172a", color: "#94a3b8",
                borderRadius: 8, padding: "10px 14px", fontSize: 11,
                fontFamily: "monospace", lineHeight: 1.6, overflow: "auto", maxHeight: 260
              }}>
                <pre style={{ margin: 0, whiteSpace: "pre-wrap" }}>
                  {JSON.stringify(guardrail_trace, null, 2)}
                </pre>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

// ── Main Component ─────────────────────────────────────────────────────────

function AgentWorkspacePanel({
  backendOnline,
  lastCapabilities,
  rulesApprovedCount,
  devicesCount,
  violationsCount,
  typing,
  onAsk,
}) {
  const coverage = [
    ["Documents", true, "Uploaded evidence and chunks"],
    ["Rule Candidates", true, "Extracted and normalized rules"],
    ["Search Index", lastCapabilities?.knowledge_base, "KB records"],
    ["Relationship Graph", lastCapabilities?.knowledge_graph, "KG paths"],
    ["Inventory", lastCapabilities?.inventory, "Device and component facts"],
    ["Compliance Scan", lastCapabilities?.compliance_scan, "Advisory findings"],
  ];
  const contract = [
    ["Direct answer", "Conclusion first, no buried lead"],
    ["Evidence", "Cites rule, document, scan, or device IDs"],
    ["Impact", "Explains affected systems and blockers"],
    ["Limitations", "Calls out missing or weak evidence"],
    ["Next step", "Gives an operator action"],
  ];

  return (
    <aside className="panel detail-panel" style={{
      position: "sticky", top: 88,
      maxHeight: "calc(100vh - 110px)", overflowY: "auto",
      border: "1px solid #dbe4f0"
    }}>
      <div className="drawer-sections">
        <div className="drawer-section" style={{
          background: "linear-gradient(135deg, #0f172a, #1e3a8a)",
          color: "#e2e8f0"
        }}>
          <div style={{ padding: "18px 20px" }}>
            <div style={{
              display: "inline-flex", alignItems: "center", gap: 7,
              padding: "4px 9px", borderRadius: 999,
              background: backendOnline ? "rgba(34,197,94,0.14)" : "rgba(148,163,184,0.14)",
              border: `1px solid ${backendOnline ? "rgba(134,239,172,0.28)" : "rgba(203,213,225,0.24)"}`,
              color: backendOnline ? "#86efac" : "#cbd5e1",
              fontSize: 10.5, fontWeight: 800,
              textTransform: "uppercase", letterSpacing: "0.06em"
            }}>
              <span style={{ width: 7, height: 7, borderRadius: 99, background: backendOnline ? "#22c55e" : "#94a3b8" }} />
              {backendOnline ? "Ready to reason" : "Offline"}
            </div>
            <h3 style={{ margin: "13px 0 6px", fontSize: 19, lineHeight: 1.15, color: "#fff" }}>
              Compatibility Intelligence Agent
            </h3>
            <p style={{ margin: 0, fontSize: 12.5, lineHeight: 1.55, color: "#cbd5e1" }}>
              I analyze CompatIQ evidence, explain rollout risk, separate facts from verdicts,
              and refuse unsupported claims.
            </p>
          </div>
        </div>

        <div className="drawer-section">
          <div className="drawer-section-title">Agent Role</div>
          <div className="drawer-section-body" style={{ padding: "14px 16px" }}>
            <div style={{
              background: "#f8fafc", border: "1px solid #e2e8f0",
              borderRadius: 12, padding: "12px 13px"
            }}>
              <div style={{ fontSize: 12.5, fontWeight: 800, color: "#0f172a", marginBottom: 5 }}>
                I am your production compatibility analyst.
              </div>
              <div style={{ fontSize: 12, color: "#475569", lineHeight: 1.55 }}>
                I use only traceable CompatIQ evidence: documents, rules, KB/KG, inventory,
                compliance scans, and remediation records. If evidence is missing, I say what is missing.
              </div>
            </div>
          </div>
        </div>

        <div className="drawer-section">
          <div className="drawer-section-title">Answer Contract</div>
          <div className="drawer-section-body" style={{ padding: "12px 16px" }}>
            {contract.map(([title, text], i) => (
              <div key={title} style={{
                display: "grid", gridTemplateColumns: "24px 1fr", gap: 9,
                padding: "8px 0", borderBottom: i === contract.length - 1 ? 0 : "1px solid #eef2f7"
              }}>
                <span style={{
                  width: 22, height: 22, borderRadius: 8,
                  display: "grid", placeItems: "center",
                  background: "#eff6ff", color: "#1d4ed8",
                  fontSize: 11, fontWeight: 900
                }}>{i + 1}</span>
                <span>
                  <div style={{ fontSize: 12, fontWeight: 800, color: "#0f172a" }}>{title}</div>
                  <div style={{ fontSize: 11.5, color: "#64748b", marginTop: 1 }}>{text}</div>
                </span>
              </div>
            ))}
          </div>
        </div>

        <div className="drawer-section">
          <div className="drawer-section-title">Evidence Coverage</div>
          <div className="drawer-section-body" style={{ padding: "12px 16px" }}>
            {coverage.map(([label, active, detail]) => (
              <div key={label} style={{
                display: "flex", alignItems: "center", justifyContent: "space-between",
                gap: 10, padding: "7px 0", borderBottom: "1px solid #f1f5f9"
              }}>
                <div>
                  <div style={{ fontSize: 12, fontWeight: 750, color: "#0f172a" }}>{label}</div>
                  <div style={{ fontSize: 10.5, color: "#94a3b8" }}>{detail}</div>
                </div>
                <span style={{
                  fontSize: 10.5, fontWeight: 800, borderRadius: 999,
                  padding: "2px 8px",
                  color: active ? "#15803d" : "#64748b",
                  background: active ? "#f0fdf4" : "#f8fafc",
                  border: `1px solid ${active ? "#86efac" : "#e2e8f0"}`
                }}>
                  {active ? "Ready" : lastCapabilities ? "Limited" : "Unknown"}
                </span>
              </div>
            ))}
          </div>
        </div>

        <div className="drawer-section">
          <div className="drawer-section-title">Production Signals</div>
          <div className="drawer-section-body" style={{ padding: "12px 16px" }}>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 8, marginBottom: 12 }}>
              {[
                ["Rules", rulesApprovedCount, "#15803d"],
                ["Devices", devicesCount, "#1d4ed8"],
                ["Findings", violationsCount, "#dc2626"],
              ].map(([label, val, col]) => (
                <div key={label} style={{
                  background: "#f8fafc", border: "1px solid #e2e8f0",
                  borderRadius: 10, padding: "8px 6px", textAlign: "center"
                }}>
                  <div style={{ color: col, fontWeight: 900, fontSize: 18, lineHeight: 1 }}>
                    {backendOnline ? val : "-"}
                  </div>
                  <div style={{ color: "#64748b", fontSize: 10.5, marginTop: 4 }}>{label}</div>
                </div>
              ))}
            </div>
            <div style={{
              background: "#fff7ed", border: "1px solid #fed7aa",
              color: "#9a3412", borderRadius: 10, padding: "9px 11px",
              fontSize: 11.5, lineHeight: 1.45
            }}>
              I treat scan results as advisory unless the source data and rule promotion state prove production certification.
            </div>
          </div>
        </div>

        <div className="drawer-section">
          <div className="drawer-section-title">High-Value Questions</div>
          <div className="drawer-section-body" style={{ padding: "12px 16px", display: "grid", gap: 7 }}>
            {[
              "What is blocking rollout?",
              "Which devices violate COMP-006?",
              "Show the evidence for this rule.",
              "What should I fix first?",
            ].map((q) => (
              <button key={q} onClick={() => onAsk(q)} disabled={!backendOnline || typing}
                style={{
                  textAlign: "left", border: "1px solid #dbe4f0",
                  background: "#fff", borderRadius: 9, padding: "8px 10px",
                  color: "#334155", fontSize: 11.5, cursor: "pointer",
                  opacity: (!backendOnline || typing) ? 0.55 : 1
                }}>
                {q}
              </button>
            ))}
          </div>
        </div>
      </div>
    </aside>
  );
}

export default function GuardedAssistant({
  backendOnline, analysisRun, devicesCount, violationsCount, rulesApprovedCount,
  documentId = null, documentName = null, contextLabel = null,
}) {
  const [messages, setMessages] = useState([]);
  const [typing, setTyping] = useState(false);
  const [inputText, setInputText] = useState("");
  const [includeTrace, setIncludeTrace] = useState(false);
  const [lastCapabilities, setLastCapabilities] = useState(null);
  const messagesEndRef = useRef(null);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, typing]);

  const handleSend = (text) => {
    if (!text.trim() || !backendOnline) return;
    const ts = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    setMessages(prev => [...prev, { sender: "user", content: text, timestamp: ts }]);
    setInputText("");
    setTyping(true);

    const payload = { question: text, include_guardrail_trace: true };
    // Inject document_id when in document-scoped mode
    if (documentId) payload.document_id = documentId;

    fetch(`${API_BASE}/api/assistant/guarded-query`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })

      .then(res => { if (!res.ok) throw new Error(`HTTP ${res.status}`); return res.json(); })
      .then(data => {
        setTyping(false);
        const ts2 = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
        setMessages(prev => [...prev, { sender: "assistant", timestamp: ts2, ...data }]);
        // Capture live capabilities from guardrail trace
        if (data?.guardrail_trace?.capabilities) {
          setLastCapabilities(data.guardrail_trace.capabilities);
        }
      })
      .catch(err => {
        console.warn("Guardrail API error:", err);
        setTyping(false);
        const ts2 = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
        setMessages(prev => [...prev, {
          sender: "assistant", timestamp: ts2,
          answer: "The guardrail assistant service is not reachable. Please check the FastAPI backend.",
          mode: "error", intent: "error", allowed: false,
          evidence_used: [], limitations: ["Backend not reachable"],
          suggested_next_actions: ["Start the backend: uvicorn app.main:app --reload --port 8000"],
          guardrail_trace: {},
        }]);
      });
  };

  // PanelHeader replication since this is a separate file
  const PanelHeader = ({ title, meta, children }) => (
    <div className="panel-header">
      <div>
        <h2>{title}</h2>
        {meta && <p>{meta}</p>}
      </div>
      {children && <div className="panel-actions">{children}</div>}
    </div>
  );

  return (
    <div className="split-layout">
      {/* ── Main chat panel ── */}
      <section className="panel chat-panel" style={{
        height: "calc(100vh - 120px)", display: "flex", flexDirection: "column",
        border: "1px solid #dbe4f0"
      }}>
        <PanelHeader
          title={contextLabel || "CompatIQ Guarded Assistant"}
          meta={documentId
            ? (documentName ? `Scoped to: ${documentName}` : `Scoped to document: ${documentId}`)
            : (backendOnline ? "Guardrail pipeline active — Document Intelligence mode" : "Offline")
          }
        >
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <label style={{
              display: "flex", alignItems: "center", gap: 5,
              fontSize: 11, color: "var(--muted)", cursor: "pointer"
            }}>
              <input type="checkbox" checked={includeTrace}
                onChange={e => setIncludeTrace(e.target.checked)} />
              Debug Trace
            </label>
            <span className={`badge ${backendOnline ? "success" : "neutral"}`}
              style={{ height: 24, fontSize: 10.5 }}>
              <span className={`status-dot ${backendOnline ? "success-dot" : "neutral-dot"}`}
                style={{ width: 6, height: 6, marginRight: 6 }} />
              {backendOnline ? "Guardrails Active" : "Offline"}
            </span>
          </div>
        </PanelHeader>

        {!backendOnline && (
          <div style={{
            margin: "16px", padding: "16px",
            background: "#fffbeb", border: "1px dashed #fcd34d",
            borderRadius: 8, textAlign: "center", color: "#b45309"
          }}>
            <p style={{ margin: 0, fontWeight: 600, fontSize: 14 }}>⚠️ Backend Offline</p>
            <p style={{ margin: "8px 0 0", fontSize: 12.5 }}>
              Start the FastAPI backend to enable the guardrail assistant pipeline.
            </p>
          </div>
        )}

        {/* Messages area */}
        <div className="chat-history-scrollable" style={{
          flex: 1, overflowY: "auto", padding: "22px 24px",
          background: "linear-gradient(180deg, #f8fafc 0%, #ffffff 42%)",
          opacity: !backendOnline ? 0.7 : 1
        }}>
          {messages.length === 0 ? (
            <div style={{ maxWidth: 820, margin: "0 auto" }}>
              {/* Document context banner */}
              {documentId && (
                <div style={{
                  background: "#eff6ff", border: "1px solid #93c5fd", borderRadius: 10,
                  padding: "12px 16px", marginBottom: 20,
                  display: "flex", gap: 10, alignItems: "center"
                }}>
                  <span style={{ fontSize: 20 }}>📄</span>
                  <div>
                    <div style={{ fontWeight: 700, fontSize: 13, color: "#1e40af" }}>
                      Document Context Active
                    </div>
                    <div style={{ fontSize: 12, color: "#3b82f6" }}>
                      {documentName || documentId} — questions will be scoped to this document's evidence
                    </div>
                  </div>
                </div>
              )}
              {/* Hero */}
              <div style={{ textAlign: "center", marginBottom: 28 }}>
                <div style={{
                  width: 52, height: 52, borderRadius: "50%",
                  background: "linear-gradient(135deg, #1e40af, #7c3aed)",
                  display: "flex", alignItems: "center", justifyContent: "center",
                  margin: "0 auto 12px"
                }}>
                  <svg width="22" height="22" viewBox="0 0 24 24" fill="none"
                    stroke="white" strokeWidth="2.5">
                    <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>
                  </svg>
                </div>
                <h3 style={{ margin: "0 0 6px", fontSize: 18, fontWeight: 800, color: "#0f172a" }}>
                  {contextLabel || "CompatIQ Guarded Assistant"}
                </h3>
                <p style={{ margin: 0, color: "#64748b", fontSize: 13, lineHeight: 1.6 }}>
                  {documentId
                    ? "Ask questions about this document's extracted evidence, rule candidates, and review status."
                    : "Production-grade guardrail pipeline. Every question is scope-checked, intent-classified, evidence-retrieved, and output-validated."
                  }
                </p>
              </div>

              {/* Capability pills — driven from last response trace or defaults */}
              <div style={{ display: "flex", gap: 8, justifyContent: "center",
                flexWrap: "wrap", marginBottom: 24 }}>
                {([
                  { key: "document_intelligence", label: "Document Intelligence", always: true },
                  { key: "rule_candidates",        label: "Rule Candidates",       always: true },
                  { key: "review_status",          label: "Review Status",         always: true },
                  { key: "inventory",              label: "Inventory",             always: false },
                  { key: "knowledge_graph",        label: "Relationship Graph",    always: false },
                  { key: "knowledge_base",         label: "Search Index",          always: false },
                  { key: "compliance_scan",        label: "Compliance Scan",       always: false },
                ]).map(({ key, label, always }) => {
                  const active = always || (lastCapabilities ? lastCapabilities[key] : false);
                  const pending = !lastCapabilities && !always;
                  return (
                    <span key={key} style={{
                      padding: "4px 12px", borderRadius: 20, fontSize: 11, fontWeight: 700,
                      color: active ? "#15803d" : pending ? "#94a3b8" : "#64748b",
                      background: active ? "#f0fdf4" : pending ? "#f8fafc" : "#f1f5f9",
                      border: `1px solid ${active ? "#86efac" : pending ? "#e2e8f0" : "#cbd5e1"}`
                    }}>
                      {active ? "✓" : pending ? "◌" : "✗"} {label}
                      {pending && <span style={{ fontSize: 9, marginLeft: 4, color: "#94a3b8" }}>?</span>}
                    </span>
                  );
                })}
              </div>

              {/* Sample questions */}
              <div style={{ marginBottom: 12 }}>
                <div style={{
                  fontSize: 11, fontWeight: 700, textTransform: "uppercase",
                  color: "#94a3b8", marginBottom: 10, letterSpacing: "0.06em", textAlign: "center"
                }}>
                  Sample Questions — last 2 demonstrate guardrails
                </div>
                <div style={{
                  display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(245px, 1fr))",
                  gap: 8
                }}>
                  {SAMPLE_QUESTIONS.map((q, i) => {
                    const isDemo = i >= 5;
                    return (
                      <button
                        key={q}
                        onClick={() => handleSend(q)}
                        disabled={!backendOnline || typing}
                        style={{
                          textAlign: "left", padding: "10px 14px",
                          background: isDemo ? "#fef2f2" : "#f8fafc",
                          border: `1px solid ${isDemo ? "#fca5a5" : "#e2e8f0"}`,
                          borderRadius: 10, fontSize: 12.5, cursor: "pointer",
                          color: isDemo ? "#b91c1c" : "#1e293b",
                          fontWeight: 500,
                          display: "flex", justifyContent: "space-between", alignItems: "center",
                          opacity: (!backendOnline || typing) ? 0.5 : 1,
                        }}
                      >
                        <span>{q}</span>
                        <span style={{ fontSize: 10, color: isDemo ? "#ef4444" : "#94a3b8" }}>
                          {isDemo ? (i === 5 ? "→ capability_missing" : "→ blocked") : "→ try"}
                        </span>
                      </button>
                    );
                  })}
                </div>
              </div>
            </div>
          ) : (
            messages.map((m, i) => <GuardedMessageBubble key={i} msg={m} showTrace={includeTrace} />)
          )}

          {typing && (
            <div style={{ display: "flex", gap: 10, alignItems: "flex-start", marginBottom: 16 }}>
              <div style={{
                width: 32, height: 32, borderRadius: "50%",
                background: "#eff6ff", border: "1.5px solid #93c5fd",
                display: "flex", alignItems: "center", justifyContent: "center", flexShrink: 0
              }}>
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none"
                  stroke="#1e40af" strokeWidth="2.5">
                  <rect x="3" y="11" width="18" height="10" rx="2"/>
                  <circle cx="12" cy="5" r="2"/><path d="M12 7v4"/>
                </svg>
              </div>
              <div style={{
                background: "#f8fafc", border: "1px solid #e2e8f0",
                borderRadius: "0 10px 10px 10px", padding: "12px 16px"
              }}>
                <div style={{ fontSize: 11, color: "#64748b", marginBottom: 6 }}>
                  Running guardrail pipeline…
                </div>
                <div className="typing-indicator-dots">
                  <span className="typing-indicator-dot" />
                  <span className="typing-indicator-dot" />
                  <span className="typing-indicator-dot" />
                </div>
              </div>
            </div>
          )}
          <div ref={messagesEndRef} />
        </div>

        {/* Input footer */}
        <div style={{
          borderTop: "1px solid var(--border)", padding: "14px 20px",
          background: "rgba(248,250,252,0.96)", boxShadow: "0 -10px 24px rgba(15,23,42,0.04)"
        }}>
          <div style={{ display: "flex", gap: 8, marginBottom: messages.length > 0 ? 8 : 0 }}>
            <div className="message-input-container" style={{ flex: 1, margin: 0 }}>
              <input
                placeholder={backendOnline
                  ? "Ask about rules, documents, evidence, or review status…"
                  : "Backend offline — start FastAPI to query"}
                value={inputText}
                onChange={e => setInputText(e.target.value)}
                onKeyDown={e => e.key === "Enter" && handleSend(inputText)}
                disabled={typing || !backendOnline}
                style={{ opacity: !backendOnline ? 0.6 : 1 }}
              />
            </div>
            <button
              className="primary-button"
              onClick={() => handleSend(inputText)}
              disabled={typing || !inputText.trim() || !backendOnline}
              style={{ display: "flex", alignItems: "center", gap: 6, padding: "0 16px" }}
            >
              Send
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none"
                stroke="currentColor" strokeWidth="2.5">
                <line x1="22" y1="2" x2="11" y2="13"/>
                <polygon points="22 2 15 22 11 13 2 9 22 2"/>
              </svg>
            </button>
          </div>
          {messages.length > 0 && (
            <div style={{ display: "flex", gap: 5, flexWrap: "wrap" }}>
              {SAMPLE_QUESTIONS.slice(0, 4).map(q => (
                <button key={q} onClick={() => handleSend(q)}
                  disabled={typing || !backendOnline}
                  style={{
                    padding: "3px 9px", background: "var(--surface)",
                    border: "1px solid var(--border)", borderRadius: 6,
                    fontSize: 11, color: "var(--secondary)", cursor: "pointer"
                  }}>
                  {q.length > 36 ? q.slice(0, 36) + "…" : q}
                </button>
              ))}
            </div>
          )}
        </div>
      </section>

      {/* ── Right sidebar ── */}
      <AgentWorkspacePanel
        backendOnline={backendOnline}
        lastCapabilities={lastCapabilities}
        rulesApprovedCount={rulesApprovedCount}
        devicesCount={devicesCount}
        violationsCount={violationsCount}
        typing={typing}
        onAsk={handleSend}
      />

      <aside className="panel detail-panel" style={{
        display: "none",
        position: "sticky", top: 88,
        maxHeight: "calc(100vh - 110px)", overflowY: "auto"
      }}>
        <div className="drawer-sections">

          {/* Guardrail pipeline status — driven from live capabilities */}
          <div className="drawer-section" style={{ background: "#0f172a", color: "#e2e8f0" }}>
            <div className="drawer-section-title" style={{
              background: "rgba(255,255,255,0.04)", color: "#94a3b8",
              borderBottom: "1px solid rgba(255,255,255,0.08)",
              padding: "10px 16px", fontSize: 10, fontWeight: 800,
              textTransform: "uppercase", letterSpacing: "0.07em"
            }}>
              Guardrail Pipeline
            </div>
            <div className="drawer-section-body" style={{ padding: "12px 16px" }}>
              {([
                { label: "🔒 Scope Check",       active: true,  tip: "Domain filter + injection detection" },
                { label: "🎯 Intent Classifier",  active: true,  tip: "Multi-intent deterministic rules" },
                { label: "🤖 Retrieval Agent",    active: true,  tip: "Multi-source evidence orchestration" },
                { label: "✅ Output Validator",   active: true,  tip: "Hallucination + OOS detection" },
                { label: "📝 Audit Logger",       active: true,  tip: "JSONL at storage/guardrail_audit.jsonl" },
                { label: "🗂️ Search Index (KB)",  active: lastCapabilities?.knowledge_base ?? false,    tip: "PostgreSQL KB records" },
                { label: "🕸️ Relationship Graph",  active: lastCapabilities?.knowledge_graph ?? false,   tip: "PostgreSQL KG nodes/rels" },
                { label: "📦 Inventory",           active: lastCapabilities?.inventory ?? false,         tip: "PostgreSQL device inventory" },
                { label: "🔍 Compliance Scan",     active: lastCapabilities?.compliance_scan ?? false,   tip: "Advisory compliance scan engine; run a scan for verdicts" },
              ]).map(({ label, active, tip }) => (
                <div key={label} title={tip} style={{
                  display: "flex", justifyContent: "space-between", alignItems: "center",
                  padding: "5px 0", borderBottom: "1px solid rgba(255,255,255,0.06)"
                }}>
                  <span style={{ fontSize: 11.5, color: active ? "#e2e8f0" : "#475569" }}>
                    {label}
                  </span>
                  <span style={{
                    fontSize: 9.5, fontWeight: 700, padding: "2px 7px", borderRadius: 10,
                    background: active ? "rgba(34,197,94,0.15)" : "rgba(255,255,255,0.04)",
                    color: active ? "#4ade80" : "#64748b",
                    border: `1px solid ${active ? "rgba(34,197,94,0.3)" : "rgba(255,255,255,0.06)"}`
                  }}>
                    {lastCapabilities === null && !active ? "Pending" : active ? "Active" : "Unavailable"}
                  </span>
                </div>
              ))}
            </div>
          </div>

          {/* Current mode — driven from live capabilities */}
          <div className="drawer-section">
            <div className="drawer-section-title">Current Mode</div>
            <div className="drawer-section-body" style={{ padding: "12px 16px" }}>
              <div style={{
                background: "#eff6ff", border: "1px solid #93c5fd",
                borderRadius: 8, padding: "10px 12px"
              }}>
                <div style={{ fontWeight: 700, fontSize: 12, color: "#1e40af", marginBottom: 4 }}>
                  {lastCapabilities
                    ? (lastCapabilities.knowledge_base || lastCapabilities.knowledge_graph || lastCapabilities.inventory)
                      ? "Multi-Source Retrieval"
                      : "Document Intelligence"
                    : "Checking capabilities…"}
                </div>
                <div style={{ fontSize: 11.5, color: "#3b82f6", lineHeight: 1.5 }}>
                  {lastCapabilities
                    ? [
                        "Document Intelligence",
                        lastCapabilities.knowledge_base && "Search Index (KB)",
                        lastCapabilities.knowledge_graph && "Relationship Graph (KG)",
                        lastCapabilities.inventory && "Inventory",
                      ].filter(Boolean).join(" + ")
                    : "Ask a question to detect active sources."}
                </div>
              </div>
            </div>
          </div>

          {/* Stats */}
          <div className="drawer-section">
            <div className="drawer-section-title">Environment</div>
            <div className="drawer-section-body" style={{ padding: "12px 16px" }}>
              {[
                ["Approved Rules", rulesApprovedCount, "#15803d"],
                ["Devices Indexed", devicesCount, "#1e40af"],
                ["Violations Found", violationsCount, "#b91c1c"],
              ].map(([label, val, col]) => (
                <div key={label} className="assistant-info-stat-row">
                  <span className="assistant-info-stat-label">{label}</span>
                  <span className="assistant-info-stat-val" style={{ color: col }}>
                    {backendOnline ? val : "—"}
                  </span>
                </div>
              ))}
            </div>
          </div>

        </div>
      </aside>
    </div>
  );
}
