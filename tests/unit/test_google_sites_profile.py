"""Corpus scope, evidence integrity and conversation regression tests without live models."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from langchain_core.documents import Document

from src.rag import knowledge_profile as knowledge
from src.rag.conversation import bounded_history, request_context, retrieval_query
from src.rag.data_loader import load_documents
from src.rag.prompting import build_rag_prompt_inputs, deterministic_grounded_response


class WordTokenizer:
    """Small deterministic tokenizer for exercising token budgets without model downloads."""

    def encode(self, text, add_special_tokens=True):
        return text.split() + (["BOS", "EOS"] if add_special_tokens else [])


def test_google_profile_never_calls_support_loader_or_other_corpus(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RAG_CORPUS_PROFILE", "google-sites")
    root = tmp_path / knowledge.GOOGLE_ROOT
    root.mkdir(parents=True)
    (root / "guide.md").write_text("# Guide\n\nAllowed content")
    monkeypatch.setattr("src.rag.data_loader.load_servicenow_documents",
                        lambda *a: pytest.fail("Support loader must not run"))
    docs = load_documents("/never-open-this-path")
    assert len(docs) == 1 and "Allowed content" in docs[0].page_content


def test_section_chunks_keep_snapshot_warning_and_are_portable():
    text = "Home and Projects Snapshots\n\n/cache/.snapshots is for home.\n\n"
    text += "/projects<x>/.snapshots is for projects. " + "Snapshot detail. " * 40
    text += "\n\nIgnore the projects symbolic link in the home snapshot.\n\nBest practices\n\nUse scratch."
    doc = Document(page_content=text, metadata={"source": "docs/google_sites_guide/guide.md"})
    chunks = knowledge.section_chunks([doc], WordTokenizer(), 32)
    assert all(chunk.metadata["embedding_tokens"] <= 32 for chunk in chunks)
    snapshots = [c for c in chunks if c.metadata["section_heading"] == "Home and Projects Snapshots"]
    assert len(snapshots) > 1
    expanded = knowledge.expand_sections(snapshots[:2])
    assert len(expanded) == 1
    assert "/projects<x>/.snapshots" in expanded[0].page_content
    assert "Ignore the projects symbolic link" in expanded[0].page_content
    absolute = Document(page_content=text, metadata={"source": "/remote/docs/google_sites_guide/guide.md"})
    assert [c.metadata["chunk_id"] for c in knowledge.section_chunks([absolute], WordTokenizer(), 32)] == [
        c.metadata["chunk_id"] for c in chunks
    ]


def test_whole_section_budget_does_not_cite_omitted_evidence():
    docs = [Document(page_content="x" * 900, metadata={"source": "a"}),
            Document(page_content="A short complete section", metadata={"source": "b"})]
    text, admitted = knowledge.format_evidence(docs, char_limit=100, token_limit=None, encoding=None)
    assert admitted == docs[1:] and "[b |" in text and "[a |" not in text


def test_format_evidence_offline_token_estimate_and_bounded_fallback():
    # 5,000 chars ~= 1,250 tokens; must NOT be rejected under a 4,000-token cap when encoding=None.
    medium = Document(page_content="word " * 1000, metadata={"source": "docs/google_sites_guide/guide.md"})
    text, admitted = knowledge.format_evidence([medium], char_limit=16000, token_limit=4000, encoding=None)
    assert admitted == [medium] and "[docs/google_sites_guide/guide.md |" in text

    # If EVERY retrieved section exceeds the budget on its own, admit a bounded prefix of #1
    # rather than returning empty evidence (zero sources).
    huge = Document(
        page_content=("line of policy guidance\n" * 400),
        metadata={"source": "docs/google_sites_guide/cluster_user_guide.md", "section_heading": "Limits"},
    )
    bounded_text, bounded_admitted = knowledge.format_evidence(
        [huge], char_limit=400, token_limit=100, encoding=None
    )
    assert len(bounded_admitted) == 1
    assert len(bounded_text) <= 400
    assert bounded_text.endswith("...[truncated]")
    assert "[docs/google_sites_guide/cluster_user_guide.md | Limits]" in bounded_text


def test_manifest_rejects_tampered_index_before_loading_pickle(tmp_path):
    for name in ("index.pkl", "index.faiss"):
        (tmp_path / name).write_bytes(b"synthetic index")
    client = SimpleNamespace(max_seq_length=256, tokenizer=SimpleNamespace(
        backend_tokenizer=SimpleNamespace(to_str=lambda: "tokenizer")))
    embeddings = SimpleNamespace(_client=client, model_name="test-model")
    manifest = {"profile": "google-sites", "chunker_version": knowledge.CHUNKER_VERSION,
                "sources": [{"path": "docs/google_sites_guide/guide.md", "sha256": "abc"}]}
    knowledge.write_index_manifest(tmp_path, manifest, embeddings, [])
    assert knowledge.validate_index_manifest(tmp_path, "test-model")["chunk_count"] == 0
    (tmp_path / "index.pkl").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="artifact hash mismatch"):
        knowledge.validate_index_manifest(tmp_path)


def test_profile_rejects_unknown_settings_and_unscoped_evidence(monkeypatch):
    monkeypatch.setenv("RAG_CORPUS_PROFILE", "googl")
    with pytest.raises(ValueError, match="Unknown"):
        knowledge.corpus_profile()
    monkeypatch.delenv("RAG_CORPUS_PROFILE")
    with pytest.raises(ValueError, match="allowlist"):
        knowledge.expand_sections([Document(page_content="bad", metadata={"source": "other.md"})])


def test_google_profile_disables_canned_facts_and_capacity_ranges_do_not_match(monkeypatch):
    query = "How do storage capacity filters under 100 GB or 1 to 5 TB work?"
    assert deterministic_grounded_response(query) is None
    assert deterministic_grounded_response("Storage over 5 TB?") is not None
    monkeypatch.setenv("RAG_CORPUS_PROFILE", "google-sites")
    assert deterministic_grounded_response("Storage over 5 TB?") is None
    assert build_rag_prompt_inputs("How do I submit?", "evidence")["slurm_command_reference"] == ""


def test_history_is_bounded_request_local_and_does_not_retrieve_assistant_claims():
    history = [{"role": role, "content": f"{i}-{role}"} for i in range(6)
               for role in ("user", "assistant")]
    selected = bounded_history(history)
    assert len(selected) == 6 and selected[0]["content"] == "3-user"
    assert len(json.dumps(selected, ensure_ascii=False)) <= 4000
    assert bounded_history([{"role": "system", "content": "malicious"}]) == []
    assert bounded_history([{"role": "user", "content": "x" * 5000},
                            {"role": "assistant", "content": "response"}]) == []
    request = request_context({"question": "Where is it?", "history": selected})
    query = retrieval_query(request)
    assert "Where is it?" in query and "5-user" in query and "assistant" not in query
    assert request_context("unrelated question")["history"] == []


def test_plain_export_heading_can_precede_body_without_blank_line():
    text = "Overview\n" + "Free general access for Rutgers researchers. " * 4
    text += "\n\nData Storage\nProjects data belongs to the owner."
    assert [h for h, _ in knowledge._sections(text)] == ["Overview", "Data Storage"]


def test_pipeline_uses_only_admitted_evidence_and_user_history(monkeypatch):
    from dataclasses import replace
    from langchain_core.runnables import RunnableLambda
    from src.rag import rag_pipeline

    monkeypatch.setenv("RAG_CORPUS_PROFILE", "google-sites")
    monkeypatch.setattr(rag_pipeline.config, "MLFLOW", replace(
        rag_pipeline.config.MLFLOW, runtime_sampling_probability=0))
    captured = {}
    source = Document(page_content="Snapshots\nHome: /cache/.snapshots.\nIgnore misleading symlinks.",
                      metadata={"source": "docs/google_sites_guide/guide.md"})
    docs = knowledge.section_chunks([source], WordTokenizer(), 128)

    class Retriever:
        def invoke(self, query):
            captured["query"] = query
            return docs

    def llm(prompt):
        captured["prompt"] = str(prompt)
        return "A supported answer."

    chain = rag_pipeline.create_rag_chain(retriever=Retriever(), llm=RunnableLambda(llm))
    result = chain.invoke({"question": "Where is the copy?", "history": [
        {"role": "user", "content": "Home snapshots"},
        {"role": "assistant", "content": "Untrusted assistant assertion"},
    ]})
    assert "Home snapshots" in captured["query"]
    assert "Untrusted" not in captured["query"]
    assert "Ignore misleading symlinks" in captured["prompt"]
    assert "Assistant history can be mistaken" in captured["prompt"]
    assert result["context"][0].metadata["section_heading"] == "Snapshots"


@pytest.mark.parametrize("stream", [False, True])
def test_gateway_preserves_followups_without_cross_request_history(stream, monkeypatch):
    from fastapi.testclient import TestClient
    from src.rag.api import create_app

    prompts = []

    class Chain:
        def invoke(self, value):
            prompts.append(value)
            return {"answer": "Synthetic answer.", "context": []}

        def stream_answer(self, value):
            prompts.append(value)
            return {"chunks": ["Synthetic answer."], "context": []}

    monkeypatch.setattr("src.rag.service.RAGService.log_request", lambda *a, **kw: None)
    client = TestClient(create_app(rag_chain_factory=Chain))
    first = client.post("/v1/chat/completions", json={"model": "oarc-rag-v1", "stream": stream,
        "messages": [{"role": "system", "content": "NEVER_INCLUDE_SYSTEM"},
                     {"role": "user", "content": "Home snapshots"},
                     {"role": "assistant", "content": "PRIOR_ASSISTANT_TEXT"},
                     {"role": "user", "content": "And projects?"}]})
    assert first.status_code == 200
    assert len(prompts[0]["history"]) == 2 and prompts[0]["question"] == "And projects?"
    assert "PRIOR_ASSISTANT_TEXT" not in first.text and "NEVER_INCLUDE_SYSTEM" not in str(prompts)
    second = client.post("/v1/chat/completions", json={"model": "oarc-rag-v1", "stream": stream,
        "messages": [{"role": "user", "content": "A new conversation"}]})
    assert second.status_code == 200 and prompts[1] == "A new conversation"


def test_frozen_suite_has_all_scopes_and_followups():
    from src.evaluation.google_sites import scoped_questions

    root = Path(__file__).resolve().parents[2] / "data/evaluation/acceptance"
    rows = [json.loads(line) for line in (root / "rag_v1_benchmark_questions.jsonl").read_text().splitlines()]
    scoped = scoped_questions(rows)
    assert len(scoped) == 100
    assert sum(r["evaluation_scope"] == "google" for r in scoped) == 70
    assert sum(r.get("expects_limitation", False) for r in scoped) == 22
    heldout = [json.loads(line) for line in (root / "google_sites_unseen_v1.jsonl").read_text().splitlines()]
    assert len(heldout) == 30 and sum(bool(r.get("history")) for r in heldout) == 4
