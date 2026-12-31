'use client';

import { RefreshCw } from 'lucide-react';
import BrandMark from './BrandMark';

const TABS = [
  { id: 'investigations', label: 'Investigations' },
  { id: 'topology', label: 'Topology & Cost' },
  { id: 'security', label: 'Security & Audit' },
  { id: 'history', label: 'History' },
  { id: 'runbooks', label: 'Runbooks' },
  { id: 'architecture', label: 'Architecture' },
];

export default function TopChrome({
  activeTab,
  onSelectTab,
  sourceMode,
  onSelectSourceMode,
  simCount,
  liveCount,
  status,
  statusLoading,
  statusError,
  onRefreshStatus,
  historyCount,
  runbooksCount,
  activeRunningCount,
  resourceCount,
  warningCount,
}) {
  const modelLabel = status?.model || (statusLoading ? 'Checking model…' : 'Unavailable');
  const regionLabel = status?.region || (statusLoading ? '—' : 'Unknown region');

  let dotClass = 'status-dot--muted';
  let stateText = 'Checking';
  if (statusError) {
    dotClass = 'status-dot--error';
    stateText = 'API error';
  } else if (status) {
    if (status.ready) {
      dotClass = 'status-dot--ready';
      stateText = 'Ready';
    } else {
      dotClass = 'status-dot--warning';
      stateText = 'Not ready';
    }
  }

  return (
    <header className="app-header no-print">
      <div className="chrome-bar">
        <div className="chrome-inner">
          <div className="breadcrumb" aria-label="Workspace location">
            <button
              type="button"
              className="brand-button"
              onClick={() => onSelectTab('investigations')}
              title="Go to Investigations"
            >
              <BrandMark size={20} />
              <span className="brand-name">SentinelOps</span>
            </button>
            <span className="breadcrumb-sep" aria-hidden="true">/</span>
            <span className="breadcrumb-project">AWS sandbox</span>
            <span className="breadcrumb-sep" aria-hidden="true">/</span>
            <span className="breadcrumb-env">
              {sourceMode === 'live' ? 'Live AWS (read-only)' : 'Simulation'}
            </span>
          </div>

          <div className="chrome-meta" aria-live="polite">
            <div className="meta-item" title="Deployment region">
              <span className="meta-label">Region</span>
              <span className="mono meta-value">{regionLabel}</span>
            </div>

            <span className="meta-divider" aria-hidden="true" />

            <div
              className="meta-item"
              title={statusError ? statusError : `Model ${modelLabel} (${stateText})`}
            >
              <span className={`status-dot ${dotClass}`} aria-hidden="true" />
              <span className="mono meta-value meta-model">{modelLabel}</span>
              <span className="meta-state">{stateText}</span>
            </div>

            <button
              type="button"
              className="icon-button"
              onClick={onRefreshStatus}
              disabled={statusLoading}
              aria-label="Refresh model status"
              title="Refresh model status"
            >
              <RefreshCw size={13} className={statusLoading ? 'spin' : ''} />
            </button>
          </div>
        </div>
      </div>

      <nav className="tab-bar" aria-label="Primary navigation">
        <div className="tab-inner">
          <div className="tab-list" role="tablist">
            {TABS.map((tab) => {
              const isActive = activeTab === tab.id;
              const count =
                tab.id === 'history'
                  ? historyCount
                  : tab.id === 'runbooks'
                    ? runbooksCount
                    : tab.id === 'topology'
                      ? resourceCount
                      : tab.id === 'security'
                        ? warningCount
                        : null;
              return (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  aria-selected={isActive}
                  className={`tab-button ${isActive ? 'tab-button--active' : ''}`}
                  onClick={() => onSelectTab(tab.id)}
                >
                  <span>{tab.label}</span>
                  {tab.id === 'investigations' && activeRunningCount > 0 ? (
                    <span
                      className="tab-running-dot"
                      title={`${activeRunningCount} investigation running`}
                      aria-label={`${activeRunningCount} running`}
                    />
                  ) : null}
                  {typeof count === 'number' && count > 0 ? (
                    <span className="mono tab-count">{count}</span>
                  ) : null}
                </button>
              );
            })}
          </div>

          <div className="mode-switch" role="group" aria-label="Telemetry source">
            <div className="segmented">
              <button
                type="button"
                className={`segmented-btn ${sourceMode === 'simulation' ? 'segmented-btn--active' : ''}`}
                aria-pressed={sourceMode === 'simulation'}
                onClick={() => onSelectSourceMode('simulation')}
              >
                <span>Simulation</span>
                {simCount > 0 ? <span className="mono mode-count">{simCount}</span> : null}
              </button>
              <button
                type="button"
                className={`segmented-btn ${sourceMode === 'live' ? 'segmented-btn--active' : ''}`}
                aria-pressed={sourceMode === 'live'}
                onClick={() => onSelectSourceMode('live')}
              >
                <span className="status-dot status-dot--ready" aria-hidden="true" />
                <span>Live AWS</span>
                {liveCount > 0 ? <span className="mono mode-count">{liveCount}</span> : null}
              </button>
            </div>
          </div>
        </div>
      </nav>
    </header>
  );
}
