/**
 * DocumentIntelligenceWorkbench — Orchestrator
 *
 * Manages all state, API calls, and polling. Renders one of these child pages:
 *   1. DocumentLibraryPage   — default landing, upload + card grid
 *   2. DocumentOverviewTab   — per-document state summary + stepper
 *   3. DocumentPipelinePage  — sequential pipeline stepper + KB/KG sync
 *   4. EvidenceTab           — first-class evidence browser
 *   5. RuleReviewPage        — location-aware rule candidate review
 *   6. ExportSyncPage        — exports + Search Index + Relationship Graph status
 *   7. GuardedAssistant      — document-scoped guarded assistant ("Ask This Document")
 *
 * Navigation is state-driven (no URLs needed). "Back to Library" always works.
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { documentApi, candidateApi } from "../../lib/api";
import DocumentLibraryPage from "./DocumentLibraryPage";
import DocumentPipelinePage from "./DocumentPipelinePage";
import DocumentOverviewTab from "./DocumentOverviewTab";
import EvidenceTab from "./EvidenceTab";
import RuleReviewPage from "./RuleReviewPage";
import ExportSyncPage from "./ExportSyncPage";
import KnowledgeMapTab from "./KnowledgeMapTab";
import GuardedAssistant from "../GuardedAssistant";

// ── View names ────────────────────────────────────────────────────────────
const VIEW = {
  LIBRARY:       "library",
  OVERVIEW:      "overview",
  PIPELINE:      "pipeline",
  EVIDENCE:      "evidence",
  REVIEW:        "review",
  EXPORT:        "export",
  KNOWLEDGE_MAP: "knowledge-map",
  ASK:           "ask",
};

// sessionStorage key tracking which documentId is actively processing
const SS_KEY = "di_pipeline_running";

// ── Helpers ───────────────────────────────────────────────────────────────
function readError(err) {
  if (!err) return "Request failed.";
  try {
    const parsed = JSON.parse(err.message);
    return parsed.detail?.message || parsed.message || err.message;
  } catch {
    return err.message || "Request failed.";
  }
}

function exportsFromSummary(summary) {
  if (!summary?.exports) return {};
  return summary.exports.reduce((acc, item) => {
    acc[item.name] = { path: item.path, exists: item.exists };
    return acc;
  }, {});
}

/** Returns true if the document's pipeline is incomplete (still has work to do). */
function pipelineIsIncomplete(summary) {
  const p = summary?.pipeline || {};
  return !(p.normalized || p.ready_for_review);
}

