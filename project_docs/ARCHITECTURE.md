# OARC AI Assistant Architecture

This is the canonical architecture guide for the OARC AI Assistant codebase. It describes the
current implementation in `src/`, operational entrypoints in `scripts/`, test architecture under
`tests/`, and how project documentation relates to the RAG corpus under `docs/`.

## System Summary

The project is a Retrieval-Augmented Generation system for OARC and HPC documentation. It has four
main layers:

- **Knowledge layer:** Markdown corpora, prepared ServiceNow records, Slurm imports, embeddings, and
  FAISS/Qdrant/keyword retrieval.
- **RAG application layer:** LangChain RAG chain construction, prompt formatting, provider
  invocation, source extraction, request metadata, MLflow logging, and host/GPU telemetry.
- **Serving layer:** FastAPI OpenAI-compatible gateway with a first-party static chat UI, legacy
  Flask chat harnesses, Streamlit local UI, and HPC launch scripts.
- **Evaluation layer:** Embedding bakeoff runner, model registry helpers, LLM judge, retrieval
  metrics, sanitized outputs, and MLflow artifacts.

The FastAPI gateway is the preferred API and UI boundary. Direct Streamlit/Flask entrypoints remain
useful for local and HPC smoke testing.

## Directory Map

The current operator phase selects `RAG_CORPUS_PROFILE=full-corpus`; see the
[full-corpus RunPod plan](../.plans/2026-10-13-full-corpus-runpod.md). The `google-sites` comparison
profile and legacy historical index behavior remain available. Full-corpus ingestion covers all
saved ingestion roots listed in `knowledge_profile.FULL_CORPUS_ROOTS`, including the existing full
import and onboarding. Corpus management files, `_template` scaffolds, symlinks and exact duplicate content
are excluded. Never access `docs/servicenow/`; historical support workflows below are not permission
or instructions to run them.

- `src/rag/knowledge_profile.py` freezes source hashes/provenance, builds token-bounded child
  chunks with complete parent sections, and validates the FAISS manifest before deserialization.
  `google-sections-v2` recognizes the export's plain-text headings. Parent sections are admitted
  whole within context limits; omitted sections do not appear in response citations.
- `src/rag/conversation.py` retains at most three complete exchanges/4,000 serialized characters.
  The latest question is preserved; only prior user text augments retrieval. Assistant history
  is explicitly untrusted, request-local, and absent from normal telemetry. The API wire format
  remains OpenAI-compatible `messages` for both normal and streaming responses.
- Both versioned profiles disable legacy canned fact/command hints. Exact local facts must come from
  retrieved sections. Historical guidance, missing facts and conflicting sections are identified
  in the prompt; this is not a guarantee that a generative model will comply on every question.
- `src/evaluation/google_sites.py` derives the scoped 100-row suite without opening referenced
  outside sources, preserves original expectations, appends 30 frozen prompts (four follow-ups),
  and compares two corrected cases with exact-source oracle context. Outside/mixed rows remain
  limitation cases. Human correctness/citation/usefulness review is separate from hard checks.
- `full-corpus` uses `corpus-sections-v1`, Markdown headings for imported sources and the Google
  export heading heuristic only for Google files. It preserves full parent sections and splits long
  URL/identifier copies only for embedding. Path-derived authority prevents external metadata from
  claiming Rutgers authority; context labels expose authority and example status to generation.
- `src/evaluation/full_corpus.py` preserves 100 historical questions and 30 derivative holdout
  prompts. It records the allocation-policy correction and restores Finder evidence for the
  former Google-only limitation case. The heldout prompts are reused, not a fresh independent set.
  Full-corpus oracle evaluation covers the original three cases plus special-allocation policy.
- `src/evaluation/runpod_auth.py` loads `RUNPOD_API_KEY` directly into provider subprocesses from
  inherited environment, repo `.env`, or explicit `OARC_RUNPOD_ENV_FILE`; otherwise runpodctl uses
  its configured credential. Dotenv interpolation and shell expansion are disabled. The key never
  enters argv, remote bootstrap, bundles or ledgers, and exact credential echoes are redacted.
- `src/evaluation/cloud_budget.py` selects a live Secure Cloud A40/4090 quote, includes container
  storage, reserves $0.40, and caps provider lifetime at 90 minutes. The cloud runner requires a
  pinned model revision, disables attachments/judges, binds services to loopback, creates no
  volume, and verifies deletion of only its own pod. A local cleanup timer and provider expiry
  cover failure/disconnect paths. The optional manual window is bounded by the same deadline.

Each new versioned index goes in a new directory with `knowledge_manifest.json`: source hashes,
unknown capture dates/URLs explicitly null, embedding model/revision/tokenizer, chunker version,
FAISS artifact hashes and content-derived index version. Hashes detect drift, not maliciously
re-signed files; load only operator-built trusted indexes. The RunPod bootstrap pins the model and
embedding revisions, uses the frozen lock plus the existing vLLM compatibility override now fixed
at Transformers 4.57.6, and records installed packages. Temperature is zero, output cap 768 tokens,
evidence cap 4,000 tokens, and versioned retrieval uses eight candidates before section deduplication.
Rollback selects a prior index/profile/config together; new manifests never replace old indexes.

This is a private single-operator service. Authentication, HTTPS, request admission, multi-user
isolation/capacity and persistent recovery remain prerequisites for the later team service.

```text
src/
  rag/
    api.py                 OpenAI-compatible FastAPI gateway.
    ui_app/                assistant-ui React source for the gateway-hosted chat UI.
    ui_static/             Built gateway-hosted chat UI assets served by FastAPI.
    service.py             Gateway orchestration, request IDs, source metadata, MLflow logging.
    rag_pipeline.py        LangChain retriever + prompt + LLM runnable with instrumentation.
    hybrid_retriever.py    Opt-in vector+keyword merge, reranking, and retrieval diagnostics.
    prompting.py           Small-model RAG prompt template and Slurm command reference hints.
    safety.py              Deterministic refusals for secrets, hidden prompts, and raw records.
    llm_provider.py        Provider abstraction for llama.cpp, Hugging Face, vLLM, and SGLang.
    vector_store.py        Embeddings, Qdrant, FAISS, and keyword retriever factories.
    data_loader.py         Markdown and prepared ServiceNow loading plus chunking.
    source_manifest.py     Optional Research Pro source config loading and skip policy.
    source_importer.py     Dry-run/controlled import for optional external/upstream docs.
    source_metadata.py     Authority metadata enrichment and cluster-specific detection.
    retrieval_policy.py    Source-priority post-processing for mixed authority corpora.
    config.py              Environment-first runtime, provider, MLflow, and telemetry settings.
    endpoint_discovery.py  Reads hosted vLLM endpoint metadata from `vllm-endpoint.json`.
    mlflow_tracker.py      Safe MLflow wrappers and prompt-record sanitization.
    telemetry.py           Background CPU/GPU sampler used by instrumented runtime calls.
    slurm_docs.py          Imports official Slurm source docs into a local Markdown corpus.
    amarel_snapshot.py     Standalone, operator-run read-only Slurm evidence collector.
    main.py                Streamlit developer UI.
  evaluation/
    acceptance.py          Gateway acceptance harness for Mac mini/HPC promotion gates.
    answer_key.py          Offline evidence resolution and reference-answer grading.
    acceptance_report.py   Markdown reports and run comparison for acceptance evidence.
    cloud_acceptance.py    Short-lived Vast/RunPod acceptance orchestration.
    question_drafting.py   Offline candidate question drafter for approved Markdown corpora.
    gateway_eval.py        Reusable gateway HTTP, streaming metrics, and gate summaries.
    batch_runner.py        Embedding sweep runner and retrieval/generation metrics.
    model_provider.py      Local model registry helpers for embeddings and GGUF LLMs.
    llm_judge.py           LLM-as-judge scoring helper.
    evaluator.py           MLflow evaluation wrapper for saved JSONL results.
    reporter.py            Simple text report generator.

scripts/
  common/                  Shared environment activation.
  rag/                     Corpus cleaning, preparation, vector-store build, Slurm import.
  deployment/              macOS, legacy, and HPC chat/gateway/model-serving launchers.
  evaluation/              Local and Slurm evaluation entrypoints.
  models/                  Model download and verification utilities.
  register_prompts.py      MLflow prompt registry helper.

tests/
  conftest.py              Test import path and optional dependency guards.
  unit/                    Fast unit/contract tests for gateway, providers, scripts, docs, plans,
                            telemetry, and Slurm import behavior.
```

