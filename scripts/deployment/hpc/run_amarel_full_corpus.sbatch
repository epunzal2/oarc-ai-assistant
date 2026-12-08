#!/bin/bash
#
# Repeatable Amarel Slurm job for the active on-prem end-to-end path:
#   - Full-corpus FAISS index (manifest-validated, offline)
#   - Loopback vLLM model server on gpu
#   - FastAPI RAG gateway + first-party /ui chat surface
#   - Automated /health, /v1/models, /ui, and sourced /v1/chat/completions checks
#   - Printed SSH tunnel + browser /ui + laptop acceptance test commands
#
# Prefer submitting via scripts/deployment/hpc/submit_amarel_e2e.sh so preflight
# checks run on the login node before queueing GPU time.

#SBATCH --job-name=amarel_rag_e2e
#SBATCH --output=logs/%x_%N_%j.out
#SBATCH --error=logs/%x_%N_%j.err
#SBATCH --partition=gpu
#SBATCH --gres=gpu:1
#SBATCH --constraint='volta|adalovelace|ampere'
#SBATCH --cpus-per-task=8
#SBATCH --mem=32G
#SBATCH --time=04:00:00

set -euo pipefail

PROJECT_ROOT="${PROJECT_ROOT:-${SLURM_SUBMIT_DIR:-$PWD}}"
cd "${PROJECT_ROOT}"
mkdir -p logs runtime/amarel-e2e

# Require an explicit staged HF-format model directory so offline compute nodes
# never silently attempt to pull gated remote weights.
VLLM_MODEL="${VLLM_MODEL:?Set VLLM_MODEL to a staged HF-format model directory}"
VLLM_HOST="${VLLM_HOST:-127.0.0.1}"
VLLM_PORT="${VLLM_PORT:-8000}"
VLLM_MAX_MODEL_LEN="${VLLM_MAX_MODEL_LEN:-8192}"
VLLM_TENSOR_PARALLEL="${VLLM_TENSOR_PARALLEL:-1}"
VLLM_DTYPE="${VLLM_DTYPE:-auto}"
VLLM_GPU_MEMORY_UTILIZATION="${VLLM_GPU_MEMORY_UTILIZATION:-0.90}"
VLLM_TEMPERATURE="${VLLM_TEMPERATURE:-0}"
VLLM_MAX_TOKENS="${VLLM_MAX_TOKENS:-768}"
VLLM_EXTRA_ARGS="${VLLM_EXTRA_ARGS:-}"
VLLM_HEALTH_TIMEOUT="${VLLM_HEALTH_TIMEOUT:-900}"
VLLM_API_KEY="${VLLM_API_KEY:-}"
CUDA_MODULE="${CUDA_MODULE:-cuda/12.1}"

