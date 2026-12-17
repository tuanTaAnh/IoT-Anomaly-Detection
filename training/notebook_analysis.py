"""Data quality, plots, and error analysis for the SKAB notebook."""

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from training.skab_data import CSV_FIELDS, NORMAL_RECORDING
from training.train_skab import build_windows
from windowing import MIN_SAMPLES, WARMUP_SECONDS, WINDOW_SECONDS


def audit_recordings(raw_runs, eda_names):
    """Summarize raw sensor and timestamp quality before training preparation."""
    numeric_frames, channel_checks, recording_checks, invalid_examples = {}, [], [], []
    for name in eda_names:
        raw = pd.DataFrame(raw_runs[name])
        tokens = raw[list(CSV_FIELDS)].apply(lambda col: col.astype("string").str.strip())
        blank = tokens.isna() | tokens.eq("")
        numeric = tokens.apply(pd.to_numeric, errors="coerce")
        explicit_nonfinite = tokens.apply(lambda col: col.str.lower().isin(
            {"nan", "+nan", "-nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"}))
        malformed = ~blank & numeric.isna() & ~explicit_nonfinite
        nonfinite = explicit_nonfinite | numeric.isin([np.inf, -np.inf])
        time_text = raw["datetime"].astype("string").str.strip()
        time_blank = time_text.isna() | time_text.eq("")
        times = pd.to_datetime(time_text, format="ISO8601", errors="coerce")
        gaps = times.dropna().drop_duplicates().sort_values().diff().dt.total_seconds()
        recording_checks.append({
            "recording": name, "rows": len(raw), "blank_timestamp": int(time_blank.sum()),
            "invalid_timestamp": int((times.isna() & ~time_blank).sum()),
            "duplicate_timestamp": int(times.dropna().duplicated().sum()),
            "out_of_order": int(times.diff().dt.total_seconds().lt(0).sum()),
            "repeated_sensor_vectors": int(numeric.duplicated().sum()),
            "duplicate_rows": int(raw.duplicated().sum()),
            "gaps_over_1s": int(gaps.gt(1).sum()), "max_gap_s": gaps.max(),
        })
        for channel in CSV_FIELDS:
            channel_checks.append({"recording": name, "sensor": channel,
                                   "empty": int(blank[channel].sum()),
                                   "malformed": int(malformed[channel].sum()),
                                   "nonfinite": int(nonfinite[channel].sum())})
            for i in tokens.index[malformed[channel]][:3]:
                invalid_examples.append((name, int(i) + 2, channel, tokens.at[i, channel]))
        for i in time_text.index[times.isna() & ~time_blank][:3]:
            invalid_examples.append((name, int(i) + 2, "datetime", time_text.at[i]))
        numeric_frames[name] = numeric.replace([np.inf, -np.inf], np.nan).assign(
            elapsed_s=(times - times.min()).dt.total_seconds(),
            anomaly=pd.to_numeric(raw.get("anomaly", pd.Series(0, index=raw.index)), errors="coerce")
        )

    channel_quality = pd.DataFrame(channel_checks)
    recording_quality = pd.DataFrame(recording_checks).set_index("recording")
    sensor_quality = channel_quality.groupby("sensor", sort=False)[["empty", "malformed", "nonfinite"]].sum()
    examples = pd.DataFrame(invalid_examples, columns=["recording", "CSV line", "field", "raw value"])
    return numeric_frames, sensor_quality, recording_quality, examples


UNITS = dict(zip(CSV_FIELDS, ("g", "g", "A", "bar", "°C", "°C", "V", "L/min"), strict=True))


def _sensor_groups(numeric_frames, validation_names):
    healthy = numeric_frames[NORMAL_RECORDING][list(CSV_FIELDS)]
    val_rows = pd.concat([numeric_frames[name] for name in validation_names], ignore_index=True)
    return {
        "Train healthy": healthy,
        "Validation normal": val_rows.loc[val_rows.anomaly.eq(0), list(CSV_FIELDS)],
        "Validation anomaly": val_rows.loc[val_rows.anomaly.eq(1), list(CSV_FIELDS)],
    }


def _training_iqr_fences(healthy):
    quartiles = healthy.quantile([0.25, 0.75])
    iqr = quartiles.loc[0.75] - quartiles.loc[0.25]
    return quartiles.loc[0.25] - 1.5 * iqr, quartiles.loc[0.75] + 1.5 * iqr


def iqr_flag_rates(numeric_frames, validation_names):
    """Measure how often each split crosses the training-only IQR fences."""
    groups = _sensor_groups(numeric_frames, validation_names)
    lower, upper = _training_iqr_fences(groups["Train healthy"])

    def outside_fences(frame):
        flags = frame.lt(lower) | frame.gt(upper)
        return 100 * flags.sum() / frame.count()
    outlier_rates = pd.DataFrame({label: outside_fences(frame) for label, frame in groups.items()})
    return outlier_rates


