"""Stage and activate a pair of immutable SKAB registry versions."""

import hashlib
import json
import math
import random
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID, uuid4

import joblib
import mlflow
import numpy as np
import pandas as pd
import sklearn
from mlflow import MlflowClient
from sklearn.utils.validation import check_is_fitted

from training.config import DETECTOR_REGISTRY, ROOT, SKAB_ARCHIVE
from training.mlflow_tools.register_detectors import FEATURE_NAMES
from training.skab_data import NORMAL_RECORDING, REVISION, SPLIT_VERSION, VALIDATION, prepare_rows, read_raw_runs
from training.train_skab import build_sliding_windows, episode_intervals, training_matrix
from evaluation.time_series.metrics import classify_window, confusion_metrics
from windowing import SLIDING_STRIDE_SECONDS, MIN_SAMPLES, SCALE_FLOOR, SENSORS, WARMUP_SECONDS, WINDOW_SECONDS

RUNTIME = ROOT / "evaluation/time_series/runtime"
ACTIVE_PAIR = RUNTIME / "active.json"


def assign(recordings, ratio, seed):
    if not math.isfinite(ratio) or not 0 <= ratio <= 1:
        raise ValueError("Champion traffic ratio must be between zero and one.")
    ordered = sorted(set(recordings))
    random.Random(seed).shuffle(ordered)
    count = math.floor(len(ordered) * ratio + 0.5)
    return {name: "champion" if index < count else "challenger" for index, name in enumerate(ordered)}


def download_pair(client, targets):
    raw = read_raw_runs(SKAB_ARCHIVE)
    sample = pd.DataFrame(training_matrix(prepare_rows(raw[NORMAL_RECORDING], NORMAL_RECORDING))[:8],
                          columns=FEATURE_NAMES)
    expected = {"feature_names": FEATURE_NAMES, "window_seconds": WINDOW_SECONDS,
                "warmup_seconds": WARMUP_SECONDS, "min_samples": MIN_SAMPLES,
                "min_reference_samples": 2 * MIN_SAMPLES, "sensors": list(SENSORS),
                "scale_floor": SCALE_FLOOR.tolist(), "score_direction": "higher_is_more_anomalous",
                "scoring": "negative score_samples", "sklearn_version": sklearn.__version__}
    pair = {}
    for role, version in targets.items():
        record = (client.get_model_version(DETECTOR_REGISTRY, version) if version is not None
                  else client.get_model_version_by_alias(DETECTOR_REGISTRY, role))
        if record.status != "READY":
            raise ValueError(f"{role} version {record.version} is not ready.")
        loaded = mlflow.pyfunc.load_model(f"models:/{DETECTOR_REGISTRY}/{record.version}")
        bundle = loaded.unwrap_python_model().bundle
        check_is_fitted(bundle["model"])
        run_id = record.tags.get("run_id") or record.run_id
        run = client.get_run(run_id)
        if (any(bundle.get(key) != value for key, value in expected.items())
                or bundle["model"].n_features_in_ != len(FEATURE_NAMES)
                or bundle["run_id"] != run_id or bundle["source"]["dataset_revision"] != REVISION
                or bundle["source"]["split_version"] != SPLIT_VERSION
                or bundle["comparison_id"] != run.data.tags["comparison_id"]
                or bundle["threshold"] != float(run.data.params["threshold"])
                or bundle["consecutive"] != int(run.data.params["consecutive"])
                or not math.isfinite(bundle["threshold"])):
            raise ValueError(f"{role} bundle violates the SKAB inference contract.")
        scores = -bundle["model"].score_samples(sample.to_numpy())
        prediction = loaded.predict(sample)
        if not np.isfinite(scores).all():
            raise ValueError("Model produced a non-finite score.")
        np.testing.assert_allclose(scores, prediction["anomaly_score"], rtol=1e-12, atol=1e-12)
        np.testing.assert_array_equal(scores > bundle["threshold"], prediction["is_anomaly"])
        provenance = {"registered_model_name": DETECTOR_REGISTRY, "registry_version": str(record.version),
                      "mlflow_run_id": run_id, "algorithm": bundle["algorithm"], "deployment_role": role,
                      "skab_revision": REVISION, "split_version": SPLIT_VERSION,
                      "comparison_id": bundle["comparison_id"],
                      "evaluation_git_commit": bundle["source"]["git_commit"],
                      "evaluation_worktree_dirty": bundle["source"]["dirty"]}
        pair[role] = {**bundle, "version": bundle["algorithm"], "provenance": provenance,
                      "calibration_quantile": float(run.data.params["quantile"])}
    if pair["champion"]["provenance"]["registry_version"] == pair["challenger"]["provenance"]["registry_version"]:
        raise ValueError("Select distinct registered versions for the two roles.")
    return pair


def calibrate_sliding(pair):
    """Preserve each registered quantile and calibrate on the original validation recordings."""
    raw = read_raw_runs(SKAB_ARCHIVE)
    features, actual = [], []
    for name in sorted(VALIDATION):
        rows = prepare_rows(raw[name], name)
        intervals = episode_intervals(rows)
        for end, _, vector in build_sliding_windows(rows):
            features.append(vector)
            actual.append(classify_window(end - WINDOW_SECONDS, end, intervals))
    truth = np.asarray(actual, dtype=bool)
    report = {}
    for role, bundle in pair.items():
        scores = -bundle["model"].score_samples(np.stack(features))
        previous = bundle["threshold"]
        quantile = bundle["calibration_quantile"]
        threshold = float(np.quantile(scores[~truth], quantile))
        bundle["threshold"] = threshold
        report[role] = {"registered_threshold": previous, "threshold": threshold, "quantile": quantile,
                        "registered_threshold_metrics": confusion_metrics(zip(truth, scores > previous)),
                        "sliding_threshold_metrics": confusion_metrics(zip(truth, scores > threshold))}
    return report


