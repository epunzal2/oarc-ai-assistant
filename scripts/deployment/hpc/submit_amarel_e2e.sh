#!/usr/bin/env bash
#
# Run full-corpus offline preflight checks on the Amarel login node and submit
# the repeatable end-to-end vLLM + FastAPI gateway Slurm job.

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="${PROJECT_ROOT:-$(cd -- "${SCRIPT_DIR}/../../.." && pwd)}"

VLLM_MODEL="${VLLM_MODEL:-}"
FAISS_INDEX_PATH="${FAISS_INDEX_PATH:-${PROJECT_ROOT}/vector_index/full_corpus_20261013_v1}"
SLURM_PARTITION="${SLURM_PARTITION:-gpu}"
GPUS="${GPUS:-1}"
CPUS="${CPUS:-8}"
MEM="${MEM:-32G}"
TIME_LIMIT="${TIME_LIMIT:-04:00:00}"
VLLM_MAX_MODEL_LEN="${VLLM_MAX_MODEL_LEN:-8192}"
VLLM_HEALTH_TIMEOUT="${VLLM_HEALTH_TIMEOUT:-900}"
VLLM_PORT="${VLLM_PORT:-8000}"
RAG_GATEWAY_PORT="${RAG_GATEWAY_PORT:-8088}"
EMBEDDING_MODEL="${EMBEDDING_MODEL:-all-MiniLM-L6-v2}"
EMBEDDING_MODEL_REVISION="${EMBEDDING_MODEL_REVISION:-1110a243fdf4706b3f48f1d95db1a4f5529b4d41}"
KEEPALIVE="true"
KEEPALIVE_EXPLICIT=false
RUN_ACCEPTANCE="false"
ACCEPTANCE_QUESTIONS="${AMAREL_ACCEPTANCE_QUESTIONS:-${PROJECT_ROOT}/data/evaluation/acceptance/full_corpus_20261013/session_questions.jsonl}"
ACCEPTANCE_MAX_QUESTIONS="${AMAREL_ACCEPTANCE_MAX_QUESTIONS:-}"
ACCEPTANCE_OUTPUT_DIR="${AMAREL_ACCEPTANCE_OUTPUT_DIR:-${PROJECT_ROOT}/logs/amarel_acceptance}"
PREFLIGHT_ONLY=false
PREFETCH_EMBEDDINGS=false
SKIP_OFFLINE_EMBEDDING_CHECK=false

usage() {
    cat <<'EOF'
Usage: scripts/deployment/hpc/submit_amarel_e2e.sh --model <hf-model-dir> [options]

Validates the staged Hugging Face model directory, full-corpus FAISS manifest,
prompt scope, and offline embedding cache before submitting the combined
vLLM + FastAPI gateway Slurm job on gpu.

Required:
  --model <dir>               Staged Hugging Face-format model directory on Amarel
                              (must contain config.json; do not pass GGUF files)

Options:
  --index-dir <dir>           Full-corpus FAISS index directory
                              (default: <PROJECT_ROOT>/vector_index/full_corpus_20261013_v1)
  --partition <name>          Slurm partition (default: gpu)
  --gpus <count>              GPU count (default: 1)
  --cpus <count>              CPUs per task (default: 8)
  --mem <size>                Host RAM (default: 32G)
  --time <HH:MM:SS>           Slurm walltime (default: 04:00:00)
  --max-model-len <tokens>    vLLM max model length (default: 8192)
  --vllm-health-timeout <sec> Seconds to wait for vLLM startup (default: 900)
  --port <port>               FastAPI gateway port (default: 8088)
  --vllm-port <port>          Loopback vLLM port inside the job (default: 8000)
  --smoke-only                Run automated checks inside Slurm job then exit (KEEPALIVE=false)
  --run-acceptance            Run the full-corpus acceptance suite inside the Slurm compute job
                              against loopback 127.0.0.1 (no SSH tunnel needed); exits on completion
                              unless --keep-alive is also set
  --keep-alive                Keep vLLM + gateway running after --run-acceptance finishes
  --acceptance-questions <p>  JSONL question file for --run-acceptance
                              (default: data/evaluation/acceptance/full_corpus_20261013/session_questions.jsonl)
  --acceptance-max-questions <N>
                              Optional limit on number of questions for --run-acceptance
  --acceptance-output-dir <d> Output directory for in-job acceptance artifacts
                              (default: <PROJECT_ROOT>/logs/amarel_acceptance)
  --preflight-only            Run all preflight checks without submitting to Slurm
  --prefetch-embeddings       Download pinned MiniLM embedding revision into HF cache first
                              (run on login node with outbound access, then job runs offline)
  --skip-embedding-cache-check
                              Skip local HF embedding cache verification during preflight
  -h, --help                  Show this help message

Example:
  scripts/deployment/hpc/submit_amarel_e2e.sh \
    --model /scratch/$USER/deid-local/models/llm/Llama-3.1-8B-Instruct
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --model)
            VLLM_MODEL="$2"
            shift 2
            ;;
        --index-dir)
            FAISS_INDEX_PATH="$2"
            shift 2
            ;;
        --partition)
            SLURM_PARTITION="$2"
            shift 2
            ;;
        --gpus)
            GPUS="$2"
            shift 2
            ;;
        --cpus)
            CPUS="$2"
            shift 2
            ;;
        --mem)
            MEM="$2"
            shift 2
            ;;
        --time)
            TIME_LIMIT="$2"
            shift 2
            ;;
        --max-model-len)
            VLLM_MAX_MODEL_LEN="$2"
            shift 2
            ;;
        --vllm-health-timeout)
            VLLM_HEALTH_TIMEOUT="$2"
            shift 2
            ;;
        --port)
            RAG_GATEWAY_PORT="$2"
            shift 2
            ;;
        --vllm-port)
            VLLM_PORT="$2"
            shift 2
            ;;
        --smoke-only)
            KEEPALIVE="false"
            KEEPALIVE_EXPLICIT=true
            shift
            ;;
        --run-acceptance)
            RUN_ACCEPTANCE="true"
            if [[ "${KEEPALIVE_EXPLICIT}" != "true" ]]; then
                KEEPALIVE="false"
            fi
            shift
            ;;
        --keep-alive)
            KEEPALIVE="true"
            KEEPALIVE_EXPLICIT=true
            shift
            ;;
        --acceptance-questions)
            ACCEPTANCE_QUESTIONS="$2"
            shift 2
            ;;
        --acceptance-max-questions)
            ACCEPTANCE_MAX_QUESTIONS="$2"
            shift 2
            ;;
        --acceptance-output-dir)
            ACCEPTANCE_OUTPUT_DIR="$2"
            shift 2
            ;;
        --preflight-only)
            PREFLIGHT_ONLY=true
            shift
            ;;
        --prefetch-embeddings)
            PREFETCH_EMBEDDINGS=true
            shift
            ;;
        --skip-embedding-cache-check)
            SKIP_OFFLINE_EMBEDDING_CHECK=true
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "Error: unknown argument '$1'" >&2
            usage >&2
            exit 1
            ;;
    esac