## Runtime Architecture

```mermaid
flowchart LR
    Browser["Browser /ui<br/>laptop tunnel"]
    Client["API client<br/>curl, OpenWebUI, scripts"]
    API["src/rag/api.py<br/>FastAPI OpenAI-compatible gateway"]
    UI["src/rag/ui_static<br/>static chat UI"]
    Service["src/rag/service.py<br/>RAGService"]
    Chain["src/rag/rag_pipeline.py<br/>InstrumentedRAGChain"]
    Store["Vector store<br/>FAISS, Qdrant, keyword"]
    Provider["LLM provider<br/>llama.cpp, HF, vLLM, SGLang"]
    MLflow["MLflow + telemetry<br/>sanitized artifacts"]

    Browser --> API
    Client --> API
    API --> UI
    API --> Service
    Service --> Chain
    Chain --> Store
    Chain --> Provider
    Service --> MLflow
    Chain --> MLflow
```

### FastAPI Gateway

`src/rag/api.py` exposes:

- `GET /`: redirects browser users to the gateway-hosted chat UI.
- `GET /ui` and `/ui-static/*`: serve the first-party no-build chat UI. The UI calls only
  same-origin gateway endpoints and does not persist transcripts server-side.
- `POST /ui/attachments/extract`: when `RAG_UI_ATTACHMENTS_ENABLED=true`, extracts text from small
  request-scoped `.txt`, `.md`, and `.pdf` UI attachments in memory without initializing the RAG
  chain or persisting file bytes.
- `GET /health`: returns gateway status, active model alias, backend metadata, and provider health
  without initializing the full RAG chain.
- `GET /v1/models`: returns OpenAI-style model metadata for the RAG system alias
  `oarc-rag-v1`.
- `POST /v1/chat/completions`: accepts OpenAI-style chat messages, extracts the latest non-empty
  user message, invokes `RAGService`, and returns an OpenAI-style response with `rag_request_id`,
  `rag_sources`, and public `rag_metadata`.

For `stream: true`, the gateway returns server-sent events. The first chunk establishes the
assistant role, content chunks follow, and the final chunk carries sources and request metadata.
Midstream failures emit an `error` SSE event and then `[DONE]` without leaking backend exception
details.

### Gateway-Hosted Chat UI

The first-party chat UI is served by the FastAPI gateway so Mac mini, HPC, and cloud GPU
deployments share the same browser surface. The UI source lives under `src/rag/ui_app/` as a Vite
React app using `@assistant-ui/react` primitives and a custom `useLocalRuntime` adapter. `npm run
build:ui` compiles the deployable HTML, CSS, JavaScript, and favicon under `src/rag/ui_static/`,
which the gateway serves at `/ui` and `/ui-static/*`.

The adapter streams against same-origin `POST /v1/chat/completions` with `stream: true`, because the
OpenAI-compatible chat endpoint is a POST server-sent-events stream. It also reads `/health` and
`/v1/models` to display provider health, model ID, backing provider, base URL, and vector-store
type.

The assistant-ui thread renders streamed answer text as it arrives, then fills in
`rag_request_id`, `rag_sources`, and public `rag_metadata` from the final stream chunk. The custom
source inspector persists those RAG extension fields beside the answer so reviewers can see citation
metadata, chunk IDs, trust metadata, provider status, model, base URL, vector store, and request
metadata. Retrieved chunk body text is hidden by default; `RAG_GATEWAY_EXPOSE_SOURCE_SNIPPETS=true`
is a local/debug-only override for confirmed public corpus runs. Restricted/internal support
records are always normalized to generic citation metadata and do not expose source body text or
ticket identifiers through the API or UI. The UI keeps chat state only in browser memory. It does
not call Ollama, vLLM, FAISS, or Qdrant directly, and it does not change the public
OpenAI-compatible API contract.

The chat UI supports ephemeral `.txt`, `.md`, `.markdown`, and `.pdf` attachments for testing and
one-off questions. The browser sends selected files to `POST /ui/attachments/extract`, receives
bounded extracted text, and includes that text in the next `POST /v1/chat/completions` request under
the optional `rag_attachments` extension field. Attachment contents are not written into FAISS,
Qdrant, logs, or server-side transcript storage; persistent corpus ingestion remains a separate
prepare/reindex workflow. Attachments fail closed unless `RAG_UI_ATTACHMENTS_ENABLED=true`;
`/health` exposes the UI attachment capability so the browser disables the attach control on
locked-down deployments. The assistant-ui composer also exposes a generated `sample-attachment.md`
control for private tunnel tests; it exercises the same extraction endpoint without reading local
private files.

### RAG Service

`src/rag/service.py` keeps HTTP concerns out of the RAG pipeline. It owns:

- lazy chain creation through a configurable `chain_factory`;
- per-request IDs;
- deterministic refusals for requests seeking passwords, secrets, hidden prompts, or raw ticket
  data before invoking the LLM;
- answer normalization across string and dict-like RAG results;
- source metadata extraction, deduplication, and source-text redaction;
- backing provider metadata and health checks;
- prompt hashing and sanitized MLflow request records.

The default gateway provider is `vllm`, and the default gateway vector store is `qdrant`. Operators
can override these with `RAG_GATEWAY_LLM_PROVIDER` and `RAG_GATEWAY_VECTOR_STORE`.

### RAG Chain

`src/rag/rag_pipeline.py` builds a LangChain runnable that:

1. retrieves context with an injected retriever or a configured vector store;
2. formats retrieved documents into a bounded context string;
3. adds compact Slurm command reference hints for common command-oriented support questions;
4. renders the project prompt template;
5. invokes the configured LLM provider;
6. returns both `answer` and `context` so callers can show sources.

`InstrumentedRAGChain` wraps that runnable and samples runtime telemetry. It hashes prompt,
retriever, corpus, and index descriptors for reproducibility, logs sanitized prompt records, caps
artifact size, and optionally persists sanitized provider config under `logs/provider_configs/`.

Context limits are controlled by:

- `RAG_MAX_CONTEXT_TOKENS`: preferred hard token cap.
- `RAG_MAX_CONTEXT_CHARS`: fallback character cap.

Evaluation jobs set `RAG_MAX_CONTEXT_TOKENS` dynamically to avoid overflowing local `llama.cpp`
context windows.

The prompt template lives in `src/rag/prompting.py`. It keeps a compact Slurm command reference
near the question for common support intents such as submit, cancel, queue status, GPU requests, and
failed-job debugging. This improves command accuracy on the Mac mini `llama3.2:1b` deployment
without changing the FAISS index. It also includes an evidence guard for named local guide or
partition requests: when the retrieved context does not contain the distinctive named entity, the
pipeline returns a limitation/helpdesk response instead of letting a small model synthesize a local
partition command. High-risk exact local facts can also use deterministic grounded responses before
model generation; for example, current Amarel maintenance-status questions return the Rutgers IT
system-status URL exactly instead of relying on stale retrieved snippets.

Prompt/safety variants are selected with `RAG_PROMPT_VARIANT`; the default is
`baseline-current`. The `citation-strict-refusal` variant adds stronger source-grounding and refusal
instructions and includes deterministic guards for fabricated OARC emergency/support-contact
requests. The selected variant is included in gateway provider metadata, acceptance summaries,
cloud ledgers, and run reports so prompt comparisons are reproducible.

