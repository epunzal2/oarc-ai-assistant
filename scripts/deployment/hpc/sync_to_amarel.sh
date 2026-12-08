#!/usr/bin/env bash
#
# Safely sync the code, configs, built chat UI, and (by default) the pinned
# full-corpus FAISS index from a laptop checkout to Amarel over rsync/SSH.
#
# Security & corpus boundary:
#   - Uses an explicit allowlist of top-level paths and excludes docs/servicenow/,
#     .env files, credentials, local caches, logs, scratch, and raw models.
#   - Intended to be executed by the human operator after VPN login.

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="${PROJECT_ROOT:-$(cd -- "${SCRIPT_DIR}/../../.." && pwd)}"

HOST="${AMAREL_HOST:-}"
DEST="${AMAREL_DEST:-}"
INDEX_REL="${AMAREL_INDEX_REL:-vector_index/full_corpus_20261013_v1}"
INCLUDE_INDEX=true
DRY_RUN=false
PRINT_ONLY=false
DELETE_CODE=false

usage() {
    cat <<'EOF'
Usage: scripts/deployment/hpc/sync_to_amarel.sh --host <user@amarel-host> [options]

Syncs the allowlisted repo code, scripts, configs, built UI static assets, and
the trusted full-corpus FAISS index to Amarel while excluding docs/servicenow/,
.env files, local models, logs, and scratch artifacts.

Required:
  --host <target>        SSH target (e.g., ep523@amarel-new) or set AMAREL_HOST

Options:
  --dest <remote-dir>    Remote project directory
                         (default: /scratch/<user>/oarc-ai-assistant inferred from --host,
                          or AMAREL_DEST)
  --index-dir <relpath>  FAISS index directory to sync
                         (default: vector_index/full_corpus_20261013_v1)
  --code-only            Skip syncing the FAISS index (fast code-only iteration)
  --delete               Pass --delete for code/config subtrees (never deletes remote
                         .venv, logs, runtime, vector_index, or .env)
  --dry-run              Run rsync with --dry-run against the remote host (requires VPN/SSH)
  --print-only           Validate local paths and print exact commands offline (no SSH/rsync)
  -h, --help             Show this help message

Examples:
  # Inspect exact transfer commands completely offline
  scripts/deployment/hpc/sync_to_amarel.sh --host ep523@amarel-new --print-only

  # Preview first sync against Amarel (code + full-corpus index)
  scripts/deployment/hpc/sync_to_amarel.sh --host ep523@amarel-new --dry-run

  # Execute sync (code + full-corpus index)
  scripts/deployment/hpc/sync_to_amarel.sh --host ep523@amarel-new

  # Fast code-only resync after editing Python/scripts
  scripts/deployment/hpc/sync_to_amarel.sh --host ep523@amarel-new --code-only
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --host)
            HOST="$2"
            shift 2
            ;;
        --dest)
            DEST="$2"
            shift 2
            ;;
        --index-dir)
            INDEX_REL="$2"
            shift 2
            ;;
        --code-only)
            INCLUDE_INDEX=false
            shift
            ;;
        --delete)
            DELETE_CODE=true
            shift
            ;;
        --dry-run)
            DRY_RUN=true
            shift
            ;;
        --print-only)
            PRINT_ONLY=true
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

if [[ -z "${HOST}" ]]; then
    echo "Error: --host <user@amarel-host> (or AMAREL_HOST) is required." >&2
    usage >&2
    exit 1
fi

if [[ -z "${DEST}" ]]; then
    if [[ "${HOST}" == *"@"* ]]; then
        REMOTE_USER="${HOST%%@*}"
    else
        REMOTE_USER="${USER}"
    fi
    DEST="/scratch/${REMOTE_USER}/oarc-ai-assistant"
fi

if [[ "${INDEX_REL}" == *"servicenow"* || "${INDEX_REL}" == *".."* ]]; then
    echo "Error: invalid --index-dir '${INDEX_REL}'" >&2
    exit 1
fi

if [[ "${INCLUDE_INDEX}" == "true" ]]; then
    INDEX_PATH="${PROJECT_ROOT}/${INDEX_REL}"
    if [[ ! -f "${INDEX_PATH}/knowledge_manifest.json" || ! -f "${INDEX_PATH}/index.faiss" || ! -f "${INDEX_PATH}/index.pkl" ]]; then
        echo "Error: expected FAISS index artifacts under ${INDEX_PATH}." >&2
        exit 1
    fi