done

if [[ -z "${VLLM_MODEL}" ]]; then
    echo "Error: --model <hf-model-dir> (or VLLM_MODEL) is required." >&2
    usage >&2
    exit 1
fi

cd "${PROJECT_ROOT}"
mkdir -p logs runtime/amarel-e2e

source "${PROJECT_ROOT}/scripts/common/activate_project_env.sh"

export PROJECT_ROOT
export PYTHONPATH="${PROJECT_ROOT}:${PYTHONPATH:-}"
export VLLM_MODEL
export VLLM_PORT
export VLLM_MAX_MODEL_LEN
export VLLM_HEALTH_TIMEOUT
export VLLM_TEMPERATURE="${VLLM_TEMPERATURE:-0}"
export VLLM_MAX_TOKENS="${VLLM_MAX_TOKENS:-768}"
export VLLM_TENSOR_PARALLEL="${VLLM_TENSOR_PARALLEL:-${GPUS}}"
export RAG_GATEWAY_LLM_PROVIDER="vllm"
export RAG_GATEWAY_VECTOR_STORE="faiss"
export RAG_GATEWAY_PORT
export RAG_CORPUS_PROFILE="full-corpus"
export RAG_RETRIEVAL_MODE="${RAG_RETRIEVAL_MODE:-hybrid}"
export RAG_FINAL_TOP_K="${RAG_FINAL_TOP_K:-6}"
export RAG_MAX_CONTEXT_TOKENS="${RAG_MAX_CONTEXT_TOKENS:-4000}"
export RAG_MAX_CONTEXT_CHARS="${RAG_MAX_CONTEXT_CHARS:-16000}"
export FAISS_INDEX_PATH
export SERVICE_NOW_DATA_PATH="/dev/null"
export EMBEDDING_MODEL
export EMBEDDING_MODEL_REVISION
export EMBEDDING_DEVICE="${EMBEDDING_DEVICE:-cpu}"
export RAG_PROMPT_VARIANT="citation-strict-refusal"
export RAG_UI_ATTACHMENTS_ENABLED="false"
export RAG_UI_DIAGNOSTICS_ENABLED="false"
export MLFLOW_ENABLED="false"
export TELEMETRY_ENABLED="false"
export GIT_PYTHON_REFRESH="quiet"
export HF_HUB_OFFLINE="1"
export TRANSFORMERS_OFFLINE="1"
export AMAREL_KEEPALIVE="${KEEPALIVE}"
export AMAREL_RUN_ACCEPTANCE="${RUN_ACCEPTANCE}"
export AMAREL_ACCEPTANCE_QUESTIONS="${ACCEPTANCE_QUESTIONS}"
export AMAREL_ACCEPTANCE_MAX_QUESTIONS="${ACCEPTANCE_MAX_QUESTIONS}"
export AMAREL_ACCEPTANCE_OUTPUT_DIR="${ACCEPTANCE_OUTPUT_DIR}"