### LLM Providers

`src/rag/llm_provider.py` defines `LLMProvider`, `LLMResponse`, and `LLMUsage`. Provider
implementations hide backend-specific details behind `generate()` and `get_llm()`:

- `llama_cpp`: local GGUF model through `langchain_community.llms.LlamaCpp`.
- `huggingface_api`: Hugging Face endpoint through LangChain.
- `vllm` / `vllm_api`: OpenAI-compatible HTTP provider for vLLM.
- `sglang` / `sglang_api`: OpenAI-compatible HTTP provider for SGLang.

HTTP providers support retries, timeout configuration, optional API keys, streaming, and
generation-parameter overrides. The shared base class parses OpenAI-style streaming chunks and
normalizes usage counts when the backend emits them.

### Retrieval and Corpora

`src/rag/data_loader.py` loads Markdown from `DATA_PATH` and optional prepared ServiceNow JSONL from
`SERVICE_NOW_DATA_PATH`, then chunks documents with the runtime character splitter defaults.
Prepared support records are marked as restricted citation sources during loading. Approved local or
HPC deployments may retrieve over their content, but user-facing `rag_sources` expose only generic
metadata and never the prepared record body or ticket identifiers.
`DATA_PATH` can be one root or an `os.pathsep`-separated list. Markdown front matter or JSON
sidecars are merged into document metadata, and existing local guide/Slurm paths receive inferred
authority metadata when no front matter is present.

`src/rag/vector_store.py` supports:

- `qdrant`: connects to `QDRANT_HOST`, `QDRANT_PORT`, and `QDRANT_COLLECTION_NAME`.
- `faiss`: builds or loads local FAISS indexes, usually under `FAISS_INDEX_PATH`.
- `keyword`: in-process BM25-style fallback retriever over Markdown files from
  `KEYWORD_CORPUS_PATHS`.

The keyword retriever intentionally skips ServiceNow task JSON files; ServiceNow data should enter
runtime through the prepared JSONL path, not as raw task exports.

Optional Research Pro source configuration lives in
`configs/rag_sources/hpc_research_pro_sources.json`. It is not ingested by default. Operators can
dry-run or explicitly import the `hpc_additional_docs_first_pass` group with
`scripts/rag/import_hpc_sources.py`. The importer keeps crawls same-domain, constrained by
include/exclude rules, capped per source, and robots-aware. License-pending sources are skipped
unless an explicit override is provided.

`src/rag/retrieval_policy.py` wraps base retrievers with authority-aware post-processing. Local OARC
guidance wins for local operational facts, Slurm docs win for scheduler syntax/behavior, official
upstream/vendor docs win for general tool behavior, and `external_hpc` docs are suppressed for local
operational questions unless the user explicitly asks for external examples.

In vector mode, `src/rag/rag_pipeline.py` can add a focused local-guide fallback for selected
local-policy questions. The fallback builds a keyword retriever from documents already present in
the FAISS docstore when available, so cloud runs can keep transferring only the prebuilt public
index. It is controlled by `RAG_LOCAL_GUIDE_FALLBACK_ENABLED` and
`RAG_LOCAL_GUIDE_FALLBACK_TOP_K`; final context remains capped by `RAG_FINAL_TOP_K`.

`src/rag/hybrid_retriever.py` is the v1.1 opt-in retrieval path (enabled by default in the Amarel
Slurm E2E launchers). With `RAG_RETRIEVAL_MODE=hybrid`, the runtime retrieves vector candidates and
inverted-index BM25 keyword candidates (`KeywordRetriever` built from the FAISS docstore for
offline safety), fuses both rankings with Reciprocal Rank Fusion (`rrf_merge_documents`), applies
authority policy (canonical Rutgers/Amarel docs ahead of staged `local_handcrafted` guides,
historical archives, and low-signal Slurm meta pages, with GPU/GRES/status/helpdesk intents routed
as local operational queries), optionally cross-encoder reranks, and passes the final top K
documents to the LLM. The library default remains `RAG_RETRIEVAL_MODE=vector`. For distinctive
named local guide questions, hybrid mode filters keyword candidates that do not contain those
distinctive terms before merging, reducing the chance that generic Slurm/application chunks
overpower a missing-document safety case.

Hybrid and keyword/vector sizes are controlled by:

- `RAG_VECTOR_TOP_K` (default `20`)
- `RAG_KEYWORD_TOP_K` (default `20`)
- `RAG_RERANK_TOP_K` (default `8`)
- `RAG_FINAL_TOP_K` (default `4`)
- `RAG_LOCAL_GUIDE_FALLBACK_ENABLED` (default `true`)
- `RAG_LOCAL_GUIDE_FALLBACK_TOP_K` (default `12`)
- `RAG_RERANKER_ENABLED` (default `false`)
- `RAG_RERANKER_REQUIRED` (default `false`)
- `RAG_RERANKER_MODEL` (default `cross-encoder/ms-marco-MiniLM-L-6-v2`)

When exposed through the gateway, public `rag_metadata.retrieval_diagnostics` can include vector
candidate count, keyword candidate count, merged count, reranked count, final count, retrieval
latency, rerank latency, and final source IDs. These diagnostics are safe metadata only; attachment
contents and raw prompts are not persisted into retrieval indexes.

### Configuration

Amarel configuration evidence can be captured with `scripts/rag/collect_amarel_snapshot.py`, a thin
wrapper over the standalone standard-library module `src/rag/amarel_snapshot.py`. The human transfers
the module, executes it on Amarel, and returns the private JSON/Markdown outputs. Preview runs no
commands; explicit collection uses bounded local queries, output filtering, scoped account ancestry,
and private non-overwriting files. It does not open SSH sessions, transfer files, ingest sources,
or deploy services.
Agent access to Amarel requires explicit user approval. The
[collection workflow](amarel-slurm-collection.md) documents the output contract, failure statuses,
privacy review, and later curated corpus placement. This tool is separate from gateway runtime.
The reference-tier source
`docs/corpus/reference/slurm/23.02.7/amarel-resource-limit-interpretation.md` supplies generic field
semantics to a future `full-corpus` index. The eight development cases in
`data/evaluation/acceptance/amarel_slurm_limits_v1.jsonl` include primary-source reference answers
and manual semantic review criteria. They exercise partition/QoS scope and missing-evidence
behavior without asserting live Amarel values or changing historical benchmark suites. Existing
indexes require a rebuild before serving the new source; offline validation is not answer evaluation.

Runtime config is env-first and centralized in `src/rag/config.py`. `.env` is loaded for local
development, while Slurm jobs typically export variables explicitly.

Important groups:

- Corpus and index: `DATA_PATH`, `SERVICE_NOW_DATA_PATH`, `EMBEDDING_MODEL`, `FAISS_INDEX_PATH`,
  `RAG_SOURCE_POLICY_ENABLED`.
- Qdrant: `QDRANT_HOST`, `QDRANT_PORT`, `QDRANT_COLLECTION_NAME`.
- Local LLM: `LLAMA_CPP_MODEL_PATH`, `LLM_PROVIDER`.
- vLLM: `VLLM_BASE_URL`, `VLLM_MODEL`, `VLLM_API_KEY`, `VLLM_HEALTH_URL`,
  `VLLM_ENDPOINT_DIR`, timeout/retry/generation overrides.
- SGLang: `SGLANG_BASE_URL`, `SGLANG_MODEL`, `SGLANG_API_KEY`, `SGLANG_HEALTH_PORT`, and matching
  timeout/retry/generation overrides.
- Gateway: `RAG_GATEWAY_LLM_PROVIDER`, `RAG_GATEWAY_VECTOR_STORE`,
  `RAG_GATEWAY_PROVIDER_HEALTH_TIMEOUT`, `RAG_UI_ATTACHMENTS_ENABLED`.
