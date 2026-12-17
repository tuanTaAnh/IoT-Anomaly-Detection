BEGIN;

CREATE TABLE production_lines (
    line_id TEXT PRIMARY KEY,
    line_name TEXT NOT NULL,
    factory_name TEXT NOT NULL
);

CREATE TABLE machines (
    machine_id TEXT PRIMARY KEY,
    line_id TEXT NOT NULL REFERENCES production_lines (line_id),
    machine_name TEXT NOT NULL,
    machine_type TEXT NOT NULL,
    manufacturer TEXT NOT NULL,
    model_name TEXT NOT NULL,
    model_revision TEXT NOT NULL,
    production_year INTEGER NOT NULL,
    specifications JSONB NOT NULL DEFAULT '{}'
);

CREATE TABLE incidents (
    incident_id TEXT PRIMARY KEY,
    machine_id TEXT NOT NULL REFERENCES machines (machine_id),
    detected_at TIMESTAMPTZ NOT NULL,
    simulated_fault_category TEXT NOT NULL,
    sensor_snapshot JSONB NOT NULL,
    explanation_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (explanation_status IN ('pending', 'ready', 'failed')),
    explanation JSONB,
    explanation_model TEXT,
    explained_at TIMESTAMPTZ
);

CREATE TABLE maintenance_tickets (
    ticket_id TEXT PRIMARY KEY,
    machine_id TEXT NOT NULL REFERENCES machines (machine_id),
    incident_id TEXT REFERENCES incidents (incident_id),
    opened_at TIMESTAMPTZ NOT NULL,
    symptom TEXT NOT NULL,
    confirmed_cause TEXT,
    resolution TEXT,
    closed_at TIMESTAMPTZ,
    source_ref TEXT
);

CREATE INDEX maintenance_tickets_machine_closed_idx
    ON maintenance_tickets (machine_id, closed_at DESC);

COMMIT;
