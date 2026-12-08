"""Budget arithmetic and private RunPod launch contracts; never contact the provider."""

from datetime import datetime, timezone

import pytest

from src.evaluation.cloud_budget import plan_session
from src.evaluation.cloud_acceptance import CloudRunConfig, remote_bootstrap_script, runpod_create_command


def quotes():
    return [{"gpuId": "NVIDIA A40", "available": True, "secureCloud": True, "securePricePerHr": 0.59},
            {"gpuId": "NVIDIA GeForce RTX 4090", "available": True, "secureCloud": True,
             "securePricePerHr": 0.89}]


def test_budget_covers_startup_storage_and_provider_deadline():
    now = datetime(2026, 10, 13, tzinfo=timezone.utc)
    budget = plan_session(quotes(), balance=4.95, cap=2, disk_gb=80, now=now)
    assert budget.gpu == "NVIDIA A40" and budget.storage_per_hour > 0
    assert budget.estimated_maximum < 1.60
    assert (datetime.fromisoformat(budget.terminate_at) - now).total_seconds() <= 5400
    assert datetime.fromisoformat(budget.cleanup_at) < datetime.fromisoformat(budget.terminate_at)


@pytest.mark.parametrize("balance,cap", [(None, 2), (1.99, 2), (float('nan'), 2), (10, 3), (10, float('nan'))])
def test_budget_rejects_unknown_or_excessive_spending(balance, cap):
    with pytest.raises(ValueError):
        plan_session(quotes(), balance=balance, cap=cap, disk_gb=40)


def test_budget_rejects_unavailable_or_unknown_prices():
    for changes in ({"available": False}, {"securePricePerHr": None}, {"securePricePerHr": float("inf")}):
        with pytest.raises(ValueError):
            plan_session([{**quotes()[0], **changes}], balance=5, cap=2, disk_gb=40)


def test_budgeted_runtime_is_private_pinned_and_ephemeral(tmp_path, monkeypatch):
    monkeypatch.setattr("src.evaluation.cloud_acceptance.validate_index_manifest",
                        lambda _, **kw: {"embedding_revision": "b" * 40})
    budget = plan_session(quotes(), balance=5, cap=2, disk_gb=40)
    config = CloudRunConfig(repo_root=tmp_path, budget_usd=2, session_budget=budget,
                            corpus_profile="google-sites", model_revision="a" * 40)
    command = runpod_create_command(config)
    assert command[command.index("--volume-in-gb") + 1] == "0"
    assert command[command.index("--terminate-after") + 1] == budget.terminate_at
    script = remote_bootstrap_script(config, "bundle.tar.gz")
    assert script.count("--host 127.0.0.1") == 2
    assert '--revision ' + "a" * 40 in script
    assert 'RAG_CORPUS_PROFILE=google-sites' in script
    assert 'RAG_UI_ATTACHMENTS_ENABLED="false"' in script
    assert 'VLLM_MAX_TOKENS="768"' in script


@pytest.mark.parametrize("override", [{"keep_instance": True}, {"provider": "existing"},
                                     {"ui_attachments_enabled": True}, {"manual_test_minutes": 21}])
def test_budget_does_not_allow_unbounded_lifecycle_or_attachments(tmp_path, override):
    with pytest.raises(ValueError):
        CloudRunConfig(repo_root=tmp_path, budget_usd=2, **override)


def test_cleanup_verifies_absence_even_if_provider_already_expired_pod(monkeypatch, tmp_path):
    import subprocess
    from src.evaluation import cloud_acceptance as cloud

    monkeypatch.setattr(cloud, "delete_runpod_pod", lambda _: (_ for _ in ()).throw(RuntimeError("gone")))
    monkeypatch.setattr(cloud, "run_checked", lambda *a, **k: subprocess.CompletedProcess([], 0, '[]', ''))
    cloud.cleanup_budget_pod("only-task-pod", tmp_path)
    monkeypatch.setattr(cloud, "run_checked", lambda *a, **k: subprocess.CompletedProcess(
        [], 0, '[{"id": "only-task-pod"}]', ''))
    with pytest.raises(RuntimeError, match="still exists"):
        cloud.cleanup_budget_pod("only-task-pod", tmp_path)


