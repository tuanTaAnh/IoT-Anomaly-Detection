"""Paths, case selection, and local defaults for offline evaluation."""

import os
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
WORKBOOK = HERE / "benchmark" / "llm_explanation_benchmark.xlsx"
CORPUS = ROOT / "llm-explainer" / "rag"
SMOKE_CASES = {"V4-01", "V4-11", "V4-15", "V4-19"}
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
