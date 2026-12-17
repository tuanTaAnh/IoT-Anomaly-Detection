import React, { useState } from 'react';
import { FaultDistribution, FaultTimeline, MachineRanking, VolumeChart } from './statistics/Charts.jsx';
import { useStatistics } from './statistics/useStatistics.js';
import { formatNumber } from './utils/formatters.js';
import './statistics/statistics.css';

const PERIODS = { '15m': 'Last 15 minutes', '24h': 'Last 24 hours', '7d': 'Last 7 days' };
const hour = new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', hour: '2-digit', minute: '2-digit' });
const day = new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', month: 'short', day: 'numeric' });
const dateTime = new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', dateStyle: 'medium', timeStyle: 'medium' });

/** Provide exact counts behind the charts, including distinct fault types per interval. */
function IntervalTable({ series, labels, faults }) {
  return (
    <details className="log-panel statistics-data">
      <summary>View interval counts</summary>
      <div className="table-wrapper" tabIndex={0} role="region" aria-label="Statistics interval counts">
        <table>
          <thead><tr>
            <th scope="col">Interval (UTC)</th><th scope="col">Sensor logs</th><th scope="col">Alerts</th>
            <th scope="col">Distinct types</th>
            {faults.map(({ code, label }) => <th scope="col" key={code}>{label}</th>)}
          </tr></thead>
          <tbody>{series.map(({ at, logs, fault_counts }, index) => (
            <tr key={at}>
              <td>{labels[index]}</td><td>{formatNumber(logs)}</td>
              <td>{formatNumber(Object.values(fault_counts).reduce((a, b) => a + b, 0))}</td>
              <td>{Object.keys(fault_counts).length}</td>
              {faults.map(({ code }) => <td key={code}>{formatNumber(fault_counts[code] ?? 0)}</td>)}
            </tr>
          ))}</tbody>
        </table>
      </div>
    </details>
  );
}

/** Render the charts and totals for one loaded period. */
function StatisticsDashboard({ data, window }) {
  const { series, fault_types: faults, machines, logs, alerts, started_at: startedAt } = data;
  const formatter = window === '7d' ? day : hour;
  const labels = series.map(({ at }) => formatter.format(new Date(at)));
  return (
    <>
      <div className="summary-grid">
        <article className="metric metric--blue"><h2>Sensor logs received</h2><p className="metric-value">{formatNumber(logs)}</p></article>
        <article className="metric metric--red"><h2>Anomaly alerts</h2><p className="metric-value">{formatNumber(alerts)}</p></article>
        <article className="metric metric--teal"><h2>Distinct alert types</h2><p className="metric-value">{formatNumber(faults.length)}</p></article>
      </div>
      <div className="statistics-grid">
        <section className="log-panel chart-panel"><h2>Sensor volume</h2><VolumeChart series={series} labels={labels} /></section>
        <section className="log-panel chart-panel"><h2>Alerts over time</h2><FaultTimeline series={series} labels={labels} faults={faults} /></section>
        <section className="log-panel chart-panel"><h2>Alert type breakdown</h2><FaultDistribution faults={faults} total={alerts} /></section>
        <section className="log-panel chart-panel"><h2>Alerts by machine</h2><MachineRanking machines={machines} /></section>
      </div>
      <IntervalTable series={series} labels={labels} faults={faults} />
      <p className="statistics-note">Collection started at {dateTime.format(new Date(startedAt))} UTC. Counts reset when the backend restarts.</p>
    </>
  );
}

/** Show live statistics from the backend for the selected UTC period. */
export function StatisticsPage() {
  const [window, setWindow] = useState('15m');
  const result = useStatistics(window);
  return (
    <>
      <header className="page-heading statistics-heading">
        <div><h1>Statistics</h1><p>Sensor traffic and anomaly alerts by time period. All times are UTC.</p></div>
        <label className="statistics-period">Period
          <select value={window} onChange={(event) => setWindow(event.target.value)}>
            {Object.entries(PERIODS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
      </header>
      {result?.error && <p role="status">Could not refresh statistics. Retrying…</p>}
      {result?.data ? <StatisticsDashboard data={result.data} window={window} /> : (
        !result?.error && <p role="status">Loading statistics…</p>
      )}
    </>
  );
}
