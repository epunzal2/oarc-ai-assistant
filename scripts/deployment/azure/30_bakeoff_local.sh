#!/usr/bin/env bash
# Stage 1 bake-off: run the local gateway against each Foundry deployment and score it with
# the existing acceptance harness. Runs on your laptop; only benchmark questions are sent.
#
#   bash 30_bakeoff_local.sh rejects            # the 3 September rejects, every model
#   bash 30_bakeoff_local.sh full                # the 130-question suite, every model
#   bash 30_bakeoff_local.sh both gpt-5.6-luna   # rejects then full, one model
source "$(dirname "$0")/common.sh"
MODE="${1:-rejects}"; shift || true
# macOS ships bash 3.2: no mapfile, so build the list portably.
if [[ $# -gt 0 ]]; then MODELS=("$@"); else MODELS=($(model_names)); fi
case "$MODE" in rejects|full|both) ;; *) echo "mode must be rejects, full or both" >&2; exit 2;; esac

cd "$REPO_ROOT"
PY="${PYTHON:-$REPO_ROOT/.venv/bin/python}"
[[ -x "$PY" ]] || { echo "Python venv not found at $PY (run: uv sync)" >&2; exit 1; }
[[ -f "$BAKEOFF_INDEX/knowledge_manifest.json" ]] || { echo "Index not found: $BAKEOFF_INDEX" >&2; exit 1; }

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
RUN_DIR="logs/azure_bakeoff/${STAMP}"
mkdir -p "$RUN_DIR"
BASE="$(foundry_base_url)"
URL="http://127.0.0.1:${BAKEOFF_PORT}"
GATEWAY_PID=""
stop_gateway() {
  if [[ -n "$GATEWAY_PID" ]]; then
    { kill "$GATEWAY_PID"; wait "$GATEWAY_PID"; } 2>/dev/null || true
  fi
  GATEWAY_PID=""
}
trap stop_gateway EXIT

run_acceptance() {  # $1 model, $2 label, rest: extra args
  local model="$1" label="$2"; shift 2
  "$PY" scripts/evaluation/run_v1_acceptance.py \
    --base-url "${URL}/v1/chat/completions" \
    --questions "$BAKEOFF_QUESTIONS" \
    --output-dir "logs/rag_v1_acceptance/azure/${model}/${label}" \
    --timeout 180 --include-full-answer "$@" \
    || echo "  (acceptance reported failures for ${model} ${label}; see its report.md)"
}

for model in "${MODELS[@]}"; do
  log "Gateway for ${model}"
  FOUNDRY_API_KEY="$(foundry_credential)"   # fetched per model; bearer tokens last about an hour
  env RAG_GATEWAY_LLM_PROVIDER=azure_foundry \
      FOUNDRY_BASE_URL="$BASE" FOUNDRY_MODEL="$model" FOUNDRY_API_KEY="$FOUNDRY_API_KEY" \
      FOUNDRY_AUTH_MODE="${FOUNDRY_AUTH_MODE:-api-key}" \
      FOUNDRY_REASONING_EFFORT="${FOUNDRY_REASONING_EFFORT:-low}" \
      FOUNDRY_MAX_OUTPUT_TOKENS="${FOUNDRY_MAX_OUTPUT_TOKENS:-2048}" \
      RAG_GATEWAY_VECTOR_STORE=faiss FAISS_INDEX_PATH="$BAKEOFF_INDEX" \
      RAG_CORPUS_PROFILE=full-corpus RAG_PROMPT_VARIANT=citation-strict-refusal \
      EMBEDDING_DEVICE=cpu EMBEDDING_MODEL_REVISION=1110a243fdf4706b3f48f1d95db1a4f5529b4d41 \
      HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 MLFLOW_ENABLED=false TELEMETRY_ENABLED=false \
      RAG_UI_ATTACHMENTS_ENABLED=false \
    "$PY" -m uvicorn src.rag.api:app --host 127.0.0.1 --port "$BAKEOFF_PORT" \
    >"$RUN_DIR/${model}-gateway.log" 2>&1 &
  GATEWAY_PID=$!
  unset FOUNDRY_API_KEY
  for _ in $(seq 1 60); do curl -fs "${URL}/health" >/dev/null 2>&1 && break; sleep 2; done
  curl -fs "${URL}/health" >/dev/null || { echo "Gateway did not start; see $RUN_DIR/${model}-gateway.log" >&2; exit 1; }

  if [[ "$MODE" == rejects || "$MODE" == both ]]; then
    log "${model}: the 3 September rejects"
    ids=(); for id in $BAKEOFF_REJECT_IDS; do ids+=(--question-id "$id"); done
    run_acceptance "$model" rejects "${ids[@]}"
  fi
  if [[ "$MODE" == full || "$MODE" == both ]]; then
    log "${model}: full suite ($(wc -l <"$BAKEOFF_QUESTIONS" | tr -d ' ') questions)"
    run_acceptance "$model" full
  fi
  stop_gateway
done

log "Done. Gateway logs: ${RUN_DIR}/  Reports: logs/rag_v1_acceptance/azure/<model>/<rejects|full>/<timestamp>/report.md"
echo "Compare two runs: $PY scripts/evaluation/run_v1_acceptance.py --compare-runs <run-a> <run-b>"
