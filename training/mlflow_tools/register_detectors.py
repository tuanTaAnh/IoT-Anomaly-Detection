"""Track the validation sweep and publish a verified pair of SKAB model versions."""

from pathlib import Path
from tempfile import TemporaryDirectory

import joblib
import mlflow
import numpy as np
import pandas as pd
import sklearn
from mlflow import MlflowClient
from mlflow.models import infer_signature

from training.config import (DETECTOR_REGISTRY, EXPERIMENT_NAME, FOREST_RANDOM_STATE, PROVENANCE_FILES,
                             ROOT, TRACKING_URI)
from training.mlflow_tools.compare_skab import git_state
from training.mlflow_tools.skab_registry import sha256
from training.skab_data import REVISION, SPLIT_VERSION
from windowing import MIN_SAMPLES, SCALE_FLOOR, SENSORS, WARMUP_SECONDS, WINDOW_SECONDS

FEATURE_NAMES = [f"{stat}_{sensor}" for stat in ("relative_median_shift", "relative_IQR") for sensor in SENSORS]


def log_validation(fits, decision, split):
    """Persist all calibration results and the selection before scoring the offline model selection set."""
    mlflow.set_tracking_uri(TRACKING_URI)
    mlflow.set_registry_uri(TRACKING_URI)
    mlflow.set_experiment(EXPERIMENT_NAME)
    sources = {*PROVENANCE_FILES, "training/mlflow_tools/register_detectors.py", "training/streaming_data.py"}
    source = {"git_commit": git_state("rev-parse", "HEAD"), "dirty": bool(git_state("status", "--porcelain")),
              "dataset_revision": REVISION, "split_version": SPLIT_VERSION, "split": split,
              "model_selection_dataset": "offline_test",
              "code_sha256": {p: sha256(ROOT / p) for p in sorted(sources)}}
    contract = dict(feature_names=FEATURE_NAMES, sensors=list(SENSORS), window_seconds=WINDOW_SECONDS,
                    warmup_seconds=WARMUP_SECONDS, min_samples=MIN_SAMPLES, min_reference_samples=2 * MIN_SAMPLES,
                    scale_floor=SCALE_FLOOR.tolist(), score_direction="higher_is_more_anomalous",
                    scoring="negative score_samples", comparison="strictly greater than threshold")
    for fit in fits:
        with mlflow.start_run(run_name=fit["name"]) as run:
            fit["run_id"] = run.info.run_id
            mlflow.set_tags({"comparison_id": decision["comparison_id"], "algorithm": fit["algorithm"]})
            mlflow.log_params({**fit["params"], "quantile": fit["quantile"], "threshold": fit["threshold"],
                               "consecutive": fit["consecutive"], "window_seconds": WINDOW_SECONDS,
                               "warmup_seconds": WARMUP_SECONDS, "git_commit": source["git_commit"],
                               "dataset_revision": REVISION, "features": len(FEATURE_NAMES),
                               "random_seed": FOREST_RANDOM_STATE if fit["algorithm"] == "isolation-forest" else "n/a"})
            mlflow.log_metrics({f"val_{k}": v for k, v in fit["metrics"].items() if v is not None})
            mlflow.log_metric("fit_seconds", fit["fit_seconds"])
            mlflow.log_dict([{k: v for k, v in trial.items() if k != "delays"} for trial in fit["trials"]],
                            "calibration.json")
            mlflow.log_dict(source, "source.json")
            mlflow.log_dict({"version": SPLIT_VERSION, "recordings": split}, "dataset_split.json")
            mlflow.log_dict(contract, "features.json")
            mlflow.log_dict(decision, "validation_decision.json")
    return contract, source


