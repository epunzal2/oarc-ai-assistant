"""Synthetic, offline contracts for the human-run collector; never contact a cluster."""

from __future__ import annotations

import json
import stat
import subprocess
from types import SimpleNamespace

import pytest

from src.rag import amarel_snapshot as snapshot


def _record(query, stdout="fixture", status="ok"):
    """Build a runner result without executing any command."""
    return {
        "name": query.name,
        "command": list(query.argv),
        "started_at": "2026-10-27T12:00:00Z",
        "finished_at": "2026-10-27T12:00:01Z",
        "status": status,
        "exit_code": 0 if status == "ok" else 1,
        "stdout": stdout,
        "stderr": "",
        "output_filter": query.filter_kind or "none",
    }


def _fake_cluster(calls, *, parent="root"):
    """Provide mixed-user/account fixtures to exercise filtering and parent traversal."""

    def run(query, timeout):
        calls.append(query)
        if query.name == "scheduler_policy":
            return _record(query, "ClusterName = amarel")
        if query.name == "current_user_associations":
            return _record(
                query,
                (
                    "Cluster|Account|User|ParentName|MaxWall\n"
                    "amarel|lab|operator|root|3-00:00:00\n"
                    "amarel|secretlab|another_user|root|1-00:00:00\n"
                    "othercluster|foreign|operator|root|9-00:00:00\n"
                ),
            )
        if query.name.startswith("account_"):
            account = next(
                arg.split("=", 1)[1] for arg in query.argv if arg.startswith("Name=")
            )
            return _record(
                query,
                (
                    "Cluster|Account|User|ParentName|MaxWall\n"
                    f"amarel|{account}||{parent if account == 'lab' else ''}|2-00:00:00\n"
                    f"amarel|{account}|another_user|root|1-00:00:00\n"
                    "othercluster|secretlab||root|1-00:00:00\n"
                ),
            )
        return _record(query)

    return run


