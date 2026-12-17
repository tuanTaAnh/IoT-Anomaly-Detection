import React, { useEffect, useMemo, useRef, useState } from 'react';
import { formatNumber, formatTime } from './utils/formatters.js';
import './model-performance.css';

const BASE = '/api/model-performance';
const COLORS = { champion: '#245bc0', challenger: '#147f73' };
const title = (value) => value.replace(/[-_]/g, ' ').replace(/\b\w/g, (letter) => letter.toUpperCase());
const modeLabel = (mode) => mode === 'ab_testing' ? 'A/B Testing' : title(mode);
const algorithmLabel = (algorithm) => title(algorithm).replace('One Class', 'One-Class').replace(/\bSvm\b/, 'SVM');
const pct = (value) => value == null ? 'N/A' : `${(value * 100).toFixed(2)}%`;
const num = (value) => value == null ? 'N/A' : formatNumber(value);
const unit = (value, label) => value == null ? 'N/A' : `${num(value)} ${label}`;
const cycleKey = ({ experiment_id, cycle_id }) => `${experiment_id}/${cycle_id}`;
const dateLabel = (value) => new Date(value).toLocaleString(undefined, {
  month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit',
});

async function fetchJSON(url, signal) {
  const response = await fetch(url, { signal });
  if (!response.ok) throw new Error(`Evaluation could not be loaded (HTTP ${response.status}).`);
  return response.json();
}

function Plot({ roles, field, heading, percent = false }) {
  const ref = useRef(null);
  const [detail, setDetail] = useState(null);
  const points = roles.flatMap(([role, data]) => data.series.map((point) => ({ ...point, role })));
  const xMax = Math.max(2, ...points.map((point) => point.window));
  const yMax = percent ? 1 : Math.max(1, ...points.map((point) => point[field]));
  useEffect(() => {
    if (!ref.current) return;
    const context = ref.current.getContext('2d');
    context.clearRect(0, 0, 660, 154);
    for (const [role, data] of roles) {
      context.beginPath();
      context.strokeStyle = COLORS[role];
      context.fillStyle = COLORS[role];
      context.lineWidth = 2.5;
      data.series.forEach((point, index) => {
        const x = 5 + (point.window - 1) * 650 / (xMax - 1);
        const y = 149 - point[field] * 144 / yMax;
        if (index === 0) context.moveTo(x, y);
        else context.lineTo(x, y);
        if (data.series.length === 1) context.fillRect(x - 2, y - 2, 4, 4);
      });
      context.stroke();
    }
  }, [roles, field, xMax, yMax]);
  const formatValue = (value) => percent ? pct(value) : unit(value, 'ms');
  return <section className="mp-panel mp-chart">
    <h2>{heading}</h2>
    {!points.length ? <p className="mp-empty">Waiting for evaluated windows.</p> : <>
      <div className="mp-plot">
        <span>{formatValue(yMax)}</span>
        <canvas ref={ref} width={660} height={154} role="img" aria-label={heading}
          onPointerLeave={() => setDetail(null)}
          onPointerMove={(event) => {
            const box = event.currentTarget.getBoundingClientRect();
            const step = 1 + (event.clientX - box.left) / box.width * (xMax - 1);
            const nearest = points.reduce((choice, point) =>
              Math.abs(point.window - step) < Math.abs(choice.window - step) ? point : choice);
            setDetail({ role: nearest.role, number: nearest.window, value: nearest[field] });
          }} />
      </div>
      <div className="mp-axis"><span>Window 1</span><span>{points.length} evaluated</span></div>
      <div className="mp-chart-detail">{detail
        ? `${title(detail.role)} · window ${detail.number} · ${formatValue(detail.value)}`
        : roles.map(([role]) => <span key={role} style={{ color: COLORS[role] }}>{title(role)}</span>)}</div>
    </>}
  </section>;
}