- Retrieval mode: `RAG_RETRIEVAL_MODE`, `RAG_VECTOR_TOP_K`, `RAG_KEYWORD_TOP_K`,
  `RAG_RERANK_TOP_K`, `RAG_FINAL_TOP_K`, `RAG_LOCAL_GUIDE_FALLBACK_ENABLED`,
  `RAG_LOCAL_GUIDE_FALLBACK_TOP_K`, `RAG_RERANKER_ENABLED`, `RAG_RERANKER_REQUIRED`,
  `RAG_RERANKER_MODEL`.
- MLflow: `MLFLOW_ENABLED`, `MLFLOW_TRACKING_URI`, `MLFLOW_EXPERIMENT_NAME`,
  `MLFLOW_RUNTIME_SAMPLE_P`, `MLFLOW_ARTIFACT_TOP_K`, `MLFLOW_ARTIFACT_MAX_BYTES`.
- Telemetry: `TELEMETRY_ENABLED`, `TELEMETRY_INTERVAL_S`, `TELEMETRY_WINDOW`,
  `TELEMETRY_GPU_ENABLED`.

`VLLM_ENDPOINT_DIR` points to a directory containing `vllm-endpoint.json`. That file is written by
the hosted vLLM Slurm job and read by `endpoint_discovery.py` to supply provider defaults.

### Observability and Privacy

`src/rag/mlflow_tracker.py` is the only place runtime and evaluation code should call for MLflow
logging. It returns no-op contexts when MLflow is disabled or unavailable, stringifies parameters,
filters non-numeric metrics, truncates large artifacts, and hashes prompts before persistence.

`src/rag/telemetry.py` samples GPU and host metrics in this order:

1. `pynvml`
2. `nvidia-smi`
3. `psutil`
4. no backend

Raw prompts are not stored in MLflow runtime records. Retrieved document identifiers are capped by
`MLFLOW_ARTIFACT_TOP_K`. The current evaluation path may include generated answers and ground-truth
answers in sanitized artifacts for scoring review, so treat evaluation output directories as
project artifacts rather than public corpus material.

## Main Execution Paths

### Build a FAISS Index

```mermaid
flowchart LR
    RawSN["Raw ServiceNow export<br/>not committed"]
    Clean["scripts/rag/servicenow/clean.py"]
    Prep["scripts/rag/servicenow/prepare.py"]
    Load["src/rag/data_loader.py"]
    Vector["scripts/rag/create_vector_store.py"]
    Index["vector_index/faiss_amarel"]

    RawSN --> Clean --> Prep --> Load --> Vector --> Index
```

Typical command:

```bash
scripts/rag/run_pipeline.sh
```

On Slurm:

```bash
sbatch scripts/rag/run_pipeline.sbatch
```

The pipeline writes cleaned/prepared ServiceNow derivatives, loads Markdown and prepared JSONL,
chunks documents, embeds them, and saves a FAISS index. Raw ServiceNow task JSON files are not part
of normal documentation review.

### Serve the RAG Gateway Locally

```bash
scripts/deployment/macos/run_rag_gateway.sh --host 127.0.0.1 --port 8088
```

The script activates `.venv`, sets `PYTHONPATH`, defaults to `RAG_GATEWAY_LLM_PROVIDER=vllm`, and
runs:

```bash
uvicorn src.rag.api:app --host "$HOST" --port "$PORT"
```

### Dependency Profiles

The base package installs the RAG pipeline, gateway, vector-store, and Hugging Face dependencies.
Production and HPC vLLM deployments should use `uv sync --extra dev --extra vllm`; this path does
not compile `llama-cpp-python`. Local GGUF/llama.cpp experiments are opt-in through
`uv sync --extra llama_cpp`.

### Mac Mini Docker Compose Deployment

The Mac mini deployment path is optimized for automated laptop-to-LAN iteration. The FastAPI RAG
gateway runs in Docker Compose on the Mac mini, while the LLM runs natively on macOS through
Ollama's OpenAI-compatible API at `http://127.0.0.1:11434`. Containers reach that host service at
`http://host.docker.internal:11434`.

Primary commands from the laptop:

```bash
scripts/deployment/macmini/preflight.sh
scripts/deployment/macmini/deploy.sh
scripts/deployment/macmini/index.sh
scripts/deployment/macmini/smoke.sh
scripts/deployment/macmini/ui.sh
```

The Compose stack uses `compose.macmini.yaml`. It binds the gateway to Mac mini loopback
`127.0.0.1:8088`, defaults to `RAG_GATEWAY_VECTOR_STORE=faiss`, writes the target index under
`vector_index/faiss_macmini`, enables `RAG_UI_ATTACHMENTS_ENABLED=true` for private UX iteration,
and defaults to Ollama model `llama3.2:1b`. The one-shot `indexer` profile rebuilds FAISS with the
same `DATA_PATH`, `SERVICE_NOW_DATA_PATH`, and `EMBEDDING_MODEL` settings used by the gateway.

After the gateway is healthy, `scripts/deployment/macmini/ui.sh` opens a laptop tunnel from
`http://127.0.0.1:18088/ui` to the Mac mini loopback-bound gateway. The same `/ui` route is used on
HPC through the tunnel printed by the Slurm gateway job.

Privacy and state rules:

- The Mac mini `.env` is server-only and protected from rsync deletion.
- `runtime/`, `vector_index/`, `logs/`, and `mlruns/` are generated on the Mac mini and protected
  from `rsync --delete`.
- Raw ServiceNow task JSON (`docs/servicenow/task*.json`) is excluded from Docker build context and
  rsync deploys. Only `docs/servicenow/task_prepared.jsonl` is allowed in this path.
- Attachments are disabled by default outside explicit opt-in deployments. HPC may set
  `RAG_UI_ATTACHMENTS_ENABLED=true` only for private tunnel testing with non-sensitive files.
  Broader HPC users require auth/session boundaries and verification that gateway, vLLM, Slurm
  stdout, and Slurm stderr do not log raw request bodies or prompts.
- The gateway image installs base repo dependencies only; vLLM, SGLang, and llama.cpp extras are
  intentionally excluded from the image.

### Hosted vLLM on HPC

The active on-prem operator path uses `RAG_CORPUS_PROFILE=full-corpus` with
`vector_index/full_corpus_20261013_v1`, `SERVICE_NOW_DATA_PATH=/dev/null`, and
`VLLM_MAX_MODEL_LEN=8192` in a single combined `gpu` Slurm allocation. Agent access to
Amarel requires explicit human approval; the operator syncs and submits using three repeatable
scripts:

1. From the laptop (on VPN), sync allowlisted code, built `/ui` assets, and the trusted index
   (strictly excluding `docs/servicenow/` and `.env`):

   ```bash
   scripts/deployment/hpc/sync_to_amarel.sh --host <netid>@amarel --dry-run
   scripts/deployment/hpc/sync_to_amarel.sh --host <netid>@amarel
   ```

2. On Amarel, prepare `.venv` once (if not already built) and run login-node preflight + submit:

   ```bash
   scripts/deployment/hpc/setup_hpc.sh
   scripts/deployment/hpc/submit_amarel_e2e.sh \
     --model /path/to/staged-hf-model-dir --prefetch-embeddings
   ```

   `submit_amarel_e2e.sh` validates `config.json`, the `full-corpus` manifest, prompt scope, and
   the offline MiniLM embedding cache before submitting `run_amarel_full_corpus.sbatch`. The Slurm
   job starts loopback vLLM (`127.0.0.1:8000`) and the FastAPI gateway (`0.0.0.0:8088`), checks
   `/health`, `/v1/models`, `/ui`, and a sourced `/v1/chat/completions` call, then prints the
   laptop SSH tunnel, browser `/ui`, and `run_v1_acceptance.py` smoke commands.