def plot_sensor_boxplots(numeric_frames, validation_names, channels):
    """Compare selected sensor distributions against their training IQR fences."""
    groups = _sensor_groups(numeric_frames, validation_names)
    lower, upper = _training_iqr_fences(groups["Train healthy"])
    fig, axes = plt.subplots(1, len(channels), figsize=(3.8 * len(channels), 3.8),
                             squeeze=False, constrained_layout=True)
    for ax, channel in zip(axes[0], channels):
        boxes = ax.boxplot(
            [frame[channel].dropna() for frame in groups.values()],
            tick_labels=["Train healthy", "Val. normal", "Val. anomaly"],
            patch_artist=True, flierprops={"markersize": 2, "alpha": 0.25},
        )
        for box, color in zip(boxes["boxes"], ("#3066BE", "#73A580", "#CF6F35")):
            box.set(facecolor=color, alpha=0.65)
        ax.axhline(lower[channel], color="black", ls="--", lw=0.8)
        ax.axhline(upper[channel], color="black", ls="--", lw=0.8)
        ax.set_title(channel, fontsize=10)
        ax.set_ylabel(UNITS[channel])
    fig.suptitle("Sensor distributions · dashed lines mark the training IQR fences")
    return fig


def plot_sensor_timeline(frame, gap_run):
    """Plot all sensor channels with the warm-up and labelled fault periods."""
    seconds = frame.elapsed_s
    breaks = seconds.diff().gt(1)
    fig, axes = plt.subplots(4, 2, figsize=(12, 8), sharex=True, constrained_layout=True)
    for ax, channel in zip(axes.flat, CSV_FIELDS):
        ax.plot(seconds, frame[channel].mask(breaks), lw=0.75, color="#3066BE")
        ax.fill_between(seconds, 0, 1, where=frame.anomaly.eq(1), transform=ax.get_xaxis_transform(),
                        color="#F1AC6F", alpha=0.35)
        ax.axvspan(0, WARMUP_SECONDS, color="#80C2A0", alpha=0.18)
        ax.set_title(channel, fontsize=10)
        ax.set_ylabel(UNITS[channel])
    fig.supxlabel("Seconds since recording started")
    fig.suptitle(f"{gap_run} · green: reference period · orange: labelled fault")
    return fig


def window_coverage(validation):
    """Count empty, sparse, and scored windows in each validation recording."""
    coverage = []
    for name, rows in validation.items():
        seconds = np.array([row[0] for row in rows])
        buckets = seconds // WINDOW_SECONDS
        expected = range(WARMUP_SECONDS // WINDOW_SECONDS, int(buckets[-1]))
        counts = pd.Series(buckets).value_counts().reindex(expected, fill_value=0)
        coverage.append({"recording": name, "empty_windows": int(counts.eq(0).sum()),
                         "sparse_windows": int(counts.between(1, MIN_SAMPLES - 1).sum()),
                         "scored_windows": sum(1 for _ in build_windows(rows))})
    return pd.DataFrame(coverage).set_index("recording")


def incident_diagnostics(test_scores, test_rows, review_ids, threshold):
    """Summarize threshold crossings and high-score streaks within each incident."""
    by_recording = {row["experiment"]: row for row in test_rows}
    diagnostics = []
    for name in review_ids:
        run = test_scores[name]
        result = by_recording[name]
        for episode in result["episode_results"]:
            start, stop = episode["start_seconds"], episode["end_seconds"]
            eligible = [(end, score) for end, observed, score in run["scores"] if start <= observed < stop]
            streak = longest = 0
            previous_end = None
            for end, score in eligible:
                if previous_end is not None and end - previous_end != WINDOW_SECONDS:
                    streak = 0
                streak = streak + 1 if score > threshold else 0
                longest = max(longest, streak)
                previous_end = end
            diagnostics.append({"recording": name, "detected": episode["delay_seconds"] is not None,
                                "eligible_windows": len(eligible),
                                "above_threshold": sum(score > threshold for _, score in eligible),
                                "longest_high_streak_in_incident": longest,
                                "alerts_outside_incident": sum(not start <= alert < stop for alert in result["alert_times_seconds"])})
    return pd.DataFrame(diagnostics).set_index("recording")


def plot_incident_review(test_scores, test_rows, review_ids, threshold):
    """Plot model scores, labelled faults, and confirmed alerts for selected runs."""
    by_recording = {row["experiment"]: row for row in test_rows}
    fig, axes = plt.subplots(len(review_ids), 1, figsize=(11, 2.8 * len(review_ids)),
                             sharey=True, constrained_layout=True, squeeze=False)

    for ax, name in zip(axes[:, 0], review_ids):
        run, result = test_scores[name], by_recording[name]
        observed_line, score_line, previous_end = [], [], None
        for end, observed, score in run["scores"]:
            if previous_end is not None and end - previous_end != WINDOW_SECONDS:
                observed_line.append(np.nan)
                score_line.append(np.nan)
            observed_line.append(observed)
            score_line.append(score)
            previous_end = end
        ax.plot(observed_line, score_line, color="#3066BE", marker=".", label="Window score")
        ax.axhline(threshold, color="#242424", ls="--", label="Score threshold")
        for start, stop in run["intervals"]:
            ax.axvspan(start, stop, color="#F1AC6F", alpha=0.30)
        for alert in result["alert_times_seconds"]:
            ax.axvline(alert, color="#79489A", lw=1.6)
        ax.set(title=f"{name} · {result['detected']}/{result['episodes']} detected", ylabel="Score")

    axes[0, 0].legend(loc="upper left", fontsize=8)
    fig.supxlabel("Seconds since recording started")
    return fig