const CLASSIFICATION = [['Accuracy', 'accuracy'], ['Precision', 'precision'], ['Recall', 'recall'], ['F1-score', 'f1']];
const METRICS = [
  ...CLASSIFICATION.map(([label, key]) => [label, (row) => pct(row[key])]),
  ['Normal windows', (row) => row.windows ? num(row.normal_windows) : 'N/A'],
  ['Anomalous windows', (row) => row.windows ? num(row.anomalous_windows) : 'N/A'],
  ['Event detection rate', (row) => pct(row.detection_rate)],
  ['Detected episodes', (row) => row.completed ? `${row.detected} / ${row.episodes}` : 'N/A'],
  ['Missed episodes', (row) => row.completed ? num(row.missed) : 'N/A'],
  ['False alerts', (row) => row.completed ? num(row.false_alerts) : 'N/A'],
  ['False alerts / source hour', (row) => num(row.false_alerts_per_recorded_hour)],
  ['Duplicate alerts', (row) => row.completed ? num(row.duplicate_alerts) : 'N/A'],
  ['Median detection delay', (row) => unit(row.median_detection_delay_seconds, 's')],
  ['Mean inference latency', (row) => unit(row.mean_latency_ms, 'ms')],
  ['P95 inference latency', (row) => unit(row.p95_latency_ms, 'ms')],
];

