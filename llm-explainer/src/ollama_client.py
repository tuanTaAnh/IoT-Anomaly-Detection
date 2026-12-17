"""Generate one structured explanation with the local Ollama server."""

import json
from urllib.request import Request, urlopen

from prompt import build_messages, explanation_schema, parse_explanation


def model_is_available(base_url: str, model: str) -> bool:
    """Check whether Ollama has finished downloading the configured model."""
    with urlopen(f"{base_url.rstrip('/')}/api/tags", timeout=5) as response:
        return any(item.get("name") == model for item in json.load(response)["models"])


def post_json(base_url: str, endpoint: str, payload: dict, timeout: float) -> dict:
    """Send JSON to an Ollama API endpoint and decode its response."""
    request = Request(
        f"{base_url.rstrip('/')}/api/{endpoint}",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=timeout) as response:
        return json.load(response)


def explain(base_url: str, model: str, evidence: dict, timeout: float) -> dict:
    """Call Ollama's chat API and return the validated explanation."""
    context = evidence["database_context"]
    evidence_ids = {evidence["reading"]["evidence_id"], context["asset"]["evidence_id"]}
    evidence_ids.update(ticket["evidence_id"] for ticket in context["maintenance_history"])
    evidence_ids.update(document["evidence_id"] for document in evidence.get("rag_documents", []))
    schema = explanation_schema(evidence_ids)
    body = {
        "model": model,
        "messages": build_messages(evidence, schema),
        "format": schema,
        "stream": False,
        "think": False,
        "options": {"temperature": 0, "num_ctx": 4096, "num_predict": 512},
    }
    result = post_json(base_url, "chat", body, timeout)
    if result.get("done_reason") == "length":
        raise ValueError("Ollama truncated the explanation.")
    return parse_explanation(result["message"]["content"], evidence_ids)
