const ACRONYM_MAP = {
  p99: 'P99',
  p95: 'P95',
  p90: 'P90',
  p50: 'P50',
  api: 'API',
  http: 'HTTP',
  https: 'HTTPS',
  '5xx': '5xx',
  '4xx': '4xx',
  cpu: 'CPU',
  gpu: 'GPU',
  ram: 'RAM',
  mem: 'Memory',
  io: 'I/O',
  iops: 'IOPS',
  db: 'DB',
  sql: 'SQL',
  sla: 'SLA',
  slo: 'SLO',
  rps: 'RPS',
  qps: 'QPS',
  oom: 'OOM',
  dns: 'DNS',
  tls: 'TLS',
  gb: 'GB',
  mb: 'MB',
  kb: 'KB',
  ms: 'ms',
  usd: 'USD',
  vm: 'VM',
  pod: 'Pod',
  pods: 'Pods',
  gcp: 'GCP',
  aws: 'AWS',
  cdn: 'CDN',
  ttl: 'TTL',
  wal: 'WAL',
};

const TRAILING_UNIT_TOKENS = new Set(['ms', 'sec', 'secs', 'seconds', 'pct', 'percent', 'usd', 'gb', 'mb']);

export function formatMetricLabel(metric) {
  if (!metric || typeof metric !== 'string') return 'Metric';

  const trimmed = metric.trim();
  if (!trimmed) return 'Metric';

  // Split snake_case, kebab-case, dot.case, and camelCase
  const rawTokens = trimmed
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .replace(/[._/-]+/g, ' ')
    .split(/\s+/)
    .filter(Boolean);

  if (rawTokens.length === 0) return trimmed;

  // Drop redundant trailing unit token when the metric has descriptive words before it
  const tokens =
    rawTokens.length > 1 && TRAILING_UNIT_TOKENS.has(rawTokens[rawTokens.length - 1].toLowerCase())
      ? rawTokens.slice(0, -1)
      : rawTokens;

  return tokens
    .map((token, idx) => {
      const lower = token.toLowerCase();
      if (ACRONYM_MAP[lower]) {
        return ACRONYM_MAP[lower];
      }
      if (idx === 0) {
        return lower.charAt(0).toUpperCase() + lower.slice(1);
      }
      return lower;
    })
    .join(' ');
}

export function isFiniteNumber(value) {
  return typeof value === 'number' && Number.isFinite(value);
}

export function formatNumber(value, maxDecimals = 2) {
  if (!isFiniteNumber(value)) return '—';
  const abs = Math.abs(value);
  let decimals = maxDecimals;
  if (Number.isInteger(value)) {
    decimals = 0;
  } else if (abs >= 1000) {
    decimals = Math.min(1, maxDecimals);
  } else if (abs >= 100) {
    decimals = Math.min(1, maxDecimals);
  }
  return value.toLocaleString('en-US', {
    minimumFractionDigits: 0,
    maximumFractionDigits: decimals,
  });
}

export function formatValue(value, unit = '') {
  if (!isFiniteNumber(value)) return '—';
  const cleanUnit = typeof unit === 'string' ? unit.trim() : '';

  if (!cleanUnit) {
    return formatNumber(value);
  }

  if (cleanUnit === '$' || cleanUnit === 'USD' || cleanUnit === '$/hr' || cleanUnit === '$/h' || cleanUnit === '$/day') {
    const formatted = value.toLocaleString('en-US', {
      minimumFractionDigits: value < 100 && !Number.isInteger(value) ? 2 : 0,
      maximumFractionDigits: 2,
    });
    if (cleanUnit === '$' || cleanUnit === 'USD') {
      return `$${formatted}`;
    }
    const suffix = cleanUnit.slice(1);
    return `$${formatted}${suffix}`;
  }

  if (cleanUnit === '%') {
    return `${formatNumber(value, 2)}%`;
  }

  return `${formatNumber(value, 2)} ${cleanUnit}`;
}

export function formatDelta(value, threshold, unit = '') {
  if (!isFiniteNumber(value) || !isFiniteNumber(threshold)) return null;
  const diff = value - threshold;
  const sign = diff > 0 ? '+' : diff < 0 ? '−' : '';
  return {
    diff,
    exceeds: diff > 0,
    label: `${sign}${formatValue(Math.abs(diff), unit)}`,
  };
}