if [[ "${PREFETCH_EMBEDDINGS}" == "true" ]]; then
    echo "Prefetching pinned embedding revision (${EMBEDDING_MODEL} @ ${EMBEDDING_MODEL_REVISION})..."
    HF_HUB_OFFLINE=0 TRANSFORMERS_OFFLINE=0 python - <<'PY'
import os
from huggingface_hub import snapshot_download

model = os.environ["EMBEDDING_MODEL"]
repo_id = model if "/" in model else f"sentence-transformers/{model}"
revision = os.environ["EMBEDDING_MODEL_REVISION"]
path = snapshot_download(
    repo_id=repo_id,
    revision=revision,
    ignore_patterns=["onnx/*", "openvino/*", "*.h5", "*.ot", "*.msgpack"],
)
print(f"Cached embedding snapshot at: {path}")
PY
fi

echo "== Amarel Full-Corpus Preflight =="
SKIP_OFFLINE_EMBEDDING_CHECK="${SKIP_OFFLINE_EMBEDDING_CHECK}" python - <<'PY'
import os
from pathlib import Path

from src.rag.knowledge_profile import validate_index_manifest
from src.rag.prompting import rag_prompt_template

model_dir = Path(os.environ["VLLM_MODEL"])
if not model_dir.is_dir() or not (model_dir / "config.json").is_file():
    raise SystemExit(
        f"ERROR: VLLM_MODEL must be a staged HF-format model directory with config.json: {model_dir}"
    )

index_dir = Path(os.environ["FAISS_INDEX_PATH"])
manifest = validate_index_manifest(
    index_dir,
    os.environ["EMBEDDING_MODEL"],
    profile="full-corpus",
)
for source in manifest.get("sources", []):
    path = str(source.get("path", "")).lower()
    if "servicenow" in path:
        raise SystemExit(f"ERROR: prohibited source found in manifest: {path}")

prompt = rag_prompt_template(os.environ["RAG_PROMPT_VARIANT"])
if "Answer from the saved corpus only." not in prompt or "saved Google Sites guide" in prompt:
    raise SystemExit("ERROR: prompt template does not match full-corpus scope")

max_model_len = int(os.environ["VLLM_MAX_MODEL_LEN"])
if max_model_len < 4096:
    raise SystemExit(f"ERROR: VLLM_MAX_MODEL_LEN ({max_model_len}) is too small for full-corpus")

if os.environ.get("SKIP_OFFLINE_EMBEDDING_CHECK") != "true":
    from huggingface_hub import snapshot_download

    emb = os.environ["EMBEDDING_MODEL"]
    repo_id = emb if "/" in emb else f"sentence-transformers/{emb}"
    rev = os.environ["EMBEDDING_MODEL_REVISION"]
    try:
        cache_path = snapshot_download(repo_id=repo_id, revision=rev, local_files_only=True)
    except Exception as exc:
        raise SystemExit(
            f"ERROR: pinned embedding model {repo_id}@{rev} is not cached offline.\n"
            "Re-run with --prefetch-embeddings on the Amarel login node once.\n"
            f"Details: {exc}"
        ) from exc
    print(f"Embedding cache: {cache_path}")

print(f"Model dir:       {model_dir}")
print(f"Profile:         {manifest['profile']}")
print(f"Sources:         {len(manifest['sources'])}  Chunks: {manifest['chunk_count']}")
print(f"Index version:   {manifest['index_version']}")
print(f"Max model len:   {max_model_len}")
print(f"Retrieval mode:  {os.environ['RAG_RETRIEVAL_MODE']} (top_k={os.environ['RAG_FINAL_TOP_K']})")
PY

if [[ "${PREFLIGHT_ONLY}" == "true" ]]; then
    echo "Preflight passed (--preflight-only; no Slurm job submitted)."
    exit 0
fi

if ! command -v sbatch >/dev/null 2>&1; then
    echo "Error: sbatch not found on PATH. Run this script on an Amarel login node." >&2
    exit 1
fi

echo
echo "Submitting Amarel full-corpus E2E job..."
sbatch \
    --partition="${SLURM_PARTITION}" \
    --gres="gpu:${GPUS}" \
    --cpus-per-task="${CPUS}" \
    --mem="${MEM}" \
    --time="${TIME_LIMIT}" \
    --export=ALL \
    "${SCRIPT_DIR}/run_amarel_full_corpus.sbatch"
