'use client';

import { useMemo, useState } from 'react';
import {
  AlertCircle,
  ArrowLeft,
  ArrowUpRight,
  RefreshCw,
  RotateCcw,
  Search,
  X,
} from 'lucide-react';
import ReportView from './ReportView';
import {
  formatNumber,
  formatRelativeTime,
  formatStatusLabel,
  formatTimestampUtc,
  formatValue,
  isFiniteNumber,
} from '../lib/format';

const STATUS_OPTIONS = [
  { value: 'all', label: 'All' },
  { value: 'running', label: 'Running' },
  { value: 'complete', label: 'Complete' },
  { value: 'failed', label: 'Failed' },
];

export default function HistoryView({
  investigations,
  scenarios,
  scenariosById,
  loading,
  error,
  onRetry,
  onRefresh,
  selectedReport,
  onSelectReport,
  onBackToList,
  onOpenScenario,
  pollError,
  onRetryPoll,
  nowMs,
}) {
  const [scenarioFilter, setScenarioFilter] = useState('all');
  const [sourceFilter, setSourceFilter] = useState('all');
  const [statusFilter, setStatusFilter] = useState('all');
  const [query, setQuery] = useState('');

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return investigations.filter((report) => {
      const reportSource =
        report.source === 'live' || String(report.scenario || '').startsWith('live-')
          ? 'live'
          : 'simulation';
      if (sourceFilter !== 'all' && reportSource !== sourceFilter) {
        return false;
      }
      if (scenarioFilter !== 'all' && report.scenario !== scenarioFilter) {
        return false;
      }
      if (statusFilter !== 'all' && report.status !== statusFilter) {
        return false;
      }
      if (!q) return true;
      const scenario = scenariosById.get(report.scenario);
      const haystack = [
        report.id,
        report.scenario,
        reportSource,
        scenario?.title,
        scenario?.service,
        report.model,
        report.conclusion,
        report.error,
      ]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();
      return haystack.includes(q);
    });
  }, [investigations, sourceFilter, scenarioFilter, statusFilter, query, scenariosById]);

  const hasFilters =
    sourceFilter !== 'all' || scenarioFilter !== 'all' || statusFilter !== 'all' || query.trim() !== '';

  if (selectedReport) {
    const matchedScenario = scenariosById.get(selectedReport.scenario) || null;
    return (
      <section className="history-detail-shell">
        <div className="subbar no-print">
          <button type="button" className="btn btn-secondary btn-sm" onClick={onBackToList}>
            <ArrowLeft size={13} />
            <span>All investigations</span>
          </button>
          {matchedScenario ? (
            <button
              type="button"
              className="btn-link"
              onClick={() => onOpenScenario(matchedScenario.id)}
            >
              <span>Inspect {matchedScenario.title} telemetry</span>
              <ArrowUpRight size={13} />
            </button>
          ) : null}
        </div>

        <ReportView
          report={selectedReport}
          scenario={matchedScenario}
          pollError={pollError}
          onRetryPoll={onRetryPoll}
        />
      </section>
    );
  }

  return (
    <section className="surface-panel" aria-label="Investigation history">
      <div className="toolbar">
        <div className="toolbar-left">
          <div className="search-field">
            <Search size={14} className="search-icon" aria-hidden="true" />
            <input
              type="search"
              className="search-input"
              placeholder="Filter by ID, scenario, model, or finding…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              aria-label="Search investigations"
            />
            {query ? (
              <button
                type="button"
                className="search-clear"
                onClick={() => setQuery('')}
                aria-label="Clear search"
              >
                <X size={12} />
              </button>
            ) : null}
          </div>

          <select
            className="select-input"
            value={sourceFilter}
            onChange={(e) => setSourceFilter(e.target.value)}
            aria-label="Filter by source"
          >
            <option value="all">All sources</option>
            <option value="simulation">Simulation</option>
            <option value="live">Live AWS</option>
          </select>

          <select
            className="select-input"
            value={scenarioFilter}
            onChange={(e) => setScenarioFilter(e.target.value)}
            aria-label="Filter by scenario"
          >
            <option value="all">All scenarios</option>
            {scenarios.map((s) => (
              <option key={s.id} value={s.id}>
                {s.title || s.id}
              </option>
            ))}
          </select>

          <div className="segmented" role="group" aria-label="Filter by status">
            {STATUS_OPTIONS.map((opt) => (
              <button
                key={opt.value}
                type="button"
                className={`segmented-btn ${statusFilter === opt.value ? 'segmented-btn--active' : ''}`}
                onClick={() => setStatusFilter(opt.value)}
                aria-pressed={statusFilter === opt.value}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>

        <div className="toolbar-right">
          <span className="mono text-muted toolbar-count">
            {filtered.length} of {investigations.length}
          </span>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={onRefresh}
            disabled={loading}
          >
            <RefreshCw size={13} className={loading ? 'spin' : ''} />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      {loading && investigations.length === 0 ? (
        <div className="table-skeleton" aria-busy="true" aria-label="Loading history">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="table-skeleton-row">
              <span className="skeleton-line skeleton-line--id" />
              <span className="skeleton-line skeleton-line--title" />
              <span className="skeleton-line skeleton-line--sub" />
            </div>
          ))}
        </div>
      ) : error && investigations.length === 0 ? (
        <div className="empty-block" role="alert">
          <AlertCircle size={18} className="text-danger" />
          <h3 className="empty-title">Unable to load investigation history</h3>
          <p className="empty-desc">{error}</p>
          <button type="button" className="btn btn-secondary btn-sm" onClick={onRetry}>
            <RotateCcw size={13} />
            <span>Retry</span>
          </button>
        </div>
      ) : investigations.length === 0 ? (
        <div className="empty-block">
          <h3 className="empty-title">No investigations recorded yet</h3>
          <p className="empty-desc">
            Run an investigation from the Investigations tab to inspect telemetry, timeline steps,
            evidence, and cited runbooks.
          </p>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={() => onOpenScenario(scenarios[0]?.id || null)}
          >
            <span>Go to Investigations</span>
          </button>
        </div>
      ) : filtered.length === 0 ? (
        <div className="empty-block">
          <h3 className="empty-title">No matching investigations</h3>
          <p className="empty-desc">
            No reports match the current search or status filters.
          </p>
          {hasFilters ? (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => {
                setSourceFilter('all');
                setScenarioFilter('all');
                setStatusFilter('all');
                setQuery('');
              }}
            >
              <span>Clear filters</span>
            </button>
          ) : null}
        </div>
      ) : (
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Investigation</th>
                <th>Scenario</th>
                <th>Status</th>
                <th className="col-num">Peak</th>
                <th className="col-num">Breaches</th>
                <th className="col-hide-sm">Model</th>
                <th className="col-num">Created</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((report) => {
                const scenario = scenariosById.get(report.scenario);
                const status = report.status || 'running';
                const dotClass =
                  status === 'complete'
                    ? 'status-dot--ready'
                    : status === 'failed'
                      ? 'status-dot--error'
                      : 'status-dot--running';
                const rel = formatRelativeTime(report.created, nowMs);

                return (
                  <tr
                    key={report.id}
                    tabIndex={0}
                    className="data-table-row"
                    onClick={() => onSelectReport(report.id)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        onSelectReport(report.id);
                      }
                    }}
                  >
                    <td>
                      <div className="mono table-id">{report.id}</div>
                      {report.conclusion ? (
                        <div className="table-excerpt">{report.conclusion}</div>
                      ) : report.error ? (
                        <div className="table-excerpt text-danger">{report.error}</div>
                      ) : null}
                    </td>
                    <td>
                      <div className="table-primary-row">
                        <span className="table-primary">{scenario?.title || report.scenario || '—'}</span>
                        {report.source === 'live' || String(report.scenario || '').startsWith('live-') ? (
                          <span className="source-badge source-badge--live">Live AWS</span>
                        ) : null}
                      </div>
                      {scenario?.service ? (
                        <div className="mono table-secondary">{scenario.service}</div>
                      ) : null}
                    </td>
                    <td>
                      <span className="status-inline">
                        <span className={`status-dot ${dotClass}`} aria-hidden="true" />
                        <span>{formatStatusLabel(status)}</span>
                      </span>
                    </td>
                    <td className="col-num mono">
                      {isFiniteNumber(report.analysis?.peak)
                        ? formatValue(report.analysis.peak, scenario?.unit)
                        : '—'}
                    </td>
                    <td className="col-num mono">
                      {isFiniteNumber(report.analysis?.breaches)
                        ? formatNumber(report.analysis.breaches, 0)
                        : '—'}
                    </td>
                    <td className="col-hide-sm mono table-secondary">
                      {report.model || '—'}
                    </td>
                    <td className="col-num">
                      <div className="mono table-time" title={formatTimestampUtc(report.created)}>
                        {rel || formatTimestampUtc(report.created)}
                      </div>
                      {rel ? (
                        <div className="mono table-secondary">
                          {formatTimestampUtc(report.created).slice(0, 16)}
                        </div>
                      ) : null}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
