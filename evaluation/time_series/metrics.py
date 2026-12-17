"""Shared source-time classification and incident metrics."""

from statistics import median


def classify_window(start, end, episodes):
    return any(onset < end and stop > start for onset, stop in episodes)


def confusion_metrics(pairs):
    counts = [0, 0, 0, 0]
    for actual, predicted in pairs:
        counts[2 * bool(actual) + bool(predicted)] += 1
    tn, fp, fn, tp = counts
    total = sum(counts)

    def divide(numerator, denominator):
        return numerator / denominator if denominator else 0.0

    return {"tn": tn, "fp": fp, "fn": fn, "tp": tp, "windows": total,
            "accuracy": divide(tn + tp, total) if total else None,
            "precision": divide(tp, tp + fp) if total else None,
            "recall": divide(tp, tp + fn) if total else None,
            "f1": divide(2 * tp, 2 * tp + fp + fn) if total else None}


def episode_intervals(labels):
    """Build half-open fault intervals from ordered (second, anomaly) labels."""
    intervals = []
    start = None
    for second, anomaly in labels:
        if anomaly and start is None:
            start = second
        elif not anomaly and start is not None:
            intervals.append([start, second])
            start = None
    if start is not None:
        intervals.append([start, second + 1])
    return intervals


def match_alerts(name, intervals, alerts, duration):
    """Assign confirmed alerts to labelled episodes on the recording timeline."""
    matches = []
    for start, end in intervals:
        first = next((alert for alert in alerts if start <= alert < end), None)
        matches.append({"start_seconds": start, "end_seconds": end,
                        "delay_seconds": first - start if first is not None else None})
    delays = [row["delay_seconds"] for row in matches if row["delay_seconds"] is not None]
    matched = sum(any(start <= alert < end for start, end in intervals) for alert in alerts)
    return {"experiment": name, "episodes": len(matches), "detected": len(delays),
            "false_alerts": len(alerts) - matched, "duplicate_alerts": matched - len(delays),
            "detection_delays_seconds": delays, "replay_seconds": duration,
            "episode_results": matches, "alert_times_seconds": alerts}


def summarize_events(rows):
    totals = {key: sum(row[key] for row in rows) for key in
              ("episodes", "detected", "false_alerts", "duplicate_alerts", "replay_seconds")}
    delays = [delay for row in rows for delay in row["detection_delays_seconds"]]
    return {**totals,
            "detection_rate": totals["detected"] / totals["episodes"] if totals["episodes"] else None,
            "false_alerts_per_recorded_hour": (3600 * totals["false_alerts"] / totals["replay_seconds"]
                                               if totals["replay_seconds"] else None),
            "median_detection_delay_seconds": median(delays) if delays else None}