export function ModelPerformance({ connection, liveUpdate, latestReading }) {
  const [selected, setSelected] = useState(() => sessionStorage.getItem('model-performance-cycle') || '');
  const [history, setHistory] = useState([]);
  const [live, setLive] = useState(null);
  const [historical, setHistorical] = useState(null);
  const [running, setRunning] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [refresh, setRefresh] = useState(0);
  const latest = useRef(null);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setError('');
    Promise.all([fetchJSON(`${BASE}/current`, signal), fetchJSON(`${BASE}/history`, signal)])
      .then(([snapshot, cycles]) => {
        // A REST response may finish after a newer WebSocket update.
        if (!latest.current || Date.parse(latest.current.last_updated) <= Date.parse(snapshot?.last_updated)
            || snapshot?.experiment_id !== latest.current.experiment_id) {
          latest.current = snapshot;
          setLive(snapshot);
        }
        setHistory(cycles);
      })
      .catch((failure) => { if (!signal.aborted) setError(failure.message); })
      .finally(() => { if (!signal.aborted) setLoading(false); });
    fetchJSON('/api/streaming', signal).then((value) => setRunning(value.running)).catch(() => {});
    return () => controller.abort();
  }, [refresh, connection]);

  useEffect(() => {
    if (!liveUpdate) return;
    latest.current = liveUpdate;
    setLive(liveUpdate);
    if (liveUpdate.status === 'completed') {
      fetchJSON(`${BASE}/history`).then(setHistory).catch((failure) => setError(failure.message));
    } else {
      setRunning(true);
    }
  }, [liveUpdate]);

  useEffect(() => {
    if (!selected) return;
    const controller = new AbortController();
    setHistorical(null);
    setError('');
    fetchJSON(`${BASE}/history/${selected}`, controller.signal).then(setHistorical)
      .catch((failure) => { if (!controller.signal.aborted) setError(failure.message); });
    return () => controller.abort();
  }, [selected, refresh]);

  const data = selected ? historical : live;
  const roles = useMemo(() => Object.entries(data?.roles || {}), [data]);
  const sliding = data?.allocation_unit === 'window';
  const metrics = sliding ? METRICS.filter(([label]) =>
    CLASSIFICATION.some(([name]) => name === label) || ['Normal windows', 'Anomalous windows'].includes(label)
    || label.includes('inference latency')) : METRICS;
  const completed = data?.recordings.filter(({ status }) => status === 'completed').length;
  const windows = roles.reduce((total, [, row]) => total + row.windows, 0);
  const reading = !selected && latestReading?.experiment_id === data?.experiment_id
    && (!data?.cycle_id || latestReading?.replay_cycle_id === data.cycle_id) ? latestReading : null;
  const playing = reading && data?.recordings.find((item) => item.id === reading.recording_id);
  const nextReadings = new Map(roles.map(([role]) => [
    role, data.recordings.find((item) => item.role === role && item.status !== 'completed'),
  ]));
  const waitingMessage = (role) => {
    const next = nextReadings.get(role);
    if (sliding) return "Waiting for a window routed to this model.";
    if (!next) return 'No recordings to score in this replay.';
    if (playing?.role === role) return `Waiting for the first scored window in ${playing.id}.`;
    return `Waiting for ${next.id}, the next recording assigned to this model.`;
  };
  const status = data?.status === 'running' && !selected && running === false ? 'Paused' : title(data?.status || 'Waiting');
  return <div className="mp-view">
    <header className="page-heading mp-heading">
      <div><h1>Model Performance</h1><p>Streaming model evaluation on the SKAB pump testbed.</p></div>
      <div className="mp-controls">
        <select aria-label="Evaluation" value={selected} onChange={(event) => {
          sessionStorage.setItem('model-performance-cycle', event.target.value);
          setSelected(event.target.value);
        }}>
          <option value="">Live Evaluation</option>
          {history.map((cycle) => <option value={cycleKey(cycle)} key={cycleKey(cycle)}>
            {dateLabel(cycle.last_updated)} · {modeLabel(cycle.mode)} · {cycle.experiment_id.slice(0, 8)}
          </option>)}
        </select>
        <button type="button" className="mp-refresh" onClick={() => setRefresh((value) => value + 1)}>Refresh</button>
      </div>
    </header>
    {error && <p className="mp-panel mp-error" role="alert">{error}</p>}
    {!data && !error && <p className="mp-panel" role="status">{loading || selected ? 'Loading evaluation…' : 'No deployment is active.'}</p>}
    {data && <>
      <div className="mp-context" aria-live="polite">
        <span className="mp-state">{status}</span>
        <span>{modeLabel(data.mode)} · {num(1 / data.interval)}× replay</span>
        <strong>{completed} / {data.recordings.length} recordings complete</strong>
        <span>{num(windows)} evaluated windows</span>
        <span>Updated {data.last_updated ? formatTime(data.last_updated) : '—'}</span>
      </div>
      <section className="mp-panel mp-replay" aria-label="How to read replay progress">
        {playing && data.status !== 'completed' && <strong>Replaying {playing.id}{playing.role && ` · ${title(playing.role)}`} · {num(reading.elapsed_seconds)} s into recording</strong>}
        <p>{data.window_seconds}-second windows · {data.stride_seconds}-second stride · {sliding ? 'Traffic routed per scored window' : 'Traffic routed per recording'}</p>
      </section>
      {!data.ground_truth_available && <p className="mp-panel">Waiting for the evaluation ground truth file.</p>}
      <div className="mp-grid">
        {roles.map(([role, row]) => <section className="mp-panel mp-model" key={role} style={{ '--model-color': COLORS[role] }}>
          <div className="mp-model-heading"><span>{title(role)}</span><span>Registry v{row.model.registry_version}</span></div>
          <h2>{algorithmLabel(row.model.algorithm)}</h2>
          <p className="mp-model-progress">{sliding
            ? <><strong>{num(row.windows)} windows scored</strong> · {pct(row.allocation)} of traffic</>
            : <><strong>{row.completed} of {row.assigned}</strong> assigned recordings finished</>}</p>
          <p className="mp-model-status">
            {row.windows ? (sliding ? `Target ${pct(row.target)}` : `${num(row.windows)} scored windows · ${num(row.readings)} sensor readings through evaluation`) : waitingMessage(role)}
          </p>
          <details className="mp-meta"><summary>Deployment details</summary>
            <dl><div><dt>Target traffic</dt><dd>{pct(row.target)}</dd></div>
              {!sliding && <div><dt>Recordings with evaluation data</dt><dd>{num(row.processed)}</dd></div>}
              <div><dt>Registered model</dt><dd>{row.model.registered_model_name}</dd></div>
              <div><dt>MLflow run</dt><dd>{row.model.mlflow_run_id}</dd></div>
              <div><dt>SKAB revision</dt><dd>{row.model.skab_revision}</dd></div>
              <div><dt>Experiment</dt><dd>{data.experiment_id}</dd></div>
              <div><dt>Replay cycle</dt><dd>{data.cycle_id || 'N/A'}</dd></div></dl>
          </details>
        </section>)}
      </div>
      <section className="mp-panel">
        <h2>Performance comparison</h2>
        <p className="mp-note">{sliding
          ? 'Each model is evaluated on the windows routed to it.'
          : 'Window metrics appear after scoring. Episode metrics appear after a whole recording finishes.'}</p>
        <table className="mp-table"><thead><tr><th scope="col">Metric</th>
          {roles.map(([role]) => <th scope="col" key={role} style={{ color: COLORS[role] }}>{title(role)}</th>)}
        </tr></thead><tbody>
          {metrics.map(([label, render], index) => <tr key={label}><th scope="row">{label}</th>
            {roles.map(([role, row]) => row.windows || row.completed
              ? <td key={role}>{render(row)}</td>
              : index === 0 && <td key={role} rowSpan={metrics.length} className="mp-waiting-cell">{waitingMessage(role)}</td>)}
          </tr>)}
        </tbody></table>
      </section>
      <div className="mp-grid">
        <section className="mp-panel mp-chart">
          <h2>Traffic distribution</h2><p className="mp-note">Actual allocation by {sliding ? "scored window" : "recording"}</p>
          <div className="mp-allocation" role="img" aria-label={sliding ? "Scored windows by model" : "Assigned recordings by model"}>
            {roles.map(([role, row]) => <span key={role} style={{ flexBasis: pct(row.allocation), background: COLORS[role] }}
              title={`${title(role)} · ${sliding ? `${row.windows} windows` : `${row.assigned} recordings`}`} />)}
          </div>
          {roles.map(([role, row]) => <p className="mp-legend-row" key={role}><span style={{ color: COLORS[role] }}>{title(role)}</span>
            <strong>{sliding ? `${row.windows} windows` : `${row.assigned} recordings`} · {pct(row.allocation)}</strong></p>)}
        </section>
        <section className="mp-panel mp-chart">
          <h2>Window classification</h2><div className="mp-axis"><span>0%</span><span>100%</span></div>
          <div className="mp-bars">{CLASSIFICATION.map(([label, key]) => <div key={key}>
            <strong>{label}</strong>
            {roles.map(([role, row]) => <div className="mp-bar" key={role} title={`${title(role)} · ${label} · ${pct(row[key])}`}>
              {row[key] != null && <span style={{ width: pct(row[key]), background: COLORS[role] }} />}
              <small>{pct(row[key])}</small>
            </div>)}
          </div>)}</div>
        </section>
        <Plot roles={roles} field="accuracy" heading="Cumulative accuracy" percent />
        <Plot roles={roles} field="latency" heading="Inference latency by window" />
      </div>
      <details className="mp-panel mp-expand"><summary>Confusion matrices</summary>
        <div className="mp-grid">{roles.map(([role, row]) => <div key={role}>
          <h3 style={{ color: COLORS[role] }}>{title(role)}</h3>
          <table className="mp-table mp-matrix"><caption>Actual rows and predicted columns</caption>
            <thead><tr><th>Actual</th><th>Normal</th><th>Anomaly</th></tr></thead>
            <tbody><tr><th scope="row">Normal</th><td>{row.windows ? num(row.tn) : 'N/A'}</td><td>{row.windows ? num(row.fp) : 'N/A'}</td></tr>
              <tr><th scope="row">Anomaly</th><td>{row.windows ? num(row.fn) : 'N/A'}</td><td>{row.windows ? num(row.tp) : 'N/A'}</td></tr></tbody>
          </table>
        </div>)}</div>
      </details>
      <details className="mp-panel mp-expand"><summary>Recording-level results</summary>
        <div className="mp-table-scroll"><table className="mp-table"><thead><tr>
          {(sliding ? ['Recording', 'Windows', 'Accuracy', 'Tickets opened', 'Status'] : ['Recording', 'Model', 'Windows', 'Accuracy', 'Alerts', 'Detected', 'Delay', 'Status']).map((col) => (
            <th scope="col" key={col}>{col}</th>
          ))}
        </tr></thead><tbody>{data.recordings.map((row) => <tr key={row.id}>
          <th scope="row">{row.id}</th>{!sliding && <td style={{ color: COLORS[row.role] }}>{title(row.role)}</td>}
          <td>{num(row.windows)}</td><td>{pct(row.accuracy)}</td><td>{num(row.status === 'waiting' ? null : row.alerts)}</td>
          {!sliding && <><td>{row.episodes == null ? 'N/A' : `${row.detected} / ${row.episodes}`}</td>
          <td>{unit(row.delay, 's')}</td></>}<td>{title(row.status)}</td>
        </tr>)}</tbody></table></div>
      </details>
    </>}
  </div>;
}