RAG_GATEWAY_HOST="${RAG_GATEWAY_HOST:-0.0.0.0}"
RAG_GATEWAY_PORT="${RAG_GATEWAY_PORT:-8088}"
RAG_GATEWAY_LLM_PROVIDER="${RAG_GATEWAY_LLM_PROVIDER:-vllm}"
RAG_GATEWAY_VECTOR_STORE="${RAG_GATEWAY_VECTOR_STORE:-faiss}"
RAG_GATEWAY_HEALTH_TIMEOUT="${RAG_GATEWAY_HEALTH_TIMEOUT:-300}"
RAG_GATEWAY_PROVIDER_HEALTH_TIMEOUT="${RAG_GATEWAY_PROVIDER_HEALTH_TIMEOUT:-2.0}"
RAG_CORPUS_PROFILE="${RAG_CORPUS_PROFILE:-full-corpus}"
RAG_RETRIEVAL_MODE="${RAG_RETRIEVAL_MODE:-hybrid}"
RAG_FINAL_TOP_K="${RAG_FINAL_TOP_K:-6}"
RAG_MAX_CONTEXT_TOKENS="${RAG_MAX_CONTEXT_TOKENS:-4000}"
RAG_MAX_CONTEXT_CHARS="${RAG_MAX_CONTEXT_CHARS:-16000}"
FAISS_INDEX_PATH="${FAISS_INDEX_PATH:-${PROJECT_ROOT}/vector_index/full_corpus_20261013_v1}"
SERVICE_NOW_DATA_PATH="${SERVICE_NOW_DATA_PATH:-/dev/null}"
EMBEDDING_MODEL="${EMBEDDING_MODEL:-all-MiniLM-L6-v2}"
EMBEDDING_MODEL_REVISION="${EMBEDDING_MODEL_REVISION:-1110a243fdf4706b3f48f1d95db1a4f5529b4d41}"
EMBEDDING_DEVICE="${EMBEDDING_DEVICE:-cpu}"
RAG_PROMPT_VARIANT="${RAG_PROMPT_VARIANT:-citation-strict-refusal}"
RAG_UI_ATTACHMENTS_ENABLED="${RAG_UI_ATTACHMENTS_ENABLED:-false}"
RAG_UI_DIAGNOSTICS_ENABLED="${RAG_UI_DIAGNOSTICS_ENABLED:-false}"
MLFLOW_ENABLED="${MLFLOW_ENABLED:-false}"
TELEMETRY_ENABLED="${TELEMETRY_ENABLED:-false}"
AMAREL_VERIFY_QUESTION="${AMAREL_VERIFY_QUESTION:-How do I submit a Slurm batch job on Amarel?}"
AMAREL_KEEPALIVE="${AMAREL_KEEPALIVE:-true}"
AMAREL_RUN_ACCEPTANCE="${AMAREL_RUN_ACCEPTANCE:-false}"
AMAREL_ACCEPTANCE_QUESTIONS="${AMAREL_ACCEPTANCE_QUESTIONS:-${PROJECT_ROOT}/data/evaluation/acceptance/full_corpus_20261013/session_questions.jsonl}"
AMAREL_ACCEPTANCE_MAX_QUESTIONS="${AMAREL_ACCEPTANCE_MAX_QUESTIONS:-}"
AMAREL_ACCEPTANCE_OUTPUT_DIR="${AMAREL_ACCEPTANCE_OUTPUT_DIR:-${PROJECT_ROOT}/logs/amarel_acceptance}"
AMAREL_ACCEPTANCE_MAX_P95_LATENCY_MS="${AMAREL_ACCEPTANCE_MAX_P95_LATENCY_MS:-30000}"
AMAREL_ACCEPTANCE_MAX_P95_TTFT_MS="${AMAREL_ACCEPTANCE_MAX_P95_TTFT_MS:-15000}"

generate_api_key() {
    if command -v python3 >/dev/null 2>&1; then
        python3 -c 'import secrets; print(secrets.token_hex(32))'
        return
    fi
    if command -v python >/dev/null 2>&1; then
        python -c 'import secrets; print(secrets.token_hex(32))'
        return
    fi
    if [[ -r /dev/urandom ]] && command -v od >/dev/null 2>&1 && command -v tr >/dev/null 2>&1; then
        od -An -N32 -tx1 /dev/urandom | tr -d ' \n'
        return
    fi
    echo "Error: cannot generate VLLM_API_KEY; set VLLM_API_KEY before submitting." >&2
    exit 1
}

if [[ -z "${VLLM_API_KEY}" ]]; then
    VLLM_API_KEY="$(generate_api_key)"
fi

if command -v module &>/dev/null; then
    echo "Loading module: ${CUDA_MODULE}"
    if ! module load "${CUDA_MODULE}"; then
        echo "Warning: failed to load module ${CUDA_MODULE}; continuing with existing environment." >&2
    fi
fi

source "${PROJECT_ROOT}/scripts/common/activate_project_env.sh"

export PYTHONPATH="${PROJECT_ROOT}:${PYTHONPATH:-}"
export PYTHONUNBUFFERED=1
export TOKENIZERS_PARALLELISM=false
export HF_HUB_OFFLINE="${HF_HUB_OFFLINE:-1}"
export TRANSFORMERS_OFFLINE="${TRANSFORMERS_OFFLINE:-1}"
export GIT_PYTHON_REFRESH="${GIT_PYTHON_REFRESH:-quiet}"
export VLLM_NO_USAGE_STATS="${VLLM_NO_USAGE_STATS:-1}"
export OMP_NUM_THREADS="${SLURM_CPUS_PER_TASK:-1}"
export MKL_NUM_THREADS="${SLURM_CPUS_PER_TASK:-1}"
export OPENBLAS_NUM_THREADS="${SLURM_CPUS_PER_TASK:-1}"
export VECLIB_MAXIMUM_THREADS="${SLURM_CPUS_PER_TASK:-1}"
export NUMEXPR_NUM_THREADS="${SLURM_CPUS_PER_TASK:-1}"

