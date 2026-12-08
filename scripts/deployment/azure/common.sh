#!/usr/bin/env bash
# Shared helpers for the Azure scripts. Source it; do not run it.
set -euo pipefail

AZ_SCRIPTS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$AZ_SCRIPTS_DIR/../../.." && pwd)"
ENV_FILE="${AZURE_ENV_FILE:-$AZ_SCRIPTS_DIR/azure.env}"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "Missing $ENV_FILE. Copy azure.env.example to azure.env and fill it in." >&2
  exit 1
fi
set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a

if [[ "${AZ_FOUNDRY:-}" == *CHANGE* || "${AZ_ACR:-}" == *CHANGE* ]]; then
  echo "Set unique AZ_FOUNDRY and AZ_ACR names in $ENV_FILE first." >&2
  exit 1
fi

export AZURE_EXTENSION_USE_DYNAMIC_INSTALL=yes_without_prompt
export AZURE_CORE_ONLY_SHOW_ERRORS=true

command -v az >/dev/null || { echo "Azure CLI (az) not found. macOS: brew install azure-cli" >&2; exit 1; }
az account show >/dev/null 2>&1 || { echo "Run 'az login' first." >&2; exit 1; }
az account set --subscription "$AZ_SUBSCRIPTION"

log() { printf '\n==> %s\n' "$*"; }

# OpenAI-compatible base URL for the Foundry resource, e.g. https://name.openai.azure.com/openai
foundry_base_url() {
  local endpoint
  endpoint="$(az cognitiveservices account show -n "$AZ_FOUNDRY" -g "$AZ_RG" \
    --query 'properties.endpoints."OpenAI Language Model Instance API"' -o tsv 2>/dev/null || true)"
  [[ -n "$endpoint" ]] || endpoint="https://${AZ_FOUNDRY}.openai.azure.com/"
  printf '%s/openai' "${endpoint%/}"
}

# Credential for Foundry calls. Printed only into variables, never logged.
foundry_credential() {
  if [[ "${FOUNDRY_AUTH_MODE:-api-key}" == "bearer" ]]; then
    az account get-access-token --resource https://cognitiveservices.azure.com \
      --query accessToken -o tsv
  else
    az cognitiveservices account keys list -n "$AZ_FOUNDRY" -g "$AZ_RG" --query key1 -o tsv
  fi
}

model_names() {
  local pair
  for pair in $AZ_MODELS; do printf '%s\n' "${pair%%:*}"; done
}
