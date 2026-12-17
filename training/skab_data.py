"""Read raw SKAB recordings and prepare the experiment split."""

import csv
import math
from datetime import datetime
from io import BytesIO, TextIOWrapper
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

from windowing import SENSORS


REVISION = "b2c0d46c2971dcbfe71e26087b6d231998bb91c2"
URL = f"https://codeload.github.com/waico/SKAB/zip/{REVISION}"
NORMAL_RECORDING = "anomaly-free/anomaly-free.csv"
CSV_FIELDS = (
    "Accelerometer1RMS", "Accelerometer2RMS", "Current", "Pressure",
    "Temperature", "Thermocouple", "Voltage", "Volume Flow RateRMS",
)
VALIDATION = {"valve1/1.csv", "valve1/5.csv", "valve1/9.csv", "valve1/13.csv",
              "valve2/1.csv", "valve2/3.csv"}


SPLIT_VERSION = "skab-phase-1.5-v1"
STREAMING = {f"other/{index}.csv" for index in range(1, 15)}


def phase15_split(raw_runs):
    """Allocate whole recordings by source group and the original validation list."""
    offline = {name for name in raw_runs if name.startswith(("valve1/", "valve2/"))} - VALIDATION
    groups = {"train": {NORMAL_RECORDING}, "validation": VALIDATION,
              "offline_test": offline, "streaming": STREAMING}
    expected = set().union(*groups.values())
    if (expected != raw_runs.keys() or sum(map(len, groups.values())) != len(expected)
            or len(offline) != 14):
        raise ValueError("The pinned SKAB groups do not match the Phase 1.5 split.")
    return {group: sorted(names) for group, names in groups.items()}


def read_raw_runs(archive_path: Path, *, include_all: bool = False) -> dict:
    """Read each CSV as raw strings from the local ZIP or the pinned URL."""
    source = archive_path
    if not archive_path.exists():
        with urlopen(URL, timeout=30) as response:
            source = BytesIO(response.read())

    raw_runs = {}
    with ZipFile(source) as archive:
        path = f"SKAB-{REVISION}/data/"
        names = sorted(name.removeprefix(path) for name in archive.namelist()
                       if name.startswith(path) and name.endswith(".csv"))
        if not include_all:
            names = [name for name in names if name == NORMAL_RECORDING
                     or name.startswith(("valve1/", "valve2/"))]
        if not VALIDATION <= set(names):
            raise ValueError("The archive does not contain the expected SKAB validation experiments.")
        for name in names:
            with archive.open(path + name) as recording:
                raw_runs[name] = list(csv.DictReader(
                    TextIOWrapper(recording, encoding="utf-8-sig"), delimiter=";"
                ))
    return raw_runs


def prepare_runs(raw_runs: dict) -> tuple:
    """Parse fresh readings and split complete recordings into train, validation, and test."""
    normal = prepare_rows(raw_runs[NORMAL_RECORDING], NORMAL_RECORDING)
    runs = {name: prepare_rows(rows, name) for name, rows in raw_runs.items()
            if name != NORMAL_RECORDING}
    return normal, {name: rows for name, rows in runs.items() if name in VALIDATION}, {
        name: rows for name, rows in runs.items() if name not in VALIDATION
    }


def prepare_rows(rows: list, name: str) -> list:
    """Keep ordered finite readings, replacing repeated timestamps with the last row."""
    records = {}
    for row in rows:
        timestamp = datetime.fromisoformat(row["datetime"])
        values = [float(row[field]) for field in CSV_FIELDS]

        if not all(map(math.isfinite, values)):
            continue

        records[timestamp] = (dict(zip(SENSORS, values, strict=True)),
                              int(float(row.get("anomaly", 0))),
                              int(float(row.get("changepoint", 0))))
    if not records:
        raise ValueError(f"No valid samples in {name}")
    start = min(records)
    return [(int((timestamp - start).total_seconds()), timestamp.isoformat(), *records[timestamp])
            for timestamp in sorted(records)]
