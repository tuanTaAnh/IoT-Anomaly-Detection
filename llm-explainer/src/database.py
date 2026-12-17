"""Store alert incidents and load machine context from PostgreSQL."""

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


def prepare_evidence(evidence: dict, detected_at: str) -> dict | None:
    """Store the incident and enrich the input, or return a saved explanation on replay."""
    incident_id = evidence["alert_event_id"]
    machine_id = evidence["machine_id"]
    with psycopg.connect(connect_timeout=5, row_factory=dict_row) as conn:
        conn.execute(
            """
            INSERT INTO incidents (incident_id, machine_id, detected_at,
                                   alert_category, sensor_snapshot)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (incident_id) DO NOTHING
            """,
            (incident_id, machine_id, detected_at, evidence["alert_category"],
             Jsonb(evidence["reading"])),
        )
        incident = conn.execute(
            """
            SELECT sensor_snapshot, explanation, explanation_model
            FROM incidents WHERE incident_id = %s
            """,
            (incident_id,),
        ).fetchone()
        if incident["explanation"] is not None:
            return {"explanation": incident["explanation"], "model": incident["explanation_model"]}

        asset = conn.execute(
            """
            SELECT m.*, l.line_name, l.factory_name, 'ASSET-' || m.machine_id AS evidence_id
            FROM machines m JOIN production_lines l USING (line_id)
            WHERE m.machine_id = %s
            """,
            (machine_id,),
        ).fetchone()
        tickets = conn.execute(
            """
            SELECT ticket_id AS evidence_id, symptom, confirmed_cause, resolution,
                   closed_at::text AS closed_at, source_ref
            FROM maintenance_tickets
            WHERE machine_id = %s AND closed_at IS NOT NULL AND confirmed_cause IS NOT NULL
            ORDER BY closed_at DESC, ticket_id
            LIMIT 3
            """,
            (machine_id,),
        ).fetchall()
    evidence["reading"] = incident["sensor_snapshot"]
    evidence["database_context"] = {"asset": asset, "maintenance_history": tickets}
    return None


def save_explanation(incident_id: str, result: dict, evidence: dict) -> None:
    """Save the outcome and its evidence together before publishing."""
    explanation = result.get("explanation")
    snapshot = Jsonb(evidence) if explanation is not None else None
    with psycopg.connect(connect_timeout=5) as conn:
        conn.execute(
            """
            UPDATE incidents SET explanation_status = %s, explanation = %s,
                explanation_model = %s, llm_evidence = %s, explained_at = CURRENT_TIMESTAMP
            WHERE incident_id = %s AND explanation_status <> 'ready'
            """,
            (result["status"], Jsonb(explanation) if explanation is not None else None,
             result["model"], snapshot, incident_id),
        )
