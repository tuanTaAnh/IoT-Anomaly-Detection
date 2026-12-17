"""Build identical SKAB features in the training notebook and Kafka detector."""

from collections import deque

import numpy as np


SENSORS = (
    "accel_1_rms_g", "accel_2_rms_g", "motor_current_a", "outlet_pressure_bar",
    "motor_temp_c", "fluid_temp_c", "motor_voltage_v", "flow_rate_l_min",
)
WINDOW_SECONDS = 30
WARMUP_SECONDS = 90
MIN_SAMPLES = 15
# Engineering floors prevent near-zero reference values from dominating ratios.
SCALE_FLOOR = np.array([.01, .01, .2, .5, 5, 5, 20, 5])


class WindowFeatures:
    """Track one run and emit features when the next time window begins."""

    def __init__(self):
        self.bucket = None
        self.values = []
        self.warmup = []
        self.reference = None

    def add(self, seconds: int, sensors: dict) -> tuple | None:
        """Return a valid window when a reading enters the next 30-second bucket."""
        # Bucket by source time so windows are fixed and do not overlap.
        bucket = seconds // WINDOW_SECONDS
        window = None
        if self.bucket is not None and bucket < self.bucket:
            return None
        if bucket != self.bucket:
            # Close the previous bucket before adding the new reading.
            # Each window covers [x, x + 30) seconds.
            # skip it if 16 or more of the 30 expected readings are missing,
            # A reference is also required.
            if self.reference is not None and len(self.values) >= MIN_SAMPLES:
                window = self.summarize(seconds)
            self.values = []
            self.bucket = bucket
        values = [float(sensors[name]) for name in SENSORS]
        # Collect the first 90 seconds for the reference. Set it on the first
        # reading after warm-up if at least 30 warm-up samples are available.
        if seconds < WARMUP_SECONDS:
            self.warmup.append(values)
        elif self.reference is None and len(self.warmup) >= 2 * MIN_SAMPLES:
            self.reference = np.median(self.warmup, axis=0)
        self.values.append(values)
        return window

    def summarize(self, observed_at: int) -> tuple:
        """Summarize robust location and spread relative to the run baseline."""
        lower, median, upper = np.quantile(self.values, [.25, .5, .75], axis=0)
        scale = np.maximum(np.abs(self.reference), SCALE_FLOOR)
        features = np.concatenate(((median - self.reference) / scale, (upper - lower) / scale))
        end = (self.bucket + 1) * WINDOW_SECONDS
        return end, observed_at, features, median, self.reference


class AlertStreak:
    """Emit one alert per uninterrupted run of high anomaly scores."""

    def __init__(self, threshold: float, consecutive: int):
        self.threshold = threshold
        self.consecutive = consecutive
        self.previous_end = None
        self.count = 0

    def update(self, end: int, score: float) -> bool:
        if self.previous_end is None or end != self.previous_end + WINDOW_SECONDS:
            self.count = 0
        self.previous_end = end
        self.count = self.count + 1 if score > self.threshold else 0
        return self.count == self.consecutive


SLIDING_STRIDE_SECONDS = 10
INCIDENT_CONFIRMATION_WINDOWS = 3


class SlidingWindowFeatures:
    """Close each shared 30-second source window at its 10-second stride."""

    def __init__(self):
        self.readings = deque()
        self.warmup = []
        self.reference = None
        self.next_end = WARMUP_SECONDS + WINDOW_SECONDS

    def add(self, seconds, sensors, reading=None):
        """Yield the valid 30-second windows that close when this reading arrives."""
        values = [float(sensors[name]) for name in SENSORS]
        # Use the first 90 seconds to set the reference from at least 30 readings.
        if seconds < WARMUP_SECONDS:
            self.warmup.append(values)
            return
        if self.reference is None:
            if len(self.warmup) < 2 * MIN_SAMPLES:
                return
            self.reference = np.median(self.warmup, axis=0)
        # Close due windows before storing the new reading, so [x, x + 30)
        # excludes readings at or after x + 30. Window starts advance by 10 seconds.
        while self.next_end <= seconds:
            end = self.next_end
            self.next_end += SLIDING_STRIDE_SECONDS
            while self.readings and self.readings[0][0] < end - WINDOW_SECONDS:
                self.readings.popleft()
            # At one reading per second, skip the window if at least 16 of the
            # 30 expected readings are missing, whether consecutive or scattered.
            if len(self.readings) >= MIN_SAMPLES:
                lower, median, upper = np.quantile([item[1] for item in self.readings], [.25, .5, .75], axis=0)
                scale = np.maximum(np.abs(self.reference), SCALE_FLOOR)
                features = np.concatenate(((median - self.reference) / scale, (upper - lower) / scale))
                yield (end, seconds, features, median, self.reference), self.readings[-1][2]
            # Skip past empty windows during a gap without inventing readings.
            if not self.readings and self.next_end <= seconds:
                self.next_end = (seconds // SLIDING_STRIDE_SECONDS + 1) * SLIDING_STRIDE_SECONDS
        self.readings.append((seconds, values, reading))


class IncidentConfirmation:
    """Open once per abnormal episode and close after sustained recovery."""

    def __init__(self):
        self.previous_end = None
        self.high = self.normal = 0
        self.incident_id = None

    def update(self, end, is_anomaly):
        if self.previous_end is None or end != self.previous_end + SLIDING_STRIDE_SECONDS:
            self.high = self.normal = 0
        self.previous_end = end
        if is_anomaly:
            self.high += 1
            self.normal = 0
            return "opened" if self.high == INCIDENT_CONFIRMATION_WINDOWS and not self.incident_id else None
        self.high = 0
        self.normal += 1
        return "resolved" if self.normal == INCIDENT_CONFIRMATION_WINDOWS and self.incident_id else None
