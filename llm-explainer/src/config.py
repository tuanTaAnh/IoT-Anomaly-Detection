"""Runtime settings for the LLM Explainer."""

import os


KAFKA_BOOTSTRAP_SERVERS = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://host.docker.internal:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3.5:4b")
EMBEDDING_MODEL = os.getenv("OLLAMA_EMBED_MODEL", "all-minilm:22m")


def ollama_timeout_seconds() -> float:
    """Read the timeout for generating an explanation."""
    return float(os.getenv("OLLAMA_TIMEOUT_SECONDS", "120"))
