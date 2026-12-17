"""Embed alert context and search the demo corpus in PostgreSQL."""

import json

import psycopg
from psycopg.rows import dict_row

from config import EMBEDDING_MODEL
from ollama_client import post_json


def embed_texts(base_url: str, texts: list[str]) -> list[str]:
    """Embed complete texts and serialize vectors for PostgreSQL's vector cast."""
    response = post_json(base_url, "embed", {
        "model": EMBEDDING_MODEL, "input": texts, "truncate": False,
    }, timeout=30)
    embeddings = response["embeddings"]
    if len(embeddings) != len(texts) or any(len(vector) != 384 for vector in embeddings):
        raise ValueError("Ollama returned unexpected embedding dimensions or count.")
    return [json.dumps(vector, allow_nan=False) for vector in embeddings]


def retrieval_query(evidence: dict) -> str:
    """Describe the scenario and observed readings for semantic search."""
    asset = evidence["database_context"]["asset"]
    reading = evidence["reading"]
    if "sensors" in reading:
        model = evidence["detector"]
        channels = {
            "accel_1_rms_g": ("vibration channel 1", "g", .01),
            "accel_2_rms_g": ("vibration channel 2", "g", .01),
            "motor_current_a": ("motor current", "A", .2),
            "outlet_pressure_bar": ("outlet pressure", "bar", .5),
            "motor_temp_c": ("motor temperature", "degrees Celsius", 5),
            "fluid_temp_c": ("fluid temperature", "degrees Celsius", 5),
            "motor_voltage_v": ("motor voltage", "V", 20),
            "flow_rate_l_min": ("circulation flow", "L/min", 5),
        }
        changes = []
        for key, (label, unit, floor) in channels.items():
            observed = model["median"][key]
            reference = model["reference_median"][key]
            if observed == reference:
                continue
            relative = abs(observed - reference) / max(abs(reference), floor)
            direction = "increased" if observed > reference else "decreased"
            changes.append((relative, f"{label} {direction} from {reference:.12g} to {observed:.12g} {unit}"))
        parts = [description for _, description in sorted(changes, reverse=True)[:3]]
        if not parts:
            parts.append("All supplied sensor window medians are unchanged from their references")
            for key in ("accel_1_rms_g", "accel_2_rms_g"):
                median = model["median"][key]
                point = reading["sensors"][key]
                if point > median:
                    parts.append(f"{channels[key][0]} instantaneous reading was {point:.12g} g, above the unchanged window median of {median:.12g} g")
        observations = "; ".join(parts)
        return f"Water circulation pump. {observations}. Find monitoring and inspection guidance."
    return (
        f"{asset['model_name']} {asset['machine_type']}. "
        f"Alert scenario: {evidence['alert_category']}. "
        f"Observed vibration {reading['vibration_rms_mm_s']} mm/s, "
        f"motor speed {reading['motor_rpm']} RPM, motor load {reading['load_pct']} percent. "
        "Find maintenance checks and prior cases relevant to this scenario."
    )


def retrieve_documents(base_url: str, evidence: dict, *, query: str | None = None,
                       limit: int | None = 3) -> list[dict]:
    """Rank eligible full documents by cosine distance, returning the top three by default."""
    asset = evidence["database_context"]["asset"]
    fault_type = None if "sensors" in evidence["reading"] else evidence["fault_type"]
    vector, = embed_texts(base_url, [query if query is not None else retrieval_query(evidence)])
    with psycopg.connect(connect_timeout=5, row_factory=dict_row) as conn:
        return conn.execute(
            """
            SELECT evidence_id, source_type, source_file, document_date::text, content
            FROM rag_documents
            WHERE embedding_model = %s AND (machine_id = %s OR
                   (machine_id IS NULL AND model_name = %s))
              AND (%s::text IS NULL OR fault_type = %s)
            ORDER BY embedding <=> %s::vector, evidence_id
            LIMIT %s
            """,
            (EMBEDDING_MODEL, evidence["machine_id"], asset["model_name"], fault_type, fault_type, vector, limit),
        ).fetchall()