def write_pointer(value):
    RUNTIME.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=RUNTIME, mode="w", delete=False) as stream:
        json.dump(value, stream, indent=2)
    Path(stream.name).replace(ACTIVE_PAIR)


def deploy_pair(args, compose):
    if args.interval <= 0 or not math.isfinite(args.interval):
        raise ValueError("Replay interval must be positive and finite.")
    if args.mode == "ab" and args.fixture != "streaming":
        raise ValueError("A/B uses the reserved streaming fixture.")
    fixture = (ROOT / "evaluation/time_series/sensor_readings.json" if args.fixture == "streaming"
               else ROOT / "machine-simulator/data/skab_replay.json")
    readings = json.loads(fixture.read_text())
    recordings = list(dict.fromkeys(row["recording_id"] for row in readings))
    ratio = args.ratio if args.mode == "ab" else 1
    if not math.isfinite(ratio) or not 0 <= ratio <= 1:
        raise ValueError("Champion traffic ratio must be between zero and one.")
    if args.recording_id and args.recording_id not in recordings:
        raise ValueError("The selected recording is absent from the fixture.")
    mlflow.set_tracking_uri(args.tracking_uri)
    mlflow.set_registry_uri(args.tracking_uri)
    pair = download_pair(MlflowClient(), {"champion": args.champion_version, "challenger": args.challenger_version})
    calibration = calibrate_sliding(pair)
    experiment_id = str(uuid4())
    directory = RUNTIME / experiment_id
    directory.mkdir(parents=True)
    bundle_path = directory / "models.joblib"
    joblib.dump(pair, bundle_path, compress=3)
    shutil.copyfile(fixture, directory / "sensor_readings.json")
    manifest = {
        "experiment_id": experiment_id, "mode": "ab_testing" if args.mode == "ab" else "production",
        "fixture": args.fixture, "recording_id": args.recording_id, "interval": args.interval,
        "once": args.once, "start_paused": not args.start, "seed": args.seed, "ratio": args.ratio if args.mode == "ab" else 1,
        "dataset_revision": REVISION, "split_version": SPLIT_VERSION, "recordings": recordings,
        "allocation_unit": "window", "window_seconds": WINDOW_SECONDS, "stride_seconds": SLIDING_STRIDE_SECONDS,
        "threshold_calibration": calibration,
        "deployed_at": datetime.now(timezone.utc).isoformat(),
        "models": {role: model["provenance"] for role, model in pair.items()},
        "bundle_sha256": hashlib.sha256(bundle_path.read_bytes()).hexdigest(),
        "sensor_sha256": hashlib.sha256(fixture.read_bytes()).hexdigest(),
    }
    (directory / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")

    activate_pair(manifest, compose)
    print(json.dumps({**manifest, "status": "active"}, indent=2))



def restore_pair(experiment_id, compose):
    """Reactivate a previously staged pair by its immutable experiment ID."""
    directory = RUNTIME / str(UUID(experiment_id))
    manifest = json.loads((directory / "manifest.json").read_text())
    if manifest["experiment_id"] != directory.name:
        raise ValueError("The manifest belongs to a different experiment.")
    for filename, key in (("models.joblib", "bundle_sha256"), ("sensor_readings.json", "sensor_sha256")):
        if hashlib.sha256((directory / filename).read_bytes()).hexdigest() != manifest[key]:
            raise ValueError(f"{filename} does not match the saved deployment.")
    activate_pair({**manifest, "start_paused": True}, compose)

def wait_for_log(compose, service, marker, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        logs = compose("logs", "--no-log-prefix", service, capture=True)
        if any(line.startswith(marker) for line in logs.splitlines()):
            return
        time.sleep(1)
    raise RuntimeError(f"{service} did not confirm startup: {marker}")


def activate_pair(manifest, compose):
    """Build and start the pair, restoring the previous manifests and images on failure."""
    from training.mlflow_tools.deploy_skab import run

    services = ("iot-processor", "machine-simulator")
    config = json.loads(compose("config", "--format", "json", capture=True))
    images = {}
    running = set()
    for service in services:
        tag = config["services"][service].get("image") or f"{config['name']}-{service}"
        container = compose("ps", "-aq", service, capture=True).strip()
        if container:
            previous = json.loads(run("docker", "inspect", container, capture=True))[0]
            images[tag] = previous["Image"]
            if previous["State"]["Running"]:
                running.add(service)

    previous = json.loads(ACTIVE_PAIR.read_text()) if ACTIVE_PAIR.exists() else None
    changed = False
    try:
        # Keep previous image IDs even when the regular tags are replaced.
        compose("build", *services)
        compose("stop", "machine-simulator")
        changed = True
        write_pointer(manifest)
        compose("up", "-d", "--no-deps", "--no-build", "--force-recreate", "iot-processor")
        wait_for_log(compose, "iot-processor", f"SKAB deployment loaded {manifest['experiment_id']}")
        compose("up", "-d", "--no-deps", "--no-build", "--force-recreate", "machine-simulator")
        wait_for_log(compose, "machine-simulator", "Replaying ")
    except (Exception, KeyboardInterrupt):
        for tag, image in images.items():
            run("docker", "tag", image, tag)
        if changed:
            if previous is None:
                ACTIVE_PAIR.unlink(missing_ok=True)
            else:
                write_pointer(previous)
            if running:
                compose("up", "-d", "--no-deps", "--no-build", "--force-recreate", *sorted(running))
            stopped = set(services) - running
            if stopped:
                compose("stop", *sorted(stopped))
        raise
