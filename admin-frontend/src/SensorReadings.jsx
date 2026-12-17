import React from 'react';
import { formatMeasurement } from './utils/formatters.js';

export const SKAB_CHANNELS = [
  ['accel_1_rms_g', 'Vibration 1', ' g'],
  ['accel_2_rms_g', 'Vibration 2', ' g'],
  ['motor_current_a', 'Motor current', ' A'],
  ['outlet_pressure_bar', 'Outlet pressure', ' bar'],
  ['motor_temp_c', 'Motor temperature', ' °C'],
  ['fluid_temp_c', 'Fluid temperature', ' °C'],
  ['motor_voltage_v', 'Motor voltage', ' V'],
  ['flow_rate_l_min', 'Flow rate', ' L/min'],
];

const LEGACY_CHANNELS = [
  ['vibration_rms_mm_s', 'Vibration', ' mm/s'],
  ['motor_rpm', 'Motor speed', ' RPM'],
  ['load_pct', 'Load', '%'],
];

const accelerationFormat = new Intl.NumberFormat('en-US', { maximumFractionDigits: 4 });

export function formatSensor(value, unit) {
  return unit === ' g' && Number.isFinite(value)
    ? `${accelerationFormat.format(value)} g` : formatMeasurement(value, unit);
}

/** Present a sensor snapshot using its original dataset's channels. */
export function SensorReadingItems({ reading }) {
  const values = reading.sensors ?? reading;
  const channels = reading.sensors ? SKAB_CHANNELS : LEGACY_CHANNELS;
  return channels.map(([key, label, unit]) => (
    <div key={key}><dt>{label}</dt><dd>{formatSensor(values[key], unit)}</dd></div>
  ));
}

/** Render the detector's score and the threshold used for this alert. */
export function DetectorSummary({ detector }) {
  if (!detector || typeof detector === 'string') return null;
  return (
    <p>{detector.model} · Score {detector.score.toFixed(3)} · Threshold {detector.threshold.toFixed(3)}
      {' · '}Window {detector.window_start_seconds}–{detector.window_end_seconds}s from recording start</p>
  );
}