COMPUTE_HOST="$(hostname -f || hostname)"
VLLM_BASE_URL="http://${VLLM_HOST}:${VLLM_PORT}"
VLLM_HEALTH_URL="${VLLM_BASE_URL}/health"
GATEWAY_LOCAL_URL="http://127.0.0.1:${RAG_GATEWAY_PORT}"

export VLLM_BASE_URL
export VLLM_HEALTH_URL
export VLLM_MODEL
export VLLM_API_KEY
export VLLM_MAX_MODEL_LEN
export VLLM_TEMPERATURE
export VLLM_MAX_TOKENS
export RAG_GATEWAY_LLM_PROVIDER
export RAG_GATEWAY_VECTOR_STORE
export RAG_GATEWAY_PORT
export RAG_GATEWAY_PROVIDER_HEALTH_TIMEOUT
export RAG_CORPUS_PROFILE
export RAG_RETRIEVAL_MODE
export RAG_FINAL_TOP_K
export RAG_MAX_CONTEXT_TOKENS
export RAG_MAX_CONTEXT_CHARS
export FAISS_INDEX_PATH
export SERVICE_NOW_DATA_PATH
export EMBEDDING_MODEL
export EMBEDDING_MODEL_REVISION
export EMBEDDING_DEVICE
export RAG_PROMPT_VARIANT
export RAG_UI_ATTACHMENTS_ENABLED
export RAG_UI_DIAGNOSTICS_ENABLED
export MLFLOW_ENABLED
export TELEMETRY_ENABLED
export AMAREL_VERIFY_QUESTION

VLLM_PID=""
GATEWAY_PID=""

cleanup() {
    if [[ -n "${GATEWAY_PID}" ]] && kill -0 "${GATEWAY_PID}" 2>/dev/null; then
        kill "${GATEWAY_PID}" 2>/dev/null || true
    fi
    if [[ -n "${VLLM_PID}" ]] && kill -0 "${VLLM_PID}" 2>/dev/null; then
        kill "${VLLM_PID}" 2>/dev/null || true
    fi
}
trap cleanup EXIT

http_status() {
    local url="$1"
    local code
    if ! code="$(curl -s -o /dev/null -w "%{http_code}" "${url}" 2>/dev/null)"; then
        echo "000"
        return
    fi
    if [[ "${code}" =~ ^[0-9]{3}$ ]]; then
        echo "${code}"
    else
        echo "000"
    fi
}

wait_for_http() {
    local name="$1"
    local url="$2"
    local timeout="$3"
    local pid="$4"
    local deadline=$((SECONDS + timeout))
    local http_code="000"

    while [[ ${SECONDS} -lt ${deadline} ]]; do
        if [[ -n "${pid}" ]] && ! kill -0 "${pid}" 2>/dev/null; then
            echo "ERROR: ${name} process (PID ${pid}) exited before becoming healthy." >&2
            return 1
        fi
        http_code="$(http_status "${url}")"
        if [[ "${http_code}" =~ ^[23][0-9]{2}$ ]]; then
            echo "${name} healthy: ${url} (${http_code})"
            return 0
        fi
        sleep 5
    done

    echo "ERROR: ${name} did not become healthy at ${url}; last HTTP code: ${http_code}" >&2
    return 1
}

echo "== Amarel Full-Corpus RAG E2E Job =="
echo "Project root:   ${PROJECT_ROOT}"
echo "Compute node:   ${COMPUTE_HOST}"
echo "Slurm job:      ${SLURM_JOB_ID:-N/A}"
echo "Corpus profile: ${RAG_CORPUS_PROFILE}"
echo "Retrieval mode: ${RAG_RETRIEVAL_MODE} (top_k=${RAG_FINAL_TOP_K}, max_ctx_tokens=${RAG_MAX_CONTEXT_TOKENS}, max_ctx_chars=${RAG_MAX_CONTEXT_CHARS})"
echo "FAISS index:    ${FAISS_INDEX_PATH}"
echo "vLLM model:     ${VLLM_MODEL}"
echo "Max model len:  ${VLLM_MAX_MODEL_LEN}"
echo "Prompt variant: ${RAG_PROMPT_VARIANT}"
if command -v nvidia-smi >/dev/null 2>&1; then
    echo "Allocated GPU:  $(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader | tr '\n' '; ')"
fi

echo "Running compute-node manifest and model preflight..."
python - <<'PY'
import os
from pathlib import Path

from src.rag.knowledge_profile import validate_index_manifest
from src.rag.prompting import rag_prompt_template

