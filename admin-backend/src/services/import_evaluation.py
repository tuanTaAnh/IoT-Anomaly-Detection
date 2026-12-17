"""Import captured Phase 2 predictions through the same persistence used by Kafka."""

import argparse
import json
from pathlib import Path

from services.model_performance import ModelPerformance


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    args = parser.parse_args()
    performance = ModelPerformance("/app/evaluation/ground_truth.csv", "/app/evaluation/runtime")
    performance.initialize()
    with args.capture.open() as stream:
        events = [row["event"] for line in stream if (row := json.loads(line))["topic"] == "model.predictions"]
    changed = performance.store(events)
    print(f"Read {len(events)} prediction-topic messages. Updated {len(changed)} replay cycles.")


if __name__ == "__main__":
    main()
