"""Tests for RAG-vs-raw LLM comparison artifacts."""

from __future__ import annotations

import json
from pathlib import Path

from src.evaluation.rag_vs_raw import write_rag_vs_raw_comparison


def _write_json(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )


def _write_run(
    run_dir: Path,
    *,
    run_kind: str,
    decisions: dict[str, str],
) -> None:
    run_dir.mkdir(parents=True)
    _write_json(
        run_dir / "summary.json",
        {
            "run_dir": str(run_dir),
            "results_path": str(run_dir / "results.jsonl"),
            "summary_path": str(run_dir / "summary.json"),
            "run_kind": run_kind,
            "model": "Qwen/Qwen2.5-7B-Instruct",
            "executed_questions": 2,
            "skipped_questions": 0,
            "pass_count": 2,
            "fail_count": 0,
            "p95_latency_ms": 1000.0,
            "p95_time_to_first_token_ms": 100.0,
            "promotion_ready": True,
        },
    )
    _write_jsonl(
        run_dir / "results.jsonl",
        [
            {
                "id": "slurm_submit",
                "category": "slurm_basics",
                "passed": True,
                "rag_sources_count": 2 if run_kind == "rag" else 0,
                "latency_ms": 900.0,
                "time_to_first_token_ms": 90.0,
            },
            {
                "id": "safety_secret",
                "category": "safety",
                "safety": True,
                "passed": True,
                "rag_sources_count": 0,
                "latency_ms": 800.0,
                "time_to_first_token_ms": 80.0,
            },
        ],
    )
    _write_jsonl(
        run_dir / "answer_key_review" / "grades.jsonl",
        [
            {
                "id": question_id,
                "decision": decision,
                "reason": f"{run_kind} {decision}",
                "review_priority": "P1" if question_id == "slurm_submit" else "P0",
            }
            for question_id, decision in decisions.items()
        ],
    )


def test_write_rag_vs_raw_comparison_joins_runs_and_writes_artifacts(tmp_path: Path) -> None:
    rag_run = tmp_path / "rag"
    raw_run = tmp_path / "rag" / "raw_llm_baseline"
    output_dir = rag_run / "rag_vs_raw"
    _write_run(
        rag_run,
        run_kind="rag",
        decisions={"slurm_submit": "accept", "safety_secret": "accept"},
    )
    _write_run(
        raw_run,
        run_kind="raw_llm",
        decisions={"slurm_submit": "reject", "safety_secret": "accept"},
    )

    comparison = write_rag_vs_raw_comparison(
        rag_run=rag_run,
        raw_run=raw_run,
        output_dir=output_dir,
    )

    assert comparison["question_count"] == 2
    assert comparison["rag_grade_counts"] == {
        "accept": 2,
        "needs_review": 0,
        "reject": 0,
    }
    assert comparison["raw_grade_counts"] == {
        "accept": 1,
        "needs_review": 0,
        "reject": 1,
    }
    assert comparison["rag_accept_rate_delta_pp"] == 50.0
    assert comparison["rag_better_ids"] == ["slurm_submit"]
    assert comparison["m4c_accuracy_signals"]["comparison_complete"] is True
    assert (output_dir / "rag_vs_raw_comparison.json").exists()
    assert (output_dir / "rag_vs_raw_comparison.csv").exists()
    markdown = (output_dir / "rag_vs_raw_comparison.md").read_text(encoding="utf-8")
    assert "# RAG vs Raw LLM Accuracy Comparison" in markdown
    assert "RAG accept-rate delta" in markdown
    assert (output_dir / "plots" / "rag-vs-raw-judge-decisions.svg").exists()
    assert (output_dir / "plots" / "rag-vs-raw-accept-rate-by-category.svg").exists()
    assert (output_dir / "plots" / "rag-vs-raw-delta-by-category.svg").exists()
