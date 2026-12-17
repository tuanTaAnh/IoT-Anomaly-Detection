"""Relay dashboard streaming controls to the internal machine simulator."""

import json
import os
from urllib.request import Request, urlopen

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StrictBool


router = APIRouter(prefix="/api/streaming")


class StreamingState(BaseModel):
    running: StrictBool


def simulator_request(state: StreamingState | None = None) -> StreamingState:
    """Request or update the publisher state without exposing its internal port."""
    endpoint = os.getenv("SIMULATOR_CONTROL_URL", "http://machine-simulator:8000").rstrip("/")
    # Use GET to read the state and PUT to send a new state.
    request = Request(
        f"{endpoint}/streaming",
        method="GET" if state is None else "PUT",
        data=None if state is None else state.model_dump_json().encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=5) as response:
            # Check that the simulator returns a boolean running state.
            return StreamingState.model_validate(json.load(response))
    except (OSError, ValueError) as error:
        raise HTTPException(503, "Machine Simulator is unavailable.") from error


@router.get("")
def get_streaming() -> StreamingState:
    """Return whether the machine simulator is currently streaming."""
    return simulator_request()


@router.put("")
def update_streaming(state: StreamingState) -> StreamingState:
    """Ask the machine simulator to pause or resume streaming."""
    return simulator_request(state)
