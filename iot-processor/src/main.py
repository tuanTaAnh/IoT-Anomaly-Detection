"""Score SKAB telemetry and publish confirmed anomalies to Kafka."""

import asyncio
import json
import os
from pathlib import Path

import joblib
import sklearn
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer

from detector import Detector
from routing import RecordingRouter, WindowRouter


async def main() -> None:
    """Load the fitted notebook artifact and apply it to incoming replay windows."""
    path = Path("/app/ab/active.json")
    uses_windows = path.exists() and json.loads(path.read_text()).get("allocation_unit") == "window"
    router = (WindowRouter if uses_windows else RecordingRouter)(path) if path.exists() else None
    if not router:
        bundle = joblib.load(Path(__file__).resolve().parents[1] / "model" / "skab.joblib")
        if bundle["sklearn_version"] != sklearn.__version__:
            raise ValueError("The SKAB artifact requires the scikit-learn version used for training.")
        detector = Detector(bundle)

    kafka = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092")
    consumer = AIOKafkaConsumer(
        "telemetry",
        bootstrap_servers=kafka,
        group_id="iot-processor-skab",
        auto_offset_reset="latest",
    )
    async with AIOKafkaProducer(bootstrap_servers=kafka) as producer, consumer:
        # Wait for Kafka to assign partitions and initialize their offsets.
        while not consumer.assignment():
            await asyncio.sleep(0.1)
        for partition in consumer.assignment():
            await consumer.position(partition)
        if router:
            print("SKAB deployment loaded " + router.manifest["experiment_id"])
        else:
            print(f"Listening to SKAB telemetry with {bundle['version']}.")
            if bundle.get("provenance"):
                print("SKAB model loaded " + json.dumps(bundle["provenance"], sort_keys=True))
        async for message in consumer:
            reading = json.loads(message.value)
            if "replay_id" not in reading:
                continue
            if router:
                results = router.process_many(reading) if uses_windows else (router.process(reading),)
                for prediction, alert, completion in results:
                    if prediction:
                        await producer.send_and_wait("model.predictions", value=json.dumps(prediction).encode(),
                                                     key=message.key)
                    if alert:
                        await producer.send_and_wait("anomaly.detected", value=json.dumps(alert).encode(),
                                                     key=message.key)
                    if completion:
                        await producer.send_and_wait("model.predictions", value=json.dumps(completion).encode(),
                                                     key=message.key)
                        print(f"Completed {completion['recording_id']}: {completion['readings']} readings, "
                              f"{completion['windows']} windows.")
                continue
            if "experiment_id" in reading:
                continue
            alert = detector.add(reading)
            if alert is None:
                continue
            # Publish the confirmed anomaly to Kafka.
            await producer.send_and_wait(
                "anomaly.detected", value=json.dumps(alert).encode(), key=message.key
            )
            print(f"Anomaly for {alert['machine_id']}: {alert['event_id']}")


if __name__ == "__main__":
    asyncio.run(main())