// ── Workbench ─────────────────────────────────────────────────────────────
export default function DocumentIntelligenceWorkbench({ backendOnline }) {
  // ── Documents list ──────────────────────────────────────────────────────
  const [documents, setDocuments] = useState([]);
  const [summaries, setSummaries] = useState({}); // keyed by document_id

  // ── Selected document state ────────────────────────────────────────────
  const [selectedDocumentId, setSelectedDocumentId] = useState(null);
  const [chunks, setChunks] = useState([]);
  const [candidates, setCandidates] = useState([]);
  const [exportsMap, setExportsMap] = useState({});
  const [qualityReport, setQualityReport] = useState(null);
  const [syncStatus, setSyncStatus] = useState(null);

  // ── UI state ───────────────────────────────────────────────────────────
  const [currentView, setCurrentView] = useState(VIEW.LIBRARY);
  const [busyStage, setBusyStage] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [selectedCandidate, setSelectedCandidate] = useState(null);
  const [promotionSyncing, setPromotionSyncing] = useState(false);

  // ── Polling ───────────────────────────────────────────────────────────
  const pollRef = useRef(null);

  // ── Derived ───────────────────────────────────────────────────────────
  const selectedDocument = useMemo(
    () => documents.find(d => d.document_id === selectedDocumentId) || null,
    [documents, selectedDocumentId]
  );
  const selectedSummary = selectedDocumentId ? summaries[selectedDocumentId] : null;

  // ── API fetchers ──────────────────────────────────────────────────────

  const fetchDocuments = useCallback(async () => {
    if (!backendOnline) { setDocuments([]); return; }
    const list = await documentApi.list();
    setDocuments(list || []);
  }, [backendOnline]);

  const fetchSyncStatus = useCallback(async (documentId) => {
    if (!documentId || !backendOnline) return;
    try {
      const status = await documentApi.syncStatus(documentId);
      setSyncStatus(status);
    } catch { /* ignore */ }
  }, [backendOnline]);

  const fetchDocumentDetails = useCallback(async (documentId) => {
    if (!documentId || !backendOnline) {
      setChunks([]);
      setCandidates([]);
      setExportsMap({});
      setQualityReport(null);
      setSyncStatus(null);
      return null;
    }
    const [chunkPayload, candidatePayload, summaryPayload] = await Promise.allSettled([
      documentApi.chunks(documentId),
      documentApi.candidates(documentId),
      documentApi.summary(documentId),
    ]);
    setChunks(chunkPayload.status === "fulfilled" ? chunkPayload.value?.chunks || [] : []);
    setCandidates(candidatePayload.status === "fulfilled" ? candidatePayload.value?.rule_candidates || [] : []);
    let summary = null;
    if (summaryPayload.status === "fulfilled") {
      summary = summaryPayload.value;
      setSummaries(prev => ({ ...prev, [documentId]: summary }));
      setQualityReport(summary?.quality?.report || null);
      setExportsMap(exportsFromSummary(summary));
    }
    // Also fetch sync status
    fetchSyncStatus(documentId).catch(() => {});
    return summary;
  }, [backendOnline, fetchSyncStatus]);

  // ── Start / stop polling ──────────────────────────────────────────────

  const startPolling = useCallback((documentId) => {
    if (pollRef.current) clearInterval(pollRef.current);
    pollRef.current = setInterval(async () => {
      try {
        await fetchDocuments();
        const summary = await fetchDocumentDetails(documentId);
        if (summary && !pipelineIsIncomplete(summary)) {
          clearInterval(pollRef.current);
          pollRef.current = null;
          setBusyStage("");
          sessionStorage.removeItem(SS_KEY);
        }
      } catch { /* ignore poll errors */ }
    }, 3500);
  }, [fetchDocuments, fetchDocumentDetails]);

  const stopPolling = useCallback(() => {
    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
  }, []);

  // ── Initial load ──────────────────────────────────────────────────────
  useEffect(() => {
    fetchDocuments().catch(err => setError(readError(err)));
    return () => stopPolling();
  }, [backendOnline]);

  // ── Load details when selected document changes ───────────────────────
  useEffect(() => {
    if (!selectedDocumentId) return;

    fetchDocumentDetails(selectedDocumentId)
      .then(summary => {
        const runningId = sessionStorage.getItem(SS_KEY);
        if (runningId === selectedDocumentId) {
          if (summary && pipelineIsIncomplete(summary)) {
            setBusyStage("Run Full Pipeline");
            startPolling(selectedDocumentId);
          } else {
            sessionStorage.removeItem(SS_KEY);
            setBusyStage("");
          }
        }
      })
      .catch(err => setError(readError(err)));
  }, [selectedDocumentId, backendOnline]);

  // ── Navigation ────────────────────────────────────────────────────────

  const openDocument = useCallback((doc) => {
    setSelectedDocumentId(doc.document_id);
    setSelectedCandidate(null);
    setError("");
    setNotice("");
    setCurrentView(VIEW.OVERVIEW);
  }, []);

  const returnToLibrary = useCallback(() => {
    setSelectedDocumentId(null);
    setSelectedCandidate(null);
    setChunks([]);
    setCandidates([]);
    setExportsMap({});
    setQualityReport(null);
    setSyncStatus(null);
    setError("");
    setNotice("");
    setCurrentView(VIEW.LIBRARY);
  }, []);

  const navigateTo = useCallback((view) => {
    setError("");
    setNotice("");
    // Map tab name aliases to VIEW constants
    const aliases = { pipeline: VIEW.PIPELINE, evidence: VIEW.EVIDENCE, review: VIEW.REVIEW, export: VIEW.EXPORT, ask: VIEW.ASK, overview: VIEW.OVERVIEW };
    setCurrentView(aliases[view] || view);
  }, []);

  // ── Pipeline runner ───────────────────────────────────────────────────

  const runStage = useCallback(async (stageKey, runnerFn, targetDocumentId) => {
    const docId = targetDocumentId || selectedDocumentId;
    if (!docId || !runnerFn) return;

    const alreadyRunningId = sessionStorage.getItem(SS_KEY);
    if (alreadyRunningId && alreadyRunningId !== docId) {
      setError(
        `Another pipeline is already processing (${alreadyRunningId}). ` +
        `Please wait for it to complete before starting a new one.`
      );
      return;
    }
    if (busyStage) {
      setError("This pipeline is already running. Please wait for it to complete.");
      return;
    }

    setBusyStage(stageKey);
    sessionStorage.setItem(SS_KEY, docId);
    setError("");
    setNotice("");

    startPolling(docId);

    try {
      await runnerFn(docId);
      setNotice("Pipeline stage completed successfully.");
      await fetchDocuments();
      await fetchDocumentDetails(docId);
    } catch (err) {
      setError(readError(err));
    } finally {
      setBusyStage("");
      sessionStorage.removeItem(SS_KEY);
      stopPolling();
      fetchDocuments().catch(() => {});
      fetchDocumentDetails(docId).catch(() => {});
    }
  }, [selectedDocumentId, busyStage, fetchDocuments, fetchDocumentDetails, startPolling, stopPolling]);

  const startPipeline = useCallback((docId) => {
    runStage("Run Full Pipeline", documentApi.runPipeline, docId);
  }, [runStage]);

  const handleUploadAndRun = useCallback(async (doc) => {
    openDocument(doc);
    setTimeout(() => {
      runStage("Run Full Pipeline", documentApi.runPipeline, doc.document_id);
    }, 300);
  }, [openDocument, runStage]);

  // ── Review actions ────────────────────────────────────────────────────

  const updateReview = useCallback(async (candidateId, status, extra = {}) => {
    setError("");
    setNotice("");
    try {
      await candidateApi.review(candidateId, status, {
        tier: extra.tier || null,
        auto_approved: extra.auto_approved || null,
        rejection_reason: extra.rejection_reason || null,
        notes: extra.notes || "",
      });
      setCandidates(prev => {
        const updated = prev.map(c =>
          c.candidate_id === candidateId
            ? {
                ...c,
                review_status: status,
                metadata_json: {
                  ...(c.metadata_json || {}),
                  ...(extra.rejection_reason ? { rejection_reason: extra.rejection_reason } : {}),
                  ...(extra.tier ? { review_tier: extra.tier } : {}),
                },
              }
            : c
        );
        setSelectedCandidate(sel =>
          sel?.candidate_id === candidateId
            ? { ...sel, review_status: status }
            : sel
        );
        return updated;
      });
      setNotice("Review status updated.");
    } catch (err) {
      setError(readError(err));
    }
  }, [selectedDocumentId]);

  const refreshCandidates = useCallback(async () => {
    if (!selectedDocumentId || !backendOnline) return;
    try {
      const payload = await documentApi.candidates(selectedDocumentId);
      const freshCandidates = payload?.rule_candidates || [];
      setCandidates(freshCandidates);
      setSelectedCandidate(sel => {
        if (!sel) return sel;
        return freshCandidates.find(c => c.candidate_id === sel.candidate_id) || sel;
      });
    } catch { /* silently ignore */ }
  }, [selectedDocumentId, backendOnline]);

  const runPostReviewPipeline = useCallback(async () => {
    if (!selectedDocumentId || !backendOnline) return;
    navigateTo(VIEW.PIPELINE);
    setPromotionSyncing(true);
    setNotice("Candidates staged — syncing to Search Index and Relationship Graph…");
    try {
      await documentApi.syncAll(selectedDocumentId);
      await fetchDocumentDetails(selectedDocumentId);
      setNotice("Evidence synced to Search Index and Relationship Graph. Assistant is now ready for this document.");
    } catch (err) {
      setError(
        "Sync encountered an issue: " + readError(err) +
        " — You can retry sync from the Pipeline tab."
      );
    } finally {
      setPromotionSyncing(false);
    }
  }, [selectedDocumentId, backendOnline, navigateTo, fetchDocumentDetails]);

  // ── Breadcrumb / nav bar ──────────────────────────────────────────────
  const isInDocument = currentView !== VIEW.LIBRARY;
  const docName =
    selectedDocument?.display_name ||
    selectedDocument?.original_filename ||
    selectedDocument?.filename ||
    selectedDocumentId || "";

  const globalPipelineRunning = !!sessionStorage.getItem(SS_KEY);

  // Document tab config
  const docTabs = [
    { view: VIEW.OVERVIEW,      label: "Overview" },
    { view: VIEW.PIPELINE,      label: "Pipeline" },
    { view: VIEW.EVIDENCE,      label: `Evidence${chunks.length ? ` (${chunks.length})` : ""}` },
    { view: VIEW.REVIEW,        label: `Rule Review${candidates.length ? ` (${candidates.length})` : ""}` },
    { view: VIEW.KNOWLEDGE_MAP, label: "Knowledge Map" },
    { view: VIEW.EXPORT,        label: "Export & Sync" },
    { view: VIEW.ASK,           label: "Ask This Document" },
  ];

  return (
    <div className="diw-root">
      {/* Top breadcrumb + tab nav */}
      <div className="diw-topnav">
        <div className="diw-breadcrumb">
          <button
            className={`diw-breadcrumb-item ${currentView === VIEW.LIBRARY ? "active" : "link-button"}`}
            onClick={returnToLibrary}
          >
            Document Library
          </button>
          {isInDocument && (
            <>
              <span className="diw-breadcrumb-sep">›</span>
              <span className="diw-breadcrumb-item diw-breadcrumb-doc" title={docName}>
                {docName.length > 40 ? docName.slice(0, 40) + "…" : docName}
              </span>
              {busyStage && (
                <span className="diw-breadcrumb-running">
                  <span className="pip-running-dot" style={{ width: 7, height: 7 }} />
                  Processing
                </span>
              )}
            </>
          )}
        </div>

        {isInDocument && (
          <div className="diw-tabs">
            {docTabs.map(({ view, label }) => (
              <button
                key={view}
                className={`diw-tab ${currentView === view ? "active" : ""}`}
                onClick={() => navigateTo(view)}
                id={`diw-tab-${view}`}
              >
                {label}
              </button>
            ))}
          </div>
        )}

        {isInDocument && (
          <button className="secondary-button diw-back-btn" onClick={returnToLibrary}>
            ← Library
          </button>
        )}
      </div>

      {/* Global alerts */}
      {error && (
        <div className="di-alert error diw-alert" onClick={() => setError("")}>
          {error} <span className="diw-alert-dismiss">×</span>
        </div>
      )}
      {notice && !error && (
        <div className="di-alert success diw-alert" onClick={() => setNotice("")}>
          {notice} <span className="diw-alert-dismiss">×</span>
        </div>
      )}

      {/* Page content */}
      <div className="diw-content">
        {currentView === VIEW.LIBRARY && (
          <DocumentLibraryPage
            backendOnline={backendOnline}
            documents={documents}
            summaries={summaries}
            globalPipelineRunning={globalPipelineRunning}
            globalPipelineDocId={sessionStorage.getItem(SS_KEY)}
            onSelectDocument={openDocument}
            onRunPipeline={(doc) => {
              openDocument(doc);
              setTimeout(() => startPipeline(doc.document_id), 300);
            }}
            onUploaded={(doc) => {
              fetchDocuments().catch(() => {});
              handleUploadAndRun(doc);
            }}
          />
        )}

        {currentView === VIEW.OVERVIEW && selectedDocument && (
          <DocumentOverviewTab
            document={selectedDocument}
            summary={selectedSummary}
            candidates={candidates}
            syncStatus={syncStatus}
            onNavigate={navigateTo}
          />
        )}

        {currentView === VIEW.PIPELINE && selectedDocument && (
          <DocumentPipelinePage
            document={selectedDocument}
            summary={selectedSummary}
            busyStage={busyStage}
            backendOnline={backendOnline}
            onRunStage={runStage}
            onStartPipeline={() => startPipeline(selectedDocumentId)}
            onGoToReview={() => navigateTo(VIEW.REVIEW)}
            promotionSyncing={promotionSyncing}
          />
        )}

        {currentView === VIEW.EVIDENCE && selectedDocument && (
          <EvidenceTab
            document={selectedDocument}
            chunks={chunks}
            candidates={candidates}
            syncStatus={syncStatus}
          />
        )}

        {currentView === VIEW.REVIEW && selectedDocument && (
          <RuleReviewPage
            document={selectedDocument}
            candidates={candidates}
            selectedCandidate={selectedCandidate}
            onSelectCandidate={setSelectedCandidate}
            onUpdateReview={updateReview}
            backendOnline={backendOnline}
            onRunPostReview={runPostReviewPipeline}
            onRefreshCandidates={refreshCandidates}
          />
        )}

        {currentView === VIEW.KNOWLEDGE_MAP && selectedDocument && (
          <KnowledgeMapTab
            documentId={selectedDocument.document_id}
            onSwitchTab={(tab) => {
              if (tab === "pipeline") navigateTo(VIEW.PIPELINE);
              else if (tab === "ask") navigateTo(VIEW.ASK);
              else if (tab === "export") navigateTo(VIEW.EXPORT);
            }}
            onAskQuestion={(question) => {
              navigateTo(VIEW.ASK);
            }}
          />
        )}

        {currentView === VIEW.EXPORT && selectedDocument && (
          <ExportSyncPage
            document={selectedDocument}
            summary={selectedSummary}
            candidates={candidates}
            exportsMap={exportsMap}
            qualityReport={qualityReport}
            syncStatus={syncStatus}
            onSyncAll={async () => {
              setNotice("Syncing to Search Index and Relationship Graph…");
              try {
                await documentApi.syncAll(selectedDocument.document_id);
                await fetchDocumentDetails(selectedDocument.document_id);
                setNotice("Sync complete.");
              } catch (err) { setError(readError(err)); }
            }}
            onAskDocument={() => navigateTo(VIEW.ASK)}
            backendOnline={backendOnline}
          />
        )}

        {currentView === VIEW.ASK && selectedDocument && (
          <div className="diw-ask-wrapper">
            <GuardedAssistant
              backendOnline={backendOnline}
              documentId={selectedDocument.document_id}
              documentName={
                selectedDocument.display_name ||
                selectedDocument.original_filename ||
                selectedDocument.filename
              }
              contextLabel="Ask This Document"
            />
          </div>
        )}
      </div>
    </div>
  );
}
