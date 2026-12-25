"""Reproducible CLI runner for Phase 9.1 model reliability and research quality evaluation."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.evaluation.runner import run_live_evaluation, run_offline_evaluation  # noqa: E402
from app.evaluation.scoring import render_markdown_report  # noqa: E402
from dotenv import load_dotenv  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Researcher AI Phase 9.1 model evaluation.")
    parser.add_argument("--mode", choices=["offline", "live"], default="offline")
    parser.add_argument("--models", nargs="*", default=None, help="Explicit model names to evaluate.")
    parser.add_argument("--cases", nargs="*", default=None, help="Research case IDs to execute live.")
    parser.add_argument("--max-iterations", type=int, default=1)
    parser.add_argument("--max-searches", type=int, default=4)
    parser.add_argument("--max-sources", type=int, default=6)
    parser.add_argument("--ollama-timeout", type=int, default=90)
    parser.add_argument(
        "--json-out",
        default="../reports/PHASE_9_1_MODEL_EVALUATION_RESULTS.json",
        help="Path to write machine-readable JSON evaluation output.",
    )
    parser.add_argument(
        "--md-out",
        default="../reports/PHASE_9_1_MODEL_RELIABILITY_AND_RESEARCH_QUALITY_REPORT.md",
        help="Path to write Markdown comparison report.",
    )
    args = parser.parse_args()

    repo_env = Path(__file__).resolve().parents[2] / ".env"
    if repo_env.exists():
        load_dotenv(repo_env)

    if args.mode == "offline":
        report = run_offline_evaluation(models=args.models)
    else:
        report = asyncio.run(
            run_live_evaluation(
                models=args.models,
                research_case_ids=args.cases,
                ollama_timeout_seconds=args.ollama_timeout,
                max_iterations=args.max_iterations,
                max_searches=args.max_searches,
                max_sources=args.max_sources,
            )
        )

    json_path = Path(args.json_out)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(report.model_dump(), indent=2, ensure_ascii=False), encoding="utf-8")

    md_path = Path(args.md_out)
    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text(render_markdown_report(report), encoding="utf-8")
    print(f"Wrote JSON results to {json_path.resolve()}")
    print(f"Wrote Markdown report to {md_path.resolve()}")


if __name__ == "__main__":
    main()
