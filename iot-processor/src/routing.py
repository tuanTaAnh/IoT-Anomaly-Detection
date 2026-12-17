"""Route complete SKAB recordings to the models pinned by a deployment."""

import hashlib
import json
from datetime import datetime, timezone
from collections import Counter
import logging
from pathlib import Path
from time import perf_counter_ns
from uuid import NAMESPACE_URL, uuid5

import joblib
import sklearn

from detector import Detector, build_alert
from window_routing import window_role
from windowing import INCIDENT_CONFIRMATION_WINDOWS, IncidentConfirmation, SlidingWindowFeatures, WINDOW_SECONDS


class RecordingRouter:
    def __init__(self, path: Path):
        self.manifest = json.loads(path.read_text())
        model_path = path.parent / self.manifest["experiment_id"] / "models.joblib"
        if hashlib.sha256(model_path.read_bytes()).hexdigest() != self.manifest["bundle_sha256"]:
            raise ValueError("The pinned model bundle checksum does not match the deployment.")
        self.models = joblib.load(model_path)
        if set(self.models) != {"champion", "challenger"}:
            raise ValueError("The deployment requires both models.")
        for role, bundle in self.models.items():
            if (bundle["sklearn_version"] != sklearn.__version__
                    or bundle["provenance"] != self.manifest["models"][role]):
                raise ValueError(f"The {role} bundle does not match the deployment.")
        self.ignored = Counter()
        self.session = None
        self.last_seconds = -1
        self.detector = None

    def process(self, reading):
        """Return a window prediction, confirmed alert and recording completion when available."""
        recording = reading["recording_id"]
        experiment = self.manifest["experiment_id"]
        role = self.manifest["assignments"].get(recording)
        if reading.get("experiment_id") != experiment or not role:
            reason = "unknown experiment" if reading.get("experiment_id") != experiment else "unknown recording"
            self.ignored[reason] += 1
            if self.ignored[reason] == 1:
                logging.warning("Ignoring telemetry from %s (%s).", recording, reason)
            return None, None, None

        session = reading["replay_id"]
        seconds = reading["elapsed_seconds"]
        if session != self.session:
            # A processor that joins mid-recording must wait for a fresh reference.
            if seconds != 0:
                return None, None, None
            self.session = session
            self.last_seconds = -1
            self.detector = Detector(self.models[role])
            self.readings = self.windows = 0
            self.started_at = reading["timestamp"]

        if seconds <= self.last_seconds:
            return None, None, None

        self.last_seconds = seconds
        self.readings += 1
        run = {"experiment_id": experiment, "replay_cycle_id": reading["replay_cycle_id"],
               "replay_id": session, "recording_id": recording, "machine_id": reading["machine_id"],
               "deployment_mode": self.manifest["mode"], "model_role": role,
               **self.models[role]["provenance"]}
        result = self.detector.score(reading)
        prediction = alert = completion = None
        if result:
            window, alert = result
            self.windows += 1
            identifier = uuid5(NAMESPACE_URL, f"{experiment}:{session}:{window['window_end_seconds']}")
            prediction = {**run, **window, "event_type": "window_prediction",
                          "prediction_id": str(identifier), "processed_readings": self.readings,
                          "timestamp": datetime.now(timezone.utc).isoformat()}
            if alert:
                for key in ("experiment_id", "replay_cycle_id", "model_role", "deployment_mode"):
                    alert[key] = run[key]
                alert["prediction_id"] = str(identifier)
        if reading.get("recording_complete"):
            completion = {**run, "event_type": "recording_complete", "readings": self.readings,
                          "windows": self.windows, "source_seconds": seconds + 1,
                          "started_at": self.started_at, "timestamp": datetime.now(timezone.utc).isoformat(),
                          "replay_complete": reading["replay_complete"]}
        return prediction, alert, completion


class WindowRouter(RecordingRouter):
    """Score one model per window while preserving shared feature and incident state."""

    def __init__(self, path):
        super().__init__(path)
        self.sessions = {}
        self.recordings = set(self.manifest["recordings"])

    def process_many(self, reading):
        experiment = self.manifest["experiment_id"]
        recording = reading["recording_id"]
        machine = reading["machine_id"]
        replay = reading["replay_id"]
        seconds = reading["elapsed_seconds"]
        if reading.get("experiment_id") != experiment or recording not in self.recordings:
            return

        state = self.sessions.get(machine)
        if state is None or state["replay_id"] != replay:
            if seconds != 0:
                return
            state = {"replay_id": replay, "last": -1, "readings": 0, "windows": 0,
                     "started_at": reading["timestamp"], "features": SlidingWindowFeatures(),
                     "confirmation": IncidentConfirmation()}
            self.sessions[machine] = state
        if seconds <= state["last"]:
            return
        state["last"] = seconds
        state["readings"] += 1
        run = {"experiment_id": experiment, "replay_cycle_id": reading["replay_cycle_id"],
               "replay_id": replay, "recording_id": recording, "machine_id": machine,
               "deployment_mode": self.manifest["mode"]}
        confirmation = state["confirmation"]
        for (end, observed, features, median, reference), sample in state["features"].add(
            seconds, reading["sensors"], reading
        ):
            role = window_role(self.manifest["seed"], self.manifest["ratio"], machine, recording, end)
            bundle = self.models[role]
            start = perf_counter_ns()
            score = float(-bundle["model"].score_samples([features])[0])
            abnormal = score > bundle["threshold"]
            latency = (perf_counter_ns() - start) / 1e6
            action = confirmation.update(end, abnormal)
            alert = None
            identifier = str(uuid5(NAMESPACE_URL, f"{experiment}:{machine}:{replay}:{end}"))
            if action == "opened":
                alert = build_alert(sample, bundle, end, observed, score, median, reference)
                alert["detector"]["consecutive_windows"] = INCIDENT_CONFIRMATION_WINDOWS
                confirmation.incident_id = alert["event_id"]
                alert.update(run, prediction_id=identifier)
            incident_id = confirmation.incident_id
            if action == "resolved":
                confirmation.incident_id = None
            state["windows"] += 1
            yield ({**run, **bundle["provenance"], "model_role": role, "event_type": "window_prediction",
                    "prediction_id": identifier, "processed_readings": state["readings"],
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "window_start_seconds": end - WINDOW_SECONDS, "window_end_seconds": end,
                    "prediction_available_seconds": observed, "anomaly_score": score, "threshold": bundle["threshold"],
                    "is_anomaly": abnormal, "alert_triggered": alert is not None, "alert_id": alert["event_id"] if alert else None,
                    "incident_id": incident_id, "incident_status": action or ("open" if incident_id else None),
                    "inference_latency_ms": latency, "features": features.tolist(),
                    "source_timestamp": sample["source_timestamp"], "sensor_event_id": sample["event_id"]},
                   alert, None)
        if reading.get("recording_complete"):
            yield None, None, {**run, "event_type": "recording_complete", "readings": state["readings"],
                               "windows": state["windows"], "source_seconds": seconds + 1,
                               "started_at": state["started_at"], "timestamp": datetime.now(timezone.utc).isoformat(),
                               "replay_complete": reading["replay_complete"]}
            self.sessions.pop(machine)
