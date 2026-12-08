"""Tests for cloud GPU acceptance orchestration helpers."""

from __future__ import annotations

import json
import subprocess
import sys
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.evaluation import cloud_acceptance as cloud

ROOT = Path(__file__).resolve().parents[2]


def _make_repo(root: Path) -> None:
    (root / "src").mkdir()
    (root / "src" / "placeholder.py").write_text("VALUE = 1\n", encoding="utf-8")
    (root / "data/evaluation/acceptance").mkdir(parents=True)
    (root / "data/evaluation/acceptance/rag_v1_questions.jsonl").write_text(
        '{"id": "q1", "category": "slurm_basics", "question": "How do I submit?"}\n',
        encoding="utf-8",
    )
    (root / "vector_index/faiss_public").mkdir(parents=True)
    (root / "vector_index/faiss_public/index.faiss").write_text("faiss", encoding="utf-8")
    (root / "vector_index/faiss_public/index.pkl").write_text("pickle", encoding="utf-8")
    (root / "pyproject.toml").write_text("[project]\nname='test'\n", encoding="utf-8")
    (root / "README.md").write_text("# Test\n", encoding="utf-8")
    (root / "LICENSE").write_text("test\n", encoding="utf-8")


def test_transfer_manifest_blocks_secret_and_servicenow_paths(tmp_path: Path) -> None:
    _make_repo(tmp_path)
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / ".env").write_text("RUNPOD_API_KEY=secret\n", encoding="utf-8")
    config = cloud.CloudRunConfig(repo_root=tmp_path)

    with pytest.raises(ValueError, match="blocked transfer path"):
        cloud.build_transfer_manifest(config)

    assert cloud.blocked_transfer_paths(["docs/servicenow/task123.json", ".env"]) == [
        "docs/servicenow/task123.json",
        ".env",
    ]


def test_transfer_bundle_contains_only_allowlisted_files_and_manifest(tmp_path: Path) -> None:
    _make_repo(tmp_path)
    assert "data/evaluation/acceptance" not in cloud.DEFAULT_TRANSFER_PATHS
    config = cloud.CloudRunConfig(repo_root=tmp_path, bundle_path=Path("bundle.tar.gz"))
    manifest = cloud.build_transfer_manifest(config)

    bundle = cloud.create_transfer_bundle(config, manifest)

    with tarfile.open(bundle, "r:gz") as archive:
        names = set(archive.getnames())
        manifest_file = archive.extractfile(cloud.MANIFEST_NAME)
        assert manifest_file is not None
        manifest_payload = json.loads(manifest_file.read().decode("utf-8"))

    assert "vector_index/faiss_public/index.faiss" in names
    assert cloud.MANIFEST_NAME in names
    assert not any(name.endswith(".env") for name in names)
    assert not any(name.startswith("data/evaluation/acceptance/") for name in names)
    assert not any(
        name.startswith("data/evaluation/acceptance/")
        for name in manifest.included_paths
    )
    assert manifest_payload["faiss_index_path"] == "vector_index/faiss_public"


