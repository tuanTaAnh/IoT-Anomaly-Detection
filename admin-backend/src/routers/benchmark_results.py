"""Serve saved offline LLM benchmark results to the dashboard."""

import csv
import json
import os
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/benchmarks")
RUN_ID = re.compile(r"[0-9]{8}T[0-9]{6}Z-[a-zA-Z0-9_-]+")
RUNS_DIR = Path(os.getenv(
    "BENCHMARK_RUNS_DIR", Path(__file__).resolve().parents[3] / "evaluation/llm/runs",
))
REFERENCE_FIELDS = {
    "gold_observed_condition • examples": "Observed readings",
    "gold_detector or legacy": "Detector context",
    "gold_possible_causes policy": "Possible causes",
    "gold_next_steps • example": "Recommended checks",
    "gold_missing_information • example": "Missing information",
    "gold_critical error to reject": "Critical error to reject",
}
REVIEW_CRITERIA = ("observation", "cause", "checks", "limits")


def run_manifest(folder: Path) -> tuple[dict, list[str]]:
    """Read and validate the run manifest, then return its metadata and case IDs."""
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    # Validate the case list and check that the manifest belongs to this run.
    case_ids = manifest["case_ids"]
    if not isinstance(case_ids, list) or not all(isinstance(case_id, str) for case_id in case_ids):
        raise ValueError("Invalid benchmark case IDs.")
    if manifest.get("run_id", folder.name) != folder.name:
        raise ValueError("Manifest belongs to a different benchmark run.")
    return {
        "id": folder.name,
        "started_at": manifest["started_at"],
        "model": manifest["model"],
        "prompt_source": manifest.get("prompt_source", "workbook"),
        "prompt_sha256": manifest.get("system_prompt_sha256"),
        "case_count": len(case_ids),
        "mode": manifest.get("mode", "llm"),
        "split": manifest.get("split"),
        "workbook_version": manifest.get("workbook_version"),
    }, case_ids


@router.get("")
def benchmark_runs() -> dict:
    """List run manifests without loading any model responses."""
    runs = []
    if RUNS_DIR.is_dir():
        for folder in RUNS_DIR.iterdir():
            # Only consider run directories with the expected name format.
            if folder.is_symlink() or not folder.is_dir() or not RUN_ID.fullmatch(folder.name):
                continue
            try:
                # Hide runs that have yet to record a result.
                if not (folder / "results.jsonl").stat().st_size:
                    continue
                run, _ = run_manifest(folder)
            except (OSError, KeyError, TypeError, ValueError):
                continue
            runs.append(run)
    return {"runs": sorted(runs, key=lambda run_metadata: run_metadata["id"], reverse=True)}


def read_attempts(path: Path) -> dict:
    """Read the results file and keep the latest attempt for each case."""
    latest = {}
    if path.is_file():
        with path.open(encoding="utf-8") as source:
            for line in source:
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    # The runner may be writing the final line while the page is opened.
                    if not line.endswith("\n"):
                        break
                    raise
                # A later attempt for the same case replaces the earlier one.
                latest[record["case_id"]] = record
    return latest


def rag_case(attempt: dict, row: dict) -> dict:
    """Build the case details from the saved evidence, retrieval results, and review."""
    verdict = row.get("verdict")
    return {
        "evidence": attempt.get("evidence"),
        "request": attempt.get("request"),
        "retrieval": {
            "query": attempt.get("retrieval_query"),
            "status": attempt.get("retrieval_status"),
            "error": attempt.get("retrieval_error"),
            "metrics": attempt.get("retrieval_metrics"),
            "gold": attempt.get("gold"),
            "documents": attempt.get("retrieved_documents", []),
        },
        "generation_error": attempt.get("generation_error"),
        # A missing or unrecognized verdict appears as pending in the UI.
        "review": {
            "verdict": verdict,
            "scores": {
                name: int(row[name]) if row.get(name) in ("0", "1") else None
                for name in REVIEW_CRITERIA
            },
            "comment": row.get("comment"),
            "reviewer": row.get("reviewer"),
        } if verdict in ("PASS", "FAIL", "ERROR") else None,
    }


def rag_summary(folder: Path, run: dict, cases: list[dict]) -> dict:
    """Combine saved retrieval metrics with review counts for the run's split."""
    # Summarize only the selected split.
    split = run["split"]
    group = [case for case in cases if case["split"] == split]
    saved = {}
    summary_path = folder / "summary.json"
    # Load retrieval metrics computed by the runner.
    if summary_path.is_file():
        payload = json.loads(summary_path.read_text(encoding="utf-8"))
        if payload.get("run_id") != run["id"]:
            raise ValueError("Summary belongs to a different benchmark run.")
        saved = payload.get(split, {})
    # Count verdicts from the current case reviews.
    verdicts = [
        case["review"]["verdict"] if case["review"] else "pending"
        for case in group
    ]
    return {
        "case_count": len(group),
        "retrieval": {key: saved.get(key) for key in (
            "hit_at_3", "recall_at_3", "context_precision_at_3",
            "retrieval_metric_denominator", "retrieval_metric_na", "retrieval_errors",
        )} if saved else None,
        "review": {verdict: verdicts.count(verdict) for verdict in ("PASS", "FAIL", "ERROR", "pending")},
        "reviewers": sorted({
            case["review"]["reviewer"] for case in group
            if case["review"] and case["review"]["reviewer"]
        }),
    }


@router.get("/{run_id}")
def benchmark_run(run_id: str) -> dict:
    """Join the latest recorded attempt with the case metadata and reference answers."""
    folder = RUNS_DIR / run_id
    # Validate the run ID before opening any result files.
    if not RUN_ID.fullmatch(run_id) or folder.is_symlink() or not folder.is_dir():
        raise HTTPException(404, "Benchmark run not found.")
    try:
        run, case_ids = run_manifest(folder)
        is_rag = run["mode"] == "rag_and_llm"
        attempts = read_attempts(folder / "results.jsonl")
        review_path = folder / "review.csv"
        review = {}
        # A run can be opened before it has been reviewed.
        if review_path.is_file():
            with review_path.open(encoding="utf-8-sig", newline="") as source:
                review = {
                    row["case_id"]: row for row in csv.DictReader(source)
                    if row.get("run_id", run_id) == run_id
                }

        # Keep every case in manifest order, even when a result is missing.
        cases = []
        for case_id in case_ids:
            attempt = attempts.get(case_id, {})
            row = review.get(case_id, {})
            cases.append({
                "case_id": case_id,
                "focus": attempt.get("case_focus") or row.get("case_focus"),
                "split": attempt.get("split") or row.get("split") or run["split"],
                "family": attempt.get("family") or row.get("family"),
                "status": attempt.get("status", "not_run"),
                "schema_pass": attempt.get("schema_pass"),
                "attempt": attempt.get("attempt"),
                "latency_ms": attempt.get("latency_ms"),
                "error": attempt.get("error"),
                "parsed": attempt.get("parsed") if attempt.get("schema_pass") else None,
                "raw_output": attempt.get("raw_output"),
                "reference": {label: row[key] for key, label in REFERENCE_FIELDS.items() if row.get(key)},
                **(rag_case(attempt, row) if is_rag else {}),
            })
        if is_rag:
            run["summary"] = rag_summary(folder, run, cases)
    except (OSError, TypeError, ValueError, KeyError) as error:
        raise HTTPException(422, "The benchmark run could not be read.") from error
    return {**run, "cases": cases}
