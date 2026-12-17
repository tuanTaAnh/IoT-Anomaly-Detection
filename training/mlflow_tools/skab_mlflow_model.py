"""MLflow model packaging for the fitted SKAB detector bundle."""

import joblib
import numpy as np
import pandas as pd
import mlflow
from mlflow.pyfunc import PythonModel


class SkabDetector(PythonModel):
    """Expose a fitted SKAB detector as an MLflow pyfunc model."""

    def load_context(self, context):
        """Load the Joblib bundle packaged by the comparison run."""
        self.bundle = joblib.load(context.artifacts["bundle"])

    def predict(self, context, model_input: pd.DataFrame):
        """Score extracted SKAB windows, with higher scores indicating more anomalous input."""
        if "feature_names" not in self.bundle:
            return -self.bundle["model"].score_samples(model_input)
        if isinstance(model_input, pd.DataFrame):
            if list(model_input.columns) != self.bundle["feature_names"]:
                raise ValueError("Supply the 16 named features in the recorded order.")
        values = np.asarray(model_input, dtype=float)
        scores = -self.bundle["model"].score_samples(values)
        return pd.DataFrame({"anomaly_score": scores, "is_anomaly": scores > self.bundle["threshold"]})


mlflow.models.set_model(SkabDetector())
