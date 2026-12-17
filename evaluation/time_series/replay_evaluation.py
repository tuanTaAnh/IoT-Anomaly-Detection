"""Evaluate one completed SKAB Kafka replay against source-time ground truth."""

import argparse
from collections import defaultdict
import csv
import json
from pathlib import Path

import joblib
import numpy as np

from training.mlflow_tools.compare_skab import summarize, window_metrics
from evaluation.time_series.metrics import classify_window, confusion_metrics
from training.train_skab import build_sliding_windows, build_windows, episode_intervals, evaluate, score_runs

from window_routing import window_role
from windowing import IncidentConfirmation


def evaluate_capture(manifest, models, fixture, truth_path, capture_path):
    """Match and verify the Kafka events against the assigned frozen offline models."""
    with truth_path.open() as stream:
        truth = {(r["recording_id"], int(r["elapsed_seconds"])): r for r in csv.DictReader(stream)}
    source = defaultdict(list)
    for row in fixture:
        name, seconds = row["recording_id"], row["elapsed_seconds"]
        if manifest["recording_id"] and name != manifest["recording_id"]:
            continue
        label = truth[name, seconds]
        assert row["timestamp"] == label["source_timestamp"]
        source[name].append((seconds, row["timestamp"], row["sensors"],
                             int(label["anomaly"]), int(label["changepoint"])))

    predictions, completions, telemetry, alerts = {}, {}, {}, {}
    duplicates = 0
    samples = {}
    cycles = set()
    for line in capture_path.open():
        message = json.loads(line)
        event, topic = message["event"], message["topic"]
        if topic.startswith("explanation."):
            samples.setdefault(topic, event)
            continue
        assert event["experiment_id"] == manifest["experiment_id"]
        cycles.add(event["replay_cycle_id"])
        if topic == "telemetry":
            key = (event["recording_id"], event["elapsed_seconds"])
            telemetry[key] = event
        elif topic == "anomaly.detected":
            alerts[event["event_id"]] = event
        elif event["event_type"] == "recording_complete":
            completions[event["recording_id"]] = event
        else:
            identifier = event["prediction_id"]
            if identifier in predictions:
                duplicates += 1
                continue
            predictions[identifier] = event
        samples.setdefault(topic, event)
    assert len(cycles) == 1
    assert completions.keys() == source.keys() and sum(r["replay_complete"] for r in completions.values()) == 1
    assert len(telemetry) == sum(map(len, source.values()))
    assert all(not {"anomaly", "changepoint", "experiment"} & event.keys() for event in telemetry.values())

    if manifest.get("allocation_unit") == "window":
        metrics = verify_sliding(manifest, models, source, telemetry, predictions, completions, alerts)
        return {"experiment_id": manifest["experiment_id"], "replay_cycle_id": next(iter(cycles)),
                "metrics": metrics, "predictions": len(predictions), "alerts": len(alerts),
                "duplicates_removed": duplicates, "samples": samples}

    results = {}
    for role, bundle in models.items():
        subset = {name: rows for name, rows in source.items() if manifest["assignments"][name] == role}
        if not subset:
            continue
        offline = score_runs(bundle["model"], subset)
        offline_alerts = {row["experiment"]: row["alert_times_seconds"]
                          for row in evaluate(offline, bundle["threshold"], bundle["consecutive"])}
        scored, times = {}, []
        for name, rows in subset.items():
            events = sorted((p for p in predictions.values() if p["recording_id"] == name),
                            key=lambda p: p["window_end_seconds"])
            windows = list(build_windows(rows))
            done = completions[name]
            assert done["readings"] == len(rows) and len(events) == len(windows) == done["windows"]
            assert len({p["window_end_seconds"] for p in events}) == len(windows)
            assert all(telemetry[name, seconds]["source_timestamp"] == stamp
                       and telemetry[name, seconds]["sensors"] == sensors for seconds, stamp, sensors, _, _ in rows)
            scores = []
            for p, (end, observed, features), (_, _, score) in zip(events, windows, offline[name]["scores"], strict=True):
                assert p["model_role"] == role and p["registry_version"] == bundle["provenance"]["registry_version"]
                assert p["replay_id"] == done["replay_id"]
                assert p["window_end_seconds"] == end and p["prediction_available_seconds"] == observed
                assert p["threshold"] == bundle["threshold"] and p["is_anomaly"] == (score > p["threshold"])
                np.testing.assert_allclose(p["features"], features, atol=1e-12, rtol=1e-12)
                np.testing.assert_allclose(p["anomaly_score"], score, atol=1e-12, rtol=1e-12)
                assert p["alert_triggered"] == (observed in offline_alerts[name])
                if p["alert_triggered"]:
                    alert = alerts[p["alert_id"]]
                    assert alert["prediction_id"] == p["prediction_id"]
                    assert alert["detector"]["observed_seconds"] == observed
                scores.append((end, observed, p["anomaly_score"]))
                times.append(p["inference_latency_ms"])
            scored[name] = {"scores": scores, "intervals": episode_intervals(rows), "duration": rows[-1][0] + 1}
        event_metrics = evaluate(scored, bundle["threshold"], bundle["consecutive"])
        totals = summarize(event_metrics)
        results[role] = {"recordings": len(subset), "readings": sum(map(len, subset.values())),
                         **window_metrics(scored, bundle["threshold"]), **totals,
                         "missed": totals["episodes"] - totals["detected"],
                         "mean_latency_ms": float(np.mean(times)), "p95_latency_ms": float(np.percentile(times, 95))}
    assert len(alerts) == sum(p["alert_triggered"] for p in predictions.values())
    assert len(predictions) == sum(r["windows"] for r in results.values())
    return {"experiment_id": manifest["experiment_id"], "replay_cycle_id": next(iter(cycles)),
            "started_at": min(c["started_at"] for c in completions.values()),
            "completed_at": max(c["timestamp"] for c in completions.values()),
            "metrics": results, "predictions": len(predictions), "alerts": len(alerts),
            "duplicates_removed": duplicates, "samples": samples}


