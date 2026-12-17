"""Contract shared by the SKAB experiment and local deployment."""

import hashlib
from pathlib import Path

import joblib
import numpy as np
import sklearn
import yaml
from mlflow import artifacts
from sklearn.ensemble import IsolationForest
from sklearn.utils.validation import check_is_fitted

from training.config import MODEL_NAME


def sha256(path):
    """Return the file's SHA-256 digest for provenance records."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_bundle(path):
    """Load a trusted Joblib bundle and check compatibility with the live processor."""
    bundle = joblib.load(path)
    model = bundle["model"]
    if not isinstance(model, IsolationForest):
        raise ValueError("The bundle must contain an Isolation Forest.")
    check_is_fitted(model)
    if (model.n_features_in_ != 16 or bundle["sklearn_version"] != sklearn.__version__
            or not np.isfinite(bundle["threshold"]) or not 0 < bundle["threshold"] <= 1
            or bundle["consecutive"] not in (2, 3) or not bundle.get("version")):
        raise ValueError("The bundle is incompatible with the SKAB processor.")
    return bundle


def download_bundle(version, target):
    """Load the artifact declared by the exact registered MLflow model version."""
    uri = f"models:/{MODEL_NAME}/{version}"
    model_dir = Path(artifacts.download_artifacts(artifact_uri=uri, dst_path=str(target)))
    model = yaml.safe_load((model_dir / "MLmodel").read_text())
    bundle_path = model_dir / model["flavors"]["python_function"]["artifacts"]["bundle"]["path"]
    return read_bundle(bundle_path)