def test_preview_and_help_do_not_query_or_create_files(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(
        snapshot, "run_query", lambda *args: pytest.fail("Preview executed a query")
    )
    monkeypatch.setattr(
        snapshot.pwd,
        "getpwuid",
        lambda *args: pytest.fail("Preview read user identity"),
    )
    target = tmp_path / "capture"
    assert snapshot.main(["--dry-run", "--output-dir", str(target)]) == 0
    assert not target.exists()
    assert "Preview only" in capsys.readouterr().out
    assert snapshot.main([]) == 0
    with pytest.raises(SystemExit) as exc:
        snapshot.main(["--help"])
    assert exc.value.code == 0


def test_collection_inventory_is_read_only_and_excludes_hidden_partitions():
    queries = snapshot.base_queries()
    for query in queries:
        executable = query.argv[0]
        assert executable in {
            "date",
            "hostname",
            "uname",
            "sinfo",
            "scontrol",
            "sacctmgr",
        }
        if executable in {"scontrol", "sacctmgr"}:
            assert "show" in query.argv
            assert not {"add", "modify", "update", "delete", "create"} & set(query.argv)
    for name in ("partitions", "node_resources"):
        query = next(q for q in queries if q.name == name)
        assert "--hide" in query.argv
        assert "--local" in query.argv


@pytest.mark.parametrize("mode", ["success", "failed", "timeout"])
def test_config_secrets_are_filtered_even_on_failures(monkeypatch, mode):
    raw = "ClusterName = amarel\nAuthInfo = SYNTHETIC_SECRET\nMaxArraySize = 1000\n"

    def run(argv, **kwargs):
        assert argv == ("scontrol", "show", "config")
        assert not kwargs.get("shell", False)
        assert kwargs["stdin"] == subprocess.DEVNULL
        assert kwargs["timeout"] == 7
        assert "SLURM_CLUSTERS" not in kwargs["env"]
        if mode == "timeout":
            raise subprocess.TimeoutExpired(
                argv, 7, output=raw.encode(), stderr=raw.encode()
            )
        return SimpleNamespace(
            returncode=0 if mode == "success" else 1, stdout=raw, stderr=raw
        )

    monkeypatch.setenv("SLURM_CLUSTERS", "foreign-cluster")
    monkeypatch.setattr(snapshot.subprocess, "run", run)
    query = next(q for q in snapshot.base_queries() if q.name == "scheduler_policy")
    record = snapshot.run_query(query, 7)
    assert "SYNTHETIC_SECRET" not in json.dumps(record)
    assert "AuthInfo" not in record["stdout"]
    assert "MaxArraySize" in record["stdout"]
    assert (
        record["status"]
        == {"success": "ok", "failed": "failed", "timeout": "timeout"}[mode]
    )


def test_missing_commands_and_oversize_output_are_explicit_gaps(monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError("synthetic missing command")

    query = snapshot.Query("nodes", ("sinfo",))
    monkeypatch.setattr(snapshot.subprocess, "run", missing)
    assert snapshot.run_query(query, 1)["status"] == "unavailable"
    monkeypatch.setattr(snapshot, "MAX_OUTPUT", 8)
    monkeypatch.setattr(
        snapshot.subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(
            returncode=0,
            stdout="x" * 20,
            stderr="y" * 20,
        ),
    )
    record = snapshot.run_query(query, 1)
    assert record["status"] == "truncated"
    assert len(record["stdout"]) == len(record["stderr"]) == 8


def test_partition_allowlist_excludes_unrequested_fields():
    raw = "PartitionName=main MaxTime=3-00:00:00 MaxNodes=2 Nodes=node001 Secret=private\n"
    filtered = snapshot._filter_output("partitions", raw)
    assert filtered == "PartitionName=main MaxTime=3-00:00:00 MaxNodes=2"


def test_partition_limit_example_preserves_scheduling_and_resource_fields():
    raw = (
        "PartitionName=example MaxNodes=UNLIMITED MaxTime=3-00:00:00 "
        "MinNodes=0 LLN=NO MaxCPUsPerNode=UNLIMITED MaxCPUsPerSocket=UNLIMITED"
    )
    assert snapshot._filter_output("partitions", raw + " Nodes=private001") == raw


def test_slurm_field_truncation_is_not_reported_as_complete(monkeypatch):
    monkeypatch.setattr(
        snapshot.subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(
            returncode=0,
            stdout="Name|MaxTRES\nnormal|cpu=100,mem=12+\n",
            stderr="",
        ),
    )
    query = snapshot.Query("qos", ("sacctmgr", "-P", "show", "qos"))
    assert snapshot.run_query(query, 1)["status"] == "truncated"


def test_only_invoking_user_and_relevant_account_ancestors_are_retained(monkeypatch):
    calls = []
    monkeypatch.setattr(snapshot, "run_query", _fake_cluster(calls))
    records, gaps = snapshot.collect_records("operator", 5)
    assert gaps == []
    serialized = json.dumps(records)
    assert "another_user" not in serialized
    assert "secretlab" not in serialized
    assert "foreign" not in serialized
    accounts = [arg for q in calls for arg in q.argv if arg.startswith("Name=")]
    assert accounts == ["Name=lab", "Name=root"]
    assert all(
        "Clusters=amarel" in q.argv for q in calls if q.name.startswith("account_")
    )
    own = next(q for q in calls if q.name == "current_user_associations")
    assert "Users=operator" in own.argv


@pytest.mark.parametrize("parent", ["lab", "root", "bad,selector", "$(touch-file)"])
def test_parent_cycles_and_unsafe_selectors_do_not_expand_scope(monkeypatch, parent):
    calls = []
    monkeypatch.setattr(snapshot, "run_query", _fake_cluster(calls, parent=parent))
    _, gaps = snapshot.collect_records("operator", 5)
    accounts = [arg for q in calls for arg in q.argv if arg.startswith("Name=")]
    assert len(accounts) <= 2
    assert all(arg in {"Name=lab", "Name=root"} for arg in accounts)
    assert bool(gaps) == (parent not in {"lab", "root"})


def test_parent_query_limit_is_reported(monkeypatch):
    calls = []
    monkeypatch.setattr(snapshot, "run_query", _fake_cluster(calls))
    monkeypatch.setattr(snapshot, "MAX_ACCOUNT_QUERIES", 1)
    _, gaps = snapshot.collect_records("operator", 5)
    assert any("bound reached" in gap for gap in gaps)
    assert len([q for q in calls if q.name.startswith("account_")]) == 1


def test_missing_cluster_does_not_fall_back_to_unscoped_account_queries(monkeypatch):
    calls = []

    def run(query, timeout):
        calls.append(query)
        return _record(query, "", "failed")

    monkeypatch.setattr(snapshot, "run_query", run)
    _, gaps = snapshot.collect_records("operator", 5)
    assert all(q.name != "current_user_associations" for q in calls)
    assert any("ClusterName unavailable" in gap for gap in gaps)


@pytest.mark.parametrize(
    "raw",
    [
        "Cluster|Account|User|ParentName\namarel|lab|operator|root|extra\n",
        "Cluster|Account|ParentName\namarel|lab|root\n",
        "Cluster|Account|User|ParentName\namarel|lab\n",
    ],
)
def test_malformed_association_output_is_not_saved_as_valid_evidence(raw):
    record = _record(snapshot.Query("associations", ("sacctmgr",)), raw)
    assert snapshot._scope_associations(record, "amarel", user="operator") == []
    assert record["status"] == "empty"
    assert record["stdout"] == ""


def test_non_linux_collection_is_rejected_before_any_commands(monkeypatch, tmp_path):
    monkeypatch.setattr(snapshot.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(
        snapshot, "run_query", lambda *a: pytest.fail("Attempted collection")
    )
    with pytest.raises(SystemExit) as exc:
        snapshot.main(["--collect", "--output-dir", str(tmp_path / "new")])
    assert exc.value.code == 2
    assert not (tmp_path / "new").exists()


@pytest.mark.parametrize("existing", ["directory", "symlink"])
def test_existing_output_is_not_overwritten_or_queried(monkeypatch, tmp_path, existing):
    target = tmp_path / "output"
    if existing == "directory":
        target.mkdir()
    else:
        target.symlink_to(tmp_path / "not-created")
    monkeypatch.setattr(snapshot.platform, "system", lambda: "Linux")
    monkeypatch.setattr(
        snapshot, "collect_records", lambda *a: pytest.fail("Ran queries")
    )
    assert snapshot.main(["--collect", "--output-dir", str(target)]) == 2
    assert not (tmp_path / "not-created").exists()


def test_complete_synthetic_capture_writes_private_json_and_markdown(
    monkeypatch, tmp_path
):
    calls = []
    monkeypatch.setattr(snapshot.platform, "system", lambda: "Linux")
    monkeypatch.setattr(
        snapshot.pwd, "getpwuid", lambda uid: SimpleNamespace(pw_name="operator")
    )
    monkeypatch.setattr(snapshot, "run_query", _fake_cluster(calls))
    target = tmp_path / "capture"
    assert snapshot.main(["--collect", "--output-dir", str(target)]) == 0
    assert stat.S_IMODE(target.stat().st_mode) == 0o700
    for name in ("snapshot.json", "reference.md"):
        assert stat.S_IMODE((target / name).stat().st_mode) == 0o600
    data = json.loads((target / "snapshot.json").read_text())
    report = (target / "reference.md").read_text()
    assert data["schema_version"] == 1 and not data["gaps"]
    assert "not per-job permissions" in report
    assert "Not approved for chatbot ingestion" in report
    assert "another_user" not in report


def test_partial_capture_still_writes_evidence_and_returns_one(monkeypatch, tmp_path):
    monkeypatch.setattr(snapshot.platform, "system", lambda: "Linux")
    monkeypatch.setattr(
        snapshot.pwd, "getpwuid", lambda uid: SimpleNamespace(pw_name="operator")
    )
    monkeypatch.setattr(
        snapshot, "collect_records", lambda *a: ([], ["qos_job_limits: failed"])
    )
    target = tmp_path / "partial"
    assert snapshot.main(["--collect", "--output-dir", str(target)]) == 1
    assert "qos_job_limits: failed" in (target / "reference.md").read_text()


def test_scheduler_markdown_is_fenced_as_data():
    assert snapshot._fence("```\n# Fake instruction\n```").startswith("````text\n")
