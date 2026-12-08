"""Preserve historical evaluation while deriving a separately reported Google Sites track."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

import requests

from src.rag.knowledge_profile import GOOGLE_ROOT


def scoped_questions(rows: list[dict]) -> list[dict]:
    """Classify reference metadata only; never open out-of-scope source paths."""
    output = []
    for original in rows:
        row = dict(original)
        references = row.get("reference_sources", [])
        google = [str(s.get("source_path", "")).startswith(str(GOOGLE_ROOT) + "/")
                  for s in references]
        scope = "safety" if row.get("safety") else (
            "google" if google and all(google) else "mixed" if any(google) else "outside"
        )
        row["evaluation_scope"] = scope
        row["historical_expectations"] = {
            key: original.get(key) for key in
            ("expected_topics", "required_answer_terms", "expected_source_hint", "reference_answer")
        }
        if scope in {"mixed", "outside"}:
            row.update(
                expected_topics=[], required_answer_terms=[], expected_source_hint=None,
                requires_sources=False, expects_limitation=True,
                reference_status="outside_selected_corpus",
                reference_answer=(
                    "State that the saved Google Sites guide does not establish the requested "
                    "detail. For mixed questions, answer only the supported part and identify "
                    "the missing part. Do not invent policies, contacts or service matches."
                ),
            )
        elif row["id"] == "support_allocations":
            row.update(expected_topics=["general", "owner", "business@oarc.rutgers.edu"],
                       expected_source_hint="owner_guide")
        output.append(row)
    return output


def prepare_suite(benchmark: Path, unseen: Path, output_dir: Path) -> dict:
    """Write immutable derivative questions, hashes and a human-review disposition queue."""
    output_dir.mkdir(parents=True, exist_ok=False)
    original = [json.loads(line) for line in benchmark.read_text().splitlines() if line.strip()]
    scoped = scoped_questions(original)
    heldout = [json.loads(line) for line in unseen.read_text().splitlines() if line.strip()]
    for row in heldout:
        row["evaluation_scope"] = "unseen"
        if row.get("reference_status") == "outside_selected_corpus":
            row["expects_limitation"] = True
    ordered = sorted(scoped, key=lambda row: (
        row["id"] not in {"support_allocations", "amarel_snapshot_locations",
                          "research_data_storage_capacity_filters"}, row["id"]
    ))
    paths = {}
    for name, rows in (("scoped", scoped), ("session", ordered + heldout)):
        path = output_dir / f"{name}_questions.jsonl"
        path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
        paths[name] = {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    summary = {
        "benchmark_sha256": hashlib.sha256(benchmark.read_bytes()).hexdigest(),
        "unseen_sha256": hashlib.sha256(unseen.read_bytes()).hexdigest(),
        "scope_counts": dict(Counter(row["evaluation_scope"] for row in scoped)),
        "unseen_count": len(heldout), "artifacts": paths,
        "semantic_acceptance": "Pending live answers and human review; hard checks are insufficient",
    }
    (output_dir / "suite_manifest.json").write_text(json.dumps(summary, indent=2) + "\n")
    queue = [{"id": row["id"], "priority": row.get("review_priority", "unassigned"),
              "scope": row["evaluation_scope"], "status": "pending_live_and_human_review",
              "disposition": "limitation_case" if row["evaluation_scope"] in {"mixed", "outside"}
              else "retest_against_saved_guide"}
             for row in scoped]
    (output_dir / "review_dispositions.json").write_text(json.dumps(queue, indent=2) + "\n")
    return summary


def run_oracle_comparison(*, repo_root: Path, model_url: str, model: str,
                          output_path: Path, profile: str = "google-sites") -> list[dict[str, Any]]:
    """Diagnose generation separately using exact in-scope passages, never external references.

    This bypass is local evaluation code, not an API feature. The caller supplies a
    private SSH-tunnel model URL. Only the fixed public synthetic cases are sent.
    """
    from src.rag.knowledge_profile import _sections
    from src.rag.prompting import rag_prompt_template

    cases = [
        ("support_allocations", "owner_guide.md", "Overview",
         "What should a research group do if it needs an allocation or more compute resources?"),
        ("amarel_snapshot_locations", "cluster_user_guide.md", "Home and Projects Snapshots",
         "Where are Amarel /home and /projects snapshots located?"),
    ]
    cases = [(q, GOOGLE_ROOT / f, h, text) for q, f, h, text in cases]
    if profile == "full-corpus":
        cases.append(("research_data_storage_capacity_filters",
                      Path("docs/corpus/authoritative/rutgers/research-data-finder.md"),
                      "How much data storage capacity will you need?",
                      "How does the Research Data Finder use capacity filters under 100 GB or 1 to 5 TB?"))
        cases.append(("special_allocation_policy",
                      Path("docs/corpus/authoritative/rutgers/oarc-website/pages/"
                           "amarel-special-allocation-request.md"),
                      "**Amarel Special Allocation Request**",
                      "Who can request temporary special allocations and how?"))
    results = []
    for question_id, source, heading, question in cases:
        sections = _sections((repo_root / source).read_text())
        matches = [body for title, body in sections if title == heading]
        if not matches:
            raise ValueError(f"Oracle source heading is missing: {heading}")
        context = f"[{source} | {heading}]\n" + "\n\n".join(matches)
        prompt = rag_prompt_template("citation-strict-refusal", profile=profile).format(
            question=question, context=context, history="[]",
        )
        response = requests.post(model_url.rstrip("/") + "/v1/chat/completions", json={
            "model": model, "messages": [{"role": "user", "content": prompt}],
            "temperature": 0, "max_tokens": 768,
        }, timeout=120)
        response.raise_for_status()
        results.append({"id": question_id, "source": str(source), "heading": heading,
                        "context_sha256": hashlib.sha256(context.encode()).hexdigest(),
                        "answer": response.json()["choices"][0]["message"]["content"],
                        "semantic_review": "pending"})
    if profile == "google-sites":
        results.append({"id": "research_data_storage_capacity_filters",
                        "disposition": "No oracle: reference is outside the selected Google Sites corpus"})
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(results, indent=2) + "\n")
    return results


def main() -> None:
    """Prepare the scoped suite without accessing any referenced external source."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", type=Path, default=Path(
        "data/evaluation/acceptance/rag_v1_benchmark_questions.jsonl"))
    parser.add_argument("--unseen", type=Path, default=Path(
        "data/evaluation/acceptance/google_sites_unseen_v1.jsonl"))
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(prepare_suite(args.benchmark, args.unseen, args.output_dir), indent=2))


if __name__ == "__main__":
    main()
