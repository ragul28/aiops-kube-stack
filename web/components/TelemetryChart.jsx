'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import {
  formatDelta,
  formatMetricLabel,
  formatNumber,
  formatValue,
  isFiniteNumber,
} from '../lib/format';

function computeNiceTicks(minVal, maxVal, desiredCount = 4) {
  let low = minVal;
  let high = maxVal;
  if (low === high) {
    const pad = low === 0 ? 1 : Math.abs(low) * 0.15;
    low = Math.max(0, low - pad);
    high = high + pad;
  } else {
    const pad = (high - low) * 0.12;
    low = minVal >= 0 ? Math.max(0, low - pad * 0.5) : low - pad;
    high = high + pad;
  }

  const rawStep = (high - low) / desiredCount;
  const magnitude = Math.pow(10, Math.floor(Math.log10(rawStep || 1)));
  const normalized = rawStep / magnitude;

  let niceStep;
  if (normalized <= 1) niceStep = 1 * magnitude;
  else if (normalized <= 2) niceStep = 2 * magnitude;
  else if (normalized <= 2.5) niceStep = 2.5 * magnitude;
  else if (normalized <= 5) niceStep = 5 * magnitude;
  else niceStep = 10 * magnitude;

  const tickMin = Math.floor(low / niceStep) * niceStep;
  const tickMax = Math.ceil(high / niceStep) * niceStep;

  const ticks = [];
  for (let v = tickMin; v <= tickMax + niceStep * 0.001; v += niceStep) {
    // Eliminate IEEE floating point artifacts
    const rounded = Math.round(v * 1e6) / 1e6;
    ticks.push(rounded);
    if (ticks.length > 8) break;
  }

  return {
    domainMin: ticks[0],
    domainMax: ticks[ticks.length - 1],
    ticks,
  };
}