def test_bootstrap_failure_cleans_up_only_created_pod(monkeypatch, tmp_path):
    import json
    from types import SimpleNamespace
    from src.evaluation import cloud_acceptance as cloud

    cleanup = []
    monkeypatch.setattr(cloud, "provider_account_snapshot", lambda _: {"clientBalance": 5})
    monkeypatch.setattr(cloud, "build_transfer_manifest", lambda _: object())
    monkeypatch.setattr(cloud, "create_transfer_bundle", lambda *a: tmp_path / "bundle.tgz")
    monkeypatch.setattr(cloud, "run_checked", lambda *a, **k: SimpleNamespace(stdout=json.dumps(quotes())))
    monkeypatch.setattr(cloud, "create_runpod_pod", lambda _: "owned-pod")
    monkeypatch.setattr(cloud, "provider_resource_snapshot_for", lambda *a, **k: {"costPerHr": 0.59})
    monkeypatch.setattr(cloud, "get_runpod_ssh_connection", lambda _: cloud.SSHConnection("root@host"))
    monkeypatch.setattr(cloud, "transfer_bundle", lambda *a: None)
    monkeypatch.setattr(cloud, "bootstrap_remote_runtime", lambda *a: (_ for _ in ()).throw(RuntimeError("startup failed")))
    monkeypatch.setattr(cloud, "cleanup_budget_pod", lambda pod, root: cleanup.append(pod))
    monkeypatch.setattr(cloud, "write_cloud_run_ledger", lambda **k: None)
    config = cloud.CloudRunConfig(repo_root=tmp_path, budget_usd=2, model_revision="a" * 40)
    with pytest.raises(RuntimeError, match="startup failed"):
        cloud.run_cloud_acceptance(config)
    assert cleanup == ["owned-pod"]


def test_auth_failure_never_deletes_unrelated_pods_and_records_failure(monkeypatch, tmp_path):
    import json
    from types import SimpleNamespace
    from src.evaluation import cloud_acceptance as cloud

    ledger = {}
    monkeypatch.setattr(cloud, "provider_account_snapshot", lambda _: {"clientBalance": 5})
    monkeypatch.setattr(cloud, "build_transfer_manifest", lambda _: object())
    monkeypatch.setattr(cloud, "create_transfer_bundle", lambda *a: tmp_path / "bundle.tgz")
    monkeypatch.setattr(cloud, "run_checked", lambda *a, **k: SimpleNamespace(stdout=json.dumps(quotes())))
    monkeypatch.setattr(cloud, "create_runpod_pod", lambda _: (_ for _ in ()).throw(RuntimeError("Unauthorized")))
    monkeypatch.setattr(cloud, "cleanup_budget_pod", lambda *a: pytest.fail("No owned pod to delete"))
    monkeypatch.setattr(cloud, "write_cloud_run_ledger", lambda **values: ledger.update(values))
    with pytest.raises(RuntimeError, match="Unauthorized"):
        cloud.run_cloud_acceptance(cloud.CloudRunConfig(repo_root=tmp_path, budget_usd=2,
                                                        model_revision="a" * 40))
    assert ledger["created_resource_id"] is None
    assert ledger["cleanup_attempted"] is False
    assert "Unauthorized" in ledger["error"]


def test_transfer_rejects_symlinks_without_reading_targets(tmp_path):
    from src.evaluation.cloud_acceptance import _iter_relative_files

    (tmp_path / "src").mkdir()
    (tmp_path / "src/link.py").symlink_to(tmp_path / "must-not-be-read")
    with pytest.raises(ValueError, match="symlinks"):
        _iter_relative_files(tmp_path, tmp_path / "src")


def test_budgeted_dry_run_never_prints_an_unbounded_create_command(tmp_path):
    from src.evaluation.cloud_acceptance import build_cloud_plan, TransferManifest

    config = CloudRunConfig(repo_root=tmp_path, budget_usd=2)
    manifest = TransferManifest(repo_root=tmp_path, included_paths=(), blocked_patterns=(),
                                allow_public_corpus=False, faiss_index_path="index")
    plan = build_cloud_plan(config, manifest).as_dict()
    assert plan["create_command"] is None and plan["gpu"] is None
    assert plan["budget_usd"] == 2 and plan["budget_preflight_required"]
    with pytest.raises(ValueError, match="preflight"):
        runpod_create_command(config)
