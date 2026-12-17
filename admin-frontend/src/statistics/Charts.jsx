import React, { useEffect, useRef } from 'react';
import { formatNumber } from '../utils/formatters.js';

const COLORS = ['#1e64c8', '#147d72', '#c24a63', '#936018', '#6856a6'];

/** Assign colors consistently by category, including for legacy alerts. */
export function faultColor(code) {
  const index = ['high_vibration', 'motor_speed_deviation', 'abnormal_load', 'sensor_signal_fault'].indexOf(code);
  return COLORS[index < 0 ? 4 : index];
}

function tickIndexes(length) {
  return [...new Set([0, Math.floor((length - 1) / 2), length - 1])];
}

function AxisLabels({ labels }) {
  return <div className="chart-axis">{tickIndexes(labels.length).map((index) => (
    <span key={index}>{labels[index]}</span>
  ))}</div>;
}

function drawVolume(canvas, points, max) {
  const ctx = canvas.getContext('2d');
  const { width, height } = canvas;
  ctx.clearRect(0, 0, width, height);
  ctx.beginPath();
  points.forEach(({ logs }, index) => {
    const x = 5 + index / (points.length - 1) * (width - 10);
    const y = height - 5 - logs / max * (height - 10);
    if (index === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.strokeStyle = '#1e64c8';
  ctx.lineWidth = 3;
  ctx.lineJoin = 'round';
  ctx.stroke();
}

/** Plot incoming sensor log volume per interval. */
export function VolumeChart({ series, labels }) {
  const canvas = useRef(null);
  const max = Math.max(1, ...series.map(({ logs }) => logs));
  useEffect(() => { drawVolume(canvas.current, series, max); }, [series, max]);
  return (
    <>
      <div className="chart-plot">
        <span className="plot-scale">{formatNumber(max)}</span>
        <canvas ref={canvas} width={640} height={160} role="img" aria-label={`Sensor logs per interval, peak ${max}`} />
      </div>
      <AxisLabels labels={labels} />
    </>
  );
}

/** Stack alert counts by simulated fault type for each interval. */
export function FaultTimeline({ series, labels, faults }) {
  const totals = series.map(({ fault_counts }) => Object.values(fault_counts).reduce((sum, count) => sum + count, 0));
  const max = Math.max(1, ...totals);
  return (
    <>
      <div className="chart-plot stacked-chart" role="img" aria-label={`Alerts by interval and fault type, peak ${max}`}>
        <span className="plot-scale">{formatNumber(max)}</span>
        {series.map(({ at, fault_counts }, index) => (
          <div className="stacked-column" key={at} title={`${labels[index]} UTC: ${totals[index]} alerts, ${Object.keys(fault_counts).length} types`}>
            {faults.map(({ code, label }) => fault_counts[code] > 0 && (
              <span key={code} title={`${label}: ${fault_counts[code]}`}
                style={{ height: `${fault_counts[code] / max * 100}%`, background: faultColor(code) }} />
            ))}
          </div>
        ))}
      </div>
      <AxisLabels labels={labels} />
    </>
  );
}

/** Show the distribution of alerts across fault categories. */
export function FaultDistribution({ faults, total }) {
  if (!total) return <p className="statistics-empty">No alerts in this period.</p>;
  let offset = 0;
  const fill = faults.map(({ code, count }) => {
    const start = offset;
    offset += count / total * 100;
    return `${faultColor(code)} ${start}% ${offset}%`;
  });
  const background = faults.length === 1 ? faultColor(faults[0].code) : `conic-gradient(${fill.join(', ')})`;
  return (
    <div className="distribution">
      <div className="donut" style={{ background }} aria-hidden="true">
        <strong>{formatNumber(total)}</strong>
      </div>
      <ul className="chart-legend">{faults.map(({ code, label, count }) => (
        <li key={code}><i style={{ background: faultColor(code) }} /><span>{label}</span><strong>{formatNumber(count)}</strong></li>
      ))}</ul>
    </div>
  );
}

/** Compare alert counts by machine using horizontal bars. */
export function MachineRanking({ machines }) {
  if (!machines.length) return <p className="statistics-empty">No alerts in this period.</p>;
  const max = Math.max(...machines.map(({ count }) => count));
  return (
    <ul className="machine-chart">
      {machines.map(({ name, count }) => (
        <li key={name}><span>{name}</span><div aria-hidden="true"><i style={{ width: `${count / max * 100}%` }} /></div>
          <strong>{formatNumber(count)}</strong></li>
      ))}
    </ul>
  );
}
