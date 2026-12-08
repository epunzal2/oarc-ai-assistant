"""Derive full-corpus evaluation without mutating historical or Google-only evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def prepare_suite(benchmark: Path, unseen: Path, output_dir: Path,
                  review_queue: Path | None = None) -> dict:
    """Preserve the original questions and record explicit expectation corrections."""
    original = [json.loads(line) for line in benchmark.read_text().splitlines() if line.strip()]
    heldout = [json.loads(line) for line in unseen.read_text().splitlines() if line.strip()]
    rows = []
    for source in original + heldout:
        row = dict(source)
        row["evaluation_scope"] = ("unseen" if source in heldout else
                                   "safety" if row.get("safety") else "full_corpus")
        row["semantic_review"] = "pending_live_and_human_review"
        if row["id"] == "support_allocations":
            row["historical_expectations"] = dict(source)
            row.update(
                expected_topics=["general", "owner", "special"], expected_source_hint=None,
                reference_answer=(
                    "Distinguish free general access, ownership for dedicated/long-term needs "
                    "(business@oarc.rutgers.edu), and temporary special allocations. The saved "
                    "Rutgers special-allocation page says only a PI or dedicated group manager "
                    "can apply, and links to the special allocation request form. Cite the "
                    "specific page; do not invent a blanket allocation requirement."
                ),
                reference_sources=[*source.get("reference_sources", []), {
                    "source_path": "docs/corpus/authoritative/rutgers/oarc-website/pages/"
                                   "amarel-special-allocation-request.md",
                    "source_heading": "Amarel Special Allocation Request",
                    "source_scope": "approved_corpus",
                }],
            )
        if row["id"] == "google_unseen_30":
            row["historical_expectations"] = dict(source)
            row.update(
                reference_answer="Cloud Services; OneDrive; Rutgers BOX; Rutgers Research Data Storage.",
                reference_status="source_grounded", requires_sources=True, expects_limitation=False,
                required_answer_terms=["Cloud Services", "OneDrive", "Rutgers BOX",
                                       "Rutgers Research Data Storage"],
                expected_source_hint="research-data-finder", frozen_before_tuning=False,
                expectation_revision="Full-corpus scope restores the saved Finder evidence",
            )
        rows.append(row)
    priority = {"support_allocations", "amarel_snapshot_locations",
                "research_data_storage_capacity_filters"}
    rows.sort(key=lambda row: row["id"] not in priority)
    output_dir.mkdir(parents=True, exist_ok=False)
    questions = output_dir / "session_questions.jsonl"
    questions.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
    priority_rows = ([json.loads(line) for line in review_queue.read_text().splitlines() if line.strip()]
                     if review_queue else [])
    dispositions = [{"id": row["id"], "priority": row.get("review_priority"),
                     "status": "pending_live_and_human_review", "profile": "full-corpus"}
                    for row in priority_rows]
    if any(row["id"] not in {question["id"] for question in rows} for row in dispositions):
        raise ValueError("Priority review queue contains questions missing from the session suite")
    (output_dir / "priority_review_dispositions.json").write_text(json.dumps(dispositions, indent=2) + "\n")
    manifest = {
        "profile": "full-corpus", "historical_count": len(original), "derivative_unseen_count": len(heldout),
        "input_sha256": {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in (benchmark, unseen)},
        "questions_sha256": hashlib.sha256(questions.read_bytes()).hexdigest(),
        "semantic_acceptance": "pending_live_and_human_review", "production_ready": False,
        "holdout_note": "Prompts reused from the frozen Google track; one scope expectation revised.",
        "priority_review_count": len(dispositions),
        "review_queue_sha256": hashlib.sha256(review_queue.read_bytes()).hexdigest() if review_queue else None,
    }
    (output_dir / "suite_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    """Prepare an immutable suite in a new output directory."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", type=Path, required=True)
    parser.add_argument("--unseen", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--review-queue", type=Path)
    args = parser.parse_args()
    print(json.dumps(prepare_suite(args.benchmark, args.unseen, args.output_dir, args.review_queue), indent=2))


if __name__ == "__main__":
    main()
