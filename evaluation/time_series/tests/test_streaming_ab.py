"""Regression checks for recording assignments, pinned inference and rollback."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import joblib
import sklearn

from training.mlflow_tools import dual_deployment
from routing import RecordingRouter


class Scores:
    """A fitted-score stand-in for the routing and signed threshold checks."""

    def score_samples(self, features):
        return [0.2 for _ in features]


class StreamingABTests(unittest.TestCase):
    def test_assignment_counts_and_input_order_independence(self):
        names = [f"SKAB-S{i:02}" for i in range(1, 15)]
        for ratio, expected in ((0.7, 10), (0.5, 7), (1, 14), (0, 0)):
            assignment = dual_deployment.assign(names, ratio, 516)
            self.assertEqual(list(assignment.values()).count("champion"), expected)
            self.assertEqual(assignment, dual_deployment.assign(reversed(names), ratio, 516))

    def test_router_accepts_negative_threshold_and_scores_only_assigned_model(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            (folder / "test").mkdir()
            models = {
                role: {"model": Scores(), "version": role, "sklearn_version": sklearn.__version__,
                       "threshold": threshold, "consecutive": 2, "provenance": {"algorithm": role}}
                for role, threshold in (("champion", 0.1), ("challenger", -0.3))
            }
            bundle = folder / "test/models.joblib"
            joblib.dump(models, bundle)
            path = folder / "active.json"
            path.write_text(json.dumps({
                "experiment_id": "test", "mode": "ab_testing", "assignments": {"R1": "challenger"},
                "bundle_sha256": hashlib.sha256(bundle.read_bytes()).hexdigest(),
                "models": {role: model["provenance"] for role, model in models.items()},
            }))
            from windowing import SENSORS
            router = RecordingRouter(path)
            predictions, alerts = [], []
            for t in range(151):
                reading = {"experiment_id": "test", "replay_cycle_id": "cycle", "replay_id": "R1",
                           "recording_id": "R1", "machine_id": "PUMP-01", "elapsed_seconds": t,
                           "timestamp": str(t), "source_timestamp": str(t), "event_id": str(t),
                           "sensors": dict.fromkeys(SENSORS, 1),
                           "recording_complete": t == 150, "replay_complete": t == 150}
                prediction, alert, completion = router.process(reading)
                self.assertEqual(router.process(reading), (None, None, None))
                if prediction:
                    predictions.append(prediction)
                if alert:
                    alerts.append(alert)
            self.assertEqual([p["window_end_seconds"] for p in predictions], [120, 150])
            self.assertTrue(all(p["model_role"] == "challenger" and p["is_anomaly"] for p in predictions))
            self.assertEqual(len(alerts), 1)
            self.assertEqual(completion["readings"], 151)
            self.assertEqual(completion["windows"], 2)

    def test_failed_activation_restores_prior_pointer_and_images(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "active.json"
            path.write_text('{"experiment_id":"before"}')
            calls = []

            def compose(*args, **kwargs):
                calls.append(args)
                if args[0] == "config":
                    return json.dumps({"name": "demo", "services": {
                        "iot-processor": {}, "machine-simulator": {},
                    }})
                if args[0] == "ps":
                    return args[-1]

            with patch.object(dual_deployment, "RUNTIME", Path(work)), patch.object(
                dual_deployment, "ACTIVE_PAIR", path
            ), patch.object(
                dual_deployment, "wait_for_log", side_effect=RuntimeError("startup failed")
            ), patch("training.mlflow_tools.deploy_skab.run",
                     return_value='[{"Image":"previous-image","State":{"Running":true}}]') as docker:
                with self.assertRaisesRegex(RuntimeError, "startup failed"):
                    dual_deployment.activate_pair({"experiment_id": "after"}, compose)
                self.assertEqual(json.loads(path.read_text())["experiment_id"], "before")
                self.assertIn(("docker", "tag", "previous-image", "demo-iot-processor"),
                              [call.args for call in docker.call_args_list])
            self.assertEqual(calls[-1][-2:], ("iot-processor", "machine-simulator"))


if __name__ == "__main__":
    unittest.main()
