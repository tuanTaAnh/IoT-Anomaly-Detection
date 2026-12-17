"""Audit SKAB recording compatibility and stage data for future streaming evaluation."""

from collections import Counter
from datetime import datetime

import pandas as pd

from training.skab_data import CSV_FIELDS, prepare_rows
from training.train_skab import build_windows, episode_intervals, export_readings


def audit_archive(raw_runs, streaming_names):
    """Check all recording headers and source timelines without model inference."""
    audit = []
    streaming = {}
    for name, raw in raw_runs.items():
        fields = set(raw[0])
        times = [datetime.fromisoformat(row["datetime"]) for row in raw]
        gaps = [(right - left).total_seconds() for left, right in zip(times, times[1:])]
        schema_ok = set(CSV_FIELDS) <= fields
        entry = {
            "recording": name, "group": name.split("/")[0], "observations": len(raw),
            "duration_s": (times[-1] - times[0]).total_seconds(),
            "sampling_interval_s": Counter(gaps).most_common(1)[0][0], "max_gap_s": max(gaps),
            "ordered_unique": min(gaps) > 0, "sensor_schema_ok": schema_ok,
            "anomaly_label": "anomaly" in fields, "changepoint_label": "changepoint" in fields,
        }
        prepared = prepare_rows(raw, name) if schema_ok else []
        windows = sum(1 for _ in build_windows(prepared))
        entry["valid_windows"] = windows
        if name in streaming_names:
            # Replay preserves whole-second source gaps, including skipped detection windows.
            if (not entry["ordered_unique"] or not entry["anomaly_label"] or not entry["changepoint_label"]
                    or len(prepared) != len(raw) or any(not gap.is_integer() for gap in gaps)
                    or entry["sampling_interval_s"] != 1 or not windows
                    or any(anomaly not in (0, 1) or change not in (0, 1)
                           for _, _, _, anomaly, change in prepared)):
                raise ValueError(f"{name} is incompatible with the streaming evaluation fixture.")
            streaming[name] = prepared
        audit.append(entry)
    return pd.DataFrame(audit).set_index("recording"), streaming


def stage_streaming(raw_runs, names, output_dir):
    """Export the reserved recordings and report aggregate coverage without scoring."""
    inventory, streaming = audit_archive(raw_runs, set(names))
    ordered = {name: streaming[name] for name in names}
    export_readings(ordered, output_dir / "sensor_readings.json", output_dir / "ground_truth.csv",
                    id_prefix="SKAB-S")
    coverage = inventory.loc[names]
    return inventory, {
        "Recordings": len(ordered),
        "Observations": int(coverage.observations.sum()),
        "Valid Windows": int(coverage.valid_windows.sum()),
        "Anomaly Episodes": sum(len(episode_intervals(rows)) for rows in ordered.values()),
        "Recorded Seconds": int(coverage.duration_s.sum()) + len(ordered),
    }
