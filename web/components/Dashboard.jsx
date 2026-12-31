'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AlertCircle, Loader2, Play, RotateCcw } from 'lucide-react';
import {
  createInvestigation,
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

  // API status
  const [status, setStatus] = useState(null);
  const [statusLoading, setStatusLoading] = useState(true);
  const [statusError, setStatusError] = useState('');

  // Scenarios
  const [scenarios, setScenarios] = useState([]);
  const [scenariosLoading, setScenariosLoading] = useState(true);
  const [scenariosError, setScenariosError] = useState('');
  const [selectedScenarioId, setSelectedScenarioId] = useState(null);

  // Investigations history
  const [investigations, setInvestigations] = useState([]);
  const [investigationsLoading, setInvestigationsLoading] = useState(true);
  const [investigationsError, setInvestigationsError] = useState('');

  // Active investigation selection per view
  const [activeReportByScenario, setActiveReportByScenario] = useState({});
  const [historyReportId, setHistoryReportId] = useState(null);

  // Submission & polling states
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

  const loadScenarios = useCallback(async (signal) => {
    setScenariosLoading(true);
    try {
      const data = await fetchScenarios(signal);
      if (!mountedRef.current) return;
      setScenarios(data);
      setScenariosError('');
      setSelectedScenarioId((prev) => {
        if (prev && data.some((s) => s.id === prev)) return prev;
        return data[0]?.id ?? null;
      });
    } catch (err) {
      if (err?.name === 'AbortError' || !mountedRef.current) return;
      setScenariosError(err?.message || 'Failed to load scenarios.');
    } finally {
      if (mountedRef.current) setScenariosLoading(false);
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

  // Initial parallel load
  useEffect(() => {
    const controller = new AbortController();
    loadStatus(controller.signal);
    loadScenarios(controller.signal);
    loadInvestigations(controller.signal);
    return () => controller.abort();
  }, [loadStatus, loadScenarios, loadInvestigations]);

  // Periodic model readiness polling (faster when not ready)
  useEffect(() => {
    const intervalMs = status && !status.ready ? 5000 : 20000;
    const timer = setInterval(() => {
      loadStatus();
    }, intervalMs);
    return () => clearInterval(timer);
  }, [status, loadStatus]);

  const scenariosById = useMemo(() => {
    const map = new Map();
    for (const s of scenarios) {
      if (s?.id) map.set(s.id, s);
    }
    return map;
  }, [scenarios]);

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
        const created = await createInvestigation(scenarioId);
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
    [startingScenarioId]
  );

  const handleSelectScenario = (id) => {
    setSelectedScenarioId(id);
    setStartError('');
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
      setSelectedScenarioId(scenarioId);
    }
    setHistoryReportId(null);
    setActiveTab('investigations');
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
        status={status}
        statusLoading={statusLoading}
        statusError={statusError}
        onRefreshStatus={() => loadStatus()}
        historyCount={investigations.length}
        runbooksCount={citedRunbooksCount}
        activeRunningCount={runningReports.length}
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
                onRetry={() => loadScenarios()}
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
                    <h2 className="empty-title">Scenario telemetry unavailable</h2>
                    <p className="empty-desc">{scenariosError}</p>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => loadScenarios()}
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
                        <button
                          type="button"
                          className="btn btn-primary"
                          onClick={() => handleRunInvestigation(selectedScenario.id)}
                          disabled={!canStartInvestigation}
                          title={
                            modelUnavailable
                              ? 'Model is not ready yet. Refresh status or wait for readiness.'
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
                        Run an investigation to record execution steps, observed evidence,
                        runbook citations, and recommended actions. All events are simulated.
                      </span>
                    </div>
                  </div>
                )}
              </section>
            ) : null}
          </div>
        ) : activeTab === 'history' ? (
          <HistoryView
            investigations={investigations}
            scenarios={scenarios}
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
