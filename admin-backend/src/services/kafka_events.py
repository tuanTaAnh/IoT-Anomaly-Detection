"""Forward Kafka messages to the live WebSocket broadcast."""

import json
import logging

from aiokafka import AIOKafkaConsumer


# Map Kafka topics to the event types used by the frontend.
EVENT_TYPES = {
    "telemetry": "sensor",
    "anomaly.detected": "alert",
    "explanation.ready": "explanation",
    "explanation.failed": "explanation",
}
logger = logging.getLogger("uvicorn.error")


async def forward_events(consumer: AIOKafkaConsumer, publish) -> None:
    """Wrap each Kafka object with its UI event type and send it to subscribers."""
    async for message in consumer:
        try:
            payload = json.loads(message.value)
        except (UnicodeDecodeError, ValueError):
            # Skip a bad message and keep consuming the topic.
            logger.warning("Skipping invalid JSON on %s at offset %s", message.topic, message.offset)
            continue
        # Pass JSON objects to the callback that updates statistics and live clients.
        if isinstance(payload, dict):
            publish({"type": EVENT_TYPES[message.topic], "payload": payload})