export function computeSeriesStats(series, threshold) {
  const valid = Array.isArray(series) ? series.filter(isFiniteNumber) : [];
  if (valid.length === 0) {
    return {
      count: 0,
      current: null,
      peak: null,
      min: null,
      mean: null,
      breaches: 0,
    };
  }

  let peak = valid[0];
  let min = valid[0];
  let sum = 0;
  let breaches = 0;
  const hasThreshold = isFiniteNumber(threshold);

  for (let i = 0; i < valid.length; i += 1) {
    const v = valid[i];
    if (v > peak) peak = v;
    if (v < min) min = v;
    sum += v;
    if (hasThreshold && v > threshold) {
      breaches += 1;
    }
  }

  return {
    count: valid.length,
    current: valid[valid.length - 1],
    peak,
    min,
    mean: sum / valid.length,
    breaches,
  };
}

export function normalizeSeverity(severity) {
  const raw = typeof severity === 'string' ? severity.trim() : '';
  const lower = raw.toLowerCase();

  if (lower === 'critical' || lower === 'sev1' || lower === 'p1' || lower === 'high') {
    return {
      tone: 'critical',
      label: raw ? raw.charAt(0).toUpperCase() + raw.slice(1).toLowerCase() : 'High',
    };
  }
  if (lower === 'warning' || lower === 'warn' || lower === 'sev2' || lower === 'p2' || lower === 'medium' || lower === 'elevated') {
    return {
      tone: 'warning',
      label: raw ? raw.charAt(0).toUpperCase() + raw.slice(1).toLowerCase() : 'Medium',
    };
  }
  return {
    tone: 'neutral',
    label: raw ? raw.charAt(0).toUpperCase() + raw.slice(1).toLowerCase() : 'Normal',
  };
}

export function formatTimestampUtc(isoString) {
  if (!isoString || typeof isoString !== 'string') return '—';
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return isoString;

  const year = date.getUTCFullYear();
  const month = String(date.getUTCMonth() + 1).padStart(2, '0');
  const day = String(date.getUTCDate()).padStart(2, '0');
  const hours = String(date.getUTCHours()).padStart(2, '0');
  const mins = String(date.getUTCMinutes()).padStart(2, '0');
  const secs = String(date.getUTCSeconds()).padStart(2, '0');
  return `${year}-${month}-${day} ${hours}:${mins}:${secs} UTC`;
}

export function formatTimeUtc(isoString) {
  if (!isoString || typeof isoString !== 'string') return '—';
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return isoString;

  const hours = String(date.getUTCHours()).padStart(2, '0');
  const mins = String(date.getUTCMinutes()).padStart(2, '0');
  const secs = String(date.getUTCSeconds()).padStart(2, '0');
  return `${hours}:${mins}:${secs}`;
}

export function formatRelativeTime(isoString, nowMs) {
  if (!isoString || typeof isoString !== 'string' || !isFiniteNumber(nowMs)) return '';
  const ts = Date.parse(isoString);
  if (Number.isNaN(ts)) return '';

  const diffSec = Math.max(0, Math.floor((nowMs - ts) / 1000));
  if (diffSec < 10) return 'just now';
  if (diffSec < 60) return `${diffSec}s ago`;
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr}h ago`;
  const diffDays = Math.floor(diffHr / 24);
  return `${diffDays}d ago`;
}

export function formatStepOffset(stepIso, startIso) {
  if (!stepIso || !startIso) return '';
  const t1 = Date.parse(stepIso);
  const t0 = Date.parse(startIso);
  if (Number.isNaN(t1) || Number.isNaN(t0)) return '';
  const diffMs = Math.max(0, t1 - t0);
  if (diffMs < 1000) return `+${diffMs}ms`;
  const sec = diffMs / 1000;
  return `+${sec < 10 ? sec.toFixed(1) : Math.round(sec)}s`;
}

export function formatScore(score) {
  if (!isFiniteNumber(score)) return '—';
  if (score >= 0 && score <= 1) {
    return `${Math.round(score * 100)}%`;
  }
  return formatNumber(score, 2);
}

export function formatStatusLabel(status) {
  if (status === 'complete') return 'Complete';
  if (status === 'running') return 'Running';
  if (status === 'failed') return 'Failed';
  return typeof status === 'string' && status ? status : 'Unknown';
}

export function downloadReportJson(report) {
  if (!report || typeof window === 'undefined') return;
  const json = JSON.stringify(report, null, 2);
  const blob = new Blob([json], { type: 'application/json;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  const safeId = String(report.id || 'report').replace(/[^a-zA-Z0-9_-]/g, '_');
  link.href = url;
  link.download = `sentinelops-investigation-${safeId}.json`;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
