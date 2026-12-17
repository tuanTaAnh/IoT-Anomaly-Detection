BEGIN;

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS rag_documents (
    evidence_id TEXT PRIMARY KEY,
    source_file TEXT UNIQUE NOT NULL,
    source_type TEXT NOT NULL,
    document_date DATE NOT NULL,
    fault_type TEXT NOT NULL,
    machine_id TEXT REFERENCES machines (machine_id),
    model_name TEXT,
    content TEXT NOT NULL,
    embedding_model TEXT NOT NULL,
    embedding vector(384) NOT NULL,
    CHECK (machine_id IS NOT NULL OR model_name IS NOT NULL)
);

COMMIT;
