"""Publish the sample readings to Kafka in a continuous loop."""

import asyncio
import hashlib
import json
import math
import os
from contextlib import asynccontextmanager
from itertools import cycle
from pathlib import Path
from uuid import uuid4

from aiokafka import AIOKafkaProducer
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, StrictBool

from readings import load_readings, stamp_reading


class Replay:
    """Pause the Kafka publisher without losing its position in the file."""

    def __init__(self, *, start_paused: bool) -> None:
        self._running = asyncio.Event()
        if not start_paused:
            self._running.set()
        self._publish_lock = asyncio.Lock()

    @property
    def running(self) -> bool:
        return self._running.is_set()

    async def set_running(self, running: bool) -> None:
        """Wait for an in-flight publish before acknowledging a pause."""
        async with self._publish_lock:
            if running:
                self._running.set()
            else:
                self._running.clear()

    async def publish(self, producer: AIOKafkaProducer, readings: list[dict], interval: float, manifest=None) -> None:
        """Publish the next reading only while the replay is running."""
        sequence = iter(readings) if manifest and manifest["once"] else cycle(readings)
        reading = next(sequence)
        replay_id = str(uuid4())
        cycle_id = str(uuid4())
        for following in sequence:
            await self.send(producer, reading, following, replay_id, cycle_id, manifest, interval)
            boundary = following["recording_id"] != reading["recording_id"] or not following["elapsed_seconds"]
            if boundary:
                replay_id = str(uuid4())
                if following is readings[0]:
                    cycle_id = str(uuid4())
            reading = following
        await self.send(producer, reading, None, replay_id, cycle_id, manifest, interval)
        await self.set_running(False)

    async def send(self, producer, reading, following, replay_id, cycle_id, manifest, interval):
        """Send a reading and preserve its source-time spacing."""
        while True:
            await self._running.wait()
            async with self._publish_lock:
                if not self.running:
                    continue
                event = stamp_reading(reading, replay_id)
                boundary = (following is None or following["recording_id"] != reading["recording_id"]
                            or following["elapsed_seconds"] == 0)
                if manifest:
                    event.update(experiment_id=manifest["experiment_id"], replay_cycle_id=cycle_id,
                                 recording_complete=boundary, replay_complete=following is None or following is manifest["first_reading"])
                await producer.send_and_wait(
                    "telemetry", value=json.dumps(event).encode(), key=event["machine_id"].encode(),
                )
                break
        if following is not None:
            delta = 1 if boundary else following["elapsed_seconds"] - reading["elapsed_seconds"]
            await asyncio.sleep(delta * interval)


class StreamingState(BaseModel):
    running: StrictBool


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Load the replay and own the publisher for the lifetime of the control API."""
    data_path = Path(__file__).resolve().parents[1] / "data" / "skab_replay.json"
    manifest_path = Path(os.getenv("SKAB_DEPLOYMENT_MANIFEST", "/app/ab/active.json"))
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else None
    if manifest:
        data_path = manifest_path.parent / manifest["experiment_id"] / "sensor_readings.json"
        if hashlib.sha256(data_path.read_bytes()).hexdigest() != manifest["sensor_sha256"]:
            raise ValueError("The staged sensor fixture does not match the deployment.")
    readings = load_readings(data_path)
    recording_id = manifest["recording_id"] if manifest else os.getenv("SKAB_RECORDING_ID")
    if recording_id:
        readings = [reading for reading in readings if reading["recording_id"] == recording_id]
        if not readings or readings[0]["elapsed_seconds"] != 0:
            raise ValueError(f"No complete SKAB recording found for {recording_id}.")
    if manifest:
        manifest["first_reading"] = readings[0]
    interval = float(manifest["interval"] if manifest else os.getenv("SAMPLE_INTERVAL_SECONDS", "1"))
    if not math.isfinite(interval) or interval <= 0:
        raise ValueError("SAMPLE_INTERVAL_SECONDS must be a positive finite number.")

    kafka = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092")
    async with AIOKafkaProducer(bootstrap_servers=kafka) as producer:
        print(f"Replaying {len(readings)} SKAB samples at {1 / interval:g}x source speed.", flush=True)
        app.state.replay = Replay(start_paused=manifest["start_paused"] if manifest else os.getenv("STREAMING_START_PAUSED", "false").lower() == "true")
        app.state.publisher = asyncio.create_task(app.state.replay.publish(producer, readings, interval, manifest))
        try:
            yield
        finally:
            app.state.publisher.cancel()
            await asyncio.gather(app.state.publisher, return_exceptions=True)


app = FastAPI(lifespan=lifespan)


def active_replay(request: Request) -> Replay:
    """Reject controls if the background publisher has exited."""
    if request.app.state.publisher.done() and (request.app.state.publisher.cancelled()
                                               or request.app.state.publisher.exception()):
        raise HTTPException(503, "The telemetry publisher is unavailable.")
    return request.app.state.replay


@app.get("/streaming")
async def get_streaming(request: Request) -> StreamingState:
    """Return whether the telemetry replay is currently running."""
    return StreamingState(running=active_replay(request).running)


@app.put("/streaming")
async def update_streaming(state: StreamingState, request: Request) -> StreamingState:
    """Pause or resume the telemetry replay at its current position."""
    await active_replay(request).set_running(state.running)
    return state
