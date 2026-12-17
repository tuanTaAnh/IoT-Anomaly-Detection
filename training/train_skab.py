"""Fit, calibrate, evaluate, and export the SKAB replay detector."""

import csv
import json
from pathlib import Path
from tempfile import mkdtemp

import joblib
import numpy as np
import sklearn
from sklearn.ensemble import IsolationForest

from evaluation.time_series.metrics import episode_intervals as label_intervals, match_alerts
from training.config import (
    ACTIVE, ALERT_RULES, ARTIFACTS_DIR, BASELINE, BASELINE_RULE, FOREST_RANDOM_STATE,
    REPLAY_FIXTURE, SKAB_ARCHIVE,
)
from training.skab_data import REVISION, prepare_runs, read_raw_runs
from windowing import AlertStreak, SlidingWindowFeatures, WINDOW_SECONDS, WARMUP_SECONDS, WindowFeatures


def build_windows(rows):
    """Run the same chronological feature extraction as the streaming detector."""
    features = WindowFeatures()
    for seconds, _, sensors, _, _ in rows:
        window = features.add(seconds, sensors)
        if window is not None:
            end, observed, values, _, _ = window
            yield end, observed, values


def build_sliding_windows(rows):
    """Build the same closed rolling windows used by the live processor."""
    extractor = SlidingWindowFeatures()
    for seconds, _, sensors, _, _ in rows:
        for (end, observed, values, _, _), _ in extractor.add(seconds, sensors):
            yield end, observed, values


def training_matrix(normal):
    """Build training windows from the anomaly-free recording, resetting the reference every 10 minutes."""
    windows = []
    for start in range(0, normal[-1][0] + 1, 600):
        segment = [(seconds - start, stamp, sensors, anomaly, change)
                   for seconds, stamp, sensors, anomaly, change in normal
                   if start <= seconds < start + 600]
        windows.extend(build_windows(segment))
    return np.stack([values for _, _, values in windows])


def episode_intervals(rows):
    """Return half-open source-time intervals from the offline anomaly labels."""
    return label_intervals((seconds, anomaly) for seconds, _, _, anomaly, _ in rows)


def score_runs(model, runs):
    """Score each independent recording and derive event intervals from offline labels."""
    scored = {}
    for name, rows in runs.items():
        windows = list(build_windows(rows))
        scores = -model.score_samples(np.stack([values for _, _, values in windows])) if windows else []
        scored[name] = {
            "scores": [(end, observed, float(score)) for (end, observed, _), score in zip(windows, scores)],
            "intervals": episode_intervals(rows), "duration": rows[-1][0] + 1,
        }
    return scored


def evaluate(scored, threshold, consecutive):
    """Match alerts to labeled episodes and count false and repeated alerts."""
    results = []
    for name, run in scored.items():
        streak = AlertStreak(threshold, consecutive)
        alerts = [observed for end, observed, score in run["scores"] if streak.update(end, score)]
        results.append(match_alerts(name, run["intervals"], alerts, run["duration"]))
    return results


def save_baseline(model, threshold):
    """Save this run's forest and initialize the original baseline once."""
    bundle = {"model": model, "threshold": threshold, "consecutive": ALERT_RULES[BASELINE_RULE],
              "version": "skab-iforest-v1", "sklearn_version": sklearn.__version__}
    runs = ARTIFACTS_DIR / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    run_baseline = Path(mkdtemp(prefix="skab-", dir=runs)) / BASELINE.name
    joblib.dump(bundle, run_baseline, compress=3)

    BASELINE.parent.mkdir(parents=True, exist_ok=True)
    try:
        BASELINE.hardlink_to(run_baseline)
    except FileExistsError:
        pass
    return run_baseline


def export_readings(runs, sensor_path, truth_path, *, id_prefix):
    """Write simulator readings and timestamp-aligned labels to separate files."""
    sensor_path.parent.mkdir(parents=True, exist_ok=True)
    truth_path.parent.mkdir(parents=True, exist_ok=True)
    with sensor_path.open("w") as replay, truth_path.open("w", newline="") as truth:
        writer = csv.writer(truth)
        writer.writerow(["recording_id", "experiment", "elapsed_seconds", "source_timestamp",
                         "anomaly", "changepoint"])
        replay.write("[\n")
        separator = ""
        for index, (name, rows) in enumerate(runs.items(), 1):
            recording_id = f"{id_prefix}{index:02}"
            for seconds, timestamp, sensors, anomaly, change in rows:
                writer.writerow([recording_id, name, seconds, timestamp, anomaly, change])
                event = {"machine_id": "PUMP-01", "recording_id": recording_id, "elapsed_seconds": seconds,
                         "timestamp": timestamp, "sensors": sensors}
                replay.write(separator + json.dumps(event, separators=(",", ":"), allow_nan=False))
                separator = ",\n"
        replay.write("\n]\n")


def export(threshold, consecutive, test, results):
    """Export the replay fixture and the selected detector's held-out results."""
    export_readings(test, REPLAY_FIXTURE, ARTIFACTS_DIR / "skab_ground_truth.csv", id_prefix="SKAB-R")
    metrics = {"source_revision": REVISION, "threshold": threshold, "consecutive_windows": consecutive,
               "window_seconds": WINDOW_SECONDS, "warmup_seconds": WARMUP_SECONDS,
               "test_recordings": len(test), "replay_rows": sum(map(len, test.values())),
               "episodes": sum(row["episodes"] for row in results),
               "detected": sum(row["detected"] for row in results),
               "false_alerts": sum(row["false_alerts"] for row in results),
               "duplicate_alerts": sum(row["duplicate_alerts"] for row in results)}
    duration = sum(row["replay_seconds"] for row in results)
    delays = [delay for row in results for delay in row["detection_delays_seconds"]]
    metrics["false_alerts_per_recorded_hour"] = metrics["false_alerts"] * 3600 / duration
    metrics["median_detection_delay_seconds"] = float(np.median(delays)) if delays else None
    metrics["per_recording"] = results
    (ARTIFACTS_DIR / "skab_metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")
    return metrics


def prepare_legacy_demo():
    """Initialize fresh Docker demo assets using the historical Isolation Forest settings."""
    if ACTIVE.exists() and REPLAY_FIXTURE.exists():
        return
    normal, validation, test = prepare_runs(read_raw_runs(SKAB_ARCHIVE))
    model = IsolationForest(n_estimators=150, random_state=FOREST_RANDOM_STATE).fit(training_matrix(normal))
    scores = score_runs(model, validation)
    healthy = [score for run in scores.values() for end, _, score in run["scores"]
               if not any(start < end and stop > end - WINDOW_SECONDS for start, stop in run["intervals"])]
    threshold = float(np.quantile(healthy, 0.85))
    baseline = save_baseline(model, threshold)
    ACTIVE.parent.mkdir(parents=True, exist_ok=True)
    try:
        ACTIVE.hardlink_to(baseline)
    except FileExistsError:
        pass
    if not REPLAY_FIXTURE.exists():
        consecutive = ALERT_RULES[BASELINE_RULE]
        export(threshold, consecutive, test, evaluate(score_runs(model, test), threshold, consecutive))


if __name__ == "__main__":
    prepare_legacy_demo()
