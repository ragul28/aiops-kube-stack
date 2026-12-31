'use client';

import { useState } from 'react';
import {
  AlertCircle,
  Check,
  Copy,
  Download,
  Loader2,
  Printer,
  RotateCcw,
} from 'lucide-react';
import {
  downloadReportJson,
  formatMetricLabel,
  formatNumber,
  formatScore,
  formatStatusLabel,
  formatStepOffset,
  formatTimestampUtc,
  formatTimeUtc,
  formatValue,
  isFiniteNumber,
} from '../lib/format';

export default function ReportView({
  report,
  scenario,
  pollError,
  onRetryPoll,
  onRerun,
  rerunning = false,
  canRerun = true,
}) {
  const [copiedId, setCopiedId] = useState(false);
  const [copiedActions, setCopiedActions] = useState(false);

  if (!report) return null;

  const status = report.status || 'running';
  const isRunning = status === 'running';
  const isFailed = status === 'failed';

  const steps = Array.isArray(report.steps) ? report.steps : [];
  const evidence = Array.isArray(report.evidence) ? report.evidence : [];
  const citations = Array.isArray(report.citations) ? report.citations : [];
  const actions = Array.isArray(report.actions) ? report.actions.filter(Boolean) : [];
  const analysis = report.analysis && typeof report.analysis === 'object' ? report.analysis : null;
  const diagnostic = report.diagnostic && typeof report.diagnostic === 'object' ? report.diagnostic : null;

  const hasAnalysis =
    analysis &&
    (isFiniteNumber(analysis.peak) ||
      isFiniteNumber(analysis.mean) ||
      isFiniteNumber(analysis.breaches));

  const unit = scenario?.unit || '';
  const metricLabel = scenario?.metric ? formatMetricLabel(scenario.metric) : 'Telemetry';
  const scenarioTitle = scenario?.title || report.scenario || 'Unknown scenario';
  const scenarioService = scenario?.service || '';
  const startAt = steps[0]?.at || report.created || '';

  const copyText = async (text, onSuccess) => {
    try {
      if (navigator?.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
        onSuccess();
      }
    } catch {
      // Ignore clipboard permission errors silently
    }
  };

  const handleCopyId = () => {
    copyText(String(report.id || ''), () => {
      setCopiedId(true);
      setTimeout(() => setCopiedId(false), 1600);
    });
  };

  const handleCopyActions = () => {
    const formatted = actions.map((item, idx) => `${idx + 1}. ${item}`).join('\n');
    copyText(formatted, () => {
      setCopiedActions(true);
      setTimeout(() => setCopiedActions(false), 1600);
    });
  };

  const handlePrint = () => {
    if (typeof window !== 'undefined') {
      window.print();
    }
  };

  let statusDotClass = 'status-dot--muted';
  if (status === 'complete') statusDotClass = 'status-dot--ready';
  else if (status === 'running') statusDotClass = 'status-dot--running';
  else if (status === 'failed') statusDotClass = 'status-dot--error';

  return (
    <article className="report-surface" aria-label={`Investigation report ${report.id}`}>
      {/* Report Header */}
      <header className="report-header">
        <div className="report-header-main">
          <div className="report-title-row">
            <h2 className="report-title">Investigation report</h2>
            <span className="report-status" aria-live="polite">
              <span className={`status-dot ${statusDotClass}`} aria-hidden="true" />
              <span>{formatStatusLabel(status)}</span>
              {isRunning ? <Loader2 size={12} className="spin text-muted" aria-hidden="true" /> : null}
            </span>
          </div>

          <div className="report-meta-row">
            <button
              type="button"
              className="mono report-id-btn"
              onClick={handleCopyId}
              title="Copy investigation ID"
            >
              <span>{report.id}</span>
              {copiedId ? (
                <Check size={12} className="text-ready no-print" />
              ) : (
                <Copy size={12} className="text-muted no-print" />
              )}
            </button>
            <span className="dot-sep" aria-hidden="true">·</span>
            <span>{scenarioTitle}</span>
            {scenarioService ? (
              <>
                <span className="dot-sep" aria-hidden="true">·</span>
                <span className="mono">{scenarioService}</span>
              </>
            ) : null}
            {report.created ? (
              <>
                <span className="dot-sep" aria-hidden="true">·</span>
                <time className="mono" dateTime={report.created}>
                  {formatTimestampUtc(report.created)}
                </time>
              </>
            ) : null}
            {report.model ? (
              <>
                <span className="dot-sep" aria-hidden="true">·</span>
                <span className="mono">{report.model}</span>
              </>
            ) : null}
            <span className="dot-sep" aria-hidden="true">·</span>
            <span className={report.source === 'live' || String(report.scenario || '').startsWith('live-') ? 'source-badge source-badge--live' : 'text-muted'}>
              {report.source === 'live' || String(report.scenario || '').startsWith('live-')
                ? 'Live AWS telemetry'
                : 'Simulated event'}
            </span>
          </div>
        </div>

        <div className="report-actions-bar no-print">
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => downloadReportJson(report)}
          >
            <Download size={13} />
            <span>JSON</span>
          </button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={handlePrint}>
            <Printer size={13} />
            <span>Print</span>
          </button>
        </div>
      </header>

      {/* Poll warning if transient network error while running */}
      {pollError ? (
        <div className="report-banner report-banner--warn no-print" role="alert">
          <div className="report-banner-body">
            <AlertCircle size={14} />
            <span>Live update interrupted: {pollError}</span>
          </div>
          {onRetryPoll ? (
            <button type="button" className="btn btn-secondary btn-sm" onClick={onRetryPoll}>
              <RotateCcw size={12} />
              <span>Retry</span>
            </button>
          ) : null}
        </div>
      ) : null}

      {/* Failure error block */}
      {isFailed ? (
        <div className="report-banner report-banner--error" role="alert">
          <div className="report-banner-body">
            <AlertCircle size={15} />
            <div>
              <div className="report-banner-title">Investigation failed</div>
              <div className="report-banner-detail">
                {report.error || 'The backend reported a failure without an error message.'}
              </div>
            </div>
          </div>
          {onRerun ? (
            <button
              type="button"
              className="btn btn-secondary btn-sm no-print"
              onClick={onRerun}
              disabled={rerunning || !canRerun}
            >
              <RotateCcw size={12} />
              <span>Run again</span>
            </button>
          ) : null}
        </div>
      ) : null}

      {/* Conclusion */}
      {report.conclusion ? (
        <section className="report-section">
          <h3 className="report-section-title">Conclusion</h3>
          <p className="report-prose">{report.conclusion}</p>
        </section>
      ) : isRunning ? (
        <section className="report-section">
          <h3 className="report-section-title">Conclusion</h3>
          <p className="report-pending">
            <Loader2 size={13} className="spin" aria-hidden="true" />
            <span>Collecting telemetry, matching runbooks, and compiling findings…</span>
          </p>
        </section>
      ) : null}

      {/* Analysis metrics strip */}
      {hasAnalysis ? (
        <section className="report-section">
          <div className="report-section-head">
            <h3 className="report-section-title">Analysis</h3>
            <span className="text-muted report-section-sub">{metricLabel}</span>
          </div>
          <div className="metric-strip metric-strip--3">
            <div className="metric-cell">
              <span className="metric-label">Peak</span>
              <span className="mono metric-value">
                {isFiniteNumber(analysis.peak) ? formatValue(analysis.peak, unit) : '—'}
              </span>
            </div>
            <div className="metric-cell">
              <span className="metric-label">Mean</span>
              <span className="mono metric-value">
                {isFiniteNumber(analysis.mean) ? formatValue(analysis.mean, unit) : '—'}
              </span>
            </div>
            <div className="metric-cell">
              <span className="metric-label">Threshold breaches</span>
              <span
                className={`mono metric-value ${
                  isFiniteNumber(analysis.breaches) && analysis.breaches > 0 ? 'text-danger' : ''
                }`}
              >
                {isFiniteNumber(analysis.breaches) ? formatNumber(analysis.breaches, 0) : '—'}
              </span>
            </div>
          </div>
        </section>
      ) : null}

      {/* Extended Isolated Diagnostic (gVisor Sandbox) */}
      {diagnostic ? (
        <section className="report-section" aria-label="Isolated diagnostic">
          <div className="report-section-head">
            <h3 className="report-section-title">Isolated diagnostic</h3>
            <span className="mono text-muted report-section-sub">
              {diagnostic.question || diagnostic.kind} · {diagnostic.status}
              {diagnostic.reason_code && diagnostic.reason_code !== 'ok' ? ` (${diagnostic.reason_code})` : ''}
            </span>
          </div>
          <div className="metric-strip metric-strip--3">
            <div className="metric-cell">
              <span className="metric-label">Verification status</span>
              <span
                className={`mono metric-value ${
                  diagnostic.status === 'verified'
                    ? ''
                    : diagnostic.status === 'skipped'
                      ? 'text-muted'
                      : 'text-danger'
                }`}
              >
                {diagnostic.status}
              </span>
            </div>
            <div className="metric-cell">
              <span className="metric-label">Execution / Overhead</span>
              <span className="mono metric-value">
                {`${Number(diagnostic.duration_ms || 0)}ms / ${Number(diagnostic.overhead_ms || 0)}ms`}
              </span>
            </div>
            <div className="metric-cell">
              <span className="metric-label">Cleanup &amp; Policy</span>
              <span className="mono metric-value">
                {`${diagnostic.cleanup_status || 'none'} · ${diagnostic.policy_version || ''}`}
              </span>
            </div>
          </div>
          {diagnostic.status === 'verified' && diagnostic.verified_result ? (
            <div className="report-prose" style={{ marginTop: 10 }}>
              {diagnostic.verified_result.kind === 'sustained_breach' ? (
                <span className="mono">
                  {`Verified sustained breach: ${diagnostic.verified_result.breaches} breaches, longest run ${diagnostic.verified_result.longest_run}` +
                    (diagnostic.verified_result.start_index !== null && diagnostic.verified_result.start_index !== undefined
                      ? ` (indices ${diagnostic.verified_result.start_index}–${diagnostic.verified_result.end_index})`
                      : '')}
                </span>
              ) : (
                <span className="mono">
                  {`Verified event counts (${diagnostic.verified_result.total_events} total): ` +
                    Object.entries(diagnostic.verified_result.counts || {})
                      .map(([k, v]) => `${k}=${v}`)
                      .join(', ')}
                </span>
              )}
            </div>
          ) : (
            <p className="report-prose text-muted" style={{ marginTop: 10 }}>
              {`Extended diagnostic did not verify (${diagnostic.status}: ${diagnostic.reason_code || 'unavailable'}). Baseline analysis and report were preserved.`}
            </p>
          )}
        </section>
      ) : null}

      {/* Recommended Actions */}
      {actions.length > 0 ? (
        <section className="report-section">
          <div className="report-section-head">
            <h3 className="report-section-title">Recommended actions</h3>
            <div className="report-section-tools no-print">
              <span className="text-muted report-section-sub">Advisory only</span>
              <button
                type="button"
                className="btn-link"
                onClick={handleCopyActions}
              >
                {copiedActions ? 'Copied' : 'Copy list'}
              </button>
            </div>
          </div>
          <ol className="actions-list">
            {actions.map((action, idx) => (
              <li key={idx} className="actions-item">
                <span className="mono actions-index">{String(idx + 1).padStart(2, '0')}</span>
                <span className="actions-text">{action}</span>
              </li>
            ))}
          </ol>
        </section>
      ) : null}

      {/* Execution Timeline */}
      {(steps.length > 0 || isRunning) ? (
        <section className="report-section">
          <div className="report-section-head">
            <h3 className="report-section-title">Timeline</h3>
            <span className="mono text-muted report-section-sub">
              {steps.length} {steps.length === 1 ? 'step' : 'steps'}
            </span>
          </div>
          <ol className="timeline">
            {steps.map((step, idx) => {
              const offset = formatStepOffset(step?.at, startAt);
              return (
                <li key={`${step?.at || idx}-${idx}`} className="timeline-item">
                  <div className="timeline-time mono">
                    <span>{formatTimeUtc(step?.at)}</span>
                    {offset && idx > 0 ? (
                      <span className="timeline-offset">{offset}</span>
                    ) : null}
                  </div>
                  <div className="timeline-rail" aria-hidden="true">
                    <span className="timeline-node" />
                  </div>
                  <div className="timeline-body">
                    <div className="timeline-label">{step?.label || `Step ${idx + 1}`}</div>
                    {step?.detail ? <p className="timeline-detail">{step.detail}</p> : null}
                  </div>
                </li>
              );
            })}
            {isRunning ? (
              <li className="timeline-item timeline-item--pending">
                <div className="timeline-time mono">Now</div>
                <div className="timeline-rail" aria-hidden="true">
                  <span className="timeline-node timeline-node--active" />
                </div>
                <div className="timeline-body">
                  <div className="timeline-label text-muted">Awaiting next step…</div>
                </div>
              </li>
            ) : null}
          </ol>
        </section>
      ) : null}

      {/* Observed Evidence */}
      {evidence.length > 0 ? (
        <section className="report-section">
          <div className="report-section-head">
            <h3 className="report-section-title">Observed evidence</h3>
            <span className="mono text-muted report-section-sub">{evidence.length}</span>
          </div>
          <div className="evidence-list">
            {evidence.map((item, idx) => (
              <div key={item?.id || idx} className="evidence-row">
                <div className="evidence-meta">
                  {item?.source ? <span className="evidence-source">{item.source}</span> : null}
                  {item?.id ? <span className="mono evidence-id">{item.id}</span> : null}
                </div>
                <p className="evidence-text">{item?.text || ''}</p>
              </div>
            ))}
          </div>
        </section>
      ) : null}

      {/* Cited Runbooks */}
      {citations.length > 0 ? (
        <section className="report-section">
          <div className="report-section-head">
            <h3 className="report-section-title">Cited runbooks</h3>
            <span className="mono text-muted report-section-sub">{citations.length}</span>
          </div>
          <div className="citations-list">
            {citations.map((cite, idx) => (
              <div key={`${cite?.id || 'cite'}-${idx}`} className="citation-row">
                <div className="citation-head">
                  <div className="citation-title-group">
                    <span className="citation-title">{cite?.title || cite?.id || 'Untitled runbook'}</span>
                    {cite?.id ? <span className="mono citation-id">{cite.id}</span> : null}
                  </div>
                  {isFiniteNumber(cite?.score) ? (
                    <span
                      className="mono citation-score"
                      title={`Relevance score: ${cite.score}`}
                    >
                      Match {formatScore(cite.score)}
                    </span>
                  ) : null}
                </div>
                {cite?.text ? <p className="citation-text">{cite.text}</p> : null}
              </div>
            ))}
          </div>
        </section>
      ) : null}
    </article>
  );
}