export default function TelemetryChart({ series, threshold, unit, metric }) {
  const containerRef = useRef(null);
  const [width, setWidth] = useState(640);
  const [activeIndex, setActiveIndex] = useState(null);

  useEffect(() => {
    const node = containerRef.current;
    if (!node) return undefined;

    const measure = () => {
      const next = Math.floor(node.getBoundingClientRect().width);
      if (next > 0) setWidth(next);
    };
    measure();

    if (typeof ResizeObserver === 'undefined') {
      window.addEventListener('resize', measure);
      return () => window.removeEventListener('resize', measure);
    }

    const observer = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const next = Math.floor(entry.contentRect.width);
        if (next > 0) setWidth(next);
      }
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  const values = useMemo(
    () => (Array.isArray(series) ? series.filter(isFiniteNumber) : []),
    [series]
  );

  // Reset hover selection if the underlying series changes length/reference
  useEffect(() => {
    setActiveIndex(null);
  }, [series]);

  const height = 228;
  const pad = { top: 18, right: 16, bottom: 28, left: 58 };
  const plotW = Math.max(120, width - pad.left - pad.right);
  const plotH = height - pad.top - pad.bottom;

  const hasThreshold = isFiniteNumber(threshold);
  const metricLabel = formatMetricLabel(metric);

  const scale = useMemo(() => {
    if (values.length === 0) return null;
    let minVal = Math.min(...values);
    let maxVal = Math.max(...values);
    if (hasThreshold) {
      minVal = Math.min(minVal, threshold);
      maxVal = Math.max(maxVal, threshold);
    }
    const { domainMin, domainMax, ticks } = computeNiceTicks(minVal, maxVal, 4);
    const range = domainMax - domainMin || 1;

    const xAt = (idx) => {
      if (values.length === 1) return pad.left + plotW / 2;
      return pad.left + (idx / (values.length - 1)) * plotW;
    };
    const yAt = (val) => pad.top + plotH - ((val - domainMin) / range) * plotH;

    return { domainMin, domainMax, ticks, xAt, yAt };
  }, [values, hasThreshold, threshold, plotW, plotH, pad.left, pad.top]);

  const xTicks = useMemo(() => {
    const n = values.length;
    if (n === 0) return [];
    if (n === 1) return [0];
    const maxTicks = width < 440 ? 4 : 6;
    if (n <= maxTicks) {
      return values.map((_, i) => i);
    }
    const indices = new Set([0, n - 1]);
    const step = (n - 1) / (maxTicks - 1);
    for (let i = 1; i < maxTicks - 1; i += 1) {
      indices.add(Math.round(i * step));
    }
    return Array.from(indices).sort((a, b) => a - b);
  }, [values, width]);

  if (values.length === 0 || !scale) {
    return (
      <div ref={containerRef} className="chart-empty">
        No telemetry samples returned for this scenario.
      </div>
    );
  }

  const linePath = values
    .map((v, i) => `${i === 0 ? 'M' : 'L'} ${scale.xAt(i).toFixed(2)} ${scale.yAt(v).toFixed(2)}`)
    .join(' ');

  const baselineY = pad.top + plotH;
  const areaPath =
    values.length > 1
      ? `${linePath} L ${scale.xAt(values.length - 1).toFixed(2)} ${baselineY.toFixed(2)} L ${scale.xAt(0).toFixed(2)} ${baselineY.toFixed(2)} Z`
      : '';

  const thresholdY = hasThreshold ? scale.yAt(threshold) : null;

  const updateIndexFromClientX = (clientX, rect) => {
    const relX = clientX - rect.left - pad.left;
    const ratio = Math.max(0, Math.min(1, relX / plotW));
    const idx = values.length === 1 ? 0 : Math.round(ratio * (values.length - 1));
    setActiveIndex(idx);
  };

  const handlePointerMove = (e) => {
    const rect = e.currentTarget.getBoundingClientRect();
    updateIndexFromClientX(e.clientX, rect);
  };

  const handleKeyDown = (e) => {
    if (e.key === 'ArrowRight') {
      e.preventDefault();
      setActiveIndex((prev) => (prev === null ? 0 : Math.min(values.length - 1, prev + 1)));
    } else if (e.key === 'ArrowLeft') {
      e.preventDefault();
      setActiveIndex((prev) => (prev === null ? values.length - 1 : Math.max(0, prev - 1)));
    } else if (e.key === 'Escape') {
      setActiveIndex(null);
    }
  };

  const activeVal = activeIndex !== null ? values[activeIndex] : null;
  const activeX = activeIndex !== null ? scale.xAt(activeIndex) : null;
  const activeY = activeIndex !== null ? scale.yAt(activeVal) : null;
  const activeDelta = activeIndex !== null ? formatDelta(activeVal, threshold, unit) : null;
  const tooltipOnLeft = activeX !== null && activeX > width * 0.62;

  return (
    <div ref={containerRef} className="chart-shell">
      <div className="chart-header">
        <div className="chart-legend">
          <span className="legend-item">
            <span className="legend-swatch legend-swatch--line" aria-hidden="true" />
            <span>{metricLabel}</span>
          </span>
          {hasThreshold ? (
            <span className="legend-item">
              <span className="legend-swatch legend-swatch--threshold" aria-hidden="true" />
              <span>Threshold ({formatValue(threshold, unit)})</span>
            </span>
          ) : null}
        </div>
        <span className="mono chart-sample-meta">{values.length} samples</span>
      </div>

      <div className="chart-canvas-wrap">
        <svg
          width={width}
          height={height}
          viewBox={`0 0 ${width} ${height}`}
          role="img"
          tabIndex={0}
          aria-label={`${metricLabel} time series across ${values.length} samples. Use left and right arrow keys to inspect individual samples.`}
          className="chart-svg"
          onPointerMove={handlePointerMove}
          onPointerDown={handlePointerMove}
          onPointerLeave={() => setActiveIndex(null)}
          onBlur={() => setActiveIndex(null)}
          onKeyDown={handleKeyDown}
        >
          {/* Horizontal gridlines and Y-axis ticks */}
          {scale.ticks.map((tick) => {
            const y = scale.yAt(tick);
            return (
              <g key={tick}>
                <line
                  x1={pad.left}
                  y1={y}
                  x2={width - pad.right}
                  y2={y}
                  stroke="#EFEFEF"
                  strokeWidth="1"
                />
                <text
                  x={pad.left - 10}
                  y={y + 3.5}
                  textAnchor="end"
                  className="chart-axis-text"
                >
                  {formatNumber(tick, 1)}
                </text>
              </g>
            );
          })}

          {/* Baseline axis */}
          <line
            x1={pad.left}
            y1={baselineY}
            x2={width - pad.right}
            y2={baselineY}
            stroke="#E5E5E5"
            strokeWidth="1"
          />

          {/* X-axis sample labels */}
          {xTicks.map((idx) => {
            const x = scale.xAt(idx);
            return (
              <g key={idx}>
                <line
                  x1={x}
                  y1={baselineY}
                  x2={x}
                  y2={baselineY + 4}
                  stroke="#D4D4D4"
                  strokeWidth="1"
                />
                <text
                  x={x}
                  y={baselineY + 17}
                  textAnchor={idx === 0 ? 'start' : idx === values.length - 1 ? 'end' : 'middle'}
                  className="chart-axis-text"
                >
                  #{idx + 1}
                </text>
              </g>
            );
          })}

          {/* Subtle flat area tint (no decorative gradient) */}
          {areaPath ? <path d={areaPath} fill="#2563EB" fillOpacity="0.045" /> : null}

          {/* Dashed threshold line */}
          {hasThreshold && thresholdY !== null ? (
            <g>
              <line
                x1={pad.left}
                y1={thresholdY}
                x2={width - pad.right}
                y2={thresholdY}
                stroke="#DC2626"
                strokeOpacity="0.72"
                strokeWidth="1.25"
                strokeDasharray="4 4"
              />
              <text
                x={width - pad.right - 4}
                y={Math.max(pad.top + 10, thresholdY - 6)}
                textAnchor="end"
                className="chart-threshold-label"
              >
                Threshold {formatValue(threshold, unit)}
              </text>
            </g>
          ) : null}

          {/* Primary telemetry series */}
          {values.length > 1 ? (
            <path
              d={linePath}
              fill="none"
              stroke="#2563EB"
              strokeWidth="1.75"
              strokeLinejoin="round"
              strokeLinecap="round"
            />
          ) : (
            <circle cx={scale.xAt(0)} cy={scale.yAt(values[0])} r="3.5" fill="#2563EB" />
          )}

          {/* Subtle dots on threshold breaches */}
          {hasThreshold
            ? values.map((v, idx) => {
                if (v <= threshold) return null;
                return (
                  <circle
                    key={idx}
                    cx={scale.xAt(idx)}
                    cy={scale.yAt(v)}
                    r="2.4"
                    fill="#FFFFFF"
                    stroke="#DC2626"
                    strokeWidth="1.4"
                  />
                );
              })
            : null}

          {/* Interactive crosshair and focus marker */}
          {activeIndex !== null && activeX !== null && activeY !== null ? (
            <g>
              <line
                x1={activeX}
                y1={pad.top}
                x2={activeX}
                y2={baselineY}
                stroke="#A3A3A3"
                strokeWidth="1"
                strokeDasharray="2 2"
              />
              <circle
                cx={activeX}
                cy={activeY}
                r="4.25"
                fill="#FFFFFF"
                stroke={hasThreshold && activeVal > threshold ? '#DC2626' : '#2563EB'}
                strokeWidth="2"
              />
            </g>
          ) : null}
        </svg>

        {activeIndex !== null && activeX !== null ? (
          <div
            className="chart-tooltip"
            style={{
              left: tooltipOnLeft
                ? Math.max(8, activeX - 188)
                : Math.min(width - 188, activeX + 12),
              top: Math.max(8, Math.min(height - 86, (activeY ?? 40) - 24)),
            }}
          >
            <div className="chart-tooltip-row">
              <span className="chart-tooltip-muted">Sample</span>
              <span className="mono">
                #{activeIndex + 1} / {values.length}
              </span>
            </div>
            <div className="chart-tooltip-value mono">{formatValue(activeVal, unit)}</div>
            {activeDelta ? (
              <div
                className={`chart-tooltip-delta mono ${
                  activeDelta.exceeds ? 'text-danger' : 'text-muted'
                }`}
              >
                {activeDelta.exceeds
                  ? `${activeDelta.label} above threshold`
                  : `${activeDelta.label} vs threshold`}
              </div>
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  );
}
