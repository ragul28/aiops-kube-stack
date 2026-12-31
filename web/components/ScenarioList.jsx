'use client';

import { AlertCircle, RotateCcw } from 'lucide-react';
import Sparkline from './Sparkline';
import { computeSeriesStats, formatValue, normalizeSeverity } from '../lib/format';

export default function ScenarioList({
  scenarios,
  selectedId,
  onSelect,
  loading,
  error,
  onRetry,
  runningScenarioIds,
}) {
  const handleKeyDown = (e, index) => {
    if (!Array.isArray(scenarios) || scenarios.length === 0) return;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      const next = scenarios[(index + 1) % scenarios.length];
      if (next) onSelect(next.id);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      const prev = scenarios[(index - 1 + scenarios.length) % scenarios.length];
      if (prev) onSelect(prev.id);
    }
  };

  return (
    <aside className="scenario-pane no-print" aria-label="Incident scenarios">
      <div className="pane-header">
        <span className="pane-title">Scenarios</span>
        {!loading && !error ? (
          <span className="mono pane-count">{scenarios.length}</span>
        ) : null}
      </div>

      {loading ? (
        <div className="scenario-skeleton-list" aria-busy="true" aria-label="Loading scenarios">
          {[0, 1, 2, 3, 4].map((row) => (
            <div key={row} className="scenario-skeleton-row">
              <div className="skeleton-col">
                <span className="skeleton-line skeleton-line--title" />
                <span className="skeleton-line skeleton-line--sub" />
              </div>
              <span className="skeleton-spark" />
            </div>
          ))}
        </div>
      ) : error ? (
        <div className="inline-state" role="alert">
          <div className="inline-state-head">
            <AlertCircle size={15} className="text-danger" />
            <span>Failed to load scenarios</span>
          </div>
          <p className="inline-state-text">{error}</p>
          <button type="button" className="btn btn-secondary btn-sm" onClick={onRetry}>
            <RotateCcw size={13} />
            <span>Retry</span>
          </button>
        </div>
      ) : scenarios.length === 0 ? (
        <div className="inline-state">
          <p className="inline-state-text">No scenarios were returned by /api/scenarios.</p>
          <button type="button" className="btn btn-secondary btn-sm" onClick={onRetry}>
            <RotateCcw size={13} />
            <span>Reload</span>
          </button>
        </div>
      ) : (
        <ul className="scenario-list" role="listbox" aria-label="Select scenario">
          {scenarios.map((scenario, idx) => {
            const isSelected = scenario.id === selectedId;
            const sev = normalizeSeverity(scenario.severity);
            const stats = computeSeriesStats(scenario.series, scenario.threshold);
            const isRunning = runningScenarioIds.has(scenario.id);

            return (
              <li key={scenario.id} role="option" aria-selected={isSelected}>
                <button
                  type="button"
                  className={`scenario-row ${isSelected ? 'scenario-row--selected' : ''}`}
                  onClick={() => onSelect(scenario.id)}
                  onKeyDown={(e) => handleKeyDown(e, idx)}
                >
                  <div className="scenario-row-main">
                    <div className="scenario-row-title-line">
                      <span
                        className={`sev-dot sev-dot--${sev.tone}`}
                        title={`Severity: ${sev.label}`}
                        aria-hidden="true"
                      />
                      <span className="scenario-row-title">{scenario.title || scenario.id}</span>
                      {isRunning ? (
                        <span
                          className="row-running-dot"
                          title="Investigation in progress"
                          aria-label="Investigation running"
                        />
                      ) : null}
                    </div>
                    <div className="scenario-row-sub">
                      <span className="mono">{scenario.service || scenario.id}</span>
                      <span className="dot-sep" aria-hidden="true">·</span>
                      <span>{sev.label}</span>
                    </div>
                  </div>

                  <div className="scenario-row-telemetry">
                    <Sparkline
                      series={scenario.series}
                      threshold={scenario.threshold}
                      selected={isSelected}
                    />
                    <span className="mono scenario-row-val">
                      {formatValue(stats.current, scenario.unit)}
                    </span>
                  </div>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </aside>
  );
}
