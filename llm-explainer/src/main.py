"""Consume simulated alerts and publish explanation results through Kafka."""

import asyncio
import json
import logging

import psycopg
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer

from config import KAFKA_BOOTSTRAP_SERVERS, OLLAMA_BASE_URL, OLLAMA_MODEL, ollama_timeout_seconds
from database import prepare_evidence, save_explanation
from evidence import build_evidence
from ollama_client import explain, model_is_available
from retrieval import retrieve_documents


logger = logging.getLogger(__name__)


async def wait_for_model(url: str, model: str) -> None:
    """Wait for the local server and model before subscribing to Kafka alerts."""
    logger.info("Waiting for %s at %s", model, url)
    while True:
        try:
            # Check Ollama in a worker thread to keep the event loop responsive.
            if await asyncio.to_thread(model_is_available, url, model):
                return
        except (OSError, KeyError, TypeError, ValueError):
            pass
        await asyncio.sleep(10)


async def process_alert(message, producer, url: str, model: str, timeout: float) -> None:
    """Publish one ready or failed result carrying the original alert ID."""
    try:
        # Build the initial evidence from the Kafka alert's sensor and detector data.
        # Evidence includes sensor readings, detector details, and the alert ID.
        alert = json.loads(message.value)
        evidence = build_evidence(alert)
        detected_at = alert.get("timestamp") or alert["sensor_timestamp"]
        alert_id = evidence["alert_event_id"]
        if not isinstance(alert_id, str) or not alert_id:
            raise ValueError("Missing alert event ID.")
    except (KeyError, TypeError, ValueError):
        logger.warning("Ignoring malformed alert at Kafka offset %s", message.offset)
        return

    result = {"alert_event_id": alert_id, "model": model, "context_source": "postgresql"}
    try:
        # Load the saved explanation or add asset and maintenance context.
        saved = await asyncio.to_thread(prepare_evidence, evidence, detected_at)
        if saved is None:
            await generate_explanation(result, url, model, evidence, timeout)
            # Save the outcome and any evidence snapshot before notifying consumers.
            await asyncio.to_thread(save_explanation, alert_id, result, evidence)
        else:
            result.update(saved, status="ready")
    except psycopg.Error as error:
        logger.warning("PostgreSQL operation failed for %s: %s", alert_id, error)
        result.pop("explanation", None)
        result["status"] = "failed"
    # Publish to explanation.ready or explanation.failed using the original alert ID.
    await producer.send_and_wait(
        f"explanation.{result['status']}", json.dumps(result).encode(), key=alert_id.encode()
    )
    logger.info("Published %s explanation for %s", result["status"], alert_id)


async def generate_explanation(result: dict, url: str, model: str, evidence: dict, timeout: float) -> None:
    """Add the Ollama response or failure status to the Kafka result."""
    try:
        # Retrieve relevant documents and add them to the model's evidence.
        documents = await asyncio.to_thread(retrieve_documents, url, evidence)
        evidence["rag_documents"] = documents
        logger.info("RAG sources for %s: %s", result["alert_event_id"],
                    [document["evidence_id"] for document in documents])
    except (psycopg.Error, OSError, KeyError, TypeError, ValueError) as error:
        logger.warning("RAG retrieval unavailable for %s: %s", result["alert_event_id"], error)
    # Ask Qwen to explain the alert using whatever evidence is available.
    try:
        result["explanation"] = await asyncio.to_thread(explain, url, model, evidence, timeout)
        result["status"] = "ready"
    except (OSError, KeyError, TypeError, ValueError) as error:
        logger.warning("Explanation failed for %s: %s", result["alert_event_id"], error)
        result["status"] = "failed"


async def main() -> None:
    """Subscribe as a separate consumer group and process alerts sequentially."""
    kafka = KAFKA_BOOTSTRAP_SERVERS
    url = OLLAMA_BASE_URL
    model = OLLAMA_MODEL
    timeout = ollama_timeout_seconds()
    await wait_for_model(url, model)
    consumer = AIOKafkaConsumer(
        "anomaly.detected", bootstrap_servers=kafka, group_id="llm-explainer",
        auto_offset_reset="latest", enable_auto_commit=False,
    )
    async with AIOKafkaProducer(bootstrap_servers=kafka) as producer, consumer:
        logger.info("Listening for alerts; model=%s, Ollama=%s", model, url)
        async for message in consumer:
            await process_alert(message, producer, url, model, timeout)
            # Commit the Kafka offset after processing the alert.
            await consumer.commit()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
