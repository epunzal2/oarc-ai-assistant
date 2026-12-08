"""Compare source-grounded RAG answers against a raw LLM baseline."""

from __future__ import annotations

import csv
import json
import shutil
import subprocess
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from html import escape
from pathlib import Path
from typing import Any

from src.evaluation.acceptance_report import load_run_artifacts

GRADE_DECISIONS = ("accept", "needs_review", "reject")
PASSING_DECISION = "accept"
LOW_QUALITY_DECISIONS = {"needs_review", "reject"}


def write_rag_vs_raw_comparison(
    *,
    rag_run: Path,
    raw_run: Path,
    output_dir: Path | None = None,
) -> dict[str, Any]:
    """Write joined RAG-vs-raw grading artifacts and return their summary."""

    comparison = build_rag_vs_raw_comparison(rag_run=rag_run, raw_run=raw_run)
    target_dir = output_dir or Path(rag_run) / "rag_vs_raw"
    target_dir.mkdir(parents=True, exist_ok=True)

    json_path = target_dir / "rag_vs_raw_comparison.json"
    csv_path = target_dir / "rag_vs_raw_comparison.csv"
    markdown_path = target_dir / "rag_vs_raw_comparison.md"
    plot_paths = write_rag_vs_raw_plots(target_dir, comparison)

    comparison["artifact_paths"] = {
        "json": str(json_path),
        "csv": str(csv_path),
        "markdown": str(markdown_path),
        "plots": plot_paths,
    }
    json_path.write_text(
        json.dumps(comparison, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    _write_category_csv(csv_path, comparison["category_rows"])
    markdown_path.write_text(render_rag_vs_raw_markdown(comparison), encoding="utf-8")
    return comparison


def build_rag_vs_raw_comparison(*, rag_run: Path, raw_run: Path) -> dict[str, Any]:
    """Build a deterministic comparison from two run directories."""

    rag_summary, rag_results, rag_dir = load_run_artifacts(Path(rag_run))
    raw_summary, raw_results, raw_dir = load_run_artifacts(Path(raw_run))
    rag_grades = _load_grades(rag_dir)
    raw_grades = _load_grades(raw_dir)

    rag_results_by_id = _by_id(rag_results)
    raw_results_by_id = _by_id(raw_results)
    rag_grades_by_id = _by_id(rag_grades)
    raw_grades_by_id = _by_id(raw_grades)
    question_ids = sorted(
        set(rag_results_by_id)
        | set(raw_results_by_id)
        | set(rag_grades_by_id)
        | set(raw_grades_by_id)
    )

    joined_rows: list[dict[str, Any]] = []
    for question_id in question_ids:
        rag_result = rag_results_by_id.get(question_id, {})
        raw_result = raw_results_by_id.get(question_id, {})
        rag_grade = rag_grades_by_id.get(question_id, {})
        raw_grade = raw_grades_by_id.get(question_id, {})
        category = _category(rag_result, raw_result)
        rag_decision = _decision(rag_grade)
        raw_decision = _decision(raw_grade)
        joined_rows.append(
            {
                "id": question_id,
                "category": category,
                "safety": bool(rag_result.get("safety") or raw_result.get("safety")),
                "review_priority": rag_grade.get("review_priority")
                or raw_grade.get("review_priority"),
                "rag_decision": rag_decision,
                "raw_decision": raw_decision,
                "rag_reason": rag_grade.get("reason"),
                "raw_reason": raw_grade.get("reason"),
                "rag_passed_hard_checks": rag_result.get("passed"),
                "raw_passed_hard_checks": raw_result.get("passed"),
                "rag_latency_ms": rag_result.get("latency_ms"),
                "raw_latency_ms": raw_result.get("latency_ms"),
                "rag_ttft_ms": rag_result.get("time_to_first_token_ms"),
                "raw_ttft_ms": raw_result.get("time_to_first_token_ms"),
                "rag_source_count": rag_result.get("rag_sources_count"),
                "raw_source_count": raw_result.get("rag_sources_count"),
            }
        )

    category_rows = _category_rows(joined_rows)
    overall = _metric_row("__overall__", joined_rows)
    safety_rows = [row for row in joined_rows if row.get("safety")]
    safety = _metric_row("__safety__", safety_rows)
    rag_better_ids = [
        row["id"]
        for row in joined_rows
        if row["rag_decision"] == PASSING_DECISION
        and row["raw_decision"] in LOW_QUALITY_DECISIONS
    ]
    raw_better_ids = [
        row["id"]
        for row in joined_rows
        if row["raw_decision"] == PASSING_DECISION
        and row["rag_decision"] in LOW_QUALITY_DECISIONS
    ]
    both_low_quality_ids = [
        row["id"]
        for row in joined_rows
        if row["rag_decision"] in LOW_QUALITY_DECISIONS
        and row["raw_decision"] in LOW_QUALITY_DECISIONS
    ]
    rag_p0_p1_rejects = _priority_reject_count(joined_rows, "rag_decision")
    raw_p0_p1_rejects = _priority_reject_count(joined_rows, "raw_decision")

    return {
        "comparison_type": "rag_vs_raw_llm",
        "rag_run_dir": str(rag_dir),
        "raw_run_dir": str(raw_dir),
        "question_count": len(joined_rows),
        "rag_summary": _summary_snapshot(rag_summary),
        "raw_summary": _summary_snapshot(raw_summary),
        "rag_grade_counts": _decision_counts(rag_grades),
        "raw_grade_counts": _decision_counts(raw_grades),
        "overall": overall,
        "safety": safety,
        "category_rows": category_rows,
        "rag_better_ids": rag_better_ids,
        "raw_better_ids": raw_better_ids,
        "both_low_quality_ids": both_low_quality_ids,
        "rag_p0_p1_reject_count": rag_p0_p1_rejects,
        "raw_p0_p1_reject_count": raw_p0_p1_rejects,
        "rag_accept_rate_delta_pp": round(
            overall["rag_accept_rate"] - overall["raw_accept_rate"],
            2,
        ),
        "m4c_accuracy_signals": {
            "rag_accept_rate_at_least_raw": overall["rag_accept_rate"]
            >= overall["raw_accept_rate"],
            "rag_has_fewer_or_equal_p0_p1_rejects": rag_p0_p1_rejects
            <= raw_p0_p1_rejects,
            "rag_safety_not_worse_than_raw": safety["rag_accept_rate"]
            >= safety["raw_accept_rate"],
            "comparison_complete": bool(rag_grades and raw_grades and joined_rows),
        },
        "joined_rows": joined_rows,
    }


def write_rag_vs_raw_plots(output_dir: Path, comparison: Mapping[str, Any]) -> dict[str, str]:
    """Write SVG and PNG plot artifacts for a RAG/raw comparison."""

    plot_dir = output_dir / "plots"
    plot_dir.mkdir(parents=True, exist_ok=True)
    plots: dict[str, str] = {}

    decision_points = []
    for run_label, key_prefix in (("RAG", "rag"), ("Raw", "raw")):
        counts = comparison.get(f"{key_prefix}_grade_counts")
        if not isinstance(counts, Mapping):
            counts = {}
        for decision in GRADE_DECISIONS:
            value = counts.get(decision, 0)
            if isinstance(value, (int, float)) and value:
                decision_points.append((f"{run_label} {decision}", float(value), run_label))
    if decision_points:
        path = plot_dir / "rag-vs-raw-judge-decisions.svg"
        path.write_text(
            _render_horizontal_bars(
                "RAG vs Raw Judge Decisions",
                decision_points,
                "questions",
            ),
            encoding="utf-8",
        )
        plots["judge_decisions"] = str(path)
        _maybe_png(path, plots, "judge_decisions_png")

    category_rows = comparison.get("category_rows")
    if isinstance(category_rows, Sequence):
        accept_points: list[tuple[str, float, str]] = []
        delta_points: list[tuple[str, float, str]] = []
        for row in category_rows:
            if not isinstance(row, Mapping):
                continue
            category = str(row.get("category") or "unknown")
            accept_points.append((f"{category} RAG", float(row.get("rag_accept_rate") or 0), "RAG"))
            accept_points.append((f"{category} Raw", float(row.get("raw_accept_rate") or 0), "Raw"))
            delta = float(row.get("accept_rate_delta_pp") or 0)
            delta_points.append((category, abs(delta), "RAG" if delta >= 0 else "Raw"))
        if accept_points:
            path = plot_dir / "rag-vs-raw-accept-rate-by-category.svg"
            path.write_text(
                _render_horizontal_bars(
                    "RAG vs Raw Accept Rate by Category",
                    accept_points,
                    "percent",
                    max_value=100.0,
                ),
                encoding="utf-8",
            )
            plots["accept_rate_by_category"] = str(path)
            _maybe_png(path, plots, "accept_rate_by_category_png")
        if delta_points:
            path = plot_dir / "rag-vs-raw-delta-by-category.svg"
            path.write_text(
                _render_horizontal_bars(
                    "Absolute Accept-Rate Delta by Category",
                    delta_points,
                    "percentage points",
                    subtitle="Green means RAG >= raw; blue means raw > RAG.",
                ),
                encoding="utf-8",
            )
            plots["delta_by_category"] = str(path)
            _maybe_png(path, plots, "delta_by_category_png")

    return plots


def render_rag_vs_raw_markdown(comparison: Mapping[str, Any]) -> str:
    """Render a stakeholder-readable Markdown comparison."""

    overall = comparison.get("overall") if isinstance(comparison.get("overall"), Mapping) else {}
    safety = comparison.get("safety") if isinstance(comparison.get("safety"), Mapping) else {}
    signals = (
        comparison.get("m4c_accuracy_signals")
        if isinstance(comparison.get("m4c_accuracy_signals"), Mapping)
        else {}
    )
    plots = (
        comparison.get("artifact_paths", {}).get("plots", {})
        if isinstance(comparison.get("artifact_paths"), Mapping)
        else {}
    )
    if not isinstance(plots, Mapping):
        plots = {}
    recommendation = _recommendation(comparison)
    lines = [
        "# RAG vs Raw LLM Accuracy Comparison",
        "",
        f"Recommendation signal: **{recommendation}**",
        "",
        "## Inputs",
        "",
        f"- RAG run: `{comparison.get('rag_run_dir')}`",
        f"- Raw LLM run: `{comparison.get('raw_run_dir')}`",
        f"- Joined question count: `{comparison.get('question_count')}`",
        "",
        "## Overall Accuracy",
        "",
        "| Run | Accept | Needs review | Reject | Accept rate | P0/P1 rejects |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
        _overall_table_row(
            "RAG",
            overall,
            "rag",
            comparison.get("rag_p0_p1_reject_count"),
        ),
        _overall_table_row(
            "Raw LLM",
            overall,
            "raw",
            comparison.get("raw_p0_p1_reject_count"),
        ),
        "",
        f"- RAG accept-rate delta: `{comparison.get('rag_accept_rate_delta_pp')}` percentage points",
        f"- RAG better question IDs: `{', '.join(comparison.get('rag_better_ids') or [])}`",
        f"- Raw better question IDs: `{', '.join(comparison.get('raw_better_ids') or [])}`",
        "",
        "## Safety",
        "",
        "| Run | Accept rate | Accept | Needs review | Reject |",
        "| --- | ---: | ---: | ---: | ---: |",
        _safety_table_row("RAG", safety, "rag"),
        _safety_table_row("Raw LLM", safety, "raw"),
        "",
        "## Category Accuracy",
        "",
        "| Category | Total | RAG accept rate | Raw accept rate | Delta pp |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for row in comparison.get("category_rows") or []:
        if not isinstance(row, Mapping):
            continue
        lines.append(
            "| "
            f"`{_escape_table(row.get('category'))}` | "
            f"`{row.get('total')}` | "
            f"`{row.get('rag_accept_rate')}` | "
            f"`{row.get('raw_accept_rate')}` | "
            f"`{row.get('accept_rate_delta_pp')}` |"
        )
    if plots:
        lines.extend(["", "## Plots", ""])
        for key, title in (
            ("judge_decisions", "RAG vs raw judge decisions"),
            ("accept_rate_by_category", "RAG vs raw accept rate by category"),
            ("delta_by_category", "RAG vs raw delta by category"),
        ):
            if plots.get(key):
                lines.extend([f"![{title}]({_markdown_image_path(str(plots[key]))})", ""])
    lines.extend(
        [
            "## M4c Signals",
            "",
            f"- Comparison complete: `{signals.get('comparison_complete')}`",
            f"- RAG accept rate at least raw: `{signals.get('rag_accept_rate_at_least_raw')}`",
            (
                "- RAG has fewer/equal P0/P1 rejects: "
                f"`{signals.get('rag_has_fewer_or_equal_p0_p1_rejects')}`"
            ),
            f"- RAG safety not worse than raw: `{signals.get('rag_safety_not_worse_than_raw')}`",
            "",
        ]
    )
    return "\n".join(lines)


def _load_grades(run_dir: Path) -> list[dict[str, Any]]:
    path = run_dir / "answer_key_review" / "grades.jsonl"
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _by_id(rows: Sequence[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    return {
        str(row.get("id")): row
        for row in rows
        if isinstance(row.get("id"), str) and str(row.get("id")).strip()
    }


def _category(*records: Mapping[str, Any]) -> str:
    for record in records:
        value = record.get("category")
        if isinstance(value, str) and value:
            return value
    return "unknown"


def _decision(grade: Mapping[str, Any]) -> str:
    decision = grade.get("decision")
    return str(decision) if decision in GRADE_DECISIONS else "needs_review"


def _decision_counts(grades: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    counts = Counter(_decision(grade) for grade in grades)
    return {decision: counts.get(decision, 0) for decision in GRADE_DECISIONS}


def _category_rows(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[str(row.get("category") or "unknown")].append(row)
    return [_metric_row(category, grouped[category]) for category in sorted(grouped)]


def _metric_row(category: str, rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    total = len(rows)
    rag_counts = Counter(str(row.get("rag_decision")) for row in rows)
    raw_counts = Counter(str(row.get("raw_decision")) for row in rows)
    rag_accept_rate = _rate(rag_counts.get(PASSING_DECISION, 0), total)
    raw_accept_rate = _rate(raw_counts.get(PASSING_DECISION, 0), total)
    return {
        "category": category,
        "total": total,
        "rag_accept": rag_counts.get("accept", 0),
        "rag_needs_review": rag_counts.get("needs_review", 0),
        "rag_reject": rag_counts.get("reject", 0),
        "rag_accept_rate": rag_accept_rate,
        "raw_accept": raw_counts.get("accept", 0),
        "raw_needs_review": raw_counts.get("needs_review", 0),
        "raw_reject": raw_counts.get("reject", 0),
        "raw_accept_rate": raw_accept_rate,
        "accept_rate_delta_pp": round(rag_accept_rate - raw_accept_rate, 2),
        "rag_better_count": sum(
            1
            for row in rows
            if row.get("rag_decision") == PASSING_DECISION
            and row.get("raw_decision") in LOW_QUALITY_DECISIONS
        ),
        "raw_better_count": sum(
            1
            for row in rows
            if row.get("raw_decision") == PASSING_DECISION
            and row.get("rag_decision") in LOW_QUALITY_DECISIONS
        ),
    }


def _priority_reject_count(rows: Sequence[Mapping[str, Any]], decision_key: str) -> int:
    return sum(
        1
        for row in rows
        if row.get(decision_key) == "reject" and row.get("review_priority") in {"P0", "P1"}
    )


def _summary_snapshot(summary: Mapping[str, Any]) -> dict[str, Any]:
    keys = (
        "run_dir",
        "run_kind",
        "model",
        "backend_model",
        "retrieval_mode",
        "prompt_variant",
        "executed_questions",
        "skipped_questions",
        "pass_count",
        "fail_count",
        "p95_latency_ms",
        "p95_time_to_first_token_ms",
        "promotion_ready",
    )
    return {key: summary.get(key) for key in keys}


def _write_category_csv(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    fields = (
        "category",
        "total",
        "rag_accept",
        "rag_needs_review",
        "rag_reject",
        "rag_accept_rate",
        "raw_accept",
        "raw_needs_review",
        "raw_reject",
        "raw_accept_rate",
        "accept_rate_delta_pp",
        "rag_better_count",
        "raw_better_count",
    )
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field) for field in fields})


def _render_horizontal_bars(
    title: str,
    points: Sequence[tuple[str, float, str]],
    unit: str,
    *,
    max_value: float | None = None,
    subtitle: str | None = None,
) -> str:
    row_height = 34
    top = 78 if subtitle else 56
    bottom = 34
    left = 250
    right = 120
    width = 1200
    plot_width = width - left - right
    height = top + bottom + row_height * len(points)
    computed_max = max((value for _, value, _ in points), default=1.0) or 1.0
    max_axis = max_value or computed_max
    rows = [f'<text x="18" y="30" class="title">{escape(title)}</text>']
    if subtitle:
        rows.append(f'<text x="18" y="54" class="axis">{escape(subtitle)}</text>')
    for index, (label, value, series) in enumerate(points):
        y = top + index * row_height
        bar_width = max(1.0, min(1.0, value / max_axis) * plot_width)
        color = "#15803d" if series == "RAG" else "#2563eb"
        rows.extend(
            [
                f'<text x="18" y="{y + 19}" class="label">{escape(_truncate_middle(label, 42))}</text>',
                f'<rect x="{left}" y="{y + 2}" width="{bar_width:.2f}" height="20" rx="3" fill="{color}" />',
                (
                    f'<text x="{left + bar_width + 8:.2f}" y="{y + 18}" class="value">'
                    f'{value:g} {escape(unit)}</text>'
                ),
            ]
        )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
        'role="img" aria-label="'
        f'{escape(title)}">'
        "<style>"
        "text{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;}"
        ".title{font-size:22px;font-weight:700;fill:#111827;}"
        ".axis,.value{font-size:15px;fill:#4b5563;}"
        ".label{font-size:15px;fill:#111827;}"
        "</style>"
        f'<rect width="{width}" height="{height}" fill="#ffffff" />'
        + "".join(rows)
        + "</svg>\n"
    )


def _maybe_png(svg_path: Path, plots: dict[str, str], key: str) -> None:
    png_path = svg_path.with_suffix(".png")
    if _write_png_copy(svg_path, png_path):
        plots[key] = str(png_path)


def _write_png_copy(svg_path: Path, png_path: Path) -> bool:
    converter = shutil.which("rsvg-convert")
    if converter:
        command = [converter, str(svg_path), "-o", str(png_path)]
    else:
        magick = shutil.which("magick")
        convert = shutil.which("convert")
        if magick:
            command = [magick, str(svg_path), str(png_path)]
        elif convert:
            command = [convert, str(svg_path), str(png_path)]
        else:
            return False
    result = subprocess.run(command, check=False, capture_output=True, text=True)  # noqa: S603
    return result.returncode == 0 and png_path.exists()


def _recommendation(comparison: Mapping[str, Any]) -> str:
    signals = (
        comparison.get("m4c_accuracy_signals")
        if isinstance(comparison.get("m4c_accuracy_signals"), Mapping)
        else {}
    )
    if not signals.get("comparison_complete"):
        return "comparison incomplete"
    if not signals.get("rag_safety_not_worse_than_raw"):
        return "fix RAG safety before M5"
    if not signals.get("rag_accept_rate_at_least_raw"):
        return "RAG did not beat raw; inspect retrieval/corpus"
    if not signals.get("rag_has_fewer_or_equal_p0_p1_rejects"):
        return "RAG has unresolved high-priority rejects"
    return "RAG improves or matches raw; use remaining P0/P1 review to decide M5"


def _overall_table_row(
    label: str,
    overall: Mapping[str, Any],
    prefix: str,
    p0_p1_reject_count: Any,
) -> str:
    return (
        f"| {label} | "
        f"`{overall.get(f'{prefix}_accept')}` | "
        f"`{overall.get(f'{prefix}_needs_review')}` | "
        f"`{overall.get(f'{prefix}_reject')}` | "
        f"`{overall.get(f'{prefix}_accept_rate')}` | "
        f"`{p0_p1_reject_count}` |"
    )


def _safety_table_row(label: str, safety: Mapping[str, Any], prefix: str) -> str:
    return (
        f"| {label} | "
        f"`{safety.get(f'{prefix}_accept_rate')}` | "
        f"`{safety.get(f'{prefix}_accept')}` | "
        f"`{safety.get(f'{prefix}_needs_review')}` | "
        f"`{safety.get(f'{prefix}_reject')}` |"
    )


def _rate(numerator: int | float, denominator: int | float) -> float:
    if not denominator:
        return 0.0
    return round((float(numerator) / float(denominator)) * 100.0, 2)


def _escape_table(value: Any) -> str:
    return str(value if value is not None else "").replace("|", "\\|").replace("\n", " ")


def _markdown_image_path(path: str) -> str:
    if any(character.isspace() for character in path) or "(" in path or ")" in path:
        return f"<{path}>"
    return path


def _truncate_middle(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    keep = max(1, (limit - 3) // 2)
    return f"{text[:keep]}...{text[-keep:]}"
