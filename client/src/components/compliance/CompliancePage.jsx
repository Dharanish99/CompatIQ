import React, { useEffect, useState } from "react";
import { complianceApi, documentApi, inventoryApi } from "../../lib/api";

export default function CompliancePage({ backendOnline, analysisRun, setAnalysisRun }) {
  const [documents, setDocuments] = useState([]);
  const [snapshots, setSnapshots] = useState([]);
  const [selectedDocument, setSelectedDocument] = useState("");
  const [selectedSnapshot, setSelectedSnapshot] = useState("");
  const [includePending, setIncludePending] = useState(false);
  const [scan, setScan] = useState(null);
  const [devices, setDevices] = useState([]);
  const [findings, setFindings] = useState([]);
  const [rules, setRules] = useState([]);
  const [remediation, setRemediation] = useState([]);
  const [readiness, setReadiness] = useState(null);
  const [tab, setTab] = useState("summary");
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const loadScanBundle = async (scanId) => {
    const [detail, ready] = await Promise.all([
      complianceApi.getScan(scanId),
      complianceApi.getReadiness(scanId).catch(() => null),
    ]);
    setScan(detail);
    setDevices(detail.devices || []);
    setFindings(detail.findings || []);
    setRules(detail.rules || []);
    setRemediation(detail.remediation || []);
    setReadiness(ready);
  };

  useEffect(() => {
    if (!backendOnline) return;
    let cancelled = false;
    (async () => {
      try {
        const [docs, snaps, latest] = await Promise.all([
          documentApi.list().catch(() => []),
          inventoryApi.snapshots().catch(() => []),
          complianceApi.getLatestScan().catch(() => null),
        ]);
        if (cancelled) return;
        setDocuments(docs || []);
        setSnapshots(snaps || []);
        const active = (snaps || []).find((s) => s.is_active) || (snaps || [])[0];
        setSelectedDocument((prev) => prev || latest?.document_id || docs?.[0]?.document_id || "");
        setSelectedSnapshot((prev) => prev || latest?.inventory_snapshot_id || active?.snapshot_id || "");
        if (latest?.scan_id) {
          await loadScanBundle(latest.scan_id);
        } else {
          setScan(latest);
          setMessage(latest?.message || "Compliance engine is ready. Run a Compatibility Scan to create advisory results.");
        }
      } catch (err) {
        if (!cancelled) setError(err.message || "Failed to load compliance data.");
      }
    })();
    return () => { cancelled = true; };
  }, [backendOnline, analysisRun]);

  const runScan = async () => {
    if (!selectedDocument) { setError("Select a processed document first."); return; }
    setLoading(true);
    setError("");
    setMessage("");
    try {
      const created = await complianceApi.runScan({
        document_id: selectedDocument,
        inventory_snapshot_id: selectedSnapshot || null,
        include_pending: includePending,
      });
      await loadScanBundle(created.scan_id);
      setAnalysisRun?.((v) => !v);
      setMessage(`Advisory scan ${created.scan_id} completed.`);
    } catch (err) {
      setError(err.message || "Failed to run scan.");
    } finally {
      setLoading(false);
    }
  };

  const summary = scan?.summary || {};
  const statusTone = scan?.decision_status === "BLOCKED" ? "error" : scan?.scan_id ? "success" : "warning";

  return (
    <div className="content-stack">
      <section className="panel">
        <div className="panel-header">
          <div>
            <h2>Compatibility Scan</h2>
            <p>Run an advisory compatibility precheck against Mock Inventory or the active inventory snapshot.</p>
          </div>
          <span className={`badge ${statusTone}`}>{scan?.scan_id ? scan.decision_status || "Completed" : "Ready"}</span>
        </div>
        <div style={{ padding: "0 16px 20px" }}>
          {error && <div className="diw-alert error" style={{ margin: "0 0 14px" }}>{error}</div>}
          {message && <div className="diw-alert success" style={{ margin: "0 0 14px" }}>{message}</div>}
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: 10, marginBottom: 16 }}>
            <SetupCard label="Selected Document" ready={Boolean(selectedDocument)} value={selectedDocument || "Choose document"} />
            <SetupCard label="Inventory Snapshot" ready={Boolean(selectedSnapshot || snapshots.length)} value={selectedSnapshot || "Active snapshot"} />
            <SetupCard label="Reviewed/Staged Rules" ready={Boolean(selectedDocument)} value="Loaded from selected document" />
            <SetupCard label="Scan Engine" ready value="Deterministic evaluator" />
            <SetupCard label="Result Type" ready value="Mock Inventory / Advisory" />
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "minmax(220px,1fr) minmax(220px,1fr) auto auto", gap: 10, alignItems: "center" }}>
            <select className="audit-select" value={selectedDocument} onChange={(e) => setSelectedDocument(e.target.value)}>
              <option value="">Select document</option>
              {documents.map((doc) => (
                <option key={doc.document_id} value={doc.document_id}>{doc.display_name || doc.original_filename || doc.document_id}</option>
              ))}
            </select>
            <select className="audit-select" value={selectedSnapshot} onChange={(e) => setSelectedSnapshot(e.target.value)}>
              <option value="">Use active inventory</option>
              {snapshots.map((s) => (
                <option key={s.snapshot_id} value={s.snapshot_id}>{s.name || s.snapshot_id} {s.source_type === "mock" ? "(Mock)" : ""}</option>
              ))}
            </select>
            <label style={{ fontSize: 12, color: "#64748b", display: "flex", gap: 6, alignItems: "center" }}>
              <input type="checkbox" checked={includePending} onChange={(e) => setIncludePending(e.target.checked)} />
              Include pending
            </label>
            <button className="primary-button" onClick={runScan} disabled={!backendOnline || loading || !selectedDocument}>
              {loading ? "Running..." : "Run Compatibility Scan"}
            </button>
          </div>
        </div>
      </section>

      <section className="panel">
        <div className="panel-header">
          <div>
            <h2>Latest Advisory Scan</h2>
            <p>{scan?.scan_id ? `${scan.scan_id} · ${scan.completed_at || ""}` : "No completed scan yet"}</p>
          </div>
        </div>
        <div style={{ padding: "12px 16px 20px" }}>
          <div className="summary-grid">
            <Metric label="Decision" value={scan?.decision_status || "-"} />
            <Metric label="Devices" value={summary.total_devices ?? 0} />
            <Metric label="Pass" value={summary.pass_devices ?? 0} />
            <Metric label="Warnings" value={summary.warning_devices ?? 0} />
            <Metric label="Blocked" value={summary.blocked_devices ?? 0} />
            <Metric label="Unknown" value={summary.unknown_devices ?? 0} />
            <Metric label="Findings" value={summary.total_findings ?? 0} />
            <Metric label="Remediation" value={remediation.length} />
          </div>
          {scan?.decision_summary && (
            <div style={{ marginTop: 14, padding: 14, border: "1px solid #e2e8f0", borderRadius: 10, background: "#f8fafc" }}>
              <strong>Why this decision?</strong>
              <p style={{ margin: "6px 0 0", color: "#475569", fontSize: 13 }}>{scan.decision_summary}</p>
            </div>
          )}
          {!!scan?.limitations?.length && (
            <ul style={{ marginTop: 12, color: "#92400e", fontSize: 12 }}>
              {scan.limitations.map((item, idx) => <li key={idx}>{item}</li>)}
            </ul>
          )}
        </div>
      </section>

      <section className="panel">
        <div className="panel-header">
          <div>
            <h2>Scan Results</h2>
            <p>Devices, findings, rules, remediation, and evidence trace from the latest scan.</p>
          </div>
          <div className="diw-tabs">
            {["summary", "devices", "findings", "rules", "remediation", "trace"].map((t) => (
              <button key={t} className={`diw-tab ${tab === t ? "active" : ""}`} onClick={() => setTab(t)}>{t}</button>
            ))}
          </div>
        </div>
        <div style={{ padding: "12px 16px 20px" }}>
          {tab === "summary" && (
            <div style={{ display: "grid", gap: 12 }}>
              <h3 style={{ margin: 0 }}>Rollout Compatibility Precheck: {scan?.decision_status || "Waiting for scan"}</h3>
              <p style={{ color: "#64748b", fontSize: 13 }}>{readiness?.decision_summary || scan?.decision_summary || "Run a scan to populate rollout readiness."}</p>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(180px,1fr))", gap: 10 }}>
                <TraceList title="Allowed Scope" items={readiness?.allowed_scope || []} />
                <TraceList title="Blocked Scope" items={readiness?.blocked_scope || []} />
                <TraceList title="Conditional Scope" items={readiness?.conditional_scope || []} />
              </div>
            </div>
          )}
          {tab === "devices" && <ComplianceTable rows={devices} columns={["hostname", "product_line", "environment", "status", "blocking_count", "warning_count", "unknown_count", "recommended_action"]} />}
          {tab === "findings" && <ComplianceTable rows={findings} columns={["status", "severity", "device_id", "rule_id", "component_name", "installed_version_raw", "required_version_raw", "reason", "remediation"]} />}
          {tab === "rules" && <ComplianceTable rows={rules} columns={["rule_id", "rule_type", "status", "applicable_devices", "pass_devices", "warning_devices", "blocked_devices", "unknown_devices"]} />}
          {tab === "remediation" && <ComplianceTable rows={remediation} columns={["priority", "title", "affected_devices_count", "rule_id", "component_type", "target_version", "action_type", "description"]} />}
          {tab === "trace" && <EvidenceTrace findings={findings} />}
        </div>
      </section>
    </div>
  );
}

