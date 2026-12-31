'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AlertCircle, Loader2, Play, RefreshCw, RotateCcw, Terminal } from 'lucide-react';
import {
  createInvestigation,
  fetchCloudLogs,
  fetchCloudOverview,
  fetchCloudSecurity,
  fetchInvestigation,
  fetchInvestigations,
  fetchScenarios,
  fetchStatus,
} from '../lib/api';
import {
  computeSeriesStats,
  formatMetricLabel,
  formatNumber,
  formatRelativeTime,
  formatStatusLabel,
  formatValue,
  isFiniteNumber,
  normalizeSeverity,
} from '../lib/format';
import TopChrome from './TopChrome';
import ScenarioList from './ScenarioList';
import TelemetryChart from './TelemetryChart';
import ReportView from './ReportView';
import HistoryView from './HistoryView';
import RunbooksView from './RunbooksView';
import TopologyCostView from './TopologyCostView';
import SecurityAuditView from './SecurityAuditView';
import ChatView from './ChatView';

function upsertReportNewestFirst(list, incoming) {
  if (!incoming || !incoming.id) return list;
  const idx = list.findIndex((item) => item.id === incoming.id);
  if (idx === -1) {
    return [incoming, ...list];
  }
  const next = list.slice();
  next[idx] = { ...next[idx], ...incoming };
  return next;
}