model = Path(os.environ["VLLM_MODEL"])
if not (model / "config.json").is_file():
    raise SystemExit(f"ERROR: VLLM_MODEL must contain config.json: {model}")

manifest = validate_index_manifest(
    Path(os.environ["FAISS_INDEX_PATH"]),
    os.environ["EMBEDDING_MODEL"],
    profile=os.environ["RAG_CORPUS_PROFILE"],
)
prompt = rag_prompt_template(os.environ["RAG_PROMPT_VARIANT"])
if os.environ["RAG_CORPUS_PROFILE"] == "full-corpus":
    assert "Answer from the saved corpus only." in prompt
    assert "saved Google Sites guide" not in prompt
print(
    f"Preflight OK: profile={manifest['profile']} sources={len(manifest['sources'])} "
    f"chunks={manifest['chunk_count']} index_version={manifest['index_version'][:12]}"
)
PY

VLLM_CMD=(
    vllm serve "${VLLM_MODEL}"
    --host "${VLLM_HOST}"
    --port "${VLLM_PORT}"
    --dtype "${VLLM_DTYPE}"
    --max-model-len "${VLLM_MAX_MODEL_LEN}"
    --tensor-parallel-size "${VLLM_TENSOR_PARALLEL}"
    --gpu-memory-utilization "${VLLM_GPU_MEMORY_UTILIZATION}"
    --api-key "${VLLM_API_KEY}"
)

# shellcheck disable=SC2086
if [[ -n "${VLLM_EXTRA_ARGS}" ]]; then
    VLLM_CMD+=(${VLLM_EXTRA_ARGS})
fi

echo "Starting vLLM on ${VLLM_BASE_URL}..."
stdbuf -oL -eL "${VLLM_CMD[@]}" &
VLLM_PID=$!
wait_for_http "vLLM" "${VLLM_HEALTH_URL}" "${VLLM_HEALTH_TIMEOUT}" "${VLLM_PID}"

cat > "runtime/amarel-e2e/vllm-endpoint.json" <<ENDPOINT_JSON
{
  "base_url": "${VLLM_BASE_URL}",
  "health_url": "${VLLM_HEALTH_URL}",
  "model": "${VLLM_MODEL}",
  "node": "${COMPUTE_HOST}",
  "port": ${VLLM_PORT},
  "gateway_port": ${RAG_GATEWAY_PORT},
  "corpus_profile": "${RAG_CORPUS_PROFILE}",
  "faiss_index_path": "${FAISS_INDEX_PATH}",
  "slurm_job_id": "${SLURM_JOB_ID:-}",
  "started_at": "$(date -u +"%Y-%m-%dT%H:%M:%SZ")",
  "api_key_required": true
}
ENDPOINT_JSON

echo "Starting FastAPI RAG gateway on ${RAG_GATEWAY_HOST}:${RAG_GATEWAY_PORT}..."
stdbuf -oL -eL uvicorn src.rag.api:app \
    --host "${RAG_GATEWAY_HOST}" \
    --port "${RAG_GATEWAY_PORT}" &
GATEWAY_PID=$!
wait_for_http "RAG gateway" "${GATEWAY_LOCAL_URL}/health" "${RAG_GATEWAY_HEALTH_TIMEOUT}" "${GATEWAY_PID}"

echo "Running end-to-end gateway verification checks..."
python - <<'PY'
import json
import os
import urllib.request

gateway = f"http://127.0.0.1:{os.environ['RAG_GATEWAY_PORT']}"
question = os.environ["AMAREL_VERIFY_QUESTION"]
expected_profile = os.environ["RAG_CORPUS_PROFILE"]


def get_json(path: str):
    with urllib.request.urlopen(f"{gateway}{path}", timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def get_status(path: str) -> int:
    with urllib.request.urlopen(f"{gateway}{path}", timeout=30) as response:
        return int(response.status)


def post_json(path: str, payload: dict):
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        f"{gateway}{path}",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=300) as response:
        return json.loads(response.read().decode("utf-8"))


health = get_json("/health")
models = get_json("/v1/models")
ui_status = get_status("/ui")

model_ids = [item.get("id") for item in models.get("data", [])]
backend = health.get("backend", {})
if health.get("status") != "ok":
    raise SystemExit(f"/health failed: {health}")
if backend.get("corpus_profile") != expected_profile:
    raise SystemExit(
        f"/health corpus_profile mismatch: expected {expected_profile}, got {backend.get('corpus_profile')}"
    )
