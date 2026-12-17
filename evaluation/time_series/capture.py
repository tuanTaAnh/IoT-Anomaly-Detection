"""Capture the first complete Kafka replay for one SKAB deployment as NDJSON."""

import argparse
import asyncio
import json
import os

from aiokafka import AIOKafkaConsumer

TOPICS = ("telemetry", "model.predictions", "anomaly.detected", "explanation.ready", "explanation.failed")


async def capture(manifest, explanation_wait, cycle):
    consumer = AIOKafkaConsumer(*TOPICS, bootstrap_servers=os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092"),
                                auto_offset_reset="earliest", group_id=None)
    experiment = manifest["experiment_id"]
    alerts = set()
    explanations = {}
    deadline = None
    completions = {}
    telemetry = set()
    predictions = set()
    confirmed = set()
    replay_complete = False
    async with consumer:
        while deadline is None or asyncio.get_running_loop().time() < deadline:
            batches = await consumer.getmany(timeout_ms=500)
            for messages in batches.values():
                for message in messages:
                    event = json.loads(message.value)
                    topic = message.topic
                    if topic.startswith("explanation."):
                        identifier = event.get("alert_event_id")
                        if identifier in alerts:
                            emit(topic, event)
                        elif identifier:
                            explanations[identifier] = (topic, event)
                        continue
                    if event.get("experiment_id") != experiment:
                        continue
                    if cycle is None:
                        cycle = event["replay_cycle_id"]
                    if event["replay_cycle_id"] != cycle:
                        continue
                    emit(topic, event)
                    if topic == "anomaly.detected":
                        identifier = event["event_id"]
                        alerts.add(identifier)
                        if identifier in explanations:
                            emit(*explanations.pop(identifier))
                    if topic == "telemetry":
                        telemetry.add((event["replay_id"], event["elapsed_seconds"]))
                    if topic == "model.predictions":
                        if event["event_type"] == "recording_complete":
                            completions[event["recording_id"]] = (event["readings"], event["windows"])
                            replay_complete |= event["replay_complete"]
                        else:
                            predictions.add(event["prediction_id"])
                            if event["alert_triggered"]:
                                confirmed.add(event["alert_id"])
            if replay_complete and deadline is None:
                expected = 1 if manifest["recording_id"] else len(
                    manifest.get("recordings", manifest.get("assignments", {}))
                )
                if (len(completions) == expected
                        and len(telemetry) == sum(row[0] for row in completions.values())
                        and len(predictions) == sum(row[1] for row in completions.values())
                        and confirmed <= alerts):
                    deadline = asyncio.get_running_loop().time() + explanation_wait


def emit(topic, event):
    print(json.dumps({"topic": topic, "event": event}, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", default="/app/ab/active.json")
    parser.add_argument("--explanation-wait", type=float, default=5)
    parser.add_argument("--cycle-id", help="Select a particular replay when an experiment has multiple cycles.")
    parser.add_argument("--timeout", type=float, default=600)
    args = parser.parse_args()
    with open(args.manifest) as stream:
        asyncio.run(asyncio.wait_for(capture(json.load(stream), args.explanation_wait, args.cycle_id), args.timeout))
