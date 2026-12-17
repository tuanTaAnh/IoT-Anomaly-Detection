"""Run the offline SKAB RAG and LLM explanation benchmark."""

import argparse
import sys
from pathlib import Path

from evaluation_config import ROOT, WORKBOOK

EXPLAINER_SRC = ROOT / "llm-explainer" / "src"
sys.path.insert(0, str(EXPLAINER_SRC))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    rag_run = commands.add_parser("rag-run", help="Run the RAG and LLM benchmark.")
    rag_run.add_argument("--split", default="test", choices=["smoke", "test"])
    rag_run.add_argument("--workbook", type=Path)
    rag_run.add_argument("--inputs", type=Path)
    args = parser.parse_args()
    from rag_llm_evaluation import run_evaluation

    workbook = args.workbook or WORKBOOK
    run_evaluation(workbook, args.inputs or workbook.with_name("benchmark_inputs.jsonl"), args.split)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (KeyError, OSError, ValueError) as error:
        raise SystemExit(f"Benchmark error: {error}") from error