if "oarc-rag-v1" not in model_ids:
    raise SystemExit(f"/v1/models missing oarc-rag-v1: {models}")
if ui_status != 200:
    raise SystemExit(f"/ui returned HTTP {ui_status}")

completion = post_json(
    "/v1/chat/completions",
    {
        "model": "oarc-rag-v1",
        "messages": [{"role": "user", "content": question}],
    },
)
sources = completion.get("rag_sources") or []
request_id = completion.get("rag_request_id")
answer = completion.get("choices", [{}])[0].get("message", {}).get("content", "")
if not request_id:
    raise SystemExit(f"completion missing rag_request_id: {completion}")
if not sources:
    raise SystemExit(f"completion missing rag_sources: {completion}")

summary = {
    "health_status": health.get("status"),
    "corpus_profile": backend.get("corpus_profile"),
    "backing_model": backend.get("backing_model"),
    "provider_health": backend.get("provider_health", {}),
    "ui_http_status": ui_status,
    "model_ids": model_ids,
    "rag_request_id": request_id,
    "rag_source_count": len(sources),
    "first_source": sources[0],
    "answer_preview": answer[:500],
}
print(json.dumps(summary, indent=2))
PY

echo
echo "========================================================================"
echo "Amarel Full-Corpus RAG E2E checks PASSED."
echo "========================================================================"
echo
echo "1. On your laptop, open an SSH tunnel:"
echo "   ssh -N -L ${RAG_GATEWAY_PORT}:${COMPUTE_HOST}:${RAG_GATEWAY_PORT} ${USER:-<your_netid>}@amarel"
echo
echo "2. Open the chat UI in your browser:"
echo "   http://127.0.0.1:${RAG_GATEWAY_PORT}/ui"
echo
echo "3. Verify /health from your laptop:"
echo "   curl -s http://127.0.0.1:${RAG_GATEWAY_PORT}/health | python3 -m json.tool"
echo
echo "4. Run a 5-question live acceptance smoke against this live Amarel gateway:"
echo "   .venv/bin/python scripts/evaluation/run_v1_acceptance.py \\"
echo "     --base-url http://127.0.0.1:${RAG_GATEWAY_PORT} \\"
echo "     --max-questions 5"
echo
echo "5. To stop this allocation early:"
echo "   scancel ${SLURM_JOB_ID:-<job_id>}"
echo "========================================================================"
echo

if [[ "${AMAREL_RUN_ACCEPTANCE}" == "true" ]]; then
    echo
    echo "========================================================================"
    echo "Running in-job acceptance suite against ${GATEWAY_LOCAL_URL} (no SSH tunnel needed)..."
    echo "Questions:  ${AMAREL_ACCEPTANCE_QUESTIONS}"
    echo "Output dir: ${AMAREL_ACCEPTANCE_OUTPUT_DIR}"
    echo "========================================================================"
    mkdir -p "${AMAREL_ACCEPTANCE_OUTPUT_DIR}"
    ACCEPTANCE_CMD=(
        python scripts/evaluation/run_v1_acceptance.py
        --base-url "${GATEWAY_LOCAL_URL}"
        --questions "${AMAREL_ACCEPTANCE_QUESTIONS}"
        --output-dir "${AMAREL_ACCEPTANCE_OUTPUT_DIR}"
        --max-p95-latency-ms "${AMAREL_ACCEPTANCE_MAX_P95_LATENCY_MS}"
        --max-p95-ttft-ms "${AMAREL_ACCEPTANCE_MAX_P95_TTFT_MS}"
        --include-full-answer
    )
    if [[ -n "${AMAREL_ACCEPTANCE_MAX_QUESTIONS}" ]]; then
        ACCEPTANCE_CMD+=(--max-questions "${AMAREL_ACCEPTANCE_MAX_QUESTIONS}")
    fi
    ACCEPTANCE_EXIT=0
    "${ACCEPTANCE_CMD[@]}" || ACCEPTANCE_EXIT=$?
    echo "In-job acceptance suite finished (exit code: ${ACCEPTANCE_EXIT}; artifacts under ${AMAREL_ACCEPTANCE_OUTPUT_DIR})."
fi

if [[ "${AMAREL_KEEPALIVE}" == "true" ]]; then
    echo "Keeping vLLM and the RAG gateway alive until Slurm timeout or scancel."
    wait "${GATEWAY_PID}"
else
    echo "AMAREL_KEEPALIVE=false; stopping services after automated smoke verification."
fi