def verify_model(uri, candidate, samples):
    """Verify the public pyfunc scores and binary predictions against the fitted estimator."""
    loaded = mlflow.pyfunc.load_model(uri)
    metadata = loaded.metadata.metadata
    bundle = loaded.unwrap_python_model().bundle
    expected_metadata = {"threshold": candidate["threshold"], "algorithm": candidate["algorithm"],
                         "consecutive": candidate["consecutive"], "feature_names": FEATURE_NAMES}
    if any(metadata[key] != value or bundle[key] != value for key, value in expected_metadata.items()):
        raise ValueError(f"{uri} did not preserve the detector configuration.")
    if candidate["algorithm"] == "one-class-svm":
        expected_scaler = candidate["model"].named_steps["standardscaler"]
        actual_scaler = bundle["model"].named_steps["standardscaler"]
        np.testing.assert_array_equal(actual_scaler.mean_, expected_scaler.mean_)
        np.testing.assert_array_equal(actual_scaler.scale_, expected_scaler.scale_)
    predicted = loaded.predict(samples)
    expected = -candidate["model"].score_samples(samples.to_numpy())
    np.testing.assert_allclose(predicted["anomaly_score"], expected, rtol=1e-12, atol=1e-12)
    np.testing.assert_array_equal(predicted["is_anomaly"], expected > candidate["threshold"])
    return loaded


def publish_pair(finalists, validation, offline, decision, contract, source, samples):
    """Register and reload both exact versions before switching their aliases."""
    client = MlflowClient()
    versions = {}
    for alias, fit in finalists.items():
        name = fit["algorithm"]
        metadata = {**contract, **fit["params"], "algorithm": name, "threshold": fit["threshold"],
                    "consecutive": fit["consecutive"], "version": fit["name"], "role": alias,
                    "sklearn_version": sklearn.__version__, "comparison_id": decision["comparison_id"],
                    "run_id": fit["run_id"], "source": source, "validation": fit["metrics"],
                    "selection_reason": decision["reason"], "model_selection_dataset": "offline_test",
                    "split_version": SPLIT_VERSION}
        with mlflow.start_run(run_id=fit["run_id"]), TemporaryDirectory() as work:
            mlflow.log_dict(decision, "offline_selection_decision.json")
            mlflow.set_tags({"role": alias, "model_selection_dataset": "offline_test"})
            for split, result in [("val", validation[name]), ("offline_test", offline[name])]:
                metrics, rows, _ = result
                mlflow.log_dict({"metrics": metrics, "recordings": rows}, f"{split}_recordings.json")
                mlflow.log_metrics({f"{split}_{k}": v for k, v in metrics.items() if v is not None})
            path = Path(work) / "skab.joblib"
            joblib.dump({**metadata, "model": fit["model"]}, path, compress=3)
            sample_scores = -fit["model"].score_samples(samples.to_numpy())
            signature = infer_signature(samples, pd.DataFrame({
                "anomaly_score": sample_scores, "is_anomaly": sample_scores > fit["threshold"],
            }))
            logged = mlflow.pyfunc.log_model(
                name=name, python_model=str(Path(__file__).with_name("skab_mlflow_model.py")),
                artifacts={"bundle": str(path)}, metadata=metadata, signature=signature,
                input_example=samples.head(2),
                pip_requirements=[f"mlflow=={mlflow.__version__}", f"scikit-learn=={sklearn.__version__}",
                                  f"joblib=={joblib.__version__}", f"numpy=={np.__version__}", f"pandas=={pd.__version__}"])
            version = mlflow.register_model(logged.model_uri, DETECTOR_REGISTRY, tags={
                "algorithm": name, "comparison_id": decision["comparison_id"], "run_id": fit["run_id"],
                "dataset_revision": REVISION, "git_commit": source["git_commit"],
                "selection_reason": decision["reason"], "model_selection_dataset": "offline_test",
                "split_version": SPLIT_VERSION})
            versions[alias] = version.version
            verify_model(f"models:/{DETECTOR_REGISTRY}/{version.version}", fit, samples)

    previous = client.get_registered_model(DETECTOR_REGISTRY).aliases
    updated = []
    try:
        for alias, version in versions.items():
            client.set_registered_model_alias(DETECTOR_REGISTRY, alias, version)
            updated.append(alias)
        for alias, fit in finalists.items():
            assert client.get_model_version_by_alias(DETECTOR_REGISTRY, alias).version == versions[alias]
            verify_model(f"models:/{DETECTOR_REGISTRY}@{alias}", fit, samples)
    except Exception:
        for alias in reversed(updated):
            if alias in previous:
                client.set_registered_model_alias(DETECTOR_REGISTRY, alias, previous[alias])
            else:
                client.delete_registered_model_alias(DETECTOR_REGISTRY, alias)
        raise
    return versions