fi

# Strict allowlist of paths required to set up .venv, run the FastAPI gateway + /ui,
# run the Amarel snapshot collector, and execute evaluation/acceptance checks.
CODE_PATHS=(
    "pyproject.toml"
    "uv.lock"
    ".python-version"
    "requirements.txt"
    "requirements_hpc.txt"
    "constraints_hpc.txt"
    "README.md"
    "src/"
    "scripts/"
    "configs/"
    "data/evaluation/acceptance/"
)

RSYNC_COMMON=(
    -az
    --human-readable
    --itemize-changes
    --exclude ".DS_Store"
    --exclude "__pycache__/"
    --exclude "*.pyc"
    --exclude ".pytest_cache/"
    --exclude ".ruff_cache/"
    --exclude ".env"
    --exclude ".env.*"
    --exclude "azure.env"
    --exclude "servicenow/"
    --exclude "*servicenow*"
    --exclude "node_modules/"
    --exclude "src/rag/ui_app/"
)

if [[ "${DRY_RUN}" == "true" ]]; then
    RSYNC_COMMON+=(--dry-run)
fi

RSYNC_CODE_ARGS=("${RSYNC_COMMON[@]}" --relative)
if [[ "${DELETE_CODE}" == "true" ]]; then
    RSYNC_CODE_ARGS+=(--delete)
fi

echo "== Amarel Safe Sync =="
echo "Source root:   ${PROJECT_ROOT}"
echo "Remote target: ${HOST}:${DEST}"
echo "Include index: ${INCLUDE_INDEX} (${INDEX_REL})"
echo "Dry run:       ${DRY_RUN}"
echo

# Guard: verify none of the allowlisted roots reference prohibited paths.
for rel in "${CODE_PATHS[@]}"; do
    if [[ "${rel}" == *"servicenow"* ]]; then
        echo "Error: prohibited path in allowlist: ${rel}" >&2
        exit 1
    fi
    if [[ ! -e "${PROJECT_ROOT}/${rel}" ]]; then
        echo "Error: missing required path: ${PROJECT_ROOT}/${rel}" >&2
        exit 1
    fi
done

if [[ "${PRINT_ONLY}" == "true" ]]; then
    echo "[print-only] Commands that would run:"
    echo "  ssh ${HOST} \"mkdir -p '${DEST}' '${DEST}/${INDEX_REL}' '${DEST}/logs' '${DEST}/runtime'\""
    printf "  rsync"
    printf " %q" "${RSYNC_CODE_ARGS[@]}" "${CODE_PATHS[@]}" "${HOST}:${DEST}/"
    echo
    if [[ "${INCLUDE_INDEX}" == "true" ]]; then
        printf "  rsync"
        printf " %q" "${RSYNC_COMMON[@]}" "${PROJECT_ROOT}/${INDEX_REL}/" "${HOST}:${DEST}/${INDEX_REL}/"
        echo
    fi
    exit 0
fi

if [[ "${DRY_RUN}" == "true" ]]; then
    echo "[dry-run] Would ensure remote directories exist:"
    echo "  ssh ${HOST} \"mkdir -p '${DEST}' '${DEST}/${INDEX_REL}' '${DEST}/logs' '${DEST}/runtime'\""
else
    ssh "${HOST}" "mkdir -p '${DEST}' '${DEST}/${INDEX_REL}' '${DEST}/logs' '${DEST}/runtime'"
fi

echo "Syncing allowlisted code, scripts, configs, and built UI assets..."
(
    cd "${PROJECT_ROOT}"
    rsync "${RSYNC_CODE_ARGS[@]}" "${CODE_PATHS[@]}" "${HOST}:${DEST}/"
)

if [[ "${INCLUDE_INDEX}" == "true" ]]; then
    echo
    echo "Syncing trusted FAISS index (${INDEX_REL})..."
    rsync "${RSYNC_COMMON[@]}" \
        "${PROJECT_ROOT}/${INDEX_REL}/" \
        "${HOST}:${DEST}/${INDEX_REL}/"
fi

echo
if [[ "${DRY_RUN}" == "true" ]]; then
    echo "Dry run complete. Re-run without --dry-run to transfer."
else
    echo "Sync complete."
    echo "Next on Amarel:"
    echo "  cd ${DEST}"
    echo "  scripts/deployment/hpc/submit_amarel_e2e.sh --model /path/to/hf-model-dir --preflight-only"
fi
