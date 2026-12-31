'use client';

import { isFiniteNumber } from '../lib/format';

export default function Sparkline({ series, threshold, selected = false, width = 76, height = 24 }) {
  const valid = Array.isArray(series) ? series.filter(isFiniteNumber) : [];
  if (valid.length === 0) {
    return (
      <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden="true">
        <line
          x1="2"
          y1={height / 2}
          x2={width - 2}
          y2={height / 2}
          stroke="#27272A"
          strokeWidth="1"
          strokeDasharray="2 2"
        />
      </svg>
    );
  }

  const padX = 2.5;
  const padY = 3;
  const innerW = width - padX * 2;
  const innerH = height - padY * 2;

  const hasThreshold = isFiniteNumber(threshold);
  let minVal = Math.min(...valid);
  let maxVal = Math.max(...valid);
  if (hasThreshold) {
    minVal = Math.min(minVal, threshold);
    maxVal = Math.max(maxVal, threshold);
  }
  const span = maxVal - minVal;
  const safeMin = span === 0 ? minVal - 1 : minVal - span * 0.08;
  const safeMax = span === 0 ? maxVal + 1 : maxVal + span * 0.08;
  const range = safeMax - safeMin || 1;

  const toX = (i) =>
    valid.length === 1 ? padX + innerW / 2 : padX + (i / (valid.length - 1)) * innerW;
  const toY = (v) => padY + innerH - ((v - safeMin) / range) * innerH;

  const points = valid.map((v, i) => `${toX(i).toFixed(1)},${toY(v).toFixed(1)}`).join(' ');
  const lastVal = valid[valid.length - 1];
  const lastX = toX(valid.length - 1);
  const lastY = toY(lastVal);
  const lastBreaches = hasThreshold && lastVal > threshold;
  const thresholdY = hasThreshold ? toY(threshold) : null;

  return (
    <svg
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      className="sparkline"
      aria-hidden="true"
    >
      {hasThreshold ? (
        <line
          x1={padX}
          y1={thresholdY.toFixed(1)}
          x2={width - padX}
          y2={thresholdY.toFixed(1)}
          stroke="#EF4444"
          strokeOpacity="0.45"
          strokeWidth="1"
          strokeDasharray="2 2"
        />
      ) : null}
      {valid.length > 1 ? (
        <polyline
          fill="none"
          stroke={selected ? '#60A5FA' : '#71717A'}
          strokeWidth="1.4"
          strokeLinejoin="round"
          strokeLinecap="round"
          points={points}
        />
      ) : null}
      <circle
        cx={lastX.toFixed(1)}
        cy={lastY.toFixed(1)}
        r="2"
        fill={lastBreaches ? '#EF4444' : selected ? '#60A5FA' : '#E4E4E7'}
      />
    </svg>
  );
}
