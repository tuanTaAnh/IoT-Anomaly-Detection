"""Fit SKAB detectors and select configurations using complete validation recordings."""

from time import perf_counter, perf_counter_ns

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.model_selection import ParameterGrid
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import OneClassSVM

from training.config import ALERT_RULES, FOREST_RANDOM_STATE, THRESHOLD_QUANTILES
from training.mlflow_tools.compare_skab import detected_episodes, summarize, window_metrics
from training.train_skab import evaluate, score_runs
from windowing import WINDOW_SECONDS


def latency(model, samples):
    """Time one scaled/scored vector per call after ten warm-ups, in milliseconds."""
    probes = samples[np.linspace(0, len(samples) - 1, 32, dtype=int)]
    for x in probes[:10]:
        model.score_samples(x[None, :])
    times = []
    for _ in range(3):
        for x in probes:
            start = perf_counter_ns()
            -model.score_samples(x[None, :])[0]
            times.append((perf_counter_ns() - start) / 1e6)
    return {"mean_ms": np.mean(times).item(), "p95_ms": np.percentile(times, 95).item()}


def assess(scores, threshold, consecutive):
    """Measure window classification before confirmation and incidents after it."""
    rows = evaluate(scores, threshold, consecutive)
    metrics = {**summarize(rows), **window_metrics(scores, threshold)}
    metrics["missed"] = metrics["episodes"] - metrics["detected"]
    metrics["nuisance"] = metrics["false_alerts"] + metrics["duplicate_alerts"]
    return metrics, rows


def select(candidates):
    """Resolve ties on the intersection of episodes detected by the remaining candidates."""
    pool = list(candidates)

    def narrow(key, best, reason):
        nonlocal pool
        value = best(key(candidate) for candidate in pool)
        pool = [candidate for candidate in pool if key(candidate) == value]
        return (pool[0], reason) if len(pool) == 1 else None

    for metric, best in [("detection_rate", max), ("nuisance", min)]:
        result = narrow(lambda c: c["metrics"][metric], best, metric)
        if result:
            return result
    common = set.intersection(*(set(c["delays"]) for c in pool))
    if common:
        result = narrow(lambda c: np.median([c["delays"][key] for key in common]),
                        min, "median delay on jointly detected episodes")
        if result:
            return result
    for metric, best in [("f1", max), ("mean_ms", min)]:
        result = narrow(lambda c: c["metrics"][metric], best, metric)
        if result:
            return result
    return next((c for c in pool if c["algorithm"] == "isolation-forest"), pool[0]), "stable baseline tie-break"


def tune(algorithm, grid, train, validation, probes):
    """Fit once per parameter set and calibrate thresholds on normal validation windows."""
    fits = []
    for index, params in enumerate(ParameterGrid(grid), 1):
        model = (IsolationForest(**params, random_state=FOREST_RANDOM_STATE)
                 if algorithm == "isolation-forest" else make_pipeline(StandardScaler(), OneClassSVM(**params)))
        start = perf_counter()
        model.fit(train)
        fit_seconds = perf_counter() - start
        scores = score_runs(model, validation)
        healthy = [score for run in scores.values() for end, _, score in run["scores"]
                   if not any(a < end and b > end - WINDOW_SECONDS for a, b in run["intervals"])]
        timing = latency(model, probes)
        trials = []
        for q in THRESHOLD_QUANTILES:
            threshold = float(np.quantile(healthy, q))
            for consecutive in ALERT_RULES.values():
                metrics, rows = assess(scores, threshold, consecutive)
                trials.append(dict(algorithm=algorithm, params=params, quantile=q, threshold=threshold,
                                   consecutive=consecutive, metrics={**metrics, **timing},
                                   delays=detected_episodes(rows)))
        selected, reason = select(trials)
        fits.append(dict(**selected, model=model, trials=trials, reason=reason, fit_seconds=fit_seconds,
                         name=f"{algorithm}-{index:02}"))
    return fits


def leaderboard(fits):
    """Show the best calibration for each fit in validation selection order."""
    remaining = list(fits)
    rows = []
    while remaining:
        best, _ = select(remaining)
        remaining.remove(best)
        rows.append({"run": best["name"], **best["params"], "threshold": best["threshold"],
                     "streak": best["consecutive"], **{key: best["metrics"][key] for key in
                         ("detected", "false_alerts", "duplicate_alerts", "median_detection_delay_seconds", "f1")}})
    return pd.DataFrame(rows).set_index("run")


def evaluate_final(candidate, runs):
    """Evaluate the frozen model and rule on one split."""
    scores = score_runs(candidate["model"], runs)
    metrics, rows = assess(scores, candidate["threshold"], candidate["consecutive"])
    return metrics, rows, scores