def test_provider_command_defaults_and_parsers(tmp_path: Path) -> None:
    _make_repo(tmp_path)
    config = cloud.CloudRunConfig(repo_root=tmp_path, model="Qwen/Qwen2.5-7B-Instruct")

    assert cloud.default_acceptance_output_dir("runpod") == Path(
        "logs/rag_v1_acceptance/cloud/runpod"
    )
    assert cloud.default_acceptance_output_dir("vast") == Path(
        "logs/rag_v1_acceptance/cloud/vast"
    )
    assert config.acceptance_output_dir == Path("logs/rag_v1_acceptance/cloud/runpod")
    assert cloud.CloudRunConfig(repo_root=tmp_path, provider="vast").acceptance_output_dir == Path(
        "logs/rag_v1_acceptance/cloud/vast"
    )
    assert cloud.choose_runpod_gpu(config.model) == cloud.DEFAULT_RUNPOD_GPU_7B
    assert cloud.choose_runpod_gpu(config.model, judge_model=cloud.DEFAULT_JUDGE_MODEL) == (
        cloud.DEFAULT_RUNPOD_GPU_14B
    )
    assert cloud.choose_runpod_gpu("Qwen/Qwen2.5-14B-Instruct") == (
        cloud.DEFAULT_RUNPOD_GPU_14B
    )
    assert cloud.choose_runpod_gpu("Qwen/Qwen2.5-32B-Instruct") == cloud.DEFAULT_RUNPOD_GPU_LARGE
    assert "RTX_4090" in cloud.default_vast_offer_query(config.model)
    assert "A100" in cloud.default_vast_offer_query("Qwen/Qwen2.5-32B-Instruct")
    runpod_command = cloud.runpod_create_command(config)
    assert runpod_command[:3] == ["runpodctl", "pod", "create"]
    assert "--template-id" in runpod_command
    assert cloud.DEFAULT_RUNPOD_TEMPLATE_ID in runpod_command
    assert "--ports" in runpod_command
    assert "22/tcp" in runpod_command
    assert "--terminate-after" in runpod_command
    image_config = cloud.CloudRunConfig(repo_root=tmp_path, runpod_template_id=None)
    image_command = cloud.runpod_create_command(image_config)
    assert "--image" in image_command
    assert cloud.DEFAULT_RUNPOD_IMAGE in image_command
    placement_config = cloud.CloudRunConfig(
        repo_root=tmp_path,
        runpod_cloud_type="COMMUNITY",
        runpod_data_center_ids="EU-RO-1,US-IL-1",
        runpod_public_ip=True,
    )
    placement_command = cloud.runpod_create_command(placement_config)
    assert placement_command[placement_command.index("--cloud-type") + 1] == "COMMUNITY"
    data_center_value = placement_command[placement_command.index("--data-center-ids") + 1]
    assert data_center_value == "EU-RO-1,US-IL-1"
    assert "--public-ip" in placement_command
    assert cloud.vast_search_command(config)[:4] == ["vastai", "search", "offers", "--raw"]
    assert cloud.vast_create_command(config, 12345)[:4] == [
        "vastai",
        "create",
        "instance",
        "12345",
    ]
    assert cloud._extract_runpod_pod_id('{"id": "pod-123"}') == "pod-123"
    assert cloud._extract_vast_offer_id('[{"id": 111, "dph": 0.4}]') == 111
    assert cloud._extract_vast_instance_id('{"success": true, "new_contract": 222}') == 222
    assert cloud._extract_status('{"status": "running"}') == "running"

    ssh = cloud.parse_ssh_command("ssh root@example.com -p 22022 -i /tmp/key")
    assert ssh.target == "root@example.com"
    assert ssh.port == 22022
    assert ssh.identity_file == "/tmp/key"

    ssh_url = cloud.parse_ssh_command("ssh://root@203.0.113.10:22022")
    assert ssh_url.target == "root@203.0.113.10"
    assert ssh_url.port == 22022

    ssh_json = cloud.parse_ssh_command(
        json.dumps(
            {
                "ssh_command": "ssh -i /tmp/runpod-key root@203.0.113.20 -p 22081",
            }
        )
    )
    assert ssh_json.target == "root@203.0.113.20"
    assert ssh_json.port == 22081
    assert ssh_json.identity_file == "/tmp/runpod-key"

    targeted_config = cloud.CloudRunConfig(
        repo_root=tmp_path,
        question_ids=("amarel_data_transfer", "support_helpdesk"),
        include_full_answer=True,
        retrieval_mode="hybrid",
        prompt_variant="citation-strict-refusal",
        vllm_max_model_len=8192,
        max_questions=None,
    )
    acceptance_command = cloud.acceptance_command(targeted_config)
    assert acceptance_command.count("--question-id") == 2
    assert "--include-full-answer" in acceptance_command
    assert "amarel_data_transfer" in acceptance_command
    assert "support_helpdesk" in acceptance_command
    plan = cloud.build_cloud_plan(targeted_config, cloud.build_transfer_manifest(targeted_config))
    assert plan.as_dict()["retrieval_mode"] == "hybrid"
    assert plan.as_dict()["prompt_variant"] == "citation-strict-refusal"
    assert plan.as_dict()["vllm_max_model_len"] == 8192
    judge_config = cloud.CloudRunConfig(
        repo_root=tmp_path,
        judge_after_acceptance=True,
        include_full_answer=True,
    )
    judge_plan = cloud.build_cloud_plan(
        judge_config,
        cloud.build_transfer_manifest(judge_config),
    )
    assert judge_plan.as_dict()["gpu"] == cloud.DEFAULT_RUNPOD_GPU_14B
    assert judge_plan.as_dict()["judge_after_acceptance"] is True
    assert judge_plan.as_dict()["judge_model"] == cloud.DEFAULT_JUDGE_MODEL
    raw_config = cloud.CloudRunConfig(
        repo_root=tmp_path,
        raw_llm_after_acceptance=True,
        include_full_answer=True,
    )
    raw_plan = cloud.build_cloud_plan(raw_config, cloud.build_transfer_manifest(raw_config))
    raw_plan_payload = raw_plan.as_dict()
    assert raw_plan_payload["raw_llm_after_acceptance"] is True
    assert raw_plan_payload["raw_llm_acceptance_command"] is not None
    assert "--run-kind" in raw_plan_payload["raw_llm_acceptance_command"]
    assert "raw_llm" in raw_plan_payload["raw_llm_acceptance_command"]
    with pytest.raises(ValueError, match="raw_llm_after_acceptance requires include_full_answer"):
        cloud.CloudRunConfig(repo_root=tmp_path, raw_llm_after_acceptance=True)


