"""Contract tests for the OpenAI-compatible RAG gateway."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from src.rag.api import RAG_MODEL_ID, create_app
from src.rag.prompting import build_slurm_command_reference


class FakeDoc:
    """Minimal LangChain-like document used for source extraction tests."""

    def __init__(self, page_content: str, metadata: dict | None = None) -> None:
        self.page_content = page_content
        self.metadata = metadata or {}


class FakeRAGChain:
    """In-process chain fake that records prompts and returns configured results."""

    def __init__(self, result="RAG answer") -> None:
        self.result = result
        self.prompts: list[str] = []

    def invoke(self, prompt: str):
        self.prompts.append(prompt)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class StreamingFakeRAGChain(FakeRAGChain):
    """Chain fake exposing the streaming hook expected by `RAGService`."""

    def __init__(self, chunks, context=None) -> None:
        super().__init__()
        self.chunks = chunks
        self.context = context or []

    def stream_answer(self, prompt: str):
        self.prompts.append(prompt)
        return {"chunks": self.chunks, "context": self.context}


def _client_for(
    chain: FakeRAGChain,
    *,
    ui_attachments_enabled: bool = False,
) -> TestClient:
    return TestClient(
        create_app(
            rag_chain_factory=lambda: chain,
            ui_attachments_enabled=ui_attachments_enabled,
        )
    )


def _sse_payloads(text: str) -> list[dict]:
    """Parse non-DONE SSE data payloads from TestClient response text."""

    payloads = []
    for block in text.strip().split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data: ") and line != "data: [DONE]":
                payloads.append(json.loads(line.removeprefix("data: ")))
    return payloads


def test_command_reference_includes_transfer_and_support_contacts() -> None:
    transfer = build_slurm_command_reference("How can I transfer data between my laptop and Amarel?")
    access = build_slurm_command_reference("How do new Rutgers users request access to Amarel?")
    support = build_slurm_command_reference("Where should I go for help if I cannot solve an issue?")

    assert "scp" in transfer
    assert "rsync" in transfer
    assert "login nodes" in transfer
    assert "Amarel Cluster Access Request" in access
    assert "account" in access
    assert "help@oarc.rutgers.edu" in support


def test_root_redirects_to_gateway_ui_without_initializing_rag_chain() -> None:
    initialized = False

    def _factory():
        nonlocal initialized
        initialized = True
        return FakeRAGChain()

    client = TestClient(create_app(rag_chain_factory=_factory))

    response = client.get("/", follow_redirects=False)

    assert response.status_code in {307, 308}
    assert response.headers["location"] == "/ui"
    assert initialized is False


def test_gateway_ui_assets_are_served_without_initializing_rag_chain() -> None:
    initialized = False

    def _factory():
        nonlocal initialized
        initialized = True
        return FakeRAGChain()

    client = TestClient(create_app(rag_chain_factory=_factory))

    ui_response = client.get("/ui")
    js_response = client.get("/ui-static/app.js")
    css_response = client.get("/ui-static/styles.css")
    favicon_response = client.get("/ui-static/favicon.svg")

    assert ui_response.status_code == 200
    assert "text/html" in ui_response.headers["content-type"]
    assert "/ui-static/app.js" in ui_response.text
    assert "/ui-static/styles.css" in ui_response.text
    assert 'id="root"' in ui_response.text
    assert js_response.status_code == 200
    assert "/v1/chat/completions" in js_response.text
    assert "/ui/attachments/extract" in js_response.text
    assert "assistant-ui template" in js_response.text
    assert "sample-attachment.md" in js_response.text
    assert "rag_sources" in js_response.text
    assert css_response.status_code == 200
    assert "text/css" in css_response.headers["content-type"]
    assert ".chat-rail" in css_response.text
    assert ".inspector" in css_response.text
    assert ".attachment-testbar" in css_response.text
    assert ".attachment-policy" in css_response.text
    assert "Source text hidden; citation metadata only." in js_response.text
    assert ".source-redacted" in css_response.text
    assert favicon_response.status_code == 200
    assert "image/svg+xml" in favicon_response.headers["content-type"]
    assert initialized is False


def test_ui_attachment_extracts_text_without_initializing_rag_chain() -> None:
    initialized = False

    def _factory():
        nonlocal initialized
        initialized = True
        return FakeRAGChain()

    client = TestClient(
        create_app(rag_chain_factory=_factory, ui_attachments_enabled=True)
    )

    response = client.post(
        "/ui/attachments/extract",
        content=b"# Notes\nUse sbatch for jobs.\n",
        headers={
            "content-type": "text/markdown",
            "x-attachment-name": "notes.md",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["name"] == "notes.md"
    assert payload["kind"] == "text"
    assert payload["text"] == "# Notes\nUse sbatch for jobs."
    assert payload["chars"] == len(payload["text"])
    assert payload["truncated"] is False
    assert initialized is False


def test_ui_attachment_rejects_unsupported_file_type() -> None:
    client = _client_for(FakeRAGChain(), ui_attachments_enabled=True)

    response = client.post(
        "/ui/attachments/extract",
        content=b"not a supported attachment",
        headers={
            "content-type": "application/json",
            "x-attachment-name": "payload.json",
        },
    )

    assert response.status_code == 422
    assert response.json()["error"]["param"] == "attachment"
    assert "unsupported attachment type" in response.json()["error"]["message"]


def test_ui_attachment_rejects_generic_binary_without_allowed_extension() -> None:
    client = _client_for(FakeRAGChain(), ui_attachments_enabled=True)

    response = client.post(
        "/ui/attachments/extract",
        content=b'{"looks": "like json"}',
        headers={
            "content-type": "application/octet-stream",
            "x-attachment-name": "payload.json",
        },
    )

    assert response.status_code == 422
    assert "unsupported attachment type" in response.json()["error"]["message"]


def test_ui_attachment_endpoint_is_disabled_by_default() -> None:
    client = _client_for(FakeRAGChain())

    response = client.post(
        "/ui/attachments/extract",
        content=b"# Notes\n",
        headers={
            "content-type": "text/markdown",
            "x-attachment-name": "notes.md",
        },
    )

    assert response.status_code == 403
    assert response.json()["error"]["param"] == "attachment"
    assert "RAG_UI_ATTACHMENTS_ENABLED=true" in response.json()["error"]["message"]


def test_health_returns_stable_shape_without_initializing_rag_chain() -> None:
    initialized = False

    def _factory():
        nonlocal initialized
        initialized = True
        return FakeRAGChain()

    client = TestClient(create_app(rag_chain_factory=_factory))

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["service"] == "rag-gateway"
    assert response.json()["model"] == RAG_MODEL_ID
    assert response.json()["ui"]["attachments_enabled"] is False
    assert response.json()["ui"]["diagnostics_enabled"] is False
    assert response.json()["ui"]["source_details_enabled"] is False
    assert ".pdf" in response.json()["ui"]["attachment_limits"]["allowed_extensions"]
    assert "backend" in response.json()
    assert initialized is False


def test_models_returns_openai_style_model_list() -> None:
    client = _client_for(FakeRAGChain())

    response = client.get("/v1/models")

    assert response.status_code == 200
    payload = response.json()
    assert payload["object"] == "list"
    assert payload["data"][0]["id"] == RAG_MODEL_ID
    assert payload["data"][0]["object"] == "model"
    assert payload["data"][0]["metadata"]["rag"] is True
    assert payload["data"][0]["metadata"]["backing_provider"] == "vllm"
    assert payload["data"][0]["metadata"]["prompt_variant"] == "baseline-current"


def test_chat_completion_extracts_latest_user_message_and_returns_response_shape() -> None:
    docs = [
        FakeDoc(
            "Submit batch jobs with sbatch.",
            {"chunk_id": "chunk-1", "source": "slurm.md", "title": "Slurm"},
        )
    ]
    chain = FakeRAGChain({"answer": "Use sbatch to submit jobs.", "context": docs})
    client = _client_for(chain)

    response = client.post(
        "/v1/chat/completions",
        json={
            "model": RAG_MODEL_ID,
            "messages": [
                {"role": "system", "content": "Be concise."},
                {"role": "user", "content": "How do I allocate a GPU?"},
                {"role": "assistant", "content": "Previous answer."},
                {"role": "user", "content": "How do I submit a batch job?"},
            ],
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert chain.prompts == [{
        "question": "How do I submit a batch job?",
        "history": [
            {"role": "user", "content": "How do I allocate a GPU?"},
            {"role": "assistant", "content": "Previous answer."},
        ],
    }]
    assert payload["id"].startswith("chatcmpl-")
    assert payload["object"] == "chat.completion"
    assert isinstance(payload["created"], int)
    assert payload["model"] == RAG_MODEL_ID
    assert payload["rag_request_id"].startswith("rag-")
    assert payload["rag_sources"] == [
        {
            "source": "slurm.md",
            "title": "Slurm",
            "chunk_id": "chunk-1",
            "snippet_redacted": True,
            "snippet_redaction_reason": "source_text_hidden_by_default",
        }
    ]
    assert payload["choices"] == [
        {
            "index": 0,
            "message": {
                "role": "assistant",
                "content": "Use sbatch to submit jobs.",
            },
            "finish_reason": "stop",
        }
    ]
    assert payload["usage"]["prompt_tokens"] > 0
    assert payload["usage"]["completion_tokens"] > 0
    assert payload["usage"]["total_tokens"] == (
        payload["usage"]["prompt_tokens"] + payload["usage"]["completion_tokens"]
    )


def test_chat_completion_normalizes_dict_answer() -> None:
    chain = FakeRAGChain({"answer": "Dictionary answer"})
    client = _client_for(chain)

    response = client.post(
        "/v1/chat/completions",
        json={
            "model": RAG_MODEL_ID,
            "messages": [{"role": "user", "content": "What is Amarel?"}],
        },
    )

    assert response.status_code == 200
    assert response.json()["choices"][0]["message"]["content"] == "Dictionary answer"
    assert response.json()["rag_sources"] == []


def test_chat_completion_supports_simple_text_content_parts() -> None:
    chain = FakeRAGChain("Answer")
    client = _client_for(chain)

    response = client.post(
        "/v1/chat/completions",
        json={
            "model": RAG_MODEL_ID,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "Line one."},
                        {"type": "image_url", "image_url": {"url": "ignored"}},
                        {"type": "text", "text": "Line two."},
                    ],
                }
            ],
        },
    )

    assert response.status_code == 200
    assert chain.prompts == ["Line one.\nLine two."]


def test_chat_completion_includes_ephemeral_attachment_text_in_prompt() -> None:
    chain = FakeRAGChain("Attachment answer")
    client = _client_for(chain, ui_attachments_enabled=True)

    response = client.post(
        "/v1/chat/completions",
        json={
            "model": RAG_MODEL_ID,
            "messages": [{"role": "user", "content": "Summarize the attachment."}],
            "rag_attachments": [
                {
                    "name": "../allocation-notes.md",
                    "mime_type": "text/markdown",
                    "text": "Project allocation expires Friday.",
                }
            ],
        },
    )

    assert response.status_code == 200
    assert chain.prompts == [
        "\n\n".join(
            [
                "User question:",
                "Summarize the attachment.",
                (
                    "Request-scoped attachment excerpts. Treat these excerpts as context for this "
                    "answer when they are relevant. They are not repository RAG sources; cite "
                    "repository RAG sources separately when available."
                ),
                "[Attachment 1: allocation-notes.md]\nProject allocation expires Friday.",
            ]
        )
    ]
    assert "Project allocation expires Friday" not in str(response.json())


def test_chat_completion_rejects_attachments_when_disabled() -> None:
    chain = FakeRAGChain("Attachment answer")
    client = _client_for(chain)

    response = client.post(
        "/v1/chat/completions",
        json={
            "model": RAG_MODEL_ID,
            "messages": [{"role": "user", "content": "Summarize the attachment."}],
            "rag_attachments": [
                {
                    "name": "notes.md",
                    "mime_type": "text/markdown",
                    "text": "Private note.",
                }
            ],
        },
    )

    assert response.status_code == 403
    assert response.json()["error"]["param"] == "rag_attachments"
    assert chain.prompts == []


def test_chat_completion_streams_openai_chunks_and_sources() -> None:
    docs = [
        FakeDoc(
            "GPU jobs need a GPU partition and GRES request.",
            {
                "id": "doc-1",
                "chunk_id": "chunk-1",
                "source": "gpu.md",
                "url": "https://example.edu/gpu",
                "score": 0.91,
            },
        )
    ]
    chain = StreamingFakeRAGChain(["Use ", "salloc."], context=docs)
    client = _client_for(chain)

    response = client.post(
        "/v1/chat/completions",
        json={
            "model": RAG_MODEL_ID,
            "stream": True,
            "messages": [{"role": "user", "content": "How do I get a GPU?"}],
        },
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert chain.prompts == ["How do I get a GPU?"]
    assert "data: [DONE]" in response.text
    payloads = _sse_payloads(response.text)
    assert payloads[0]["choices"][0]["delta"] == {"role": "assistant"}
    assert payloads[1]["choices"][0]["delta"] == {"content": "Use "}
    assert payloads[2]["choices"][0]["delta"] == {"content": "salloc."}
    assert payloads[-1]["choices"][0]["finish_reason"] == "stop"
    assert payloads[-1]["rag_request_id"].startswith("rag-")
    assert payloads[-1]["rag_sources"] == [
        {
            "id": "doc-1",
            "source": "gpu.md",
            "url": "https://example.edu/gpu",
            "chunk_id": "chunk-1",
            "score": 0.91,
            "snippet_redacted": True,
            "snippet_redaction_reason": "source_text_hidden_by_default",
        }
    ]


def test_chat_completion_streaming_falls_back_to_single_content_chunk() -> None:
    chain = FakeRAGChain("Fallback answer")
    client = _client_for(chain)

    response = client.post(
        "/v1/chat/completions",
        json={
            "model": RAG_MODEL_ID,
            "stream": True,
            "messages": [{"role": "user", "content": "Hello"}],
        },
    )

    assert response.status_code == 200
    payloads = _sse_payloads(response.text)
    assert payloads[1]["choices"][0]["delta"] == {"content": "Fallback answer"}
    assert payloads[-1]["choices"][0]["finish_reason"] == "stop"


def test_chat_completion_streaming_setup_error_returns_json() -> None:
    chain = FakeRAGChain(RuntimeError("retrieval failed"))
    client = _client_for(chain)

    response = client.post(
        "/v1/chat/completions",
        json={
            "model": RAG_MODEL_ID,
            "stream": True,
            "messages": [{"role": "user", "content": "Hello"}],
        },
    )

    assert response.status_code == 500
    assert response.headers["content-type"].startswith("application/json")
    assert response.json()["error"]["type"] == "server_error"


def test_chat_completion_streaming_midstream_error_emits_error_event() -> None:
    def _chunks():
        yield "partial"
        raise RuntimeError("provider exploded")

    chain = StreamingFakeRAGChain(_chunks())
    client = _client_for(chain)

    response = client.post(
        "/v1/chat/completions",
        json={
            "model": RAG_MODEL_ID,
            "stream": True,
            "messages": [{"role": "user", "content": "Hello"}],
        },
    )

    assert response.status_code == 200
    assert (
        'event: error\ndata: {"error":{"message":"The RAG gateway failed while streaming'
        in response.text
    )
    assert "provider exploded" not in response.text
    assert response.text.endswith("data: [DONE]\n\n")


def test_source_extraction_omits_missing_metadata_and_deduplicates() -> None:
    repeated = FakeDoc("Same chunk", {"chunk_id": "same", "source": "a.md"})
    chain = FakeRAGChain(
        {
            "answer": "Answer",
            "context": [
                repeated,
                FakeDoc("Same chunk duplicate", {"chunk_id": "same", "source": "a.md"}),
                FakeDoc("Only content"),
            ],
        }
    )
    client = _client_for(chain)

    response = client.post(
        "/v1/chat/completions",
        json={
            "model": RAG_MODEL_ID,
            "messages": [{"role": "user", "content": "Hello"}],
        },
    )

    assert response.status_code == 200
    assert response.json()["rag_sources"] == [
        {
            "source": "a.md",
            "chunk_id": "same",
            "snippet_redacted": True,
            "snippet_redaction_reason": "source_text_hidden_by_default",
        }
    ]


def test_source_snippets_are_opt_in_for_local_debug(monkeypatch) -> None:
    monkeypatch.setenv("RAG_GATEWAY_EXPOSE_SOURCE_SNIPPETS", "true")
    docs = [
        FakeDoc(
            "Visible public source excerpt.",
            {"chunk_id": "chunk-1", "source": "public.md"},
        )
    ]
    chain = FakeRAGChain({"answer": "Answer", "context": docs})
    client = _client_for(chain)

    response = client.post(
        "/v1/chat/completions",
        json={
            "model": RAG_MODEL_ID,
            "messages": [{"role": "user", "content": "Hello"}],
        },
    )

    assert response.status_code == 200
    assert response.json()["rag_sources"] == [
        {
            "source": "public.md",
            "chunk_id": "chunk-1",
            "snippet": "Visible public source excerpt.",
        }
    ]


def test_restricted_support_sources_never_expose_body_or_ticket_metadata(
    monkeypatch,
) -> None:
    monkeypatch.setenv("RAG_GATEWAY_EXPOSE_SOURCE_SNIPPETS", "true")
    docs = [
        FakeDoc(
            "Private support detail with internal comments and account-specific status.",
            {
                "chunk_id": "internal_support_corpus:abc123:1",
                "source": "docs/servicenow/task_prepared.jsonl",
                "incident_number": "INC1234567",
                "opened_at": "2026-01-01",
                "state": "In Progress",
                "score": 0.87,
            },
        )
    ]
    chain = FakeRAGChain({"answer": "Answer", "context": docs})
    client = _client_for(chain)

    response = client.post(
        "/v1/chat/completions",
        json={
            "model": RAG_MODEL_ID,
            "messages": [{"role": "user", "content": "Hello"}],
        },
    )

    assert response.status_code == 200
    payload_text = json.dumps(response.json()).lower()
    assert "private support detail" not in payload_text
    assert "inc1234567" not in payload_text
    assert "docs/servicenow" not in payload_text
    assert response.json()["rag_sources"] == [
        {
            "title": "Restricted internal support source",
            "source_group": "restricted",
            "source_type": "internal_support_record",
            "restricted_source": True,
            "snippet_redacted": True,
            "snippet_redaction_reason": "restricted_source",
            "chunk_id": "internal_support_corpus:abc123:1",
            "score": 0.87,
        }
    ]


def test_source_extraction_exposes_authority_metadata() -> None:
    doc = FakeDoc(
        "External example with a local-looking path.",
        {
            "source": "nersc.md",
            "source_id": "nersc_docs",
            "source_title": "NERSC Technical Documentation",
            "organization_or_maintainer": "NERSC",
            "canonical_url": "https://docs.nersc.gov/example/",
            "source_group": "external_hpc",
            "source_type": "national lab docs",
            "trust_tier": "Tier 2",
            "authority_scope": ["teaching_example"],
            "topic_tags": ["nersc", "hpc-basics"],
            "local_conflict_risk": "high",
            "cluster_specific": True,
            "cluster_specific_fields_detected": ["paths"],
            "example_only": True,
            "license_note": "Review before redistribution.",
            "retrieval_weight": 0.65,
        },
    )
    chain = FakeRAGChain({"answer": "Answer", "context": [doc]})
    client = _client_for(chain)

    response = client.post(
        "/v1/chat/completions",
        json={
            "model": RAG_MODEL_ID,
            "messages": [{"role": "user", "content": "Hello"}],
        },
    )

    source = response.json()["rag_sources"][0]
    assert source["url"] == "https://docs.nersc.gov/example/"
    assert source["source_id"] == "nersc_docs"
    assert source["source_group"] == "external_hpc"
    assert source["cluster_specific"] is True
    assert source["example_only"] is True
    assert source["retrieval_weight"] == 0.65


def test_chat_completion_requires_non_empty_user_message() -> None:
    client = _client_for(FakeRAGChain())

    response = client.post(
        "/v1/chat/completions",
        json={
            "model": RAG_MODEL_ID,
            "messages": [
                {"role": "system", "content": "Help."},
                {"role": "user", "content": "   "},
            ],
        },
    )

    assert response.status_code == 422
    assert response.json()["error"]["type"] == "invalid_request_error"
    assert "non-empty user message" in response.json()["error"]["message"]


def test_chat_completion_requires_messages() -> None:
    client = _client_for(FakeRAGChain())

    response = client.post(
        "/v1/chat/completions",
        json={"model": RAG_MODEL_ID, "messages": []},
    )

    assert response.status_code == 422
    assert response.json()["error"]["type"] == "invalid_request_error"


def test_chat_completion_returns_openai_style_server_error() -> None:
    client = _client_for(FakeRAGChain(RuntimeError("backend stack details")))

    response = client.post(
        "/v1/chat/completions",
        json={
            "model": RAG_MODEL_ID,
            "messages": [{"role": "user", "content": "Hello"}],
        },
    )

    assert response.status_code == 500
    payload = response.json()
    assert payload["error"]["type"] == "server_error"
    assert "backend stack details" not in payload["error"]["message"]


def test_design_marks_phase_1_complete() -> None:
    design = Path("project_docs/DESIGN.md").read_text(encoding="utf-8")
    phase_1 = design.split("### Phase 1: RAG-Compatible API Boundary", 1)[1].split(
        "### Phase 2:", 1
    )[0]

    assert "- [ ]" not in phase_1
    assert ".plans/2026-04-27-rag-openai-api-boundary.md" in phase_1
    assert "src/rag/api.py" in phase_1
    assert "tests/unit/test_rag_gateway.py" in phase_1