export default function Dashboard() {
  const [activeTab, setActiveTab] = useState('investigations');
  const [sourceMode, setSourceMode] = useState('simulation');

  // API status
  const [status, setStatus] = useState(null);
  const [statusLoading, setStatusLoading] = useState(true);
  const [statusError, setStatusError] = useState('');

  // Scenarios (simulation + live AWS read-only)
  const [simScenarios, setSimScenarios] = useState([]);
  const [simLoading, setSimLoading] = useState(true);
  const [simError, setSimError] = useState('');
  const [liveScenarios, setLiveScenarios] = useState([]);
  const [liveLoading, setLiveLoading] = useState(false);
  const [liveError, setLiveError] = useState('');
  const [selectedByMode, setSelectedByMode] = useState({ simulation: null, live: null });

  // Investigations history
  const [investigations, setInvestigations] = useState([]);
  const [investigationsLoading, setInvestigationsLoading] = useState(true);
  const [investigationsError, setInvestigationsError] = useState('');

  // Holistic Cloud OS state (topology/cost, security/audit, live logs)
  const [cloudOverview, setCloudOverview] = useState(null);
  const [cloudOverviewLoading, setCloudOverviewLoading] = useState(false);
  const [cloudOverviewError, setCloudOverviewError] = useState('');
  const [cloudSecurity, setCloudSecurity] = useState(null);
  const [cloudLogs, setCloudLogs] = useState(null);
  const [cloudSecurityLoading, setCloudSecurityLoading] = useState(false);
  const [cloudSecurityError, setCloudSecurityError] = useState('');

  // Active investigation selection per view
  const [activeReportByScenario, setActiveReportByScenario] = useState({});
  const [historyReportId, setHistoryReportId] = useState(null);

  // Submission & polling states
  const [diagnosticKind, setDiagnosticKind] = useState('');
  const [startingScenarioId, setStartingScenarioId] = useState(null);
  const [startError, setStartError] = useState('');
  const [pollErrors, setPollErrors] = useState({});
  const [pollTick, setPollTick] = useState(0);

  // Client clock for relative timestamps (updated only in effect to stay SSR-safe)
  const [nowMs, setNowMs] = useState(null);

  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    setNowMs(Date.now());
    const id = setInterval(() => setNowMs(Date.now()), 30000);
    return () => {
      mountedRef.current = false;
      clearInterval(id);
    };
  }, []);

  const loadStatus = useCallback(async (signal) => {
    setStatusLoading(true);
    try {
      const data = await fetchStatus(signal);
      if (!mountedRef.current) return;
      setStatus(data);
      setStatusError('');
    } catch (err) {
      if (err?.name === 'AbortError' || !mountedRef.current) return;
      setStatusError(err?.message || 'Failed to check model status.');
    } finally {
      if (mountedRef.current) setStatusLoading(false);
    }
  }, []);

  const loadSimScenarios = useCallback(async (signal) => {
    setSimLoading(true);
    try {
      const data = await fetchScenarios(signal, 'simulation');
      if (!mountedRef.current) return;
      setSimScenarios(data);
      setSimError('');
      setSelectedByMode((prev) => ({
        ...prev,
        simulation:
          prev.simulation && data.some((s) => s.id === prev.simulation)
            ? prev.simulation
            : data[0]?.id ?? null,
      }));
    } catch (err) {
      if (err?.name === 'AbortError' || !mountedRef.current) return;
      setSimError(err?.message || 'Failed to load simulation scenarios.');
    } finally {
      if (mountedRef.current) setSimLoading(false);
    }
  }, []);

  const loadLiveScenarios = useCallback(async (signal, refresh = false) => {
    setLiveLoading(true);
    try {
      const data = await fetchScenarios(signal, 'live', refresh);
      if (!mountedRef.current) return;
      setLiveScenarios(data);
      setLiveError('');
      setSelectedByMode((prev) => ({
        ...prev,
        live:
          prev.live && data.some((s) => s.id === prev.live)
            ? prev.live
            : data[0]?.id ?? null,
      }));
    } catch (err) {
      if (err?.name === 'AbortError' || !mountedRef.current) return;
      setLiveError(err?.message || 'Live AWS telemetry is unavailable.');
    } finally {
      if (mountedRef.current) setLiveLoading(false);
    }
  }, []);

  const loadInvestigations = useCallback(async (signal, silent = false) => {
    if (!silent) setInvestigationsLoading(true);
    try {
      const data = await fetchInvestigations(signal);
      if (!mountedRef.current) return;
      setInvestigations(data);
      setInvestigationsError('');
    } catch (err) {
      if (err?.name === 'AbortError' || !mountedRef.current) return;
      setInvestigationsError(err?.message || 'Failed to load investigation history.');
    } finally {
      if (mountedRef.current && !silent) setInvestigationsLoading(false);
    }
  }, []);

  const loadCloudOverview = useCallback(async (signal, refresh = false) => {
    setCloudOverviewLoading(true);
    try {
      const data = await fetchCloudOverview(signal, refresh);
      if (!mountedRef.current) return;
      setCloudOverview(data);
      setCloudOverviewError('');
    } catch (err) {
      if (err?.name === 'AbortError' || !mountedRef.current) return;
      setCloudOverviewError(err?.message || 'AWS resource & cost map is unavailable.');
    } finally {
      if (mountedRef.current) setCloudOverviewLoading(false);
    }
  }, []);

  const loadCloudSecurity = useCallback(async (signal, refresh = false) => {
    setCloudSecurityLoading(true);
    try {
      const [secData, logsData] = await Promise.all([
        fetchCloudSecurity(signal, refresh),
        fetchCloudLogs(signal, refresh).catch(() => null),
      ]);
      if (!mountedRef.current) return;
      setCloudSecurity(secData);
      if (logsData) setCloudLogs(logsData);
      setCloudSecurityError('');
    } catch (err) {
      if (err?.name === 'AbortError' || !mountedRef.current) return;
      setCloudSecurityError(err?.message || 'Security & audit posture is unavailable.');
    } finally {
      if (mountedRef.current) setCloudSecurityLoading(false);
    }
  }, []);

  // Initial parallel load
  useEffect(() => {
    const controller = new AbortController();
    loadStatus(controller.signal);
    loadSimScenarios(controller.signal);
    loadLiveScenarios(controller.signal);
    loadInvestigations(controller.signal);
    loadCloudOverview(controller.signal);
    loadCloudSecurity(controller.signal);
    return () => controller.abort();
  }, [
    loadStatus,
    loadSimScenarios,
    loadLiveScenarios,
    loadInvestigations,
    loadCloudOverview,
    loadCloudSecurity,
  ]);

  // Periodic model readiness polling (faster when not ready)
  useEffect(() => {
    const intervalMs = status && !status.ready ? 5000 : 20000;
    const timer = setInterval(() => {
      loadStatus();
    }, intervalMs);
    return () => clearInterval(timer);
  }, [status, loadStatus]);

  const allScenarios = useMemo(
    () => [...simScenarios, ...liveScenarios],
    [simScenarios, liveScenarios]
  );

  const scenarios = sourceMode === 'live' ? liveScenarios : simScenarios;
  const scenariosLoading = sourceMode === 'live' ? liveLoading : simLoading;
  const scenariosError = sourceMode === 'live' ? liveError : simError;
  const selectedScenarioId = selectedByMode[sourceMode];

  const scenariosById = useMemo(() => {
    const map = new Map();
    for (const s of allScenarios) {
      if (s?.id) map.set(s.id, s);
    }
    return map;
  }, [allScenarios]);

  const selectedScenario = useMemo(
    () => (selectedScenarioId ? scenariosById.get(selectedScenarioId) || null : null),
    [selectedScenarioId, scenariosById]
  );

  // Reports belonging to the currently selected scenario (newest first)
  const scenarioReports = useMemo(() => {
    if (!selectedScenarioId) return [];
    return investigations.filter((r) => r.scenario === selectedScenarioId);
  }, [investigations, selectedScenarioId]);

  const activeScenarioReport = useMemo(() => {
    if (!selectedScenarioId) return null;
    const pinnedId = activeReportByScenario[selectedScenarioId];
    if (pinnedId) {
      const found = investigations.find((r) => r.id === pinnedId);
      if (found) return found;
    }
    return scenarioReports[0] || null;
  }, [selectedScenarioId, activeReportByScenario, investigations, scenarioReports]);

  const selectedHistoryReport = useMemo(() => {
    if (!historyReportId) return null;
    return investigations.find((r) => r.id === historyReportId) || null;
  }, [historyReportId, investigations]);

  // Running investigation IDs across the whole list
  const runningReports = useMemo(
    () => investigations.filter((r) => r.status === 'running'),
    [investigations]
  );

  const runningScenarioIds = useMemo(() => {
    const set = new Set();
    for (const r of runningReports) {
      if (r.scenario) set.add(r.scenario);
    }
    return set;
  }, [runningReports]);

  const runningIdsKey = useMemo(
    () => runningReports.map((r) => r.id).sort().join(','),
    [runningReports]
  );

  // Poll every active running investigation until it reaches a terminal state
  useEffect(() => {
    if (!runningIdsKey) return undefined;
    const ids = runningIdsKey.split(',').filter(Boolean);
    let cancelled = false;
    let timerId = null;

    const pollOnce = async () => {
      let anyFinished = false;
      await Promise.all(
        ids.map(async (id) => {
          try {
            const latest = await fetchInvestigation(id);
            if (cancelled || !mountedRef.current) return;
            setInvestigations((prev) => upsertReportNewestFirst(prev, latest));
            setPollErrors((prev) => {
              if (!prev[id]) return prev;
              const next = { ...prev };
              delete next[id];
              return next;
            });
            if (latest.status && latest.status !== 'running') {
              anyFinished = true;
            }
          } catch (err) {
            if (cancelled || !mountedRef.current || err?.name === 'AbortError') return;
            setPollErrors((prev) => ({
              ...prev,
              [id]: err?.message || 'Unable to poll investigation status.',
            }));
          }
        })
      );

      if (cancelled || !mountedRef.current) return;
      if (anyFinished) {
        loadInvestigations(undefined, true);
      } else {
        timerId = setTimeout(pollOnce, 1200);
      }
    };

    timerId = setTimeout(pollOnce, 1000);
    return () => {
      cancelled = true;
      if (timerId) clearTimeout(timerId);
    };
  }, [runningIdsKey, pollTick, loadInvestigations]);

  // Unique cited runbooks count for tab counter
  const citedRunbooksCount = useMemo(() => {
    const keys = new Set();
    for (const report of investigations) {
      if (!Array.isArray(report?.citations)) continue;
      for (const c of report.citations) {
        if (c?.id || c?.title) keys.add(c.id || c.title);
      }
    }
    return keys.size;
  }, [investigations]);

  const handleRunInvestigation = useCallback(
    async (scenarioId) => {
      if (!scenarioId || startingScenarioId) return;
      setStartError('');
      setStartingScenarioId(scenarioId);

      try {
        const created = await createInvestigation(scenarioId, diagnosticKind);
        if (!mountedRef.current) return;

        let initialReport = null;
        try {
          initialReport = await fetchInvestigation(created.id);
        } catch {
          initialReport = {
            id: created.id,
            scenario: scenarioId,
            status: 'running',
            created: new Date().toISOString(),
          };
        }

        if (!mountedRef.current) return;
        setInvestigations((prev) => upsertReportNewestFirst(prev, initialReport));
        setActiveReportByScenario((prev) => ({
          ...prev,
          [scenarioId]: initialReport.id,
        }));
      } catch (err) {
        if (!mountedRef.current || err?.name === 'AbortError') return;
        setStartError(err?.message || 'Failed to start investigation.');
      } finally {
        if (mountedRef.current) setStartingScenarioId(null);
      }
    },
    [startingScenarioId, diagnosticKind]
  );

  const handleSelectScenario = (id) => {
    setSelectedByMode((prev) => ({ ...prev, [sourceMode]: id }));
    setStartError('');
  };

  const handleSelectSourceMode = (mode) => {
    setSourceMode(mode);
    setStartError('');
    setActiveTab('investigations');
    if (mode === 'live' && liveScenarios.length === 0 && !liveLoading) {
      loadLiveScenarios(undefined, true);
    }
  };

  const handleSelectTab = (tab) => {
    setActiveTab(tab);
    if (tab !== 'history') {
      setHistoryReportId(null);
    }
  };

  const handleOpenReportFromRunbooks = (reportId) => {
    setHistoryReportId(reportId);
    setActiveTab('history');
  };

  const handleOpenScenarioFromHistory = (scenarioId) => {
    if (scenarioId) {
      const targetMode = scenarioId.startsWith('live-') ? 'live' : 'simulation';
      setSourceMode(targetMode);
      setSelectedByMode((prev) => ({ ...prev, [targetMode]: scenarioId }));
    }
    setHistoryReportId(null);
    setActiveTab('investigations');
  };

  const handleInvestigateCost = (scenarioId) => {
    const id = scenarioId || 'live-cost-runrate';
    setSourceMode('live');
    setSelectedByMode((prev) => ({ ...prev, live: id }));
    setActiveTab('investigations');
    if (liveScenarios.length === 0 && !liveLoading) {
      loadLiveScenarios(undefined, true);
    }
  };

  const selectedStats = useMemo(
    () =>
      selectedScenario
        ? computeSeriesStats(selectedScenario.series, selectedScenario.threshold)
        : null,
    [selectedScenario]
  );

  const selectedSeverity = selectedScenario ? normalizeSeverity(selectedScenario.severity) : null;
  const isSelectedRunning =
    Boolean(selectedScenario) &&
    (startingScenarioId === selectedScenario.id || runningScenarioIds.has(selectedScenario.id));
  const modelUnavailable = status !== null && !status.ready;
  const canStartInvestigation =
    Boolean(selectedScenario) && !startingScenarioId && !modelUnavailable;

  return (
    <div className="app-shell">
      <TopChrome
        activeTab={activeTab}
        onSelectTab={handleSelectTab}
        sourceMode={sourceMode}
        onSelectSourceMode={handleSelectSourceMode}
        simCount={simScenarios.length}
        liveCount={liveScenarios.length}
        status={status}
        statusLoading={statusLoading}
        statusError={statusError}
        onRefreshStatus={() => loadStatus()}
        historyCount={investigations.length}
        runbooksCount={citedRunbooksCount}
        activeRunningCount={runningReports.length}
        resourceCount={cloudOverview?.summary?.resource_count ?? null}
        warningCount={cloudSecurity?.summary?.warned ?? null}
      />

      <main className="main-container">
        {activeTab === 'investigations' ? (
          <div className="workspace-stack">
            <section className="workspace-frame no-print-border" aria-label="Scenario telemetry">
              <ScenarioList
                scenarios={scenarios}
                selectedId={selectedScenarioId}
                onSelect={handleSelectScenario}
                loading={scenariosLoading}
                error={scenariosError}
                onRetry={() =>
                  sourceMode === 'live' ? loadLiveScenarios(undefined, true) : loadSimScenarios()
                }
                runningScenarioIds={runningScenarioIds}
              />

              <div className="detail-pane no-print">
                {scenariosLoading && !selectedScenario ? (
                  <div className="detail-skeleton" aria-busy="true" aria-label="Loading scenario detail">
                    <div className="skeleton-line skeleton-line--lg" />
                    <div className="skeleton-line skeleton-line--wide" />
                    <div className="skeleton-chart" />
                  </div>
                ) : scenariosError && !selectedScenario ? (
                  <div className="empty-block" role="alert">
                    <AlertCircle size={18} className="text-danger" />
                    <h2 className="empty-title">
                      {sourceMode === 'live'
                        ? 'Live AWS telemetry unavailable'
                        : 'Scenario telemetry unavailable'}
                    </h2>
                    <p className="empty-desc">{scenariosError}</p>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() =>
                        sourceMode === 'live' ? loadLiveScenarios(undefined, true) : loadSimScenarios()
                      }
                    >
                      <RotateCcw size={13} />
                      <span>Retry</span>
                    </button>
                  </div>
                ) : !selectedScenario ? (
                  <div className="empty-block">
                    <h2 className="empty-title">No scenario selected</h2>
                    <p className="empty-desc">
                      Select an incident scenario from the list to inspect its telemetry series.
                    </p>
                  </div>
                ) : (
                  <>
                    <div className="detail-head">
                      <div className="detail-head-text">
                        <div className="detail-kicker">
                          <span
                            className={`source-badge ${
                              sourceMode === 'live' ? 'source-badge--live' : 'source-badge--sim'
                            }`}
                          >
                            {sourceMode === 'live' ? 'Live AWS' : 'Simulation'}
                          </span>
                          <span className="dot-sep" aria-hidden="true">·</span>
                          <span
                            className={`sev-dot sev-dot--${selectedSeverity.tone}`}
                            aria-hidden="true"
                          />
                          <span>{selectedSeverity.label} severity</span>
                          <span className="dot-sep" aria-hidden="true">·</span>
                          <span className="mono">{selectedScenario.service}</span>
                          <span className="dot-sep" aria-hidden="true">·</span>
                          <span>{formatMetricLabel(selectedScenario.metric)}</span>
                        </div>
                        <h1 className="detail-title">{selectedScenario.title}</h1>
                        {selectedScenario.summary ? (
                          <p className="detail-summary">{selectedScenario.summary}</p>
                        ) : null}
                      </div>

                      <div className="detail-cta">
                        <div className="detail-cta-row">
                          <select
                            aria-label="Extended sandbox diagnostic"
                            className="btn btn-secondary"
                            value={diagnosticKind}
                            onChange={(e) => setDiagnosticKind(e.target.value)}
                            disabled={Boolean(startingScenarioId)}
                            title={
                              status?.diagnostics_enabled
                                ? 'Optionally run Nemotron-proposed Python inside a one-shot isolated sandbox'
                                : 'Extended sandbox diagnostics are currently disabled on the server (requests record skipped)'
                            }
                          >
                            <option value="">Baseline only</option>
                            <option value="sustained_breach">Sandbox: Sustained breach</option>
                            <option value="event_counts">Sandbox: Event counts</option>
                          </select>
                          {sourceMode === 'live' ? (
                            <button
                              type="button"
                              className="btn btn-secondary"
                              onClick={() => loadLiveScenarios(undefined, true)}
                              disabled={liveLoading}
                              title="Fetch fresh CloudWatch, EC2, EKS, and DynamoDB telemetry"
                            >
                              <RefreshCw size={13} className={liveLoading ? 'spin' : ''} />
                              <span>Refresh</span>
                            </button>
                          ) : null}
                          <button
                            type="button"
                            className="btn btn-primary"
                            onClick={() => handleRunInvestigation(selectedScenario.id)}
                            disabled={!canStartInvestigation}
                            title={
                              modelUnavailable
                                ? 'Model is not ready yet. Refresh status or wait for readiness.'
                                : sourceMode === 'live'
                                  ? 'Run a read-only AI investigation on live AWS sandbox telemetry'
                                  : 'Start a simulated incident investigation for this scenario'
                            }
                          >
                            {startingScenarioId === selectedScenario.id ? (
                              <>
                                <Loader2 size={14} className="spin" />
                                <span>Starting…</span>
                              </>
                            ) : (
                              <>
                                <Play size={13} fill="currentColor" />
                                <span>Run investigation</span>
                              </>
                            )}
                          </button>
                        </div>
                        {modelUnavailable ? (
                          <span className="cta-hint text-warning">
                            Model not ready ({status?.model || 'backend'})
                          </span>
                        ) : isSelectedRunning ? (
                          <span className="cta-hint text-accent">Investigation running</span>
                        ) : null}
                      </div>
                    </div>

                    {startError ? (
                      <div className="inline-alert inline-alert--error" role="alert">
                        <AlertCircle size={14} />
                        <span>{startError}</span>
                      </div>
                    ) : null}

                    {/* Key telemetry numbers in a clean hairline-divided strip */}
                    <div className="metric-strip metric-strip--4" aria-label="Key telemetry metrics">
                      <div className="metric-cell">
                        <span className="metric-label">Latest</span>
                        <span className="mono metric-value">
                          {formatValue(selectedStats?.current, selectedScenario.unit)}
                        </span>
                      </div>
                      <div className="metric-cell">
                        <span className="metric-label">Peak</span>
                        <span className="mono metric-value">
                          {formatValue(selectedStats?.peak, selectedScenario.unit)}
                        </span>
                      </div>
                      <div className="metric-cell">
                        <span className="metric-label">Threshold</span>
                        <span className="mono metric-value">
                          {isFiniteNumber(selectedScenario.threshold)
                            ? formatValue(selectedScenario.threshold, selectedScenario.unit)
                            : '—'}
                        </span>
                      </div>
                      <div className="metric-cell">
                        <span className="metric-label">Breaches</span>
                        <span
                          className={`mono metric-value ${
                            selectedStats?.breaches > 0 ? 'text-danger' : ''
                          }`}
                        >
                          {selectedStats
                            ? `${formatNumber(selectedStats.breaches, 0)} / ${selectedStats.count}`
                            : '—'}
                        </span>
                      </div>
                    </div>

                    <TelemetryChart
                      series={selectedScenario.series}
                      threshold={selectedScenario.threshold}
                      unit={selectedScenario.unit}
                      metric={selectedScenario.metric}
                    />

                    {/* Correlating AWS Metrics Strip (Live AWS mode) */}
                    {Array.isArray(selectedScenario.correlating_metrics) &&
                    selectedScenario.correlating_metrics.length > 0 ? (
                      <div className="corr-block" aria-label="Correlating AWS metrics">
                        <div className="corr-head">
                          <span className="corr-title">Correlating AWS Metrics</span>
                          <span className="mono text-muted">Same 2h live window</span>
                        </div>
                        <div className="corr-grid">
                          {selectedScenario.correlating_metrics.map((m) => (
                            <div key={m.label} className="corr-card">
                              <div className="corr-card-top">
                                <span className="corr-label">{m.label}</span>
                                <span className="mono corr-ns">{m.namespace}</span>
                              </div>
                              <div className="mono corr-val">{m.latest}</div>
                              <div className="mono corr-peak">Peak {m.peak}</div>
                            </div>
                          ))}
                        </div>
                      </div>
                    ) : null}

                    {/* Live Resource Logs & CloudTrail Stream (Live AWS mode) */}
                    {Array.isArray(selectedScenario.logs) && selectedScenario.logs.length > 0 ? (
                      <div className="resource-logs" aria-label="Live resource logs">
                        <div className="corr-head">
                          <span className="corr-title">
                            <Terminal size={12} style={{ marginRight: 6, verticalAlign: '-1px' }} />
                            Live Resource Logs &amp; CloudTrail Events
                          </span>
                          <span className="mono text-muted">{selectedScenario.logs.length} recent</span>
                        </div>
                        <div className="log-console log-console--compact">
                          {selectedScenario.logs.slice(0, 8).map((entry, idx) => (
                            <div key={`${entry.timestamp}-${idx}`} className="log-line">
                              <span className="mono log-ts">
                                {entry.timestamp ? entry.timestamp.slice(11, 19) : '--:--:--'}
                              </span>
                              <span
                                className={`pill pill--${
                                  entry.level === 'error'
                                    ? 'danger'
                                    : entry.level === 'warn'
                                      ? 'warn'
                                      : 'neutral'
                                }`}
                              >
                                {entry.source}
                              </span>
                              <span className="mono log-msg">{entry.message}</span>
                            </div>
                          ))}
                        </div>
                      </div>
                    ) : null}
                  </>
                )}
              </div>
            </section>

            {/* Active / Latest Investigation Report for the Selected Scenario */}
            {selectedScenario ? (
              <section className="report-region" aria-label="Scenario investigation report">
                {scenarioReports.length > 1 ? (
                  <div className="report-switcher no-print">
                    <span className="report-switcher-label">
                      Runs for {selectedScenario.title}
                    </span>
                    <div className="report-switcher-pills">
                      {scenarioReports.slice(0, 6).map((r) => {
                        const isSelected = activeScenarioReport?.id === r.id;
                        const rel = formatRelativeTime(r.created, nowMs);
                        return (
                          <button
                            key={r.id}
                            type="button"
                            className={`run-chip ${isSelected ? 'run-chip--active' : ''}`}
                            onClick={() =>
                              setActiveReportByScenario((prev) => ({
                                ...prev,
                                [selectedScenario.id]: r.id,
                              }))
                            }
                          >
                            <span
                              className={`status-dot ${
                                r.status === 'complete'
                                  ? 'status-dot--ready'
                                  : r.status === 'failed'
                                    ? 'status-dot--error'
                                    : 'status-dot--running'
                              }`}
                              aria-hidden="true"
                            />
                            <span className="mono">{r.id}</span>
                            <span className="text-muted">
                              {rel || formatStatusLabel(r.status)}
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                ) : null}

                {activeScenarioReport ? (
                  <ReportView
                    report={activeScenarioReport}
                    scenario={selectedScenario}
                    pollError={pollErrors[activeScenarioReport.id] || ''}
                    onRetryPoll={() => setPollTick((t) => t + 1)}
                    onRerun={() => handleRunInvestigation(selectedScenario.id)}
                    rerunning={startingScenarioId === selectedScenario.id}
                    canRerun={!modelUnavailable}
                  />
                ) : investigationsLoading ? (
                  <div className="report-empty-surface no-print" aria-busy="true">
                    <Loader2 size={14} className="spin text-muted" />
                    <span className="text-muted">Checking prior investigations…</span>
                  </div>
                ) : investigationsError ? (
                  <div className="report-empty-surface no-print" role="alert">
                    <AlertCircle size={14} className="text-danger" />
                    <span>{investigationsError}</span>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => loadInvestigations()}
                    >
                      <RotateCcw size={12} />
                      <span>Retry</span>
                    </button>
                  </div>
                ) : (
                  <div className="report-empty-surface no-print">
                    <div className="report-empty-copy">
                      <span className="report-empty-title">
                        No investigation run for {selectedScenario.title}
                      </span>
                      <span className="text-muted">
                        {sourceMode === 'live'
                          ? 'Run an investigation to analyze real read-only AWS CloudWatch telemetry in WebAssembly, retrieve runbooks from S3 Vectors, and archive findings.'
                          : 'Run an investigation to record execution steps, observed evidence, runbook citations, and recommended actions. All events are simulated.'}
                      </span>
                    </div>
                  </div>
                )}
              </section>
            ) : null}
          </div>
        ) : activeTab === 'chat' ? (
          <ChatView
            scenarios={scenarios}
            sourceMode={sourceMode}
            selectedScenarioId={selectedScenarioId || ''}
            status={status}
          />
        ) : activeTab === 'topology' ? (
          <TopologyCostView
            overview={cloudOverview}
            loading={cloudOverviewLoading}
            error={cloudOverviewError}
            onRefresh={(force) => loadCloudOverview(undefined, force)}
            onInvestigateCost={handleInvestigateCost}
          />
        ) : activeTab === 'security' ? (
          <SecurityAuditView
            security={cloudSecurity}
            logs={cloudLogs}
            loading={cloudSecurityLoading}
            error={cloudSecurityError}
            onRefresh={(force) => loadCloudSecurity(undefined, force)}
          />
        ) : activeTab === 'history' ? (
          <HistoryView
            investigations={investigations}
            scenarios={allScenarios}
            scenariosById={scenariosById}
            loading={investigationsLoading}
            error={investigationsError}
            onRetry={() => loadInvestigations()}
            onRefresh={() => loadInvestigations()}
            selectedReport={selectedHistoryReport}
            onSelectReport={(id) => setHistoryReportId(id)}
            onBackToList={() => setHistoryReportId(null)}
            onOpenScenario={handleOpenScenarioFromHistory}
            pollError={
              selectedHistoryReport ? pollErrors[selectedHistoryReport.id] || '' : ''
            }
            onRetryPoll={() => setPollTick((t) => t + 1)}
            nowMs={nowMs}
          />
        ) : (
          <RunbooksView
            investigations={investigations}
            scenariosById={scenariosById}
            loading={investigationsLoading}
            onOpenReport={handleOpenReportFromRunbooks}
            onGoToInvestigations={() => setActiveTab('investigations')}
          />
        )}
      </main>
    </div>
  );
}
