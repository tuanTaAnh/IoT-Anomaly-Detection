"""Keep recent Kafka event counts in minute buckets without storing raw readings."""

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from time import time


# Each window specifies the bucket size in seconds and the number of buckets.
WINDOWS = {"15m": (60, 15), "24h": (3600, 24), "7d": (86400, 7)}
RETENTION_SECONDS = 7 * 86400


@dataclass
class Bucket:
    """Counts for one UTC time bucket."""

    logs: int = 0
    faults: Counter[str] = field(default_factory=Counter)
    machines: Counter[str] = field(default_factory=Counter)

    def add(self, other: "Bucket"):
        """Sum another bucket into this one."""
        self.logs += other.logs
        self.faults.update(other.faults)
        self.machines.update(other.machines)


class EventStatistics:
    """Aggregate live telemetry and alerts for the lifetime of the backend."""

    def __init__(self):
        """Record the start time and initialize empty event counters."""
        self.started_at = int(time())
        self.sensor_readings_received = 0
        self._buckets: dict[int, Bucket] = {}
        self._labels: dict[str, str] = {}
        self._last_prune = 0

    def record(self, event: dict):
        """
            Count a sensor reading or alert in its UTC minute bucket.
            Group alert counts by fault type and machine.
        """
        kind = event["type"]
        if kind not in ("sensor", "alert"):
            return
        if kind == "sensor":
            self.sensor_readings_received += 1
        payload = event["payload"]
        try:
            # Use the event timestamp to place it in a UTC minute bucket.
            at = datetime.fromisoformat(payload["timestamp"])
            if at.tzinfo is None:
                return
            minute = int(at.timestamp()) // 60 * 60
        except (KeyError, TypeError, ValueError, OverflowError):
            return

        now = int(time()) // 60 * 60
        self._prune(now)
        # Count only events within the retention period.
        if not now - RETENTION_SECONDS <= minute <= now:
            return
        bucket = self._buckets.setdefault(minute, Bucket())
        if kind == "sensor":
            bucket.logs += 1
        else:
            code, label = payload.get("fault_type"), payload.get("fault_label")
            # Count alerts with missing fault details under Unclassified.
            if not isinstance(code, str) or not code or not isinstance(label, str) or not label:
                code, label = "unclassified", "Unclassified"
            self._labels[code] = label
            bucket.faults[code] += 1
            bucket.machines[str(payload.get("machine_id") or "Unknown")] += 1

    def _prune(self, now: int):
        """Drop expired minutes at most once per minute."""
        if now <= self._last_prune:
            return
        cutoff = now - RETENTION_SECONDS
        self._buckets = {at: bucket for at, bucket in self._buckets.items() if at >= cutoff}
        # Remove labels once no retained bucket uses them.
        used = {code for bucket in self._buckets.values() for code in bucket.faults}
        self._labels = {code: label for code, label in self._labels.items() if code in used}
        self._last_prune = now

    def snapshot(self, window: str) -> dict:
        """
            Return sensor reading and anomaly alert counts for the selected time window.
            Include chart data, overall totals, and alert counts by fault type and machine.
        """
        step, count = WINDOWS[window]
        now = int(time())
        self._prune(now // 60 * 60)
        last = now // step * step
        first = last - (count - 1) * step
        # Include time slots with no events in the chart.
        grouped = {at: Bucket() for at in range(first, last + step, step)}
        # Merge minute counts into the chart's minute, hour, or day buckets.
        for minute, bucket in self._buckets.items():
            target = grouped.get(minute // step * step)
            if target is not None:
                target.add(bucket)

        # Sum the displayed buckets for the dashboard totals.
        total = Bucket()
        for bucket in grouped.values():
            total.add(bucket)
        return {
            "started_at": datetime.fromtimestamp(self.started_at, timezone.utc).isoformat(),
            "series": [
                {"at": datetime.fromtimestamp(at, timezone.utc).isoformat(),
                 "logs": bucket.logs, "fault_counts": dict(bucket.faults)}
                for at, bucket in grouped.items()
            ],
            "logs": total.logs,
            "alerts": total.faults.total(),
            "fault_types": [
                {"code": code, "label": self._labels[code], "count": value}
                for code, value in total.faults.most_common()
            ],
            "machines": [{"name": name, "count": value} for name, value in total.machines.most_common()],
        }
