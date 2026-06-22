import React, { useEffect, useMemo, useState } from "react";
import { complianceApi } from "../../lib/api";

const STATUS_META = {
  BLOCKED: { label: "Blocked", color: "#dc2626", soft: "#fef2f2", border: "#fecaca" },
  WARNING: { label: "Warnings", color: "#d97706", soft: "#fffbeb", border: "#fde68a" },
  PASS: { label: "Passing", color: "#16a34a", soft: "#f0fdf4", border: "#bbf7d0" },
  PASSED: { label: "Passing", color: "#16a34a", soft: "#f0fdf4", border: "#bbf7d0" },
  UNKNOWN: { label: "Unknown", color: "#64748b", soft: "#f8fafc", border: "#e2e8f0" },
};

const DECISION_META = {
  BLOCKED: { label: "Blocked", color: "#dc2626", soft: "#fef2f2", border: "#fecaca", score: 92 },
  PARTIAL_ROLLOUT: { label: "Partial rollout", color: "#d97706", soft: "#fffbeb", border: "#fde68a", score: 58 },
  WARNING: { label: "Review needed", color: "#d97706", soft: "#fffbeb", border: "#fde68a", score: 64 },
  PASS: { label: "Ready", color: "#16a34a", soft: "#f0fdf4", border: "#bbf7d0", score: 18 },
  PASSED: { label: "Ready", color: "#16a34a", soft: "#f0fdf4", border: "#bbf7d0", score: 18 },
};

