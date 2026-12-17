"""Build evidence from scored SKAB alerts and retain support for legacy alerts."""

def build_evidence(alert: dict) -> dict:
    """Extract the triggering sensor sample and detector details from Kafka."""
    reading = {"evidence_id": "SENSOR", "timestamp": alert["sensor_timestamp"]}
    for key in ("sensor_event_id", "replay_id"):
        if key in alert:
            reading[key] = alert[key]
    detector = alert.get("detector")
    if detector is not None:
        reading.update({
            "source_timestamp": alert["source_timestamp"],
            "recording_id": alert["recording_id"],
            "sensors": alert["sensors"],
            "detector": detector,
        })
    else:
        reading.update({key: alert[key] for key in ("vibration_rms_mm_s", "motor_rpm", "load_pct")})
    return {
        "alert_event_id": alert["event_id"],
        "machine_id": alert["machine_id"],
        "fault_type": alert.get("fault_type"),
        "alert_category": alert.get("fault_label", "Unclassified"),
        "detector": detector or "Legacy simulated alert generated randomly without an anomaly score.",
        "reading": reading,
    }
