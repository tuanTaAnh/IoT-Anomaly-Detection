"""Expose the evidence snapshot used to produce a ticket explanation."""

import logging

import psycopg
from fastapi import APIRouter, HTTPException, Request


router = APIRouter()
logger = logging.getLogger("uvicorn.error")


@router.get("/api/incidents/{incident_id}/evidence")
def incident_evidence(incident_id: str) -> dict:
    """Read the stored input for an incident without rerunning retrieval."""
    try:
        with psycopg.connect(connect_timeout=5) as conn:
            row = conn.execute(
                "SELECT llm_evidence FROM incidents WHERE incident_id = %s",
                (incident_id,),
            ).fetchone()
    except psycopg.Error as error:
        logger.warning("Could not read incident evidence: %s", error)
        raise HTTPException(503, "Incident evidence is temporarily unavailable.") from error
    # A ticket can exist without a saved evidence snapshot.
    if row is None or row[0] is None:
        raise HTTPException(404, "No evidence snapshot was saved for this ticket.")
    return row[0]


@router.get("/api/incidents/{incident_id}")
def incident_ticket(incident_id: str, request: Request) -> dict:
    """Reopen a persisted ticket using the same shape as its live events."""
    # Load the alert snapshot and explanation from the same incident row.
    try:
        with psycopg.connect(connect_timeout=5) as conn:
            row = conn.execute(
                """
                SELECT machine_id, detected_at, alert_category, sensor_snapshot,
                       explanation_status, explanation, explanation_model
                FROM incidents WHERE incident_id = %s
                """,
                (incident_id,),
            ).fetchone()
    except psycopg.Error as error:
        logger.warning("Could not read ticket: %s", error)
        raise HTTPException(503, "This ticket is temporarily unavailable.") from error
    if row is None:
        raise HTTPException(404, "This ticket was not found.")
    # Match the ticket format used by the live event stream.
    machine, detected, category, snapshot, status, explanation, model = row
    activity = request.app.state.model_performance.incident_activity(incident_id)
    return {
        "incident_activity": activity if activity["last_updated"] else None,
        "alert": {**snapshot, "event_id": incident_id, "machine_id": machine,
                  "timestamp": detected.isoformat(), "fault_label": category},
        "result": {"alert_event_id": incident_id, "status": status, "explanation": explanation,
                   "model": model, "context_source": "postgresql"},
    }
