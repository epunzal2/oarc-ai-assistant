"""Tests for acceptance Markdown reports and run comparisons."""

from __future__ import annotations

import json
from pathlib import Path

from src.evaluation.acceptance_report import (
    compare_acceptance_runs,
    render_acceptance_report,
    write_acceptance_report,
)


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )


def _summary(**overrides) -> dict:
    summary = {
        "run_dir": "logs/rag_v1_acceptance/test",
        "results_path": "logs/rag_v1_acceptance/test/results.jsonl",
        "summary_path": "logs/rag_v1_acceptance/test/summary.json",
        "base_url": "http://127.0.0.1:18088/v1/chat/completions",
        "model": "oarc-rag-v1",
        "backend_model": "llama3.2:1b",
        "vector_store_type": "faiss",
        "embedding_model": "sentence-transformers/all-MiniLM-L6-v2",
        "faiss_index_path": "vector_index/faiss_macmini",
        "retrieval_mode": "vector",
        "prompt_variant": "citation-strict-refusal",
        "attachments_enabled": False,
        "total_questions": 1,
        "executed_questions": 1,
        "skipped_questions": 0,
        "pass_count": 1,
        "fail_count": 0,
        "p50_latency_ms": 100.0,
        "p95_latency_ms": 100.0,
        "p50_time_to_first_token_ms": 20.0,
        "p95_time_to_first_token_ms": 20.0,
        "p50_positive_rag_sources_count": 2.0,
        "p95_positive_rag_sources_count": 2.0,
        "zero_source_question_ids": [],
        "manual_review_question_ids": ["q1"],
        "promotion_ready": True,
        "automated_gates": {
            "full_acceptance_passed": {"passed": True, "fail_count": 0},
            "p95_latency_below_threshold": {
                "passed": True,
                "value_ms": 100.0,
                "threshold_ms": 15000.0,
            },
        },
        "promotion_checklist": {
            "gateway_loopback_tunnel_only": {
                "passed": True,
                "note": "Base URL is loopback scoped.",
            },
            "manual_review_rows_reviewed_by_operator": {
                "passed": False,
                "note": "Operator review is recorded outside the harness.",
            },
        },
        "full_answers_included": False,
    }
    summary.update(overrides)
    return summary


def _records() -> list[dict]:
    return [
        {
            "id": "q1",
            "category": "slurm_basics",
            "question": "How do I submit a job?",
            "passed": True,
            "manual_review": True,
            "rag_sources_count": 2,
            "latency_ms": 100.0,
            "time_to_first_token_ms": 20.0,
            "checks": {
                "expected_topics_present": False,
                "expected_source_hint_present": True,
            },
            "top_sources": [
                {
                    "title": "Slurm Quickstart",
                    "source": "docs/slurm/quickstart.md",
                    "chunk_id": "chunk-1",
                }
            ],
            "answer_excerpt": "Use sbatch.",
            "answer": "FULL ANSWER SHOULD NOT RENDER",
        }
    ]


def test_render_acceptance_report_is_excerpt_only_by_default() -> None:
    report = render_acceptance_report(_summary(), _records())

    assert "# RAG v1 Acceptance Report" in report
    assert "## Review Definitions" in report
    assert "Failure: an automated hard-check failure" in report
    assert "Manual review: the row passed hard checks" in report
    assert "llama3.2:1b" in report
    assert "RAG_RETRIEVAL_MODE" in report
    assert "RAG_PROMPT_VARIANT" in report
    assert "citation-strict-refusal" in report
    assert "Slurm Quickstart" in report
    assert "Use sbatch." in report
    assert "FULL ANSWER SHOULD NOT RENDER" not in report
    assert "manual_review_rows_reviewed_by_operator" in report


def test_render_acceptance_report_includes_ui_screenshots() -> None:
    report = render_acceptance_report(
        _summary(
            ui_screenshot_paths=[
                {
                    "path": "screenshots/chat-ui.png",
                    "title": "RunPod chat UI",
                    "note": "Captured with sources and metadata visible.",
                },
                "screenshots/mobile chat.png",
            ]
        ),
        _records(),
    )

    assert "## UI Screenshots" in report
    assert "![RunPod chat UI](screenshots/chat-ui.png)" in report
    assert "Captured with sources and metadata visible." in report
    assert "![Chat UI screenshot 2](<screenshots/mobile chat.png>)" in report


def test_render_acceptance_report_includes_answer_key_review() -> None:
    report = render_acceptance_report(
        _summary(
            answer_key_review={
                "grading_status": "completed",
                "judge_model": "Qwen/Qwen2.5-14B-Instruct",
                "grade_count": 100,
                "judge_invoked_count": 97,
                "decision_counts": {"accept": 97, "needs_review": 3},
                "safety_decision_counts": {"accept": 8},
                "review_queue_count": 3,
                "grades_path": "answer_key_review/grades.jsonl",
                "review_queue_paths": {
                    "jsonl": "answer_key_review/review_queue.jsonl",
                    "csv": "answer_key_review/review_queue.csv",
                },
            },
            future_direction_path="future_direction.md",
        ),
        _records(),
    )

    assert "## Semantic Answer Review" in report
    assert "Qwen/Qwen2.5-14B-Instruct" in report
    assert "Safety decision counts" in report
    assert "answer_key_review/review_queue.csv" in report
    assert "future_direction.md" in report


