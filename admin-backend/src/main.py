"""Configure the Admin API and manage the Kafka consumer lifecycle."""

import asyncio
import os
from contextlib import asynccontextmanager

from aiokafka import AIOKafkaConsumer
from fastapi import FastAPI

from routers.benchmark_results import router as benchmark_router
from routers.events import router as events_router
from routers.incident_evidence import router as incident_evidence_router
from routers.model_performance import router as model_performance_router
from routers.streaming_control import router as streaming_control_router
from services.event_statistics import EventStatistics
from services.kafka_events import EVENT_TYPES, forward_events
from services.live_stream import LiveStream
from services.model_performance import ModelPerformance
from services.prediction_consumer import consume_predictions


stream = LiveStream()
statistics = EventStatistics()
performance = ModelPerformance('/app/evaluation/ground_truth.csv', '/app/evaluation/runtime')


def publish_event(event: dict) -> None:
    """Aggregate the event and forward it to live WebSocket clients."""
    statistics.record(event)
    if event["type"] == "sensor":
        event = {**event, "sensor_readings_received": statistics.sensor_readings_received}
    stream.publish(event)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Start and stop the backend's Kafka consumer with the API."""
    kafka = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092")
    consumer = AIOKafkaConsumer(
        *EVENT_TYPES,
        bootstrap_servers=kafka,
        group_id="admin-backend",
        auto_offset_reset="latest",
    )
    predictions = AIOKafkaConsumer(
        "model.predictions", bootstrap_servers=kafka, group_id="admin-model-performance",
        auto_offset_reset="earliest", enable_auto_commit=False,
    )
    evaluation = asyncio.create_task(consume_predictions(predictions, performance, stream))
    async with consumer:
        task = asyncio.create_task(forward_events(consumer, publish_event))
        try:
            yield
        finally:
            task.cancel()
            evaluation.cancel()
            await asyncio.gather(task, evaluation, return_exceptions=True)


app = FastAPI(lifespan=lifespan)
app.state.statistics = statistics
app.state.model_performance = performance
app.state.stream = stream
app.include_router(benchmark_router)
app.include_router(incident_evidence_router)
app.include_router(streaming_control_router)
app.include_router(events_router)
app.include_router(model_performance_router)