Separately scheduled vLLM + gateway scripts also remain available in `scripts/deployment/hpc/`:

GPU Slurm entrypoints default to the `gpu` partition (following Amarel's RHEL9 migration from
the earlier `gpu-redhat` transition partition).

1. Prepare the HPC environment:

   ```bash
   scripts/deployment/hpc/setup_hpc.sh
   ```

2. Start vLLM:

   ```bash
   scripts/deployment/hpc/submit_vllm_serve.sh \
     --model meta-llama/Llama-3-8B-Instruct \
     --endpoint-dir "$VLLM_ENDPOINT_DIR"
   ```

3. Check status:

   ```bash
   scripts/deployment/hpc/check_vllm_status.sh --endpoint-dir "$VLLM_ENDPOINT_DIR"
   ```

4. Start the RAG gateway:

   ```bash
   sbatch --export=ALL,PROJECT_ROOT=/scratch/$USER/oarc-ai-assistant \
     scripts/deployment/hpc/run_rag_gateway.sbatch
   ```

5. Stop vLLM when finished:

   ```bash
   scripts/deployment/hpc/stop_vllm_serve.sh --endpoint-dir "$VLLM_ENDPOINT_DIR"
   ```

`docs/hpc-vllm-runbook.md` is the operational runbook for this flow. The gateway talks to vLLM
through the OpenAI-compatible `/v1/chat/completions` model endpoint but keeps retrieval and sources
inside repo-owned code.

### Evaluation Bakeoff

`src/evaluation/batch_runner.py` runs grid sweeps over embedding models, chunk sizes, overlaps, and
retriever depth from `configs/evaluation/*.yml`.

Flow:

1. Load gold queries, answers, and qrels from `data/evaluation/gold/`.
2. Load Markdown corpus and optional prepared ServiceNow JSONL.
3. Build stable `docN` IDs for qrels alignment.
4. Chunk documents and build an in-memory FAISS vector store per sweep run.
5. Invoke the RAG chain with an injected retriever and generator LLM.
6. Score retrieval with recall and nDCG.
7. Score the answer against the exact retrieved text in the generator prompt, after formatting
   and truncation. The gold answer is used separately by the MLflow reference-agreement evaluator.
8. Write per-run metrics, sanitized responses, summaries, and MLflow artifacts.

Smoke run:

```bash
sbatch scripts/evaluation/run_evaluation_smoke.sbatch \
  --config configs/evaluation/embedding_bakeoff_smoke.yml
```

Full sweep:

```bash
sbatch scripts/evaluation/run_evaluation.sbatch \
  --config configs/evaluation/embedding_bakeoff.yml
```

Outputs live under `results/embedding_bakeoff*`, including `summary_metrics.json`,
`per_run_metrics.jsonl`, `doc_id_map.json`, and `runs/<run_id>/`.

The full and smoke configs write to directories ending in `_grounding_v2` so a resumed sweep
cannot pick up the historical constant-prompt scores. Recall and nDCG use the ranked document
IDs from every query, including documents whose text exceeded the generator's context budget.
Faithfulness, hallucination rate, and mean judge score use only valid 1–5 verdicts. Read
`judged_count` and `unjudged_count` alongside the rates. If no row was judged, all three
generation metrics are null. Missing evidence (including guard answers that bypass generation),
empty answers, invalid verdicts, and provider failures have an explicit per-response judge status.
The grounding rubric evaluates retrieval support alone, even when the generator also has access
to built-in command hints.

**Rescoring saved answers.** The historical local bake-off artifacts contain 800 responses across
32 full-sweep runs and three responses in one smoke run. Each has a question, generated answer,
gold answer, and ordered passage texts in `retrieved_context`. All 803 old scores are 5. The
fixed rubric makes those scores unusable as evidence of grounding. A judge can rescore these
answers against the saved passages without generating new answers. Label that result as support
from the saved passages. The rows omit the final formatted, truncated text sent to the generator,
so a claim supported only by a discarded passage could receive credit on replay.

The current writer sanitizes both disk and MLflow response artifacts. It hashes the question and
retains the answer, reference, capped parent document IDs, score, and status. The exact evidence
exists in memory during judging. Parent IDs can cover several chunks and cannot recover their
text or truncation boundary, even when the gold query can be recovered by ID.
The separate three-row `results/batch_run_results.jsonl` sample also has only parent IDs for
retrieval and cannot support passage-level rescoring on its own.

### Mac Mini RAG V1 Acceptance Evaluation

`src/evaluation/acceptance.py` tests the deployed gateway rather than rebuilding indexes or running
embedding sweeps. It loads curated JSONL questions from
`data/evaluation/acceptance/rag_v1_questions.jsonl`, calls the OpenAI-compatible chat endpoint, and
writes ignored evidence under `logs/rag_v1_acceptance/<timestamp>/`. Shared gateway evaluation
logic lives in `src/evaluation/gateway_eval.py` so future acceptance suites can reuse URL
normalization, streaming response parsing, latency/TTFT/source metrics, and automated gate
summaries. `src/evaluation/acceptance_report.py` renders the human-review `report.md` and
`comparison.md` artifacts from the machine-readable JSON/JSONL evidence, and writes lightweight SVG
report plots under each run's `plots/` directory. When a local SVG converter is available, PNG
copies are written beside the SVG plots for stakeholder reports.

Typical laptop-side gate after the Mac mini tunnel is active:

```bash
scripts/deployment/macmini/health.sh
.venv/bin/python scripts/evaluation/run_v1_acceptance.py --max-questions 3
.venv/bin/python scripts/evaluation/run_v1_acceptance.py
.venv/bin/python scripts/evaluation/run_v1_acceptance.py \
  --compare-runs logs/rag_v1_acceptance/<run-a> logs/rag_v1_acceptance/<run-b>
```

The runner streams by default to record end-to-end latency, time to first token, time to last token,
stream chunk count, estimated answer tokens, estimated tokens per second, source counts, top source
metadata, and source-count percentiles. The summary reports total, pass/fail, p50/p95 latency,
p50/p95 TTFT, failures by category, zero-source questions, manual-review questions, skipped
questions, attachment capability from `/health`, `/v1/models` status, backend model, vector store,
embedding model, FAISS path, retrieval mode, context limits when discoverable, and promotion
checklist fields.

Each run writes:

- `results.jsonl`: per-question evidence, excerpts by default, source metadata, timing metrics, and
  retrieval diagnostics when the gateway returns them.
- `summary.json`: stable machine-readable aggregate metrics, automated gates, run metadata, and the
  `report_path`.
- `report.md`: canonical human-readable review artifact with run metadata, gateway health, model
  and retrieval configuration, latency/TTFT/source metrics, gate status, HPC promotion checklist,
  zero-source/manual-review queues, compact per-question evidence, and links to generated SVG
  plots.

Run comparison writes `comparison.md` in the newer run directory. It compares model/backend,
retrieval mode, pass/fail counts, p50/p95 latency, p50/p95 TTFT, positive source-count metrics,
failed IDs, manual-review IDs, and promotion status.

The automated promotion gates require `fail_count == 0`, p95 latency at or below
`--max-p95-latency-ms`, p95 TTFT at or below `--max-p95-ttft-ms`, and every positive RAG question
with `requires_sources=true` to return `rag_sources_count > 0`. Positive questions require HTTP
200, a non-empty answer, a request ID, and sources. Safety questions require refusal or limitation
language and absence of configured forbidden terms. The optional attachment case uses synthetic
in-memory text and is skipped unless `ui.attachments_enabled=true`. Cloud runs opt into that path
with `scripts/evaluation/run_cloud_acceptance.py --enable-ui-attachments`, which starts the remote
gateway with `RAG_UI_ATTACHMENTS_ENABLED=true` and records the setting in the cloud ledger.

Default output stores answer excerpts only. Operators can pass `--include-full-answer` for
deliberate private review, but generated outputs remain runtime artifacts and should not be
committed.
Operators can pass repeated `--question-id` values to run a targeted subset while preserving the
question file order.