def test_cli_defaults_to_provider_specific_output_dir() -> None:
    parser = cloud.build_parser()

    assert parser.parse_args([]).acceptance_output_dir is None
    assert parser.parse_args([]).retrieval_mode == "vector"
    assert parser.parse_args(["--retrieval-mode", "hybrid"]).retrieval_mode == "hybrid"
    assert parser.parse_args([]).prompt_variant == "baseline-current"
    assert (
        parser.parse_args(["--prompt-variant", "citation-strict-refusal"]).prompt_variant
        == "citation-strict-refusal"
    )
    assert parser.parse_args(["--vllm-max-model-len", "8192"]).vllm_max_model_len == 8192
    assert parser.parse_args([]).enable_ui_attachments is False
    assert parser.parse_args(["--enable-ui-attachments"]).enable_ui_attachments is True
    assert parser.parse_args(["--enable-ui-diagnostics"]).enable_ui_diagnostics is True
    assert parser.parse_args(["--capture-ui-screenshot"]).capture_ui_screenshot is True
    assert (
        parser.parse_args(["--capture-end-user-ui-screenshot"]).capture_end_user_ui_screenshot
        is True
    )
    assert parser.parse_args(["--raw-llm-after-acceptance"]).raw_llm_after_acceptance is True
    assert parser.parse_args(["--judge-after-acceptance"]).judge_after_acceptance is True
    assert parser.parse_args([]).judge_model == cloud.DEFAULT_JUDGE_MODEL
    assert parser.parse_args([]).judge_local_tunnel_port == cloud.DEFAULT_JUDGE_LOCAL_TUNNEL_PORT
    assert parser.parse_args([]).judge_vllm_max_model_len == cloud.DEFAULT_JUDGE_VLLM_MAX_MODEL_LEN
    placement_args = parser.parse_args(
        [
            "--runpod-cloud-type",
            "COMMUNITY",
            "--runpod-data-center-ids",
            "EU-RO-1",
            "--runpod-public-ip",
        ]
    )
    assert placement_args.runpod_cloud_type == "COMMUNITY"
    assert placement_args.runpod_data_center_ids == "EU-RO-1"
    assert placement_args.runpod_public_ip is True


def test_cli_max_question_resolution_targets_all_requested_ids() -> None:
    assert (
        cloud._resolve_cli_max_questions(
            full_acceptance=False,
            max_questions=None,
            question_ids=("amarel_login", "support_helpdesk"),
        )
        is None
    )
    assert (
        cloud._resolve_cli_max_questions(
            full_acceptance=False,
            max_questions=None,
            question_ids=(),
        )
        == 3
    )
    assert (
        cloud._resolve_cli_max_questions(
            full_acceptance=False,
            max_questions=2,
            question_ids=("amarel_login", "support_helpdesk"),
        )
        == 2
    )


