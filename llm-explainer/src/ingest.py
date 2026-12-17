"""Ingest one full text file per document into the PostgreSQL demo RAG corpus."""

import json
from pathlib import Path

import psycopg

from config import EMBEDDING_MODEL, OLLAMA_BASE_URL
from retrieval import embed_texts


CORPUS_PATH = Path(__file__).resolve().parents[1] / "rag"


def load_documents() -> list[dict]:
    """Read the corpus manifest and preserve the full UTF-8 source texts."""
    metadata = json.loads((CORPUS_PATH / "manifest.json").read_text(encoding="utf-8"))
    documents = []
    for entry in metadata:
        source_file = Path(entry["file"])
        if (len(source_file.parts) != 2 or source_file.parts[0] not in {"manuals", "guidances", "tickets"}
                or source_file.suffix != ".txt"):
            raise ValueError(f"Invalid corpus path: {source_file}")
        content = (CORPUS_PATH / "raw" / source_file).read_text(encoding="utf-8")
        if not content.strip():
            raise ValueError(f"Empty corpus document: {source_file}")
        documents.append({**entry, "evidence_id": source_file.stem,
                          "source_type": source_file.parts[0], "content": content})
    if not documents or len({doc["evidence_id"] for doc in documents}) != len(documents):
        raise ValueError("The corpus manifest must contain unique document IDs.")
    return documents


def ingest(base_url: str) -> None:
    """Embed the corpus and refresh its document rows in a single transaction."""
    documents = load_documents()
    vectors = embed_texts(base_url, [doc["content"] for doc in documents])
    rows = [
        (doc["evidence_id"], doc["file"], doc["source_type"], doc["document_date"],
         doc["fault_type"], doc.get("machine_id"), doc.get("model_name"), doc["content"],
         EMBEDDING_MODEL, vector)
        for doc, vector in zip(documents, vectors, strict=True)
    ]
    with psycopg.connect(connect_timeout=5) as conn, conn.cursor() as cursor:
        cursor.execute("LOCK TABLE rag_documents IN SHARE ROW EXCLUSIVE MODE")
        cursor.execute("DELETE FROM rag_documents")
        cursor.executemany(
            """
            INSERT INTO rag_documents (evidence_id, source_file, source_type, document_date,
                                       fault_type, machine_id, model_name, content, embedding_model, embedding)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::vector)
            """,
            rows,
        )
    print(f"Indexed {len(documents)} full-text documents with {EMBEDDING_MODEL}.")


if __name__ == "__main__":
    ingest(OLLAMA_BASE_URL)
