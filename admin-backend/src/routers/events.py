"""Expose event statistics and live updates to the Admin Site."""

from typing import Literal

from fastapi import APIRouter, Request, WebSocket


router = APIRouter()


@router.get("/api/statistics")
async def event_statistics(request: Request, window: Literal["15m", "24h", "7d"] = "15m") -> dict:
    """Return counts for the selected dashboard period."""
    # Read the same counters that the Kafka task updates.
    return request.app.state.statistics.snapshot(window)


@router.websocket("/ws")
async def live_events(socket: WebSocket):
    """Stream sensor readings and simulated alerts to the Live Monitor."""
    # Register this browser with the shared live stream.
    stats = socket.app.state.statistics
    await socket.app.state.stream.connect(socket, initial_event=lambda: {
        "type": "monitor.snapshot",
        "sensor_readings_received": stats.sensor_readings_received,
    })