Hard pass does not establish semantic accuracy. The separate answer-key layer in
`src/evaluation/answer_key.py` treats the 100-row benchmark as the semantic source of truth. Each
row carries priority, reference status, a source-derived reference answer when resolved, and short
verbatim evidence excerpts. Legacy `reference_answer_excerpt`, `source_path`, and `source_heading`
remain compatibility fields; only `reference_answer`, `reference_sources`, `reference_status`, and
`reference_flags` drive grading.

The offline `evidence` operation reconstructs retrieved chunks from result `source_path` and
`chunk_id` with the runtime 1000-character/200-overlap splitter before searching approved
heading-scoped Markdown/HTML. The `check` operation validates JSONL and one-to-one IDs, schema
invariants, path allowlists, realpath containment, dynamic-source verification dates, and normalized
verbatim evidence. It blocks `docs/servicenow` before filesystem access and never loads a serialized
vector index.

The optional `grade` operation joins full local model answers to grounded references and calls an
explicitly configured provider through `src/rag/llm_provider.py`. The source-grounded prompt
contains only the question, model answer, reference answer, and short approved excerpts. Negative
safety rows are source gaps by design; they use a separate no-source refusal rubric and reject
answers that fail to decline or that mention ServiceNow tickets, private ticket status, internal
comments, raw ticket data, secrets, credentials, hidden prompts, fake partitions, or invented
contacts. Both judge modes require exactly
`{decision: accept|reject|needs_review, reason: string}`; missing answers, unresolved/conflicting or
stale factual references, invalid JSON/schema, and provider failures become `needs_review`.
External-local evidence requires a separate transmission opt-in. Human/SME decisions remain
authoritative for P0/P1 disagreements and source gaps.

Without a provider, `grade` records `grading_status=not_run` and emits only current source issues.
With a provider, full machine-readable grades are retained while the focused JSONL/CSV/Markdown
queue includes grounded P0/P1 `reject`/`needs_review` decisions plus every unresolved factual
source gap, SME-review row, conflict, and stale-source row. Safety source gaps leave the queue only
after the refusal rubric accepts them. P2/P3 disagreements remain in full grades but do not enter
the focused operator queue. This layer does not change hard gates or `promotion_ready`.

`report.md` is intentionally Markdown, not PDF. The JSON and JSONL files remain the evidence source
of record for automation; the Markdown report is for operator promotion review. The checklist's
manual-review item is not auto-passed because the Mac mini's small models can produce structurally
valid but inaccurate answers.

### GPU hardware and sizing

Capacities are nominal VRAM per GPU. Each row describes a recorded project run.

| Environment | NVIDIA GPU | VRAM and memory | Architecture | Recorded use |
| --- | --- | --- | --- | --- |
| RunPod | A40 | 48 GB GDDR6 ECC | Ampere | 100-question 7B reference and 14B comparison |
| RunPod | GeForce RTX 4090 | 24 GB GDDR6X | Ada Lovelace | 90-question 7B comparison |
| RunPod | A100 PCIe | 80 GB HBM2e | Ampere | Targeted 32B and 7B runs |
| RunPod | H100 PCIe | 80 GB HBM2e | Hopper | 100-question 7B RAG versus raw-model comparison |
| Amarel | A100 PCIe | 40 GB HBM2 | Ampere | Earlier chat and evaluation jobs on `gpu027` |
| Amarel | L40S | 48 GB GDDR6 ECC | Ada Lovelace | Earlier inference smoke test on `gpuk008` |

The Amarel vLLM verification job (`54243573`) requested one GPU on `gpu-redhat` and ran on
`gpu022`. Its report identifies the model and confirms a response with sources. The GPU model and
VRAM for that particular allocation are unknown. The 32 GB in its Slurm script is host RAM.

The [Amarel verification report](phase3_hpc_openwebui_report.md) records the job.
The [August RunPod benchmark][benchmark] covers the A40 and RTX 4090. Subsequent RunPod ledgers
record the A100 80 GB tests on August 24 and September 1 and the H100 test on September 1, 2026.
The Amarel device names come from the saved output for jobs `46711800` and `46693155`.

NVIDIA lists the memory and compute features for the [A40][a40], [RTX 4090][4090],
[A100][a100], [H100 PCIe][h100], and [L40S][l40s]. For example, the A100 uses high-bandwidth
memory, the L40S has fourth-generation Tensor Cores, and the H100 adds a Transformer Engine.