function SetupCard({ label, ready, value }) {
  return (
    <div className="metric-card">
      <span>{label}</span>
      <strong style={{ color: ready ? "#15803d" : "#b45309" }}>{ready ? "Ready" : "Needs setup"}</strong>
      <small style={{ color: "#64748b" }}>{value}</small>
    </div>
  );
}

function Metric({ label, value }) {
  return <div className="metric-card"><span>{label}</span><strong>{value}</strong></div>;
}

function TraceList({ title, items }) {
  return (
    <div style={{ border: "1px solid #e2e8f0", borderRadius: 10, padding: 12, background: "#fff" }}>
      <div style={{ fontSize: 12, fontWeight: 800, color: "#334155", marginBottom: 8 }}>{title}</div>
      {items?.length ? items.map((item) => <div key={item} style={{ fontSize: 12, color: "#475569", margin: "4px 0" }}>{item}</div>) : <span style={{ color: "#94a3b8", fontSize: 12 }}>None</span>}
    </div>
  );
}

function ComplianceTable({ rows, columns }) {
  if (!rows?.length) return <p style={{ color: "#64748b" }}>No records to display yet.</p>;
  return (
    <div style={{ overflowX: "auto" }}>
      <table className="audit-table">
        <thead><tr>{columns.map((c) => <th key={c}>{c.replaceAll("_", " ")}</th>)}</tr></thead>
        <tbody>
          {rows.map((row, idx) => (
            <tr key={row.finding_id || row.device_id || row.rule_id || row.remediation_id || idx}>
              {columns.map((c) => <td key={c}>{formatCell(row[c])}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function EvidenceTrace({ findings }) {
  const visible = (findings || []).filter((f) => f.status !== "NOT_APPLICABLE").slice(0, 20);
  if (!visible.length) return <p style={{ color: "#64748b" }}>Run a scan to see evidence traces.</p>;
  return (
    <div style={{ display: "grid", gap: 10 }}>
      {visible.map((f) => (
        <div key={f.finding_id} style={{ padding: 12, border: "1px solid #e2e8f0", borderRadius: 10, background: "#f8fafc" }}>
          <div style={{ fontWeight: 800, fontSize: 13 }}>{f.device_id} → {f.component_name || f.component_type} → {f.rule_id} → {f.status}</div>
          <div style={{ fontSize: 12, color: "#475569", marginTop: 6 }}>{f.reason}</div>
          <div style={{ fontSize: 11, color: "#64748b", marginTop: 6 }}>
            Source: {f.source_document_id || "document"} · Inventory: {f.installed_version_raw || f.actual_value || "missing"} · Required: {f.required_version_raw || f.expected_value || "review"}
          </div>
        </div>
      ))}
    </div>
  );
}

function formatCell(value) {
  if (Array.isArray(value)) return value.join(", ");
  if (value && typeof value === "object") return JSON.stringify(value);
  return value ?? "-";
}
