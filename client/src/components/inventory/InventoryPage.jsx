import { useState, useEffect, useCallback } from "react";
import { inventoryApi } from "../../lib/api";

const DEVICE_TYPE_ICONS = {
  server: "🖥️",
  workstation: "💻",
  laptop: "💻",
  switch: "🔌",
  router: "🛜",
  appliance: "⚙️",
  vm: "☁️",
  container: "📦",
};

const ENV_COLORS = {
  production: "#ef4444",
  staging: "#f97316",
  development: "#22c55e",
  lab: "#6366f1",
  dr: "#8b5cf6",
};

export default function InventoryPage() {
  const [summary, setSummary] = useState(null);
  const [devices, setDevices] = useState([]);
  const [loading, setLoading] = useState(true);
  const [seeding, setSeeding] = useState(false);
  const [seedResult, setSeedResult] = useState(null);
  const [expanded, setExpanded] = useState({});
  const [deviceDetail, setDeviceDetail] = useState({});
  const [filters, setFilters] = useState({ device_type: "", vendor: "", environment: "" });
  const [error, setError] = useState(null);

  const loadSummary = useCallback(async () => {
    try {
      const s = await inventoryApi.activeSummary();
      setSummary(s);
      return s;
    } catch (e) {
      setSummary({ status: "no_inventory" });
      return null;
    }
  }, []);

  const loadDevices = useCallback(async () => {
    try {
      const d = await inventoryApi.devices(
        Object.fromEntries(Object.entries(filters).filter(([, v]) => v))
      );
      setDevices(d);
    } catch (e) {
      setDevices([]);
    }
  }, [filters]);

  const initialize = useCallback(async () => {
    setLoading(true);
    setError(null);
    const s = await loadSummary();
    if (s?.status === "loaded") {
      await loadDevices();
    }
    setLoading(false);
  }, [loadSummary, loadDevices]);

  useEffect(() => { initialize(); }, [initialize]);

  const handleSeedMock = async () => {
    setSeeding(true);
    setSeedResult(null);
    try {
      const result = await inventoryApi.seedMock();
      setSeedResult(result);
      if (result.status === "success") {
        await initialize();
      }
    } catch (e) {
      setSeedResult({ status: "error", message: String(e) });
    } finally {
      setSeeding(false);
    }
  };

  const handleFilter = async () => {
    setLoading(true);
    await loadDevices();
    setLoading(false);
  };

  const toggleDevice = async (deviceId) => {
    const next = { ...expanded };
    if (next[deviceId]) {
      delete next[deviceId];
    } else {
      next[deviceId] = true;
      if (!deviceDetail[deviceId]) {
        try {
          const d = await inventoryApi.device(deviceId);
          setDeviceDetail(prev => ({ ...prev, [deviceId]: d }));
        } catch {
          setDeviceDetail(prev => ({ ...prev, [deviceId]: { components: [] } }));
        }
      }
    }
    setExpanded(next);
  };

  const uniqueValues = (key) => [...new Set(devices.map(d => d[key]).filter(Boolean))].sort();

  return (
    <div className="inventory-page">
      {/* Header */}
      <div className="inventory-header">
        <div>
          <h1 className="inventory-title">Device Inventory</h1>
          <p className="inventory-subtitle">
            Devices and components used in compatibility matching and guardrail reasoning.
          </p>
        </div>
        {summary?.status === "loaded" && (
          <div className="inventory-stats">
            <StatCard label="Devices" value={summary.device_count ?? "—"} />
            <StatCard label="Components" value={summary.component_count ?? "—"} />
            {summary.is_mock && <span className="mock-badge">Mock Data</span>}
          </div>
        )}
      </div>

      {/* No inventory state */}
      {!loading && summary?.status === "no_inventory" && (
        <div className="inventory-empty-state">
          <div className="inventory-empty-icon">📦</div>
          <h2>No inventory loaded</h2>
          <p>
            Load mock inventory to test compatibility reasoning with real device data.
            <br />
            <span className="inventory-empty-sub">
              Includes Dell/NVIDIA/VMware/Cisco devices with BIOS, TPM, drivers, GPU, and OS components.
            </span>
          </p>
          <button
            className="btn-primary inventory-seed-btn"
            onClick={handleSeedMock}
            disabled={seeding}
            id="load-mock-inventory-btn"
          >
            {seeding ? (
              <><span className="spinner" /> Loading mock inventory…</>
            ) : (
              <>📥 Load Mock Inventory</>
            )}
          </button>
          {seedResult && (
            <div className={`seed-result ${seedResult.status}`}>
              {seedResult.status === "success" ? (
                <span>✅ {seedResult.message}</span>
              ) : (
                <span>❌ {seedResult.message}</span>
              )}
            </div>
          )}
        </div>
      )}

      {/* Loaded state */}
      {summary?.status === "loaded" && (
        <>
          {/* Filters */}
          <div className="inventory-filters">
            <div className="filter-group">
              <label>Device Type</label>
              <select
                value={filters.device_type}
                onChange={e => setFilters(f => ({ ...f, device_type: e.target.value }))}
                id="filter-device-type"
              >
                <option value="">All types</option>
                {uniqueValues("device_type").map(v => (
                  <option key={v} value={v}>{v}</option>
                ))}
              </select>
            </div>
            <div className="filter-group">
              <label>Vendor</label>
              <select
                value={filters.vendor}
                onChange={e => setFilters(f => ({ ...f, vendor: e.target.value }))}
                id="filter-vendor"
              >
                <option value="">All vendors</option>
                {uniqueValues("vendor").map(v => (
                  <option key={v} value={v}>{v}</option>
                ))}
              </select>
            </div>
            <div className="filter-group">
              <label>Environment</label>
              <select
                value={filters.environment}
                onChange={e => setFilters(f => ({ ...f, environment: e.target.value }))}
                id="filter-environment"
              >
                <option value="">All environments</option>
                {uniqueValues("environment").map(v => (
                  <option key={v} value={v}>{v}</option>
                ))}
              </select>
            </div>
            <button className="btn-secondary" onClick={handleFilter} id="apply-filters-btn">
              Apply Filters
            </button>
            <button
              className="btn-ghost"
              onClick={() => { setFilters({ device_type: "", vendor: "", environment: "" }); }}
              id="clear-filters-btn"
            >
              Clear
            </button>
          </div>

          {/* Device table */}
          {loading ? (
            <div className="inventory-loading">Loading devices…</div>
          ) : devices.length === 0 ? (
            <div className="inventory-no-results">No devices match the selected filters.</div>
          ) : (
            <div className="inventory-table-wrap">
              <div className="inventory-table-header">
                <span className="col-hostname">Hostname</span>
                <span className="col-type">Type</span>
                <span className="col-vendor">Vendor / Model</span>
                <span className="col-env">Environment</span>
                <span className="col-os">OS</span>
                <span className="col-expand" />
              </div>
              <div className="inventory-rows">
                {devices.map(device => (
                  <div key={device.device_id} className="inventory-row-wrap">
                    <div
                      className={`inventory-row ${expanded[device.device_id] ? "expanded" : ""}`}
                      onClick={() => toggleDevice(device.device_id)}
                      id={`device-row-${device.device_id}`}
                    >
                      <span className="col-hostname">
                        <span className="device-icon">
                          {DEVICE_TYPE_ICONS[device.device_type?.toLowerCase()] || "🖥️"}
                        </span>
                        {device.hostname || device.device_id}
                      </span>
                      <span className="col-type">
                        <span className="device-type-chip">{device.device_type || "—"}</span>
                      </span>
                      <span className="col-vendor">
                        <strong>{device.vendor}</strong>{device.model ? ` — ${device.model}` : ""}
                      </span>
                      <span className="col-env">
                        <span
                          className="env-chip"
                          style={{ borderColor: ENV_COLORS[device.environment?.toLowerCase()] || "#6b7280" }}
                        >
                          {device.environment || "—"}
                        </span>
                      </span>
                      <span className="col-os">{device.location || "—"}</span>
                      <span className="col-expand">{expanded[device.device_id] ? "▲" : "▼"}</span>
                    </div>

                    {expanded[device.device_id] && (
                      <div className="device-components">
                        {!deviceDetail[device.device_id] ? (
                          <div className="components-loading">Loading components…</div>
                        ) : deviceDetail[device.device_id].components?.length === 0 ? (
                          <div className="no-components">No components recorded.</div>
                        ) : (
                          <table className="components-table">
                            <thead>
                              <tr>
                                <th>Component Type</th>
                                <th>Name</th>
                                <th>Vendor</th>
                                <th>Version</th>
                                <th>Status</th>
                              </tr>
                            </thead>
                            <tbody>
                              {deviceDetail[device.device_id].components.map((comp, i) => (
                                <tr key={i}>
                                  <td><span className="comp-type-chip">{comp.component_type}</span></td>
                                  <td>{comp.component_name}</td>
                                  <td>{comp.vendor || "—"}</td>
                                  <td className="version-cell">
                                    {comp.version_raw || comp.value_raw || "—"}
                                    {comp.version_normalized && comp.version_normalized !== comp.version_raw && (
                                      <span className="version-normalized"> → {comp.version_normalized}</span>
                                    )}
                                  </td>
                                  <td>
                                    <span className={`install-state ${comp.install_state}`}>
                                      {comp.install_state}
                                    </span>
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        )}
                      </div>
                    )}
                  </div>
                ))}
              </div>
              <div className="inventory-table-footer">
                Showing {devices.length} devices
                {summary?.is_mock && (
                  <span className="mock-data-note"> · Mock inventory snapshot</span>
                )}
              </div>
            </div>
          )}

          {/* Re-seed button when already loaded */}
          <div className="inventory-actions-footer">
            <button
              className="btn-ghost"
              onClick={handleSeedMock}
              disabled={seeding}
              id="reseed-btn"
            >
              {seeding ? "Reloading…" : "↺ Reload Mock Inventory"}
            </button>
            {seedResult?.status === "success" && (
              <span className="seed-success-msg">
                ✅ {seedResult.devices_upserted} devices, {seedResult.components_upserted} components refreshed
              </span>
            )}
          </div>
        </>
      )}
    </div>
  );
}

function StatCard({ label, value }) {
  return (
    <div className="stat-card">
      <span className="stat-value">{value?.toLocaleString()}</span>
      <span className="stat-label">{label}</span>
    </div>
  );
}