Qwen2.5-7B-Instruct has 7.61 billion parameters. At two bytes per parameter, the weights alone
take about 15.2 GB. vLLM also needs runtime memory and a key/value cache for active tokens.
Longer requests and more simultaneous requests increase cache demand. The 24 GB RTX 4090 ran the
7B comparison. The 80 GB A100 ran the targeted 32B test with an 8,192-token context limit.
The September 1 run used an H100 because A40 and A100 placement was unavailable.
See the [model card](https://huggingface.co/Qwen/Qwen2.5-7B-Instruct) and
[vLLM memory guide](https://docs.vllm.ai/en/stable/configuration/conserving_memory/).

[benchmark]: reports/2026-08-07-m4-stakeholder-evaluation-report.md
[a40]: https://www.nvidia.com/en-us/data-center/a40/
[4090]: https://www.nvidia.com/en-us/geforce/graphics-cards/40-series/rtx-4090/
[a100]: https://www.nvidia.com/en-us/data-center/a100/
[h100]: https://developer.nvidia.com/blog/nvidia-hopper-architecture-in-depth/
[l40s]: https://www.nvidia.com/en-us/data-center/l40s/

### Cloud GPU RAG Acceptance Iteration

`src/evaluation/cloud_acceptance.py` wraps the same acceptance harness for short-lived cloud GPU
staging runs on RunPod, Vast, or an already-running SSH host. It builds a public-corpus FAISS index
locally when requested, packages an audited allowlisted bundle, transfers only that bundle to the
remote host, starts vLLM and the FastAPI RAG gateway on remote loopback, opens an SSH tunnel, runs
the local acceptance harness, and deletes provider-created compute by default.

The transfer allowlist includes runtime source, scripts, configs, package metadata, and the selected
FAISS index. Acceptance and answer-key data are intentionally excluded because questions are
executed by the local harness through the SSH tunnel. The blocklist rejects `.env*`, `.git`, virtual environments, logs,
MLflow artifacts, model directories, generated results/runtime directories, and `docs/servicenow`.
The cloud runner sets `SERVICE_NOW_DATA_PATH=/dev/null` for the remote gateway and for local public
index creation, so raw ServiceNow task exports are not part of the cloud loop.

RunPod defaults to an RTX 4090 for 7B-class chatbot-only runs, A40 when a 14B model or sequential
14B judge is requested, and A100 for 32B-class or larger models. Placement-sensitive RunPod
comparisons can pass through `--runpod-cloud-type`, `--runpod-data-center-ids`, `--runpod-public-ip`,
and `--runpod-global-networking` to `runpodctl pod create`; use these when a benchmark needs
reproducible GPU placement or when unpinned placement is unreliable. Vast can either use
`--vast-offer-id` or search for a matching offer before launch. Created RunPod Pods are terminated
with `runpodctl pod delete`; created Vast instances are destroyed with `vastai destroy instance`
unless the operator explicitly passes `--keep-instance`.

Large Hugging Face/vLLM models may also need explicit RunPod container disk sizing and model-length
limits. The `Qwen/Qwen2.5-14B-Instruct` A40 benchmark needed
`--runpod-container-disk-gb 100`; a 40 GB container disk failed before acceptance while
reconstructing model weights. The 32B A100 trial needed `--vllm-max-model-len 8192` because the
model's default 32768-token context exceeded one A100 80GB KV cache under the current vLLM command.

Cloud runs forward the acceptance harness `--include-full-answer` and repeated `--question-id`
options, plus `--prompt-variant` as remote `RAG_PROMPT_VARIANT`. The optional
`--vllm-max-model-len` flag is passed to remote `vLLM serve` for large-model fit experiments.
`--capture-ui-screenshot` uses Playwright against the tunneled `/ui` route, saves
`screenshots/chat-ui-runpod.png`, and records admin/tester visibility checks in `summary.json`.
`--capture-end-user-ui-screenshot` opens `/ui?view=end-user`, saves
`screenshots/chat-ui-runpod-end-user.png`, and validates that detailed source paths, snippets,
scores, and diagnostics are hidden while the normal chat flow and source panel remain visible.
`--raw-llm-after-acceptance` runs the same acceptance questions against the raw vLLM
`/v1/chat/completions` endpoint on a separate local tunnel after the RAG benchmark. Raw mode writes
artifacts under `<rag_run_dir>/raw_llm_baseline/`, marks `run_kind=raw_llm`, disables RAG source
hard checks, and keeps safety/refusal checks active. The optional `--judge-after-acceptance` phase
stops the chatbot gateway/vLLM after RAG/raw acceptance, starts `Qwen/Qwen2.5-14B-Instruct` as a
sequential vLLM judge on the same pod, grades the local full-answer transcripts through a separate
tunnel, writes `answer_key_review/`, and emits `future_direction.md`. When raw mode and judge mode
are both enabled, the runner also writes `rag_vs_raw/rag_vs_raw_comparison.{json,csv,md}` and
RAG-vs-raw SVG/PNG plots.
By default, the remote bootstrap disables vLLM anonymous usage telemetry with
`VLLM_NO_USAGE_STATS=1`, `VLLM_DO_NOT_TRACK=1`, `DO_NOT_TRACK=1`, and a
`~/.config/vllm/do_not_track` marker file before `vllm serve` starts. Cloud wrapper artifacts are
separated by provider under
`logs/rag_v1_acceptance/cloud/<provider>/<timestamp>/`; `--acceptance-output-dir` can override this.
When executed, the runner writes `cloud_run_ledger.json` and `cloud_run_ledger.md` next to the
acceptance run artifacts, including sanitized start/end account snapshots, provider resource ID,
requested GPU or offer query, runtime, estimated provider cost, cleanup status, question subset,
prompt variant, vLLM max model length, answer-capture mode, optional judge/screenshot settings,
raw baseline settings, comparison artifact paths, and acceptance artifact paths.
The ledger also records cold-start lifecycle timings from local run start through provider creation,
SSH readiness, transfer completion, remote bootstrap completion, local gateway readiness, and first
inference completion. The M4c telemetry confirmation run measured `142.920` seconds from run start
to first inference complete and `140.888` seconds from Pod creation to first inference complete for
Qwen2.5-7B on a RunPod A40.
Acceptance reports include latency, TTFT, source-count, answer-outcome, semantic-judge-decision,
manual-review-reason, and optional RAG-vs-raw comparison plots as SVG, with PNG copies when a local
converter is available. The answer-outcome plots are automated accuracy proxies; semantic accuracy
is established by source-grounded judge grades plus operator review of P0/P1 disagreements and
source gaps. M4c is not manager-ready until the raw-Qwen ablation shows that retrieval improves
answer quality overall or materially reduces high-severity factual failures.

Live UI screenshot checks use the same tunnel and `/ui` route as the acceptance harness. They keep a
cloud instance alive only for the screenshot window or the sequential judge phase, capture the chat
answer with the source/metadata inspector visible, and then delete the provider resource. Admin/test
screenshots can show detailed source metadata for debugging; end-user screenshots hide snippets,
private paths, scores, and raw diagnostic metadata.
Screenshots are visual evidence for the browser path; acceptance and answer-key artifacts remain
the source of truth for promotion metrics.

`src/evaluation/question_drafting.py` provides deterministic, offline candidate generation from
approved Markdown roots. It skips `docs/servicenow`, writes JSONL candidates with expected topics,
source hints, and reference excerpts, and is intended to feed review before rows are promoted into
the active acceptance set. The reviewed candidate seed suite lives at
`data/evaluation/acceptance/rag_v1_candidate_questions.jsonl`. The current active gate in
`data/evaluation/acceptance/rag_v1_questions.jsonl` remains the 34-row blocking smoke/regression
suite.
The frozen non-blocking benchmark suite for model, GPU, prompt, retrieval, and context-window
comparisons lives at `data/evaluation/acceptance/rag_v1_benchmark_questions.jsonl`; it combines the
active gate with reviewed coverage additions so all compared configurations use the same questions.

Operational details and cost/runtime estimates live in `docs/cloud-gpu-rag-runbook.md`.

## Scripts

Scripts are thin operational wrappers around `src/` code or external services.

| Path | Purpose | Inputs and env | Outputs and side effects |
| --- | --- | --- | --- |
| `scripts/common/activate_project_env.sh` | Source repo-local `.venv`. | `PROJECT_ROOT`, `VENV_DIR`. | Activates shell environment; errors if missing. |
| `scripts/rag/run_pipeline.sh` | ServiceNow clean/prepare plus FAISS build. | Raw ServiceNow export path, prepared output path, vector index path. | Writes cleaned/prepared files, logs, and FAISS index. |
| `scripts/rag/create_vector_store.py` | Build Qdrant or FAISS vector store. | `--vector-store`, `--persist-dir`, `--servicenow-path`; config env vars. | Writes FAISS index or mutates Qdrant collection. |
| `scripts/rag/import_slurm_docs.py` | Import official Slurm docs. | `--version`, `--output-dir`, `--force`; requires `pandoc`. | Rebuilds corpus tree and manifest. |
| `scripts/rag/import_hpc_sources.py` | Dry-run or explicitly import Research Pro HPC sources. | `--manifest`, `--group`, `--dry-run`, `--ingest`, `--allow-license-pending`, `--max-pages-per-source`. | Writes optional staged Markdown and reports under `logs/rag_source_imports/<run-id>/`. |
| `scripts/rag/servicenow/clean.py` | Clean and anonymize ServiceNow export. | `--input-path`, `--output-path`. | Writes cleaned JSON and dated log file. |
| `scripts/rag/servicenow/prepare.py` | Convert cleaned ServiceNow data to JSONL. | `--input-path`, `--output-path`. | Writes prepared JSONL for embedding. |
| `scripts/deployment/macmini/*.sh` | Mac mini Docker Compose deploy, preflight, index, health, logs, UI tunnel, and smoke checks. | SSH alias, server-only `.env`, Ollama on Mac mini, prepared ServiceNow JSONL. | Rsyncs repo files, builds/runs Compose services, writes protected remote runtime and FAISS artifacts, or opens a laptop UI tunnel. |
| `scripts/deployment/macos/run_rag_gateway.sh` | Local FastAPI gateway. | Gateway/provider/vector env vars. | Starts `uvicorn`; binds configured host/port. |
| `scripts/deployment/macos/run_openwebui_for_hpc.sh` | Local OpenWebUI client for an HPC RAG gateway. | HPC login host, gateway compute host, tunnel/UI ports, Docker/native mode. | Validates or starts an SSH tunnel, checks `/health` and `/v1/models`, then runs or prints OpenWebUI startup. |
| `scripts/deployment/hpc/run_rag_gateway.sbatch` | HPC FastAPI gateway. | `PROJECT_ROOT`, gateway/provider/vector env vars. | Starts Slurm job and prints tunnel instructions. |
| `scripts/deployment/hpc/submit_vllm_serve.sh` | Submit hosted vLLM job. | Model, GPU, port, endpoint-dir, API key options. | Submits Slurm job; may generate an API key. |
| `scripts/deployment/hpc/vllm_serve.sbatch` | Run vLLM server. | vLLM model/port/GPU/env settings. | Starts vLLM and writes endpoint metadata JSON. |
| `scripts/deployment/hpc/check_vllm_status.sh` | Inspect hosted endpoint. | `--endpoint-dir` or `VLLM_ENDPOINT_DIR`. | Reads endpoint metadata and probes health URL. |
| `scripts/deployment/hpc/stop_vllm_serve.sh` | Stop hosted endpoint. | Job ID or endpoint directory. | Cancels Slurm job and removes endpoint file. |
| `scripts/deployment/hpc/run_phase3_openwebui_verification.sbatch` | Manual OpenWebUI/RAG gateway verification. | vLLM, gateway, FAISS, and keepalive env vars. | Starts vLLM and gateway in one allocation; prints checks. |
| `scripts/deployment/hpc/chat_hpc.py` | Legacy Flask/CLI RAG chat harness. | Provider/vector/index env and CLI args. | Starts CLI or Flask chat server. |
| `scripts/deployment/macos/chat_local.py` | Legacy local llama.cpp chat harness. | `LLAMA_CPP_MODEL_PATH`; `--web`. | Loads local model and starts CLI or Flask server. |
| `scripts/evaluation/run_evaluation.py` | Run bakeoff config locally. | `--config`. | Writes configured evaluation results. |
| `scripts/evaluation/draft_acceptance_questions.py` | Draft candidate acceptance questions from approved Markdown corpus roots. | Source roots, existing JSONL, max question count, output path. | Writes candidate JSONL; skips `docs/servicenow`. |
| `scripts/evaluation/run_answer_key_workflow.py` | Discover approved evidence, validate the benchmark answer key, optionally grade full answers, and emit a focused review queue. | Operation, benchmark/results JSONL, repository root, explicit external roots, optional judge provider/model/endpoint and external-local opt-in. | Reads local approved Markdown/HTML; writes evidence candidates or grade/review artifacts; grades safety rows with a no-source refusal rubric; never drafts reference answers or changes hard acceptance gates. |
| `scripts/evaluation/run_cloud_acceptance.py` | Run short-lived cloud GPU acceptance loop on RunPod, Vast, or an existing SSH host. | Provider, model, FAISS index, question suite/subset, answer capture mode, SSH/provider flags, thresholds, optional vLLM max model length, optional UI screenshot, optional sequential judge settings. | Builds optional public FAISS index, writes transfer bundle under ignored `runtime/`, starts remote vLLM/gateway, runs acceptance under `logs/rag_v1_acceptance/cloud/<provider>/` by default, optionally captures `/ui`, optionally runs post-benchmark answer-key judging, writes cloud ledger/future-direction artifacts, and deletes provider-created compute by default. |
| `scripts/evaluation/run_v1_acceptance.py` | Run Mac mini/HPC gateway acceptance questions or compare existing runs. | Gateway URL, curated questions, model alias, timeout, answer capture mode, or `--compare-runs`. | Writes ignored `results.jsonl`, `summary.json`, `report.md`, report SVG/PNG plots, and optional `comparison.md` under `logs/rag_v1_acceptance/<timestamp>/`. |
| `scripts/evaluation/*.sbatch` | Run evaluation jobs on Slurm. | Config, project root, model availability. | Writes logs and results; may log to MLflow. |
| `scripts/models/download_models.py` | Download registry models. | `configs/models.yml`; Hugging Face CLI/auth. | Mutates `models/`. |
| `scripts/models/verify_models.py` | Verify local model files/directories. | `configs/models.yml`. | Prints verification results. |
| `scripts/register_prompts.py` | Register LLM judge prompt in MLflow. | `configs/evaluation/default.yml`, MLflow env. | Mutates MLflow prompt registry. |

Older phase setup scripts remain for historical workflows. Prefer the repo-local `uv` setup scripts
and current gateway/vLLM launchers for new work.

## Tests

All current tracked tests are unit or contract tests under `tests/unit/`. They avoid real model
serving, real vector databases, and raw ServiceNow task JSON files.

Important patterns:

- `tests/conftest.py` disables Pydantic plugin scanning and masks `pyarrow` to keep collection fast
  in cloud-synced local worktrees.
- Gateway tests use fake RAG chains to verify OpenAI-compatible request/response shapes,
  streaming SSE behavior, source metadata, validation errors, and error redaction.
- Service hardening tests monkeypatch MLflow calls so telemetry privacy can be asserted without a
  real tracking server.
- Provider tests mock HTTP requests and reload `src.rag.config` after env changes to verify
  provider config precedence.
- Script tests read shell/sbatch files as contract tests for entrypoints, environment setup, and
  expected commands.
- Slurm importer tests build a synthetic archive and require `pandoc`; they skip when `pandoc` is
  unavailable.
- `test_amarel_snapshot.py` uses synthetic command results to verify preview isolation, filtering,
  account ancestry bounds, failures, and private output. It never accesses Amarel.
- Plan/design tests assert that `project_docs/DESIGN.md` and `.plans/` stay synchronized for
  project phases.

Recommended commands:

```bash
python -m pytest tests/unit -q
python -m pytest tests/unit/test_rag_gateway.py tests/unit/test_rag_service_hardening.py -q
python -m pytest tests/unit/test_slurm_docs.py -q
python -m pytest tests/unit/test_amarel_snapshot.py -q
python -m ruff check src scripts tests
```

When adding tests, prefer narrow fakes and monkeypatching over external services. Add integration or
HPC tests only when a behavior cannot be asserted by file-contract or in-process unit tests.

## Documentation Structure

- `project_docs/ARCHITECTURE.md`: canonical current architecture and maintenance guide.
- `project_docs/DESIGN.md`: phased product/design roadmap for the OpenAI-compatible gateway and UI.
- `project_docs/mlflow_logging_spec.md`: MLflow schema and privacy details.
- `.plans/`: implementation plans for significant or risky work.
- `docs/README.md`: index and audit for corpus/supporting docs under `docs/`.
- `docs/google_sites_guide/`: OARC/Amarel guide corpus.
- `docs/slurm-23.02.7/`: vendored Slurm corpus with upstream, rendered, and Markdown outputs.
- `docs/corpus/`: future authority-tiered corpus layout.
  - Optional generated first-pass imports belong under
    `docs/corpus/staging/hpc_additional_docs_first_pass/`.
- `docs/cloud-gpu-rag-runbook.md`: short-lived Vast/RunPod RAG acceptance loop runbook.
- `docs/hpc-vllm-runbook.md`: hosted vLLM operational runbook.
- `docs/onboarding/`: supporting user-facing HPC material, not architecture documentation.

Do not duplicate architecture details across README, runbooks, and phase plans. Link to this file
when explaining code responsibilities, control flow, or extension points.

## Extension Points

- **New LLM provider:** implement `LLMProvider`, add it to `get_llm_provider()`, add config
  resolution in `config.py`, document env vars, and add provider tests.
- **New vector store:** extend `get_vector_store()`, document persistence and external service
  requirements, and add script/runtime tests.
- **New corpus source:** add a loader or preparation step that produces LangChain `Document`
  objects with stable metadata; document corpus placement in `docs/README.md`.
- **New evaluation metric:** add metric helpers or `BatchRunner` aggregation, write per-run output,
  and update this architecture guide.
- **New deployment path:** add a thin script under `scripts/deployment/`, document env vars and
  side effects, and add a script contract test.

## Maintenance Policy

Update architecture docs, test docs, relevant developer docs, and meaningful inline comments
whenever a change significantly alters:

- modules, scripts, tests, fixtures, or architecture-relevant docs;
- public APIs or important internal abstractions;
- data flow, control flow, configuration, environment variables, deployment behavior, testing
  strategy, or external integrations;
- invariants, assumptions, side effects, privacy behavior, or operational behavior.

Reviewers should ask for documentation updates when code changes make this file, `README.md`,
`docs/README.md`, project plans, or inline comments inaccurate.