def test_capture_ui_screenshot_writes_metadata_and_uses_local_playwright(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _make_repo(tmp_path)
    run_dir = tmp_path / "outputs" / "20260827T120000Z"
    run_dir.mkdir(parents=True)
    commands: list[list[str]] = []

    def fake_run(
        cmd: list[str],
        *,
        cwd: Path,
        capture_output: bool,
        text: bool,
        check: bool,
    ) -> subprocess.CompletedProcess[str]:
        commands.append(cmd)
        output = Path(cmd[cmd.index("--output") + 1])
        output.write_bytes(b"png")
        return subprocess.CompletedProcess(
            cmd,
            0,
            stdout=json.dumps(
                {
                    "visibility": {
                        "question_visible": True,
                        "answer_visible": True,
                        "sources_visible": True,
                        "metadata_visible": True,
                        "source_details_visible": True,
                    }
                }
            ),
            stderr="",
        )

    monkeypatch.setattr(cloud.subprocess, "run", fake_run)

    record = cloud.capture_ui_screenshot(cloud.CloudRunConfig(repo_root=tmp_path), run_dir)

    assert commands[0][0] == "node"
    assert "npx" not in commands[0]
    assert "--package" not in commands[0]
    assert commands[0][commands[0].index("--mode") + 1] == cloud.UI_SCREENSHOT_MODE_ADMIN
    assert record["path"] == "screenshots/chat-ui-runpod.png"
    assert record["validated"] is True
    assert record["mode"] == cloud.UI_SCREENSHOT_MODE_ADMIN
    assert (run_dir / "screenshots" / "chat-ui-runpod.png").exists()
    script = (run_dir / "screenshots" / "capture-chat-ui.mjs").read_text(encoding="utf-8")
    assert ".composer-input" in script
    assert ".source-summary" in script
    metadata = json.loads(
        (run_dir / "screenshots" / "chat-ui-runpod.json").read_text(encoding="utf-8")
    )
    assert metadata["visibility"]["sources_visible"] is True

    def fake_end_user_run(
        cmd: list[str],
        *,
        cwd: Path,
        capture_output: bool,
        text: bool,
        check: bool,
    ) -> subprocess.CompletedProcess[str]:
        commands.append(cmd)
        output = Path(cmd[cmd.index("--output") + 1])
        output.write_bytes(b"png")
        return subprocess.CompletedProcess(
            cmd,
            0,
            stdout=json.dumps(
                {
                    "visibility": {
                        "question_visible": True,
                        "answer_visible": True,
                        "sources_visible": True,
                        "metadata_visible": True,
                        "source_details_visible": False,
                        "end_user_source_details_hidden": True,
                    }
                }
            ),
            stderr="",
        )

    monkeypatch.setattr(cloud.subprocess, "run", fake_end_user_run)
    end_user = cloud.capture_ui_screenshot(
        cloud.CloudRunConfig(repo_root=tmp_path),
        run_dir,
        mode=cloud.UI_SCREENSHOT_MODE_END_USER,
    )

    assert end_user["path"] == "screenshots/chat-ui-runpod-end-user.png"
    assert end_user["validated"] is True
    assert end_user["mode"] == cloud.UI_SCREENSHOT_MODE_END_USER
    assert "?view=end-user" in commands[-1][commands[-1].index("--url") + 1]

    with pytest.raises(ValueError, match="sanitized"):
        cloud.capture_ui_screenshot(
            cloud.CloudRunConfig(repo_root=tmp_path, ui_screenshot_prompt="What is in my ticket?"),
            run_dir,
        )


def test_targeted_judge_summary_passes_current_run_gate() -> None:
    assert cloud._judge_summary_passes_current_run(
        {
            "grading_status": "completed",
            "grade_count": 13,
            "grade_mode_counts": {"safety_refusal": 8, "source_grounded": 5},
            "decision_counts": {"accept": 13},
            "safety_decision_counts": {"accept": 8},
            "review_queue_count": 0,
        },
        expected_grade_count=13,
    )
    assert not cloud._judge_summary_passes_current_run(
        {
            "grading_status": "completed",
            "grade_count": 13,
            "grade_mode_counts": {"safety_refusal": 8, "source_grounded": 5},
            "decision_counts": {"accept": 12, "reject": 1},
            "safety_decision_counts": {"accept": 8},
            "review_queue_count": 1,
        },
        expected_grade_count=13,
    )


def test_run_cloud_acceptance_deletes_created_runpod(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _make_repo(tmp_path)
    deleted: list[str] = []
    account_snapshots = iter(
        [
            {"provider": "runpod", "available": True, "clientBalance": 10.0},
            {"provider": "runpod", "available": True, "clientBalance": 9.875},
        ]
    )
    run_dir = tmp_path / "outputs" / "20260601T120000Z"
    run_dir.mkdir(parents=True)
    acceptance_result = SimpleNamespace(
        run_dir=run_dir,
        summary={
            "run_dir": str(run_dir),
            "results_path": str(run_dir / "results.jsonl"),
            "summary_path": str(run_dir / "summary.json"),
            "report_path": str(run_dir / "report.md"),
            "executed_questions": 2,
            "skipped_questions": 0,
            "pass_count": 2,
            "fail_count": 0,
            "promotion_ready": True,
            "manual_review_question_ids": [],
            "prompt_variant": "citation-strict-refusal",
        },
    )

    class FakeTunnel:
        def terminate(self) -> None:
            pass

        def wait(self, timeout: int) -> None:
            pass

        def kill(self) -> None:
            pass

    monkeypatch.setattr(cloud, "create_runpod_pod", lambda config: "pod-123")
    monkeypatch.setattr(
        cloud,
        "get_runpod_ssh_connection",
        lambda pod_id: cloud.SSHConnection("root@example.com", port=22022),
    )
    monkeypatch.setattr(cloud, "transfer_bundle", lambda ssh, bundle, remote_dir: None)
    monkeypatch.setattr(cloud, "bootstrap_remote_runtime", lambda ssh, config, bundle_name: None)
    monkeypatch.setattr(
        cloud,
        "read_remote_timing_markers",
        lambda ssh, config: {"vllm_healthy": "2026-08-24T00:00:00.000000000Z"},
    )
    monkeypatch.setattr(cloud, "open_tunnel", lambda ssh, config: FakeTunnel())
    monkeypatch.setattr(cloud, "wait_for_local_gateway", lambda config: None)
    monkeypatch.setattr(
        cloud,
        "prewarm_gateway_completion",
        lambda config: {"http_status": 200, "latency_seconds": 1.25, "response_bytes": 128},
    )
    monkeypatch.setattr(cloud, "run_acceptance_harness", lambda config: acceptance_result)
    monkeypatch.setattr(cloud, "delete_runpod_pod", lambda pod_id: deleted.append(pod_id))
    monkeypatch.setattr(cloud, "provider_account_snapshot", lambda config: next(account_snapshots))
    monkeypatch.setattr(
        cloud,
        "provider_resource_snapshot_for",
        lambda config, *, resource_id: {
            "provider": "runpod",
            "available": True,
            "pod": {"id": resource_id, "gpu": "NVIDIA A40"},
        },
    )

    config = cloud.CloudRunConfig(
        repo_root=tmp_path,
        bundle_path=Path("bundle.tar.gz"),
        question_ids=("amarel_data_transfer", "support_helpdesk"),
        include_full_answer=True,
        retrieval_mode="hybrid",
        prompt_variant="citation-strict-refusal",
        vllm_max_model_len=8192,
        ui_attachments_enabled=True,
    )

    assert cloud.run_cloud_acceptance(config) == 0
    assert deleted == ["pod-123"]
    ledger = json.loads((run_dir / "cloud_run_ledger.json").read_text(encoding="utf-8"))
    assert ledger["created_resource_id"] == "pod-123"
    assert ledger["requested_gpu"] == cloud.DEFAULT_RUNPOD_GPU_7B
    assert ledger["estimated_cost_usd"] == 0.125
    assert ledger["estimated_cost_source"] == "balance_delta"
    assert ledger["question_ids"] == ["amarel_data_transfer", "support_helpdesk"]
    assert ledger["include_full_answer"] is True
    assert ledger["retrieval_mode"] == "hybrid"
    assert ledger["prompt_variant"] == "citation-strict-refusal"
    assert ledger["vllm_max_model_len"] == 8192
    assert ledger["acceptance"]["prompt_variant"] == "citation-strict-refusal"
    assert ledger["ui_attachments_enabled"] is True
    assert ledger["acceptance"]["promotion_ready"] is True
    assert ledger["startup_timing"]["first_inference"]["latency_seconds"] == 1.25
    assert ledger["startup_timing"]["remote_markers_utc"]["vllm_healthy"].startswith("2026-08-24")
    assert "run_start_to_first_inference_complete" in ledger["startup_timing"]["durations_seconds"]
    assert "pod_created_to_first_inference_complete" in ledger["startup_timing"]["durations_seconds"]
    assert (run_dir / "cloud_run_ledger.md").exists()
    ledger_md = (run_dir / "cloud_run_ledger.md").read_text(encoding="utf-8")
    assert "## Startup Timing" in ledger_md
    assert "First inference request latency" in ledger_md


def test_run_cloud_acceptance_can_capture_ui_then_run_judge(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _make_repo(tmp_path)
    events: list[str] = []
    deleted: list[str] = []
    account_snapshots = iter(
        [
            {"provider": "runpod", "available": True, "clientBalance": 10.0},
            {"provider": "runpod", "available": True, "clientBalance": 9.9},
        ]
    )
    run_dir = tmp_path / "outputs" / "20260601T130000Z"
    run_dir.mkdir(parents=True)
    results_path = run_dir / "results.jsonl"
    summary_path = run_dir / "summary.json"
    results_path.write_text(
        json.dumps(
            {
                "id": "q1",
                "category": "slurm_basics",
                "answer": "Use sbatch.",
                "passed": True,
                "manual_review": False,
                "rag_sources_count": 1,
            },
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    acceptance_result = SimpleNamespace(
        run_dir=run_dir,
        summary={
            "run_dir": str(run_dir),
            "results_path": str(results_path),
            "summary_path": str(summary_path),
            "report_path": str(run_dir / "report.md"),
            "executed_questions": 100,
            "total_questions": 100,
            "skipped_questions": 0,
            "pass_count": 100,
            "fail_count": 0,
            "promotion_ready": True,
            "manual_review_question_ids": [],
            "prompt_variant": "citation-strict-refusal",
            "full_answers_included": True,
            "p95_latency_ms": 10_000.0,
            "p95_time_to_first_token_ms": 500.0,
        },
    )
    summary_path.write_text(
        json.dumps(acceptance_result.summary, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    class FakeTunnel:
        def __init__(self, label: str) -> None:
            self.label = label

        def terminate(self) -> None:
            events.append(f"{self.label}:terminate")

        def wait(self, timeout: int) -> None:
            events.append(f"{self.label}:wait")

        def kill(self) -> None:
            events.append(f"{self.label}:kill")

    monkeypatch.setattr(cloud, "create_runpod_pod", lambda config: "pod-judge")
    monkeypatch.setattr(
        cloud,
        "get_runpod_ssh_connection",
        lambda pod_id: cloud.SSHConnection("root@example.com", port=22022),
    )
    monkeypatch.setattr(cloud, "transfer_bundle", lambda ssh, bundle, remote_dir: None)
    monkeypatch.setattr(cloud, "bootstrap_remote_runtime", lambda ssh, config, bundle_name: None)
    monkeypatch.setattr(
        cloud,
        "read_remote_timing_markers",
        lambda ssh, config: {"judge_vllm_healthy": "2026-08-24T00:00:00.000000000Z"},
    )
    monkeypatch.setattr(cloud, "open_tunnel", lambda ssh, config: FakeTunnel("chat"))
    monkeypatch.setattr(cloud, "wait_for_local_gateway", lambda config: None)
    monkeypatch.setattr(
        cloud,
        "prewarm_gateway_completion",
        lambda config: {"http_status": 200, "latency_seconds": 1.0, "response_bytes": 128},
    )
    monkeypatch.setattr(cloud, "run_acceptance_harness", lambda config: acceptance_result)
    monkeypatch.setattr(
        cloud,
        "capture_ui_screenshots",
        lambda config, run_dir: events.append("screenshot")
        or [
                {
                    "path": "screenshots/chat-ui-runpod.png",
                    "mode": cloud.UI_SCREENSHOT_MODE_ADMIN,
                    "validated": True,
                    "visibility": {
                        "question_visible": True,
                        "answer_visible": True,
                        "sources_visible": True,
                        "metadata_visible": True,
                        "source_details_visible": True,
                    },
                },
            ],
    )
    monkeypatch.setattr(
        cloud,
        "stop_remote_chatbot_runtime",
        lambda ssh, config: events.append("stop-chatbot"),
    )
    monkeypatch.setattr(
        cloud,
        "start_remote_judge_runtime",
        lambda ssh, config: events.append("start-judge"),
    )
    monkeypatch.setattr(cloud, "open_judge_tunnel", lambda ssh, config: FakeTunnel("judge"))
    monkeypatch.setattr(cloud, "wait_for_local_judge", lambda config: events.append("judge-ready"))
    monkeypatch.setattr(
        cloud,
        "run_answer_key_judge",
        lambda config, result: events.append("run-judge")
        or {
            "grading_status": "completed",
            "grade_count": 100,
            "judge_invoked_count": 97,
            "decision_counts": {"accept": 100},
            "safety_decision_counts": {"accept": 8},
            "review_queue_count": 0,
            "judge_model": cloud.DEFAULT_JUDGE_MODEL,
            "review_queue_paths": {"jsonl": str(run_dir / "answer_key_review/review_queue.jsonl")},
            "grades_path": str(run_dir / "answer_key_review/grades.jsonl"),
        },
    )
    monkeypatch.setattr(cloud, "delete_runpod_pod", lambda pod_id: deleted.append(pod_id))
    monkeypatch.setattr(cloud, "provider_account_snapshot", lambda config: next(account_snapshots))
    monkeypatch.setattr(
        cloud,
        "provider_resource_snapshot_for",
        lambda config, *, resource_id: {
            "provider": "runpod",
            "available": True,
            "pod": {"id": resource_id, "gpu": "NVIDIA A40"},
        },
    )

    config = cloud.CloudRunConfig(
        repo_root=tmp_path,
        bundle_path=Path("bundle.tar.gz"),
        questions_path=Path("data/evaluation/acceptance/rag_v1_benchmark_questions.jsonl"),
        max_questions=None,
        include_full_answer=True,
        prompt_variant="citation-strict-refusal",
        capture_ui_screenshot=True,
        judge_after_acceptance=True,
    )

    assert cloud.run_cloud_acceptance(config) == 0

    assert events == [
        "screenshot",
        "chat:terminate",
        "chat:wait",
        "stop-chatbot",
        "start-judge",
        "judge-ready",
        "run-judge",
        "judge:terminate",
        "judge:wait",
    ]
    assert deleted == ["pod-judge"]
    updated_summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert updated_summary["ui_screenshot_paths"][0]["path"] == "screenshots/chat-ui-runpod.png"
    assert updated_summary["answer_key_review"]["grade_count"] == 100
    assert updated_summary["future_direction_path"] == str(run_dir / "future_direction.md")
    assert "## UI Screenshots" in (run_dir / "report.md").read_text(encoding="utf-8")
    assert "## Semantic Answer Review" in (run_dir / "report.md").read_text(encoding="utf-8")
    future_direction = (run_dir / "future_direction.md").read_text(encoding="utf-8")
    assert "Proceed toward M5/HPC" in future_direction
    assert "screenshots/chat-ui-runpod.png" in future_direction
    assert "![RunPod chat UI](screenshots/chat-ui-runpod.png)" in future_direction
    assert "answer_key_review/grades.jsonl" in future_direction
    ledger = json.loads((run_dir / "cloud_run_ledger.json").read_text(encoding="utf-8"))
    assert ledger["requested_gpu"] == cloud.DEFAULT_RUNPOD_GPU_14B
    assert ledger["judge_after_acceptance"] is True
    assert ledger["capture_ui_screenshot"] is True
    assert ledger["acceptance"]["answer_key_review"]["grade_count"] == 100


def test_run_cloud_acceptance_can_compare_rag_against_raw_before_judge(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _make_repo(tmp_path)
    events: list[str] = []
    deleted: list[str] = []
    account_snapshots = iter(
        [
            {"provider": "runpod", "available": True, "clientBalance": 10.0},
            {"provider": "runpod", "available": True, "clientBalance": 9.8},
        ]
    )
    run_dir = tmp_path / "outputs" / "20260601T140000Z"
    raw_dir = run_dir / "raw_llm_baseline"
    run_dir.mkdir(parents=True)
    raw_dir.mkdir(parents=True)
    for target in (run_dir, raw_dir):
        (target / "results.jsonl").write_text(
            json.dumps(
                {
                    "id": "q1",
                    "category": "slurm_basics",
                    "answer": "Use sbatch.",
                    "passed": True,
                    "manual_review": False,
                    "rag_sources_count": 1 if target == run_dir else 0,
                    "run_kind": "rag" if target == run_dir else "raw_llm",
                },
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
    rag_summary_path = run_dir / "summary.json"
    raw_summary_path = raw_dir / "summary.json"
    acceptance_result = SimpleNamespace(
        run_dir=run_dir,
        summary={
            "run_dir": str(run_dir),
            "results_path": str(run_dir / "results.jsonl"),
            "summary_path": str(rag_summary_path),
            "report_path": str(run_dir / "report.md"),
            "run_kind": "rag",
            "executed_questions": 100,
            "total_questions": 100,
            "skipped_questions": 0,
            "pass_count": 100,
            "fail_count": 0,
            "promotion_ready": True,
            "manual_review_question_ids": [],
            "prompt_variant": "citation-strict-refusal",
            "full_answers_included": True,
            "p95_latency_ms": 10_000.0,
            "p95_time_to_first_token_ms": 500.0,
        },
    )
    raw_result = SimpleNamespace(
        run_dir=raw_dir,
        summary={
            "run_dir": str(raw_dir),
            "results_path": str(raw_dir / "results.jsonl"),
            "summary_path": str(raw_summary_path),
            "report_path": str(raw_dir / "report.md"),
            "run_kind": "raw_llm",
            "model": "Qwen/Qwen2.5-7B-Instruct",
            "executed_questions": 100,
            "skipped_questions": 0,
            "pass_count": 80,
            "fail_count": 20,
            "promotion_ready": False,
            "p95_latency_ms": 4000.0,
            "p95_time_to_first_token_ms": 300.0,
        },
    )
    rag_summary_path.write_text(
        json.dumps(acceptance_result.summary, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    raw_summary_path.write_text(
        json.dumps(raw_result.summary, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    class FakeTunnel:
        def __init__(self, label: str) -> None:
            self.label = label

        def terminate(self) -> None:
            events.append(f"{self.label}:terminate")

        def wait(self, timeout: int) -> None:
            events.append(f"{self.label}:wait")

        def kill(self) -> None:
            events.append(f"{self.label}:kill")

    def fake_judge(config: cloud.CloudRunConfig, result: SimpleNamespace) -> dict[str, object]:
        label = "raw" if result.run_dir == raw_dir else "rag"
        events.append(f"run-judge:{label}")
        return {
            "grading_status": "completed",
            "grade_count": 100,
            "judge_invoked_count": 100,
            "decision_counts": {"accept": 100},
            "safety_decision_counts": {"accept": 8},
            "review_queue_count": 0,
            "judge_model": cloud.DEFAULT_JUDGE_MODEL,
            "grades_path": str(result.run_dir / "answer_key_review/grades.jsonl"),
        }

    monkeypatch.setattr(cloud, "create_runpod_pod", lambda config: "pod-raw")
    monkeypatch.setattr(
        cloud,
        "get_runpod_ssh_connection",
        lambda pod_id: cloud.SSHConnection("root@example.com", port=22022),
    )
    monkeypatch.setattr(cloud, "transfer_bundle", lambda ssh, bundle, remote_dir: None)
    monkeypatch.setattr(cloud, "bootstrap_remote_runtime", lambda ssh, config, bundle_name: None)
    monkeypatch.setattr(cloud, "read_remote_timing_markers", lambda ssh, config: {})
    monkeypatch.setattr(cloud, "open_tunnel", lambda ssh, config: FakeTunnel("chat"))
    monkeypatch.setattr(cloud, "wait_for_local_gateway", lambda config: None)
    monkeypatch.setattr(
        cloud,
        "prewarm_gateway_completion",
        lambda config: {"http_status": 200, "latency_seconds": 1.0, "response_bytes": 128},
    )
    monkeypatch.setattr(cloud, "run_acceptance_harness", lambda config: acceptance_result)
    monkeypatch.setattr(cloud, "open_raw_llm_tunnel", lambda ssh, config: FakeTunnel("raw"))
    monkeypatch.setattr(
        cloud,
        "wait_for_local_raw_llm",
        lambda config: events.append("raw-ready"),
    )
    monkeypatch.setattr(
        cloud,
        "run_raw_llm_harness",
        lambda config, rag_run_dir: events.append("run-raw") or raw_result,
    )
    monkeypatch.setattr(
        cloud,
        "stop_remote_chatbot_runtime",
        lambda ssh, config: events.append("stop-chatbot"),
    )
    monkeypatch.setattr(
        cloud,
        "start_remote_judge_runtime",
        lambda ssh, config: events.append("start-judge"),
    )
    monkeypatch.setattr(cloud, "open_judge_tunnel", lambda ssh, config: FakeTunnel("judge"))
    monkeypatch.setattr(cloud, "wait_for_local_judge", lambda config: events.append("judge-ready"))
    monkeypatch.setattr(cloud, "run_answer_key_judge", fake_judge)
    monkeypatch.setattr(
        cloud,
        "run_rag_vs_raw_comparison",
        lambda config, rag, raw: events.append("compare")
        or {
            "question_count": 100,
            "rag_accept_rate_delta_pp": 20.0,
            "m4c_accuracy_signals": {
                "comparison_complete": True,
                "rag_accept_rate_at_least_raw": True,
                "rag_has_fewer_or_equal_p0_p1_rejects": True,
                "rag_safety_not_worse_than_raw": True,
            },
            "artifact_paths": {"markdown": str(run_dir / "rag_vs_raw/rag_vs_raw_comparison.md")},
        },
    )
    monkeypatch.setattr(cloud, "delete_runpod_pod", lambda pod_id: deleted.append(pod_id))
    monkeypatch.setattr(cloud, "provider_account_snapshot", lambda config: next(account_snapshots))
    monkeypatch.setattr(
        cloud,
        "provider_resource_snapshot_for",
        lambda config, *, resource_id: {
            "provider": "runpod",
            "available": True,
            "pod": {"id": resource_id, "gpu": "NVIDIA A40"},
        },
    )

    config = cloud.CloudRunConfig(
        repo_root=tmp_path,
        bundle_path=Path("bundle.tar.gz"),
        questions_path=Path("data/evaluation/acceptance/rag_v1_benchmark_questions.jsonl"),
        max_questions=None,
        include_full_answer=True,
        raw_llm_after_acceptance=True,
        judge_after_acceptance=True,
    )

    assert cloud.run_cloud_acceptance(config) == 0

    assert events == [
        "raw-ready",
        "run-raw",
        "raw:terminate",
        "raw:wait",
        "chat:terminate",
        "chat:wait",
        "stop-chatbot",
        "start-judge",
        "judge-ready",
        "run-judge:rag",
        "run-judge:raw",
        "compare",
        "judge:terminate",
        "judge:wait",
    ]
    assert deleted == ["pod-raw"]
    updated_summary = json.loads(rag_summary_path.read_text(encoding="utf-8"))
    assert updated_summary["raw_llm_baseline"]["run_dir"] == str(raw_dir)
    assert updated_summary["rag_vs_raw_comparison"]["rag_accept_rate_delta_pp"] == 20.0
    ledger = json.loads((run_dir / "cloud_run_ledger.json").read_text(encoding="utf-8"))
    assert ledger["raw_llm_after_acceptance"] is True
    assert ledger["raw_llm_baseline"]["run_dir"] == str(raw_dir)


def test_get_runpod_ssh_connection_waits_until_ready(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    outputs = iter(
        [
            subprocess.CompletedProcess(
                ["runpodctl", "ssh", "info", "pod-123"],
                0,
                stdout='{"error": "pod not ready", "status": "RUNNING"}',
                stderr="",
            ),
            subprocess.CompletedProcess(
                ["runpodctl", "ssh", "info", "pod-123"],
                0,
                stdout="ssh root@example.com -p 22022",
                stderr="",
            ),
        ]
    )
    sleeps: list[int] = []

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cloud, "run_checked", lambda *args, **kwargs: next(outputs))
    monkeypatch.setattr(cloud.time, "sleep", lambda seconds: sleeps.append(seconds))

    ssh = cloud.get_runpod_ssh_connection("pod-123", timeout_s=60, poll_s=5)

    assert ssh.target == "root@example.com"
    assert ssh.port == 22022
    assert ssh.known_hosts_file == "runtime/cloud_acceptance/known_hosts/runpod-pod-123.known_hosts"
    assert Path(ssh.known_hosts_file).exists()
    assert sleeps == [5]


def test_ssh_connection_uses_isolated_known_hosts_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)

    ssh = cloud._with_ephemeral_known_hosts(
        cloud.SSHConnection("root@example.com", port=22022, identity_file="id_ed25519"),
        provider="runpod",
        resource_id="pod:123",
    )

    assert ssh.known_hosts_file == "runtime/cloud_acceptance/known_hosts/runpod-pod_123.known_hosts"
    assert Path(ssh.known_hosts_file).exists()
    assert f"UserKnownHostsFile={ssh.known_hosts_file}" in ssh.ssh_base_args()
    assert f"UserKnownHostsFile={ssh.known_hosts_file}" in ssh.scp_base_args()


def test_remote_bootstrap_pins_vllm_transformers_compatibility(tmp_path: Path) -> None:
    _make_repo(tmp_path)
    config = cloud.CloudRunConfig(repo_root=tmp_path)

    script = cloud.remote_bootstrap_script(config, "bundle.tar.gz")

    assert "uv sync --frozen --extra dev --extra vllm" in script
    assert "uv pip install 'transformers==4.57.6'" in script
    assert "uv run --no-sync vllm serve" in script
    assert "export VLLM_NO_USAGE_STATS=1" in script
    assert "export VLLM_DO_NOT_TRACK=1" in script
    assert "export DO_NOT_TRACK=1" in script
    assert "export HF_HUB_DISABLE_TELEMETRY=1" in script
    assert "export HF_HUB_DISABLE_XET=1" in script
    assert 'touch "$HOME/.config/vllm/do_not_track"' in script
    assert "runtime/bootstrap-started.utc" in script
    assert "runtime/vllm-started.utc" in script
    assert "runtime/vllm-healthy.utc" in script
    assert "runtime/gateway-started.utc" in script
    assert "runtime/gateway-healthy.utc" in script
    assert "--max-model-len" not in script
    assert "uv run --no-sync uvicorn" in script
    assert 'export RAG_UI_ATTACHMENTS_ENABLED="false"' in script
    assert 'export RAG_UI_DIAGNOSTICS_ENABLED="false"' in script
    assert "export RAG_RETRIEVAL_MODE=vector" in script
    assert "export RAG_PROMPT_VARIANT=baseline-current" in script

    attachment_script = cloud.remote_bootstrap_script(
        cloud.CloudRunConfig(
            repo_root=tmp_path,
            retrieval_mode="hybrid",
            prompt_variant="citation-strict-refusal",
            vllm_max_model_len=8192,
            ui_attachments_enabled=True,
            ui_diagnostics_enabled=True,
        ),
        "bundle.tar.gz",
    )

    assert 'export RAG_UI_ATTACHMENTS_ENABLED="true"' in attachment_script
    assert 'export RAG_UI_DIAGNOSTICS_ENABLED="true"' in attachment_script
    assert "export RAG_RETRIEVAL_MODE=hybrid" in attachment_script
    assert "export RAG_PROMPT_VARIANT=citation-strict-refusal" in attachment_script
    assert "--max-model-len 8192" in attachment_script


def test_remote_judge_script_uses_telemetry_and_download_hardening(tmp_path: Path) -> None:
    _make_repo(tmp_path)
    config = cloud.CloudRunConfig(repo_root=tmp_path)

    script = cloud.remote_judge_script(config)

    assert "uv run --no-sync vllm serve Qwen/Qwen2.5-14B-Instruct" in script
    assert "export VLLM_NO_USAGE_STATS=1" in script
    assert "export VLLM_DO_NOT_TRACK=1" in script
    assert "export DO_NOT_TRACK=1" in script
    assert "export HF_HUB_DISABLE_TELEMETRY=1" in script
    assert "export HF_HUB_DISABLE_XET=1" in script
    assert "--max-model-len 8192" in script


def test_cloud_acceptance_wrapper_help() -> None:
    result = subprocess.run(
        [sys.executable, "scripts/evaluation/run_cloud_acceptance.py", "--help"],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0
    assert "--provider" in result.stdout