export default function AnalysisPage({ analysisRun, backendOnline }) {
  const [scan, setScan] = useState(null);
  const [findings, setFindings] = useState([]);
  const [remediation, setRemediation] = useState([]);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!backendOnline) return;
    let cancelled = false;
    (async () => {
      setLoading(true);
      try {
        const latest = await complianceApi.getLatestScan();
        if (cancelled) return;
        if (latest?.scan_id) {
          const detail = await complianceApi.getScan(latest.scan_id);
          if (cancelled) return;
          setScan(detail);
          setFindings(detail.findings || []);
          setRemediation(detail.remediation || []);
        } else {
          setScan(latest);
          setFindings([]);
          setRemediation([]);
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [backendOnline, analysisRun]);

  const model = useMemo(() => buildAnalysisModel(findings, remediation), [findings, remediation]);
  const decision = scan?.decision_status || "UNKNOWN";
  const decisionMeta = DECISION_META[decision] || STATUS_META.UNKNOWN;

  if (!scan?.scan_id) {
    return (
      <div className="content-stack">
        <section className="panel">
          <div className="panel-header">
            <div>
              <h2>Analysis Waiting for Compliance Scan</h2>
              <p>Run an advisory Compatibility Scan first to populate root cause and impact analysis.</p>
            </div>
            <span className="badge warning">{loading ? "Loading" : "Needs Scan"}</span>
          </div>
          <div style={{ padding: "0 16px 20px", color: "#64748b", fontSize: 13 }}>
            {scan?.message || "No completed compliance scan exists yet."}
          </div>
        </section>
      </div>
    );
  }

  return (
    <div className="content-stack">
      <section className="panel" style={{ overflow: "hidden" }}>
        <div className="panel-header">
          <div>
            <h2>Root Cause Analysis</h2>
            <p>Latest scan {scan.scan_id} · decision {scan.decision_status}</p>
          </div>
          <span
            className={`badge ${decision === "BLOCKED" ? "error" : decision === "PARTIAL_ROLLOUT" ? "warning" : "success"}`}
            style={{ background: decisionMeta.soft, color: decisionMeta.color, borderColor: decisionMeta.border }}
          >
            {scan.decision_status}
          </span>
        </div>

        <div style={{ padding: 20, display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(340px, 1fr))", gap: 18 }}>
          <DecisionGauge decision={decision} blockers={model.blockers.length} warnings={model.warnings.length} />
          <div style={{ display: "grid", gap: 12 }}>
            <ImpactFlow model={model} decision={decision} />
            <div className="summary-grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 10 }}>
              <Metric label="Blocking Findings" value={model.blockers.length} tone="red" hint="Must resolve before full rollout" />
              <Metric label="Component Hotspots" value={Object.keys(model.byComponent).length} tone="amber" hint="Distinct risky components" />
              <Metric label="Rules Causing Blockers" value={Object.keys(model.byRule).length} tone="purple" hint="Rules behind blocked findings" />
              <Metric label="Affected Devices" value={Object.keys(model.byDevice).length} tone="blue" hint="Unique blocked devices" />
            </div>
          </div>
        </div>
      </section>

      <section className="panel">
        <div className="panel-header">
          <div>
            <h2>Finding Distribution</h2>
            <p>Status mix and where the risk is concentrated.</p>
          </div>
        </div>
        <div style={{ padding: "16px 20px 22px", display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: 16 }}>
          <StatusDonut counts={model.statusCounts} total={findings.length} />
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(260px,1fr))", gap: 12 }}>
            <BarCard title="Top Blocking Rules" subtitle="Which rules create the most rollout friction" data={model.byRule} color="#dc2626" />
            <BarCard title="Component Risk Hotspots" subtitle="Components most often appearing in blockers" data={model.byComponent} color="#d97706" />
          </div>
        </div>
      </section>

      <section className="panel">
        <div className="panel-header">
          <div>
            <h2>Blocker Map</h2>
            <p>Readable cross-section of rule, component, and device impact.</p>
          </div>
        </div>
        <div style={{ padding: "16px 20px 22px", display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(330px, 1fr))", gap: 16 }}>
          <BlockerMatrix rules={model.topRules} components={model.topComponents} blockers={model.blockers} />
          <DeviceImpactList devices={model.topDevices} blockers={model.blockers} />
        </div>
      </section>

      <section className="panel">
        <div className="panel-header">
          <div>
            <h2>Remediation Priority</h2>
            <p>Grouped deterministic actions generated by the compliance engine, ordered for execution.</p>
          </div>
        </div>
        <div style={{ padding: "16px 20px 22px" }}>
          <RemediationBoard remediation={remediation} blockers={model.blockers} />
        </div>
      </section>
    </div>
  );
}

function DecisionGauge({ decision, blockers, warnings }) {
  const meta = DECISION_META[decision] || STATUS_META.UNKNOWN;
  const score = meta.score ?? 50;
  const radius = 70;
  const circumference = Math.PI * radius;
  const progress = circumference * (score / 100);

  return (
    <div style={{
      border: `1px solid ${meta.border}`, background: `linear-gradient(135deg, ${meta.soft}, #fff)`,
      borderRadius: 16, padding: 18, minHeight: 220, display: "grid",
      gridTemplateColumns: "150px 1fr", alignItems: "center", gap: 14
    }}>
      <svg width="150" height="118" viewBox="0 0 160 124" role="img" aria-label={`Risk gauge ${meta.label}`}>
        <path d="M 20 94 A 60 60 0 0 1 140 94" fill="none" stroke="#e2e8f0" strokeWidth="16" strokeLinecap="round" />
        <path
          d="M 20 94 A 60 60 0 0 1 140 94"
          fill="none"
          stroke={meta.color}
          strokeWidth="16"
          strokeLinecap="round"
          strokeDasharray={`${progress} ${circumference}`}
        />
        <circle cx="80" cy="94" r="8" fill={meta.color} />
        <line
          x1="80"
          y1="94"
          x2={80 + Math.cos(Math.PI - Math.PI * (score / 100)) * 48}
          y2={94 - Math.sin(Math.PI - Math.PI * (score / 100)) * 48}
          stroke="#0f172a"
          strokeWidth="4"
          strokeLinecap="round"
        />
      </svg>
      <div>
        <div style={{ fontSize: 11, fontWeight: 800, color: meta.color, textTransform: "uppercase", letterSpacing: "0.07em" }}>
          Rollout Risk
        </div>
        <div style={{ fontSize: 26, lineHeight: 1.1, fontWeight: 900, color: "#0f172a", marginTop: 4 }}>
          {meta.label}
        </div>
        <p style={{ margin: "8px 0 0", color: "#475569", fontSize: 13, lineHeight: 1.5 }}>
          {blockers
            ? `${blockers} blocker${blockers === 1 ? "" : "s"} need attention before full rollout.`
            : warnings
              ? `${warnings} warning${warnings === 1 ? "" : "s"} should be reviewed.`
              : "No blocking findings in the latest advisory scan."}
        </p>
      </div>
    </div>
  );
}

function ImpactFlow({ model, decision }) {
  const steps = [
    { label: "Scan", value: model.totalFindings, detail: "findings", color: "#2563eb" },
    { label: "Root Cause", value: Object.keys(model.byRule).length, detail: "blocking rules", color: "#7c3aed" },
    { label: "Hotspot", value: Object.keys(model.byComponent).length, detail: "components", color: "#d97706" },
    { label: "Impact", value: Object.keys(model.byDevice).length, detail: "devices", color: "#dc2626" },
    { label: "Decision", value: decision === "PARTIAL_ROLLOUT" ? "Partial" : decision, detail: "rollout", color: (DECISION_META[decision] || STATUS_META.UNKNOWN).color },
  ];

  return (
    <div style={{ border: "1px solid #e2e8f0", borderRadius: 16, background: "#fff", padding: 14 }}>
      <div style={{ fontSize: 11, fontWeight: 800, color: "#64748b", textTransform: "uppercase", letterSpacing: "0.07em", marginBottom: 11 }}>
        Analysis Chain
      </div>
      <div style={{ display: "grid", gridTemplateColumns: `repeat(${steps.length}, minmax(0, 1fr))`, gap: 8 }}>
        {steps.map((step, i) => (
          <div key={step.label} style={{ position: "relative" }}>
            {i < steps.length - 1 && (
              <div style={{ position: "absolute", top: 21, left: "58%", width: "84%", height: 2, background: "#e2e8f0" }} />
            )}
            <div style={{ position: "relative", zIndex: 1, display: "grid", justifyItems: "center", gap: 6 }}>
              <div style={{
                width: 42, height: 42, borderRadius: 14, background: `${step.color}14`,
                border: `1px solid ${step.color}45`, color: step.color,
                display: "grid", placeItems: "center", fontWeight: 900, fontSize: 13
              }}>
                {step.value}
              </div>
              <div style={{ textAlign: "center" }}>
                <div style={{ fontSize: 12, fontWeight: 800, color: "#0f172a" }}>{step.label}</div>
                <div style={{ fontSize: 10.5, color: "#64748b" }}>{step.detail}</div>
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

function StatusDonut({ counts, total }) {
  const entries = ["BLOCKED", "WARNING", "PASS", "UNKNOWN"].map((status) => ({
    status,
    count: counts[status] || (status === "PASS" ? (counts.PASSED || 0) : 0),
    meta: STATUS_META[status],
  })).filter((e) => e.count > 0);
  const safeTotal = total || entries.reduce((sum, e) => sum + e.count, 0) || 1;
  let offset = 25;

  return (
    <div style={{ border: "1px solid #e2e8f0", borderRadius: 16, background: "#fff", padding: 16 }}>
      <div style={{ display: "flex", gap: 16, alignItems: "center" }}>
        <svg width="138" height="138" viewBox="0 0 42 42" role="img" aria-label="Finding status distribution">
          <circle cx="21" cy="21" r="15.9" fill="transparent" stroke="#e2e8f0" strokeWidth="5" />
          {entries.map((entry) => {
            const dash = (entry.count / safeTotal) * 100;
            const segment = (
              <circle
                key={entry.status}
                cx="21"
                cy="21"
                r="15.9"
                fill="transparent"
                stroke={entry.meta.color}
                strokeWidth="5"
                strokeDasharray={`${dash} ${100 - dash}`}
                strokeDashoffset={offset}
              />
            );
            offset -= dash;
            return segment;
          })}
          <text x="21" y="20" textAnchor="middle" fontSize="6" fontWeight="800" fill="#0f172a">{safeTotal}</text>
          <text x="21" y="26" textAnchor="middle" fontSize="3.2" fill="#64748b">findings</text>
        </svg>
        <div style={{ flex: 1 }}>
          <h3 style={{ margin: "0 0 8px", fontSize: 15 }}>Status Mix</h3>
          {(entries.length ? entries : [{ status: "NONE", count: 0, meta: STATUS_META.UNKNOWN }]).map((entry) => (
            <div key={entry.status} style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, marginBottom: 7 }}>
              <span style={{ display: "flex", alignItems: "center", gap: 7, color: "#475569", fontSize: 12.5 }}>
                <span style={{ width: 9, height: 9, borderRadius: 99, background: entry.meta.color }} />
                {entry.meta.label}
              </span>
              <strong>{entry.count}</strong>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function BarCard({ title, subtitle, data, color }) {
  const rows = Object.entries(data).sort((a, b) => b[1] - a[1]).slice(0, 8);
  const max = rows[0]?.[1] || 1;
  return (
    <div style={{ border: "1px solid #e2e8f0", borderRadius: 16, padding: 14, background: "#fff" }}>
      <h3 style={{ margin: 0, fontSize: 15 }}>{title}</h3>
      <p style={{ margin: "3px 0 12px", color: "#64748b", fontSize: 11.5 }}>{subtitle}</p>
      {rows.length ? rows.map(([key, count]) => (
        <div key={key} style={{ marginBottom: 10 }}>
          <div style={{ display: "flex", justifyContent: "space-between", gap: 8, fontSize: 12.5, marginBottom: 4 }}>
            <span style={{ color: "#0f172a", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{key}</span>
            <strong>{count}</strong>
          </div>
          <div style={{ height: 9, background: "#f1f5f9", borderRadius: 99, overflow: "hidden" }}>
            <div style={{ width: `${Math.max(8, (count / max) * 100)}%`, height: "100%", background: color, borderRadius: 99 }} />
          </div>
        </div>
      )) : <span style={{ color: "#94a3b8", fontSize: 12 }}>No blockers</span>}
    </div>
  );
}

function BlockerMatrix({ rules, components, blockers }) {
  const topRules = rules.slice(0, 5);
  const topComponents = components.slice(0, 5);
  const max = Math.max(1, ...topRules.flatMap(([rule]) =>
    topComponents.map(([component]) => countIntersection(blockers, rule, component))
  ));

  return (
    <div style={{ border: "1px solid #e2e8f0", borderRadius: 16, background: "#fff", padding: 14, overflowX: "auto" }}>
      <h3 style={{ margin: "0 0 4px", fontSize: 15 }}>Rule × Component Matrix</h3>
      <p style={{ margin: "0 0 12px", color: "#64748b", fontSize: 11.5 }}>Darker cells mean more blocker concentration.</p>
      {topRules.length && topComponents.length ? (
        <div style={{ display: "grid", gridTemplateColumns: `140px repeat(${topComponents.length}, minmax(72px, 1fr))`, gap: 6, minWidth: 420 }}>
          <div />
          {topComponents.map(([component]) => (
            <div key={component} title={component} style={{ fontSize: 10.5, color: "#64748b", fontWeight: 800, textAlign: "center", overflow: "hidden", textOverflow: "ellipsis" }}>
              {component}
            </div>
          ))}
          {topRules.map(([rule]) => (
            <React.Fragment key={rule}>
              <div title={rule} style={{ fontSize: 11.5, fontWeight: 800, color: "#0f172a", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{rule}</div>
              {topComponents.map(([component]) => {
                const count = countIntersection(blockers, rule, component);
                const intensity = count / max;
                return (
                  <div key={`${rule}:${component}`} title={`${rule} / ${component}: ${count}`} style={{
                    height: 34, borderRadius: 9, display: "grid", placeItems: "center",
                    background: count ? `rgba(220, 38, 38, ${0.16 + intensity * 0.64})` : "#f8fafc",
                    border: `1px solid ${count ? "rgba(220,38,38,0.25)" : "#e2e8f0"}`,
                    color: count && intensity > 0.55 ? "#fff" : "#475569",
                    fontSize: 12, fontWeight: 900
                  }}>
                    {count || ""}
                  </div>
                );
              })}
            </React.Fragment>
          ))}
        </div>
      ) : (
        <span style={{ color: "#94a3b8", fontSize: 12 }}>No blocker matrix available.</span>
      )}
    </div>
  );
}

function DeviceImpactList({ devices, blockers }) {
  const max = devices[0]?.[1] || 1;
  return (
    <div style={{ border: "1px solid #e2e8f0", borderRadius: 16, background: "#fff", padding: 14 }}>
      <h3 style={{ margin: "0 0 4px", fontSize: 15 }}>Blocked Device Impact</h3>
      <p style={{ margin: "0 0 12px", color: "#64748b", fontSize: 11.5 }}>Devices ranked by number of blocking findings.</p>
      <div style={{ display: "grid", gap: 8 }}>
        {devices.length ? devices.slice(0, 8).map(([device, count]) => {
          const deviceFindings = blockers.filter((f) => (f.device_id || "unknown device") === device);
          const components = [...new Set(deviceFindings.map((f) => f.component_type || f.component_name || "unknown"))].slice(0, 3);
          return (
            <div key={device} style={{ border: "1px solid #e2e8f0", borderRadius: 12, padding: "9px 11px" }}>
              <div style={{ display: "flex", justifyContent: "space-between", gap: 10, marginBottom: 6 }}>
                <strong style={{ fontSize: 12.5, color: "#0f172a" }}>{device}</strong>
                <span style={{ fontSize: 11, fontWeight: 800, color: "#dc2626" }}>{count} blocker{count === 1 ? "" : "s"}</span>
              </div>
              <div style={{ height: 7, borderRadius: 99, background: "#fee2e2", overflow: "hidden", marginBottom: 6 }}>
                <div style={{ width: `${Math.max(10, (count / max) * 100)}%`, height: "100%", background: "#dc2626" }} />
              </div>
              <div style={{ display: "flex", gap: 5, flexWrap: "wrap" }}>
                {components.map((component) => (
                  <span key={component} style={{ padding: "2px 7px", borderRadius: 99, background: "#f8fafc", border: "1px solid #e2e8f0", fontSize: 10.5, color: "#64748b" }}>
                    {component}
                  </span>
                ))}
              </div>
            </div>
          );
        }) : <span style={{ color: "#94a3b8", fontSize: 12 }}>No blocked devices.</span>}
      </div>
    </div>
  );
}

function RemediationBoard({ remediation, blockers }) {
  if (!remediation.length) {
    return <p style={{ color: "#64748b", margin: 0 }}>No remediation actions generated.</p>;
  }

  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(280px,1fr))", gap: 12 }}>
      {remediation.map((item) => {
        const affected = item.affected_device_ids || [];
        const priority = item.priority || "P?";
        const color = priority.startsWith("P0") ? "#dc2626" : priority.startsWith("P1") ? "#d97706" : "#2563eb";
        const count = affected.length || item.affected_devices_count || 0;
        return (
          <div key={item.remediation_id} style={{
            border: `1px solid ${color}33`, borderRadius: 16, padding: 14,
            background: `linear-gradient(135deg, ${color}10, #fff)`,
            boxShadow: "0 10px 24px rgba(15,23,42,0.04)"
          }}>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 10, marginBottom: 8 }}>
              <span style={{ color, fontWeight: 900, fontSize: 12 }}>{priority}</span>
              <span style={{ color: "#64748b", fontSize: 11 }}>{count} affected</span>
            </div>
            <h3 style={{ margin: 0, fontSize: 15, color: "#0f172a" }}>{item.title}</h3>
            <p style={{ margin: "7px 0 10px", color: "#475569", fontSize: 13, lineHeight: 1.5 }}>{item.description}</p>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <div style={{ flex: 1, height: 8, background: "#f1f5f9", borderRadius: 99, overflow: "hidden" }}>
                <div style={{
                  width: `${Math.min(100, Math.max(12, (count / Math.max(1, blockers.length)) * 100))}%`,
                  height: "100%", background: color
                }} />
              </div>
              <span style={{ color, fontWeight: 900, fontSize: 12 }}>{Math.round((count / Math.max(1, blockers.length)) * 100)}%</span>
            </div>
            <small style={{ display: "block", color: "#64748b", marginTop: 9 }}>
              Devices: {affected.slice(0, 6).join(", ") || count}
              {affected.length > 6 ? ` +${affected.length - 6} more` : ""}
            </small>
          </div>
        );
      })}
    </div>
  );
}

function Metric({ label, value, tone = "blue", hint }) {
  const palette = {
    red: ["#dc2626", "#fef2f2", "#fecaca"],
    amber: ["#d97706", "#fffbeb", "#fde68a"],
    purple: ["#7c3aed", "#f5f3ff", "#ddd6fe"],
    blue: ["#2563eb", "#eff6ff", "#bfdbfe"],
  }[tone];
  return (
    <div className="metric-card" style={{ borderColor: palette[2], background: `linear-gradient(135deg, ${palette[1]}, #fff)` }}>
      <span>{label}</span>
      <strong style={{ color: palette[0] }}>{value}</strong>
      {hint && <small style={{ color: "#64748b", fontSize: 10.5, marginTop: 3 }}>{hint}</small>}
    </div>
  );
}

function buildAnalysisModel(findings, remediation) {
  const normalized = findings.map((finding) => ({
    ...finding,
    status: String(finding.status || finding.review_status || "UNKNOWN").toUpperCase(),
  }));
  const blockers = normalized.filter((f) => f.status === "BLOCKED");
  const warnings = normalized.filter((f) => f.status === "WARNING");
  const byComponent = countBy(blockers, (f) => f.component_type || f.component_name || "unknown component");
  const byRule = countBy(blockers, (f) => f.rule_id || "unknown rule");
  const byDevice = countBy(blockers, (f) => f.device_id || "unknown device");
  return {
    totalFindings: normalized.length,
    blockers,
    warnings,
    remediation,
    byComponent,
    byRule,
    byDevice,
    statusCounts: countBy(normalized, (f) => f.status),
    topRules: Object.entries(byRule).sort((a, b) => b[1] - a[1]),
    topComponents: Object.entries(byComponent).sort((a, b) => b[1] - a[1]),
    topDevices: Object.entries(byDevice).sort((a, b) => b[1] - a[1]),
  };
}

function countIntersection(blockers, rule, component) {
  return blockers.filter((f) =>
    (f.rule_id || "unknown rule") === rule &&
    (f.component_type || f.component_name || "unknown component") === component
  ).length;
}

function countBy(rows, fn) {
  return rows.reduce((acc, row) => {
    const key = fn(row);
    acc[key] = (acc[key] || 0) + 1;
    return acc;
  }, {});
}
