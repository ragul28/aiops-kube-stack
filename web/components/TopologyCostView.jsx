'use client';

import {
  AlertCircle,
  AlertTriangle,
  ArrowUpRight,
  Cpu,
  Database,
  DollarSign,
  HardDrive,
  Layers,
  Network,
  Package,
  RefreshCw,
  RotateCcw,
} from 'lucide-react';
import { formatTimestampUtc } from '../lib/format';

const LAYER_META = [
  { id: 'network', label: 'Network Perimeter', icon: Network },
  { id: 'control', label: 'Kubernetes Control Plane', icon: Layers },
  { id: 'compute', label: 'Hybrid Compute Pools', icon: Cpu },
  { id: 'data', label: 'RAG, Audit & State Storage', icon: Database },
  { id: 'delivery', label: 'Immutable Supply Chain', icon: Package },
];

export default function TopologyCostView({
  overview,
  loading,
  error,
  onRefresh,
  onInvestigateCost,
}) {
  if (loading && !overview) {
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

  if (error && !overview) {
    return (
      <section className="surface-panel">
        <div className="empty-block" role="alert">
          <AlertCircle size={18} className="text-danger" />
          <h2 className="empty-title">AWS resource &amp; cost map unavailable</h2>
          <p className="empty-desc">{error}</p>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => onRefresh(true)}>
            <RotateCcw size={13} />
            <span>Retry</span>
          </button>
        </div>
      </section>
    );
  }

  if (!overview) return null;

  const summary = overview.summary || {};
  const resources = Array.isArray(overview.resources) ? overview.resources : [];
  const costRows = Array.isArray(overview.cost_breakdown) ? overview.cost_breakdown : [];
  const spotByAz = Array.isArray(overview.spot_by_az) ? overview.spot_by_az : [];
  const anomalies = Array.isArray(overview.anomalies) ? overview.anomalies : [];
  const volumes = Array.isArray(overview.volumes) ? overview.volumes : [];

  const maxAzPrice = spotByAz.reduce((m, row) => Math.max(m, Number(row.price) || 0), 0) || 1;
  const gpuNode = resources.find((r) => r.layer === 'compute' && r.name.toLowerCase().includes('gpu'));

  return (
    <div className="cloud-stack">
      {/* Header Toolbar */}
      <section className="surface-panel">
        <div className="panel-head">
          <div>
            <div className="panel-kicker">
              <span className="source-badge source-badge--live">Live AWS FinOps</span>
              <span className="dot-sep" aria-hidden="true">·</span>
              <span className="mono">{overview.region}</span>
              <span className="dot-sep" aria-hidden="true">·</span>
              <span className="mono">cluster/{overview.cluster}</span>
            </div>
            <h1 className="panel-title">AWS Resource Topology &amp; Cost Intelligence</h1>
            <p className="panel-sub">
              Real-time infrastructure inventory mapped directly from AWS EC2, EKS, EBS, ECR, S3, and DynamoDB with live Spot market pricing and anomaly detection.
            </p>
          </div>
          <div className="panel-actions">
            {overview.collected_at ? (
              <span className="mono text-muted panel-ts">
                Updated {formatTimestampUtc(overview.collected_at).slice(11)}
              </span>
            ) : null}
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => onRefresh(true)}
              disabled={loading}
            >
              <RefreshCw size={13} className={loading ? 'spin' : ''} />
              <span>Refresh AWS</span>
            </button>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={() => onInvestigateCost('live-cost-runrate')}
            >
              <DollarSign size={13} />
              <span>Investigate cost anomaly</span>
            </button>
          </div>
        </div>

        {/* Top KPI Strip */}
        <div className="kpi-grid kpi-grid--4">
          <div className="kpi-card">
            <span className="kpi-label">Live hourly run-rate</span>
            <span className="mono kpi-value">${Number(summary.hourly_usd || 0).toFixed(4)}/hr</span>
            <span className="kpi-sub">Spot GPU + EKS + CPU + EBS + ECR</span>
          </div>
          <div className="kpi-card">
            <span className="kpi-label">Projected 30-day spend</span>
            <span className="mono kpi-value">
              ${Number(summary.monthly_est_usd || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
            </span>
            <span className="kpi-sub">Continuous 730h sandbox estimate</span>
          </div>
          <div className="kpi-card">
            <span className="kpi-label">Spot GPU savings</span>
            <span className="mono kpi-value text-ready">{Number(summary.spot_savings_pct || 0).toFixed(1)}%</span>
            <span className="kpi-sub mono">
              ${Number(summary.gpu_spot_hr || 0).toFixed(4)} vs ${Number(summary.gpu_ondemand_hr || 0).toFixed(3)} On-Demand
            </span>
          </div>
          <div className="kpi-card">
            <span className="kpi-label">Mapped AWS resources</span>
            <span className="mono kpi-value">{summary.resource_count ?? resources.length}</span>
            <span className="kpi-sub mono">
              {summary.ebs_total_gb || 0} GiB EBS · {summary.ecr_images || 0} ECR · {summary.report_archives || 0} S3 reports
            </span>
          </div>
        </div>
      </section>

      {/* Cost & Posture Anomalies */}
      {anomalies.length > 0 ? (
        <section className="surface-panel" aria-label="Cost and resource anomalies">
          <div className="section-bar">
            <h2 className="section-bar-title">Detected FinOps &amp; Resource Signals</h2>
            <span className="mono text-muted">{anomalies.length} active</span>
          </div>
          <div className="anomaly-list">
            {anomalies.map((item) => (
              <div key={item.id} className="anomaly-row">
                <div className="anomaly-main">
                  <div className="anomaly-title-line">
                    <AlertTriangle
                      size={14}
                      className={item.severity === 'high' ? 'text-danger' : 'text-warning'}
                    />
                    <span className="anomaly-title">{item.title}</span>
                    <span className={`pill pill--${item.severity === 'high' ? 'danger' : 'warn'}`}>
                      {item.severity}
                    </span>
                  </div>
                  <p className="anomaly-detail">{item.detail}</p>
                </div>
                {item.scenario_id ? (
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => onInvestigateCost(item.scenario_id)}
                  >
                    <span>Investigate</span>
                    <ArrowUpRight size={13} />
                  </button>
                ) : null}
              </div>
            ))}
          </div>
        </section>
      ) : null}

      {/* Visual Resource Topology Map */}
      <section className="surface-panel" aria-label="Live AWS resource map">
        <div className="section-bar">
          <h2 className="section-bar-title">Live AWS Resource Dependency Map</h2>
          <span className="text-muted section-bar-sub">Read-only discovery via EKS Pod Identity</span>
        </div>
        <div className="topo-layers">
          {LAYER_META.map((layer) => {
            const Icon = layer.icon;
            const items = resources.filter((r) => r.layer === layer.id);
            if (items.length === 0) return null;
            return (
              <div key={layer.id} className="topo-layer">
                <div className="topo-layer-head">
                  <Icon size={14} className="text-accent" />
                  <span>{layer.label}</span>
                  <span className="mono text-muted">{items.length}</span>
                </div>
                <div className="topo-cards">
                  {items.map((res) => (
                    <div key={res.id} className="topo-card">
                      <div className="topo-card-head">
                        <span className="topo-card-name">{res.name}</span>
                        <span className="status-inline">
                          <span
                            className={`status-dot ${
                              res.status === 'stopped' ? 'status-dot--warning' : 'status-dot--ready'
                            }`}
                          />
                          <span className="mono topo-status">{res.status}</span>
                        </span>
                      </div>
                      <div className="mono topo-card-id">{res.id}</div>
                      <div className="topo-card-detail">{res.detail}</div>
                      <div className="topo-card-foot">
                        <span className="mono text-muted">{res.type}</span>
                        <span className="mono topo-cost">
                          {res.hourly_usd > 0 ? `$${res.hourly_usd.toFixed(4)}/hr` : 'Included / pay-per-use'}
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* Cost Breakdown Table + Cross-AZ Spot Pricing */}
      <div className="two-col-grid">
        <section className="surface-panel" aria-label="Resource cost breakdown">
          <div className="section-bar">
            <h2 className="section-bar-title">Resource Cost Breakdown</h2>
            <span className="mono text-muted">USD · Live + Reference</span>
          </div>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Resource</th>
                  <th>Category</th>
                  <th className="col-num">Hourly</th>
                  <th className="col-num">30d Est.</th>
                </tr>
              </thead>
              <tbody>
                {costRows.map((row) => (
                  <tr key={row.id}>
                    <td>
                      <div className="table-primary">{row.resource}</div>
                      <div className="mono table-secondary">{row.detail}</div>
                    </td>
                    <td>
                      <span className="pill pill--neutral">{row.category}</span>
                    </td>
                    <td className="col-num mono">${Number(row.hourly_usd).toFixed(4)}</td>
                    <td className="col-num mono">${Number(row.monthly_usd).toFixed(2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <div className="side-stack">
          <section className="surface-panel" aria-label="Cross-AZ Spot pricing">
            <div className="section-bar">
              <h2 className="section-bar-title">Live g6e.xlarge Spot Price by AZ</h2>
              <span className="mono text-muted">{overview.region}</span>
            </div>
            <div className="spot-bars">
              {spotByAz.length === 0 ? (
                <p className="text-muted" style={{ margin: 0 }}>
                  No Spot quotes returned in the last 24h.
                </p>
              ) : (
                spotByAz.map((row) => {
                  const pct = Math.max(12, Math.round((row.price / maxAzPrice) * 100));
                  const isActiveAz = gpuNode && gpuNode.detail.includes(row.az);
                  return (
                    <div key={row.az} className="spot-row">
                      <div className="spot-row-head">
                        <span className="mono">
                          {row.az}
                          {isActiveAz ? <span className="source-badge source-badge--live" style={{ marginLeft: 8 }}>Active GPU</span> : null}
                        </span>
                        <span className="mono spot-price">${row.price.toFixed(4)}/hr</span>
                      </div>
                      <div className="spot-track">
                        <div
                          className={`spot-fill ${isActiveAz ? 'spot-fill--active' : ''}`}
                          style={{ width: `${pct}%` }}
                        />
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </section>

          <section className="surface-panel" aria-label="Attached EBS volumes">
            <div className="section-bar">
              <h2 className="section-bar-title">Attached EBS Volumes</h2>
              <span className="mono text-muted">{volumes.length} volumes</span>
            </div>
            <div className="volume-list">
              {volumes.map((v) => (
                <div key={v.id} className="volume-row">
                  <div className="volume-left">
                    <HardDrive size={14} className="text-muted" />
                    <div>
                      <div className="mono table-primary">{v.id}</div>
                      <div className="mono table-secondary">
                        {v.size_gb} GiB {v.type} · {v.az} · {v.instance_id}
                      </div>
                    </div>
                  </div>
                  <span className={`pill ${v.encrypted ? 'pill--pass' : 'pill--warn'}`}>
                    {v.encrypted ? 'Encrypted' : 'Unencrypted'}
                  </span>
                </div>
              ))}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
