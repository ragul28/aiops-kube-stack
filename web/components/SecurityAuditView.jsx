'use client';

import { useMemo, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldCheck,
  Terminal,
  X,
  XCircle,
} from 'lucide-react';
import { formatTimestampUtc } from '../lib/format';

export default function SecurityAuditView({
  security,
  logs,
  loading,
  error,
  onRefresh,
}) {
  const [streamTab, setStreamTab] = useState('cloudtrail');
  const [writeOnly, setWriteOnly] = useState(false);
  const [query, setQuery] = useState('');

  const controls = Array.isArray(security?.controls) ? security.controls : [];
  const auditEvents = Array.isArray(security?.audit_events) ? security.audit_events : [];
  const podLogs = Array.isArray(logs?.pod_logs) ? logs.pod_logs : [];
  const k8sEvents = Array.isArray(logs?.k8s_events) ? logs.k8s_events : [];

  const filteredAudit = useMemo(() => {
    const q = query.trim().toLowerCase();
    return auditEvents.filter((ev) => {
      if (writeOnly && ev.read_only) return false;
      if (!q) return true;
      const hay = `${ev.event_name} ${ev.service} ${ev.principal} ${(ev.resources || []).join(' ')}`.toLowerCase();
      return hay.includes(q);
    });
  }, [auditEvents, writeOnly, query]);

  const filteredPodLogs = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = streamTab === 'k8s-events' ? k8sEvents : podLogs;
    if (!q) return list;
    return list.filter((entry) =>
      `${entry.resource} ${entry.service || ''} ${entry.reason || ''} ${entry.message}`
        .toLowerCase()
        .includes(q)
    );
  }, [podLogs, k8sEvents, streamTab, query]);

  if (loading && !security) {
    return (
      <section className="surface-panel" aria-busy="true">
        <div className="table-skeleton">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="table-skeleton-row">
              <span className="skeleton-line skeleton-line--lg" />
              <span className="skeleton-line skeleton-line--wide" />
            </div>
          ))}
        </div>
      </section>
    );
  }

  if (error && !security) {
    return (
      <section className="surface-panel">
        <div className="empty-block" role="alert">
          <AlertCircle size={18} className="text-danger" />
          <h2 className="empty-title">Security &amp; audit posture unavailable</h2>
          <p className="empty-desc">{error}</p>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => onRefresh(true)}>
            <RotateCcw size={13} />
            <span>Retry</span>
          </button>
        </div>
      </section>
    );
  }

  const summary = security?.summary || {};

  return (
    <div className="cloud-stack">
      {/* Header & KPI Strip */}
      <section className="surface-panel">
        <div className="panel-head">
          <div>
            <div className="panel-kicker">
              <span className="source-badge source-badge--live">Live Compliance &amp; Audit</span>
              <span className="dot-sep" aria-hidden="true">·</span>
              <span className="mono">{security?.region || 'us-west-2'}</span>
              <span className="dot-sep" aria-hidden="true">·</span>
              <span>CIS AWS · SOC2 · OWASP LLM</span>
            </div>
            <h1 className="panel-title">Security, Compliance &amp; Live Audit Trail</h1>
            <p className="panel-sub">
              Continuous read-only posture checks evaluated directly against AWS S3, EKS, VPC Security Groups, EBS, ECR, Pod Identity, and Wasmtime isolation, paired with CloudTrail and live EKS pod logs.
            </p>
          </div>
          <div className="panel-actions">
            {security?.collected_at ? (
              <span className="mono text-muted panel-ts">
                Scanned {formatTimestampUtc(security.collected_at).slice(11)}
              </span>
            ) : null}
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => onRefresh(true)}
              disabled={loading}
            >
              <RefreshCw size={13} className={loading ? 'spin' : ''} />
              <span>Rescan AWS</span>
            </button>
          </div>
        </div>

        <div className="kpi-grid kpi-grid--4">
          <div className="kpi-card">
            <span className="kpi-label">Compliance score</span>
            <span className="mono kpi-value text-ready">{summary.score_pct ?? 0}%</span>
            <span className="kpi-sub">
              {summary.passed ?? 0} of {summary.total ?? 0} live controls passing
            </span>
          </div>
          <div className="kpi-card">
            <span className="kpi-label">Warnings / Hardening</span>
            <span className={`mono kpi-value ${(summary.warned || 0) > 0 ? 'text-warning' : ''}`}>
              {summary.warned ?? 0}
            </span>
            <span className="kpi-sub">{summary.failed ?? 0} critical failures</span>
          </div>
          <div className="kpi-card">
            <span className="kpi-label">CloudTrail events (12h)</span>
            <span className="mono kpi-value">{summary.audit_events ?? auditEvents.length}</span>
            <span className="kpi-sub mono">{summary.write_events ?? 0} mutating API calls</span>
          </div>
          <div className="kpi-card">
            <span className="kpi-label">Live EKS telemetry streams</span>
            <span className="mono kpi-value">{podLogs.length + k8sEvents.length}</span>
            <span className="kpi-sub mono">
              {podLogs.length} pod log lines · {k8sEvents.length} K8s events
            </span>
          </div>
        </div>
      </section>

      {/* Automated Security Controls */}
      <section className="surface-panel" aria-label="Security compliance controls">
        <div className="section-bar">
          <h2 className="section-bar-title">
            <ShieldCheck size={15} className="text-ready" />
            <span>Automated Live Security &amp; Compliance Controls</span>
          </h2>
          <span className="mono text-muted">{controls.length} evaluated</span>
        </div>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Status</th>
                <th>Control</th>
                <th>Framework</th>
                <th>Target Resource</th>
                <th>Live Evidence</th>
              </tr>
            </thead>
            <tbody>
              {controls.map((ctrl) => (
                <tr key={ctrl.id}>
                  <td>
                    <span
                      className={`pill ${
                        ctrl.status === 'pass'
                          ? 'pill--pass'
                          : ctrl.status === 'fail'
                            ? 'pill--danger'
                            : 'pill--warn'
                      }`}
                    >
                      {ctrl.status === 'pass' ? (
                        <CheckCircle2 size={11} />
                      ) : ctrl.status === 'fail' ? (
                        <XCircle size={11} />
                      ) : (
                        <AlertTriangle size={11} />
                      )}
                      <span>{ctrl.status.toUpperCase()}</span>
                    </span>
                  </td>
                  <td className="table-primary">{ctrl.title}</td>
                  <td className="mono table-secondary">{ctrl.framework}</td>
                  <td className="mono table-secondary">{ctrl.resource}</td>
                  <td className="control-detail">{ctrl.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Live Audit & Log Explorer */}
      <section className="surface-panel" aria-label="Live CloudTrail and Kubernetes log stream">
        <div className="toolbar">
          <div className="toolbar-left">
            <div className="segmented" role="group" aria-label="Log source">
              <button
                type="button"
                className={`segmented-btn ${streamTab === 'cloudtrail' ? 'segmented-btn--active' : ''}`}
                onClick={() => setStreamTab('cloudtrail')}
              >
                CloudTrail ({auditEvents.length})
              </button>
              <button
                type="button"
                className={`segmented-btn ${streamTab === 'pod-logs' ? 'segmented-btn--active' : ''}`}
                onClick={() => setStreamTab('pod-logs')}
              >
                EKS Pod Logs ({podLogs.length})
              </button>
              <button
                type="button"
                className={`segmented-btn ${streamTab === 'k8s-events' ? 'segmented-btn--active' : ''}`}
                onClick={() => setStreamTab('k8s-events')}
              >
                K8s Events ({k8sEvents.length})
              </button>
            </div>

            {streamTab === 'cloudtrail' ? (
              <button
                type="button"
                className={`btn btn-sm ${writeOnly ? 'btn-primary' : 'btn-secondary'}`}
                onClick={() => setWriteOnly((v) => !v)}
              >
                <span>Writes only ({summary.write_events ?? 0})</span>
              </button>
            ) : null}

            <div className="search-field">
              <Search size={14} className="search-icon" aria-hidden="true" />
              <input
                type="search"
                className="search-input"
                placeholder="Filter logs, principals, resources…"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                aria-label="Filter live logs"
              />
              {query ? (
                <button
                  type="button"
                  className="search-clear"
                  onClick={() => setQuery('')}
                  aria-label="Clear filter"
                >
                  <X size={12} />
                </button>
              ) : null}
            </div>
          </div>
          <div className="toolbar-right">
            <span className="mono text-muted toolbar-count">
              <Terminal size={12} style={{ marginRight: 5, verticalAlign: '-2px' }} />
              {streamTab === 'cloudtrail' ? filteredAudit.length : filteredPodLogs.length} rows
            </span>
          </div>
        </div>

        {streamTab === 'cloudtrail' ? (
          filteredAudit.length === 0 ? (
            <div className="empty-block">
              <h3 className="empty-title">No matching CloudTrail events</h3>
              <p className="empty-desc">Try clearing filters or switching off Writes only.</p>
            </div>
          ) : (
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Timestamp (UTC)</th>
                    <th>Action</th>
                    <th>Service</th>
                    <th>Principal</th>
                    <th>Access</th>
                    <th>Resources</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredAudit.map((ev, i) => (
                    <tr key={`${ev.id || ev.timestamp}-${i}`}>
                      <td className="mono table-secondary">{formatTimestampUtc(ev.timestamp)}</td>
                      <td className="mono table-primary">{ev.event_name}</td>
                      <td className="mono table-secondary">{ev.service}</td>
                      <td className="mono table-secondary">{ev.principal}</td>
                      <td>
                        <span className={`pill ${ev.read_only ? 'pill--neutral' : 'pill--warn'}`}>
                          {ev.read_only ? 'Read' : 'Write'}
                        </span>
                      </td>
                      <td className="mono table-secondary">
                        {(ev.resources || []).join(', ') || '—'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        ) : filteredPodLogs.length === 0 ? (
          <div className="empty-block">
            <h3 className="empty-title">No live Kubernetes entries captured</h3>
            <p className="empty-desc">
              Live pod logs and events stream directly from the in-cluster EKS API when running inside the sentinel namespace.
            </p>
          </div>
        ) : (
          <div className="log-console">
            {filteredPodLogs.map((entry, idx) => (
              <div key={`${entry.timestamp}-${idx}`} className="log-line">
                <span className="mono log-ts">
                  {entry.timestamp ? entry.timestamp.slice(11, 19) : '--:--:--'}
                </span>
                <span className={`pill pill--${entry.level === 'error' ? 'danger' : entry.level === 'warn' ? 'warn' : 'neutral'}`}>
                  {entry.resource}
                </span>
                <span className="mono log-msg">
                  {entry.reason ? `[${entry.reason}] ` : ''}
                  {entry.message}
                </span>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
