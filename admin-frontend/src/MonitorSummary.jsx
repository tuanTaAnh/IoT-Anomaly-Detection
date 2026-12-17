import React from 'react';
import { formatSensor } from './SensorReadings.jsx';
import { formatNumber } from './utils/formatters.js';

/** Plot up to twelve recent readings from the machine shown on the card. */
function VibrationTrend({ readings, machine }) {
  if (readings.length === 0) return null;
  const max = Math.max(...readings, .0001);
  return (
    <div className="trend" role="img"
      aria-label={`Recent vibration for machine ${machine}, ${readings.length} ${readings.length === 1 ? 'sample' : 'samples'}`}>
      {readings.map((value, index) => (
        <span key={index} style={{ height: `${Math.max(3, value / max * 100)}%` }} />
      ))}
    </div>
  );
}

/** Summarize the live buffer and show recent vibration for one machine. */
export function MonitorSummary({ events, sensorReadingsReceived, machine }) {
  const sensors = events.filter(({ type }) => type === 'sensor');
  const recent = sensors
    .filter(({ payload }) => payload.machine_id === machine)
    .slice(0, 12)
    .map(({ payload }) => payload.sensors?.accel_1_rms_g);
  const latest = recent[0];
  const measured = recent.filter(Number.isFinite);

  return (
    <section className="summary-grid" aria-label="Monitoring summary">
      <article className="metric metric--blue">
        <h2>Sensor readings received</h2>
        <p className="metric-value">{formatNumber(sensorReadingsReceived)}</p>
        <p className="metric-note">Since this page was loaded</p>
      </article>
      <article className="metric metric--teal">
        <h2>Latest vibration · Channel 1</h2>
        <p className="metric-value">{formatSensor(latest, ' g')}</p>
        <p className="metric-note">{measured.length
          ? `Machine ${machine} · ${measured.length} recent ${measured.length === 1 ? 'sample' : 'samples'}`
          : 'Waiting for readings'}</p>
        <VibrationTrend readings={measured.reverse()} machine={machine} />
      </article>
      <article className="metric metric--red">
        <h2>Anomaly alerts</h2>
        <p className="metric-value">{formatNumber(events.length - sensors.length)}</p>
        <p className="metric-note">In the latest 100 events</p>
      </article>
    </section>
  );
}
