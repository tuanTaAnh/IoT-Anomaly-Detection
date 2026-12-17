"""Persist prediction events and compute replay-scoped performance snapshots."""

from bisect import bisect_right
from collections import defaultdict
import csv
from datetime import datetime
from functools import lru_cache
import json
import logging
import math
from pathlib import Path
from statistics import mean
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from streaming_metrics import classify_window, confusion_metrics, episode_intervals, match_alerts, summarize_events

from window_routing import window_role

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS model_evaluation_experiments (
    id uuid PRIMARY KEY,
    manifest jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS model_evaluation_events (
    sequence bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    experiment_id uuid NOT NULL REFERENCES model_evaluation_experiments(id),
    cycle_id uuid NOT NULL,
    event_key text NOT NULL,
    occurred_at timestamptz NOT NULL,
    payload jsonb NOT NULL,
    UNIQUE (experiment_id, cycle_id, event_key)
);
CREATE INDEX IF NOT EXISTS model_evaluation_incident_idx
ON model_evaluation_events ((payload->>'incident_id'))
WHERE payload->>'incident_id' IS NOT NULL;
CREATE INDEX IF NOT EXISTS model_evaluation_cycle_idx
ON model_evaluation_events (experiment_id, cycle_id, sequence);
"""


def percentile95(values):
    ordered = sorted(values)
    index = (len(ordered) - 1) * 0.95
    lower = int(index)
    return ordered[lower] + (ordered[math.ceil(index)] - ordered[lower]) * (index - lower)


class ModelPerformance:
    def __init__(self, dataset_path, runtime):
        self.dataset_path = Path(dataset_path)
        self.runtime = Path(runtime)

    @staticmethod
    def connect():
        return psycopg.connect(connect_timeout=5, row_factory=dict_row)

    def initialize(self):
        with self.connect() as conn:
            conn.execute(SCHEMA)

    @property
    def labels(self):
        try:
            revision = self.dataset_path.stat().st_mtime_ns
        except FileNotFoundError:
            return {}
        return self.read_labels(revision)

    @lru_cache(maxsize=2)
    def read_labels(self, revision):
        rows = defaultdict(list)
        with self.dataset_path.open(newline="") as stream:
            for row in csv.DictReader(stream):
                rows[row["recording_id"]].append((int(row["elapsed_seconds"]), int(row["anomaly"])))
        return {key: ([second for second, _ in values], episode_intervals(values))
                for key, values in rows.items()}

    def active_manifest(self):
        path = self.runtime / "active.json"
        return json.loads(path.read_text()) if path.is_file() else None

    @lru_cache(maxsize=32)
    def manifest(self, experiment_id):
        path = self.runtime / experiment_id / "manifest.json"
        return json.loads(path.read_text()) if path.is_file() else None

    def store(self, events):
        """Persist a batch before committing Kafka offsets, idempotently."""
        changed = set()
        labels = self.labels
        with self.connect() as conn, conn.cursor() as cur:
            for event in events:
                try:
                    experiment = str(UUID(event["experiment_id"]))
                    cycle = str(UUID(event["replay_cycle_id"]))
                    manifest = self.manifest(experiment)
                    if not manifest or manifest.get("fixture") != "streaming" or not labels:
                        continue
                    key = validated_key(manifest, event, labels)
                except (KeyError, ValueError, TypeError, AttributeError) as error:
                    log.warning("Skipping invalid prediction event: %s", error)
                    continue
                cur.execute("INSERT INTO model_evaluation_experiments VALUES (%s, %s) ON CONFLICT DO NOTHING",
                            (experiment, Jsonb(manifest)))
                cur.execute("""
                    INSERT INTO model_evaluation_events (experiment_id, cycle_id, event_key, occurred_at, payload)
                    VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING
                    """, (experiment, cycle, key, event["timestamp"], Jsonb(event)))
                if cur.rowcount:
                    changed.add((experiment, cycle))
        return changed

    def cycles(self, experiment_id=None, *, terminal_only=False):
        with self.connect() as conn:
            return conn.execute("""
                SELECT e.experiment_id::text, e.cycle_id::text, min(e.occurred_at) AS started_at,
                       max(e.occurred_at) AS last_updated, p.manifest->>'mode' AS mode
                FROM model_evaluation_events e JOIN model_evaluation_experiments p ON p.id=e.experiment_id
                WHERE (%s::uuid IS NULL OR e.experiment_id=%s::uuid)
                GROUP BY e.experiment_id, e.cycle_id, p.manifest
                HAVING NOT %s OR bool_or(e.payload->>'replay_complete' = 'true')
                ORDER BY max(e.occurred_at) DESC
                """, (experiment_id, experiment_id, terminal_only)).fetchall()

    def get(self, experiment_id, cycle_id):
        with self.connect() as conn:
            row = conn.execute("SELECT manifest FROM model_evaluation_experiments WHERE id=%s",
                               (experiment_id,)).fetchone()
            if not row:
                return None
            events = conn.execute("""
                SELECT payload FROM model_evaluation_events
                WHERE experiment_id=%s AND cycle_id=%s ORDER BY sequence
                """, (experiment_id, cycle_id)).fetchall()
        return snapshot(row["manifest"], cycle_id, [e["payload"] for e in events], self.labels) if events else None

    def incident_activity(self, incident_id):
        """Read the prediction timeline attached to an existing ticket."""
        with self.connect() as conn:
            return conn.execute("""
                SELECT count(*) FILTER (WHERE payload->>'is_anomaly' = 'true') AS abnormal_windows,
                       max(occurred_at) AS last_updated,
                       bool_or(payload->>'incident_status' = 'resolved') AS resolved
                FROM model_evaluation_events
                WHERE payload->>'incident_id' = %s
                """, (incident_id,)).fetchone()

    def current(self):
        manifest = self.active_manifest()
        if not manifest:
            return None
        cycles = self.cycles(manifest["experiment_id"])
        if cycles:
            return self.get(manifest["experiment_id"], cycles[0]["cycle_id"])
        return snapshot(manifest, None, [], self.labels)

    def history(self):
        history = []
        for cycle in self.cycles(terminal_only=True):
            result = self.get(cycle["experiment_id"], cycle["cycle_id"])
            if result["status"] == "completed":
                history.append(cycle)
        return history


def validated_key(manifest, event, labels):
    recording = event["recording_id"]
    sliding = manifest.get("allocation_unit") == "window"
    if (recording not in labels or event["deployment_mode"] != manifest["mode"]
            or manifest["recording_id"] not in (None, recording)):
        raise ValueError("Prediction metadata does not match the deployed recording.")
    if sliding and recording not in manifest["recordings"]:
        raise ValueError("Recording is absent from the deployment.")
    if not (sliding and event["event_type"] == "recording_complete"):
        role = (window_role(manifest["seed"], manifest["ratio"], event["machine_id"], recording,
                            event["window_end_seconds"]) if sliding else manifest["assignments"][recording])
        model = manifest["models"][role]
        if (role != event["model_role"] or event["registry_version"] != model["registry_version"]
                or event["mlflow_run_id"] != model["mlflow_run_id"] or event["algorithm"] != model["algorithm"]):
            raise ValueError("Prediction metadata does not match the deployed model.")
        if sliding and event["threshold"] != manifest["threshold_calibration"][role]["threshold"]:
            raise ValueError("Prediction threshold does not match deployment calibration.")
    UUID(event["replay_id"])
    if datetime.fromisoformat(event["timestamp"]).tzinfo is None:
        raise ValueError("Prediction timestamp requires a time zone.")
    if event["event_type"] == "recording_complete":
        if (type(event["windows"]) is not int or event["windows"] < 0
                or event["readings"] != len(labels[recording][0])
                or event["source_seconds"] != labels[recording][0][-1] + 1):
            raise ValueError("The recording completion does not cover the full source recording.")
        return f"complete:{recording}:{event['replay_id']}"
    if event["event_type"] != "window_prediction":
        raise ValueError("Unknown prediction event type.")
    UUID(event["prediction_id"])
    start, end, available = (event[key] for key in
                             ("window_start_seconds", "window_end_seconds", "prediction_available_seconds"))
    latency, score, threshold = (event[key] for key in ("inference_latency_ms", "anomaly_score", "threshold"))
    if (not all(type(t) is int for t in (start, end, available)) or not 0 <= start < end <= available
            or (sliding and (end - start != manifest["window_seconds"] or end % manifest["stride_seconds"]))
            or not all(math.isfinite(x) for x in (latency, score, threshold)) or latency < 0
            or type(event["is_anomaly"]) is not bool or event["is_anomaly"] != (score > threshold)
            or type(event["alert_triggered"]) is not bool
            or (event["alert_triggered"] and not event["alert_id"])):
        raise ValueError("Invalid prediction window.")
    return f"window:{recording}:{event['replay_id']}:{end}"


def snapshot(manifest, cycle, events, labels):
    """Derive live and completed metrics from the same durable prediction records."""
    sliding = manifest.get("allocation_unit") == "window"
    assignments = manifest.get("assignments", {})
    names = [name for name in manifest.get("recordings", sorted(assignments))
             if manifest["recording_id"] in (None, name)]
    predictions, completions = defaultdict(list), {}
    series, pairs = defaultdict(list), defaultdict(list)
    correct = defaultdict(int)
    step = 0
    for event in events:
        name = event["recording_id"]
        if event["event_type"] == "recording_complete":
            completions[name] = event
            continue
        role = event["model_role"]
        _, episodes = labels[name]
        actual = classify_window(event["window_start_seconds"], event["window_end_seconds"], episodes)
        predicted = event["is_anomaly"]
        predictions[name].append(event)
        pairs[role].append((actual, predicted))
        correct[role] += actual == predicted
        step += 1
        series[role].append({"window": step, "accuracy": correct[role] / len(pairs[role]),
                             "latency": event["inference_latency_ms"]})

    recordings = []
    closed = defaultdict(list)
    for name in names:
        role = assignments.get(name)
        rows = predictions[name]
        done = completions.get(name)
        complete = (done is not None and done["windows"] == len(rows)
                    and all(row["replay_id"] == done["replay_id"] for row in rows))
        counts = confusion_metrics(
            (classify_window(row["window_start_seconds"], row["window_end_seconds"], labels[name][1]),
             row["is_anomaly"]) for row in rows
        )
        alerts = sorted(row["prediction_available_seconds"] for row in rows if row["alert_triggered"])
        event_stats = None
        if complete and not sliding:
            event_stats = match_alerts(name, labels[name][1], alerts, done["source_seconds"])
            closed[role].append(event_stats)
        processed = 0
        if complete:
            processed = done["readings"]
        elif rows:
            latest = max(rows, key=lambda row: row["prediction_available_seconds"])
            processed = latest.get("processed_readings")
            if processed is None:
                processed = bisect_right(labels[name][0], latest["prediction_available_seconds"])
        recordings.append({"id": name, "role": role, "windows": counts["windows"], "accuracy": counts["accuracy"],
                           "readings": processed, "alerts": len(alerts),
                           "episodes": event_stats["episodes"] if event_stats else None,
                           "detected": event_stats["detected"] if event_stats else None,
                           "delay": summarize_events([event_stats])["median_detection_delay_seconds"] if event_stats else None,
                           "status": "completed" if complete else "running" if rows or done else "waiting"})

    roles = {}
    total_windows = sum(map(len, pairs.values()))
    for role, model in manifest["models"].items():
        if role == "challenger" and manifest["mode"] == "production":
            continue
        assigned_all = list(assignments.values()).count(role)
        rows = [r for r in recordings if r["role"] == role]
        latency = [point["latency"] for point in series[role]]
        metrics = confusion_metrics(pairs[role])
        event_metrics = summarize_events(closed[role])
        roles[role] = {"model": model, "target": manifest["ratio"] if role == "champion" else 1 - manifest["ratio"],
                       "assigned": assigned_all if not sliding else None,
                       "allocation": (len(pairs[role]) / total_windows if total_windows else None)
                       if sliding else assigned_all / len(assignments),
                       "processed": sum(r["status"] != "waiting" for r in rows),
                       "completed": len(closed[role]), "readings": sum(r["readings"] for r in rows),
                       **metrics, **event_metrics, "normal_windows": metrics["tn"] + metrics["fp"],
                       "anomalous_windows": metrics["fn"] + metrics["tp"],
                       "missed": event_metrics["episodes"] - event_metrics["detected"],
                       "mean_latency_ms": mean(latency) if latency else None,
                       "p95_latency_ms": percentile95(latency) if latency else None,
                       "series": series[role]}
    complete = bool(recordings) and all(row["status"] == "completed" for row in recordings)
    complete = complete and any(row["replay_complete"] for row in completions.values())
    return {"experiment_id": manifest["experiment_id"], "cycle_id": cycle, "roles": roles,
            "recordings": recordings, "mode": manifest["mode"], "interval": manifest["interval"],
            "dataset": manifest["split_version"], "ground_truth_available": bool(labels),
            "allocation_unit": "window" if sliding else "recording",
            "window_seconds": manifest.get("window_seconds", 30),
            "stride_seconds": manifest.get("stride_seconds", 30),
            "status": "completed" if complete else "running" if events else "waiting",
            "last_updated": max((row["timestamp"] for row in events), default=None)}