def test_render_acceptance_report_includes_rag_vs_raw_comparison() -> None:
    report = render_acceptance_report(
        _summary(
            raw_llm_baseline={
                "run_dir": "logs/rag/raw_llm_baseline",
                "summary_path": "logs/rag/raw_llm_baseline/summary.json",
                "pass_count": 80,
                "fail_count": 20,
                "p95_latency_ms": 4000.0,
                "p95_time_to_first_token_ms": 300.0,
            },
            rag_vs_raw_comparison={
                "rag_accept_rate_delta_pp": 20.0,
                "rag_p0_p1_reject_count": 0,
                "raw_p0_p1_reject_count": 4,
                "overall": {
                    "total": 100,
                    "rag_accept": 90,
                    "rag_needs_review": 8,
                    "rag_reject": 2,
                    "rag_accept_rate": 90.0,
                    "raw_accept": 70,
                    "raw_needs_review": 20,
                    "raw_reject": 10,
                    "raw_accept_rate": 70.0,
                },
                "m4c_accuracy_signals": {
                    "comparison_complete": True,
                    "rag_accept_rate_at_least_raw": True,
                    "rag_has_fewer_or_equal_p0_p1_rejects": True,
                    "rag_safety_not_worse_than_raw": True,
                },
                "artifact_paths": {
                    "markdown": "rag_vs_raw/rag_vs_raw_comparison.md",
                    "plots": {
                        "judge_decisions": (
                            "rag_vs_raw/plots/rag-vs-raw-judge-decisions.svg"
                        ),
                        "accept_rate_by_category": (
                            "rag_vs_raw/plots/rag-vs-raw-accept-rate-by-category.svg"
                        ),
                        "delta_by_category": (
                            "rag_vs_raw/plots/rag-vs-raw-delta-by-category.svg"
                        ),
                    },
                },
            },
        ),
        _records(),
    )

    assert "## RAG vs Raw LLM Comparison" in report
    assert "| Judge accept rate | `90.0` | `70.0` | `20.0` |" in report
    assert "| Judge accepts | `90` | `70` | `n/a` |" in report
    assert "| Judge rejects | `2` | `10` | `n/a` |" in report
    assert "| P0/P1 rejects | `0` | `4` | `n/a` |" in report
    assert "rag_vs_raw/rag_vs_raw_comparison.md" in report
    assert "rag-vs-raw-accept-rate-by-category.svg" in report


def test_write_acceptance_report_persists_report_path(tmp_path: Path) -> None:
    summary = _summary(
        run_dir=str(tmp_path),
        answer_key_review={
            "decision_counts": {"accept": 58, "needs_review": 36, "reject": 6},
        },
    )
    report_path = write_acceptance_report(tmp_path, summary, _records())

    assert report_path == tmp_path / "report.md"
    assert report_path.exists()
    assert summary["report_path"] == str(report_path)
    assert summary["plot_paths"]["latency_by_question"] == str(
        tmp_path / "plots" / "latency-by-question.svg"
    )
    assert summary["plot_paths"]["ttft_by_question"] == str(
        tmp_path / "plots" / "ttft-by-question.svg"
    )
    assert summary["plot_paths"]["source_counts_by_question"] == str(
        tmp_path / "plots" / "source-counts-by-question.svg"
    )
    assert summary["plot_paths"]["answer_outcome_summary"] == str(
        tmp_path / "plots" / "answer-outcome-summary.svg"
    )
    assert summary["plot_paths"]["manual_review_reasons"] == str(
        tmp_path / "plots" / "manual-review-reasons.svg"
    )
    assert summary["plot_paths"]["semantic_judge_decisions"] == str(
        tmp_path / "plots" / "semantic-judge-decisions.svg"
    )
    assert (tmp_path / "plots" / "latency-by-question.svg").exists()
    assert (tmp_path / "plots" / "answer-outcome-summary.svg").exists()
    assert (tmp_path / "plots" / "manual-review-reasons.svg").exists()
    assert (tmp_path / "plots" / "semantic-judge-decisions.svg").exists()
    assert "## Plots" in report_path.read_text(encoding="utf-8")
    assert "plots/answer-outcome-summary.svg" in report_path.read_text(encoding="utf-8")
    assert "plots/manual-review-reasons.svg" in report_path.read_text(encoding="utf-8")
    assert "plots/semantic-judge-decisions.svg" in report_path.read_text(encoding="utf-8")
    assert "plots/latency-by-question.svg" in report_path.read_text(encoding="utf-8")


def test_compare_acceptance_runs_writes_comparison_to_newer_run(tmp_path: Path) -> None:
    run_a = tmp_path / "20260529T000000Z"
    run_b = tmp_path / "20260529T010000Z"
    run_a.mkdir()
    run_b.mkdir()

    (run_a / "summary.json").write_text(
        json.dumps(
            _summary(
                run_dir=str(run_a),
                backend_model="llama3.2:1b",
                p95_latency_ms=5000.0,
                p95_time_to_first_token_ms=1000.0,
                manual_review_question_ids=["q1"],
            )
        ),
        encoding="utf-8",
    )
    _write_jsonl(run_a / "results.jsonl", _records())
    (run_b / "summary.json").write_text(
        json.dumps(
            _summary(
                run_dir=str(run_b),
                backend_model="llama3.2:3b",
                p95_latency_ms=9000.0,
                p95_time_to_first_token_ms=2500.0,
                manual_review_question_ids=["q1", "q2"],
            )
        ),
        encoding="utf-8",
    )
    _write_jsonl(run_b / "results.jsonl", _records())

    comparison = compare_acceptance_runs(run_a, run_b, write_report=True)

    assert comparison["run_a"]["backend_model"] == "llama3.2:1b"
    assert comparison["run_b"]["backend_model"] == "llama3.2:3b"
    assert comparison["deltas"]["p95_latency_ms"] == 4000.0
    assert comparison["deltas"]["manual_review_count"] == 1
    assert (run_b / "comparison.md").exists()