def verify_sliding(manifest, models, source, telemetry, predictions, completions, alerts):
    """Compare every captured window with batch inference on the pinned model."""
    by_recording = defaultdict(list)
    by_role = defaultdict(list)
    latency = defaultdict(list)
    for event in predictions.values():
        by_recording[event["recording_id"]].append(event)
    for name, rows in source.items():
        events = sorted(by_recording[name], key=lambda event: event["window_end_seconds"])
        windows = list(build_sliding_windows(rows))
        end_event = completions[name]
        assert end_event["readings"] == len(rows) and end_event["windows"] == len(events) == len(windows)
        assert all(telemetry[name, seconds]["source_timestamp"] == stamp
                   and telemetry[name, seconds]["sensors"] == sensors for seconds, stamp, sensors, _, _ in rows)
        matching = list(zip(events, windows, strict=True))
        machine = end_event["machine_id"]
        intervals = episode_intervals(rows)
        expected = {}
        for role, bundle in models.items():
            selected = [(event, window) for event, window in matching
                        if window_role(manifest["seed"], manifest["ratio"], machine, name, window[0]) == role]
            if not selected:
                continue
            scores = -bundle["model"].score_samples(np.stack([window[2] for _, window in selected]))
            for (event, (end, observed, features)), score in zip(selected, scores, strict=True):
                assert event["model_role"] == role and event["window_end_seconds"] == end
                assert event["replay_id"] == end_event["replay_id"]
                assert event["registry_version"] == bundle["provenance"]["registry_version"]
                assert event["prediction_available_seconds"] == observed and event["threshold"] == bundle["threshold"]
                abnormal = score > bundle["threshold"]
                assert event["is_anomaly"] == abnormal
                np.testing.assert_allclose(event["features"], features, atol=1e-12, rtol=1e-12)
                np.testing.assert_allclose(event["anomaly_score"], score, atol=1e-12, rtol=1e-12)
                expected[end] = abnormal
                by_role[role].append((classify_window(end - manifest["window_seconds"], end, intervals), abnormal))
                latency[role].append(event["inference_latency_ms"])
        state = IncidentConfirmation()
        for event, (end, observed, _) in matching:
            transition = state.update(end, expected[end])
            if transition == "opened":
                linked = alerts[event["alert_id"]]
                assert linked["prediction_id"] == event["prediction_id"]
                assert linked["detector"]["observed_seconds"] == observed
                state.incident_id = event["alert_id"]
            assert event["alert_triggered"] == (transition == "opened")
            assert event["incident_id"] == state.incident_id
            if transition == "resolved":
                state.incident_id = None
    assert len(predictions) == sum(map(len, by_role.values()))
    assert len(alerts) == sum(event["alert_triggered"] for event in predictions.values())
    return {role: {**confusion_metrics(pairs), "mean_latency_ms": float(np.mean(latency[role])),
                   "p95_latency_ms": float(np.percentile(latency[role], 95))}
            for role, pairs in by_role.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--truth", type=Path, default=Path("evaluation/time_series/ground_truth.csv"))
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text())
    folder = args.manifest.parent
    print(json.dumps(evaluate_capture(manifest, joblib.load(folder / "models.joblib"),
                                     json.loads((folder / "sensor_readings.json").read_text()),
                                     args.truth, args.capture), indent=2))
