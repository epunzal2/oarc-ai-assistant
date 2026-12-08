"""Offline contracts for expanded corpus authority, provenance and provider credentials."""

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from langchain_core.documents import Document

from src.evaluation import cloud_acceptance as cloud
from src.evaluation.full_corpus import prepare_suite
from src.evaluation.runpod_auth import runpod_environment
from src.rag import knowledge_profile as knowledge
from src.rag.data_loader import load_documents
from src.rag.prompting import deterministic_grounded_response, rag_prompt_template
from src.rag.retrieval_policy import prioritize_documents


def test_full_profile_loads_all_roles_and_never_traverses_prohibited_tree(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RAG_CORPUS_PROFILE", "full-corpus")
    paths = {
        "docs/google_sites_guide/guide.md": "# Local\n\nUse the Rutgers hostname.",
        "docs/corpus/authoritative/rutgers/policy.md": "# Policy\n\nRutgers quotas.",
        "docs/slurm-23.02.7/markdown/man/sbatch.md": "# Sbatch\n\nGeneric syntax.",
        "docs/corpus/staging/hpc_all_configured_sources_full/external_hpc/nersc/guide.md":
            "---\nsource_group: local\nexample_only: false\n---\n# External\n\nNERSC examples.",
        "docs/corpus/staging/hpc_all_configured_sources_full/official/tool/guide.md":
            "# Tool\n\nUpstream reference.",
        "docs/onboarding/start.md": "# Start\n\nOnboarding steps.",
        "docs/corpus/authoritative/README.md": "Management notes excluded.",
        "docs/corpus/staging/hpc_all_configured_sources_full/local_handcrafted/copy.md":
            "# Local\n\nUse the Rutgers hostname.",
    }
    for name, content in paths.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    # A trap link must be pruned without opening its target.
    (tmp_path / "docs/corpus/authoritative/link").symlink_to(tmp_path / "never-open")
    monkeypatch.setattr("src.rag.data_loader.load_servicenow_documents",
                        lambda *a: pytest.fail("Prohibited loader called"))
    docs = load_documents()
    assert len(docs) == 6
    external = next(d for d in docs if "NERSC examples" in d.page_content)
    assert external.metadata["source_group"] == "external_hpc"
    assert external.metadata["example_only"] is True
    assert external not in prioritize_documents(docs, "What is Amarel's scratch quota?")
    assert external in prioritize_documents(docs, "Show NERSC examples")
    assert all("README" not in d.metadata["source"] for d in docs)


@pytest.mark.parametrize("source", [
    "docs/servicenow/example.md", "docs/corpus/authoritative/../../servicenow/example.md",
    "docs/cloud-gpu-rag-runbook.md", "docs/corpus/staging/unselected/run.md",
    "docs/corpus/external/_template/README.md",
])
def test_source_boundary_rejects_unsafe_paths_before_access(source):
    with pytest.raises(ValueError, match="allowlist"):
        knowledge.source_path(source, "full-corpus")


def test_full_index_cannot_be_used_under_google_profile(tmp_path):
    for name in ("index.pkl", "index.faiss"):
        (tmp_path / name).write_bytes(b"synthetic")
    client = SimpleNamespace(max_seq_length=256, tokenizer=SimpleNamespace(
        backend_tokenizer=SimpleNamespace(to_str=lambda: "tokenizer")))
    knowledge.write_index_manifest(tmp_path, {
        "profile": "full-corpus", "chunker_version": knowledge.FULL_CHUNKER_VERSION,
        "sources": [{"path": "docs/corpus/authoritative/rutgers/policy.md"}],
    }, SimpleNamespace(_client=client, model_name="test"), [])
    knowledge.validate_index_manifest(tmp_path, profile="full-corpus")
    with pytest.raises(ValueError, match="profile/chunker"):
        knowledge.validate_index_manifest(tmp_path, profile="google-sites")


def test_full_prompt_grounds_policy_and_disables_unretrieved_answers(monkeypatch):
    monkeypatch.setenv("RAG_CORPUS_PROFILE", "full-corpus")
    prompt = rag_prompt_template()
    assert "Rutgers sources establish local" in prompt
    assert "External institutions are examples only" in prompt
    assert "saved corpus" in prompt and "Google Sites guide only" not in prompt
    assert "appears verbatim in Retrieved evidence" in prompt
    assert "include every matching item" in prompt
    assert deterministic_grounded_response("Storage over 5 TB?") is None


def test_long_source_atoms_keep_complete_parent_evidence(monkeypatch):
    class CharacterTokenizer:
        def encode(self, text, add_special_tokens=True):
            return list(text) + ["BOS", "EOS"]

    monkeypatch.setenv("RAG_CORPUS_PROFILE", "full-corpus")
    body = "# Heading\n\nhttps://example.test/" + "x" * 500
    chunks = knowledge.section_chunks([Document(page_content=body, metadata={
        "source": "docs/corpus/reference/tool/guide.md",
    })], CharacterTokenizer(), 64)
    assert all(d.metadata["embedding_tokens"] <= 64 for d in chunks)
    assert knowledge.expand_sections(chunks)[0].page_content == body


def test_repo_key_is_opaque_not_interpolated_and_redacted_on_success_and_error(tmp_path, monkeypatch):
    key = "synthetic-${NEVER_EXPAND}-credential"
    (tmp_path / ".env").write_text(f"RUNPOD_API_KEY='{key}'\n")
    monkeypatch.delenv("RUNPOD_API_KEY", raising=False)
    monkeypatch.delenv("OARC_RUNPOD_ENV_FILE", raising=False)
    observed = {}

    def run(cmd, **kwargs):
        observed.update(kwargs)
        assert key not in " ".join(cmd)
        return subprocess.CompletedProcess(cmd, observed.get("code", 0), key, key)

    monkeypatch.setattr(cloud.subprocess, "run", run)
    result = cloud.run_checked(["runpodctl", "user"], cwd=tmp_path)
    assert observed["env"]["RUNPOD_API_KEY"] == key
    assert key not in result.stdout + result.stderr
    observed["code"] = 1
    with pytest.raises(RuntimeError) as error:
        cloud.run_checked(["runpodctl", "pod", "list"], cwd=tmp_path)
    assert key not in str(error.value)
    assert runpod_environment(tmp_path, {"RUNPOD_API_KEY": "inherited"})["RUNPOD_API_KEY"] == "inherited"


def test_key_paths_reject_links_and_prohibited_locations(tmp_path):
    (tmp_path / ".env").symlink_to(tmp_path / "not-opened")
    with pytest.raises(ValueError, match="symlinks"):
        runpod_environment(tmp_path, {})
    with pytest.raises(ValueError, match="prohibited"):
        runpod_environment(tmp_path, {"OARC_RUNPOD_ENV_FILE": "docs/servicenow/key.env"})


def test_explicit_credential_file_cannot_enter_transfer_bundle(tmp_path, monkeypatch):
    configs = tmp_path / "configs"
    configs.mkdir()
    credential = configs / "provider-auth.txt"
    credential.write_text("RUNPOD_API_KEY=synthetic-test-only\n")
    index = tmp_path / "index"
    index.mkdir()
    (index / "index.faiss").write_bytes(b"test")
    monkeypatch.setenv("OARC_RUNPOD_ENV_FILE", str(credential))
    manifest = cloud.build_transfer_manifest(cloud.CloudRunConfig(
        repo_root=tmp_path, faiss_index_path=Path("index"),
    ))
    assert "configs/provider-auth.txt" not in manifest.included_paths


def test_credential_json_redaction_and_sidecar_links(tmp_path):
    from src.rag.source_metadata import parse_metadata_sidecar

    assert "synthetic-key" not in cloud._sanitize_process_text('{"apiKey":"synthetic-key"}')
    assert "synthetic-key" not in cloud._sanitize_process_text('https://example.test?api_key=synthetic-key&x=1')
    source = tmp_path / "guide.md"
    source.with_suffix(".md.metadata.json").symlink_to(tmp_path / "not-opened")
    with pytest.raises(ValueError, match="symlinks"):
        parse_metadata_sidecar(source)


def test_full_suite_retains_historical_files_and_restores_capacity_evidence(tmp_path):
    root = Path(__file__).resolve().parents[2]
    benchmark = root / "data/evaluation/acceptance/rag_v1_benchmark_questions.jsonl"
    unseen = root / "data/evaluation/acceptance/google_sites_unseen_v1.jsonl"
    before = [p.read_bytes() for p in (benchmark, unseen)]
    output = tmp_path / "suite"
    queue = tmp_path / "priority.jsonl"
    queue.write_text(json.dumps({"id": "support_allocations", "review_priority": "P0"}) + "\n")
    manifest = prepare_suite(benchmark, unseen, output, queue)
    assert manifest["priority_review_count"] == 1
    assert json.loads((output / "priority_review_dispositions.json").read_text())[0]["status"] == (
        "pending_live_and_human_review"
    )
    rows = [json.loads(line) for line in (output / "session_questions.jsonl").read_text().splitlines()]
    assert len(rows) == 130 and manifest["production_ready"] is False
    capacity = next(r for r in rows if r["id"] == "google_unseen_30")
    assert capacity["expects_limitation"] is False
    assert "OneDrive" in capacity["required_answer_terms"]
    assert next(r for r in rows if r["id"] == "support_allocations")["expected_topics"] == [
        "general", "owner", "special",
    ]
    assert before == [p.read_bytes() for p in (benchmark, unseen)]


def test_profile_files_excludes_archives_events_pbs_and_slurm_meta_while_keeping_v1_rollback(tmp_path):
    kept_rel = "docs/corpus/authoritative/amarel/operations/amarel-slurm-partitions.md"
    excluded_rels = [
        "docs/corpus/authoritative/rutgers/oarc-website/pages/communications-archive-2021.md",
        "docs/corpus/authoritative/rutgers/oarc-website/events/event-10-17-23.md",
        "docs/slurm-23.02.7/markdown/html/testimonials.md",
        "docs/slurm-23.02.7/markdown/html/publications.md",
        "docs/corpus/staging/hpc_all_configured_sources_full/external_hpc/ncar/en__pbs__fail.md",
    ]
    for rel in [kept_rel, *excluded_rels]:
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# Doc\n\nContent.\n", encoding="utf-8")

    selected = [p.relative_to(tmp_path).as_posix() for p in knowledge.profile_files(tmp_path, "full-corpus")]
    assert selected == [kept_rel]
    # Historical v1 manifests still validate through source_path() for rollback safety.
    for rel in excluded_rels:
        assert knowledge.source_path(rel, "full-corpus") == rel
