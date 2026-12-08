#!/usr/bin/env bash
# Stage 2b: run the image on Azure Container Apps, reachable only from your IP address.
# Uses the registry admin login and the Foundry key as app secrets: no role assignments.
source "$(dirname "$0")/common.sh"
cd "$REPO_ROOT"

TAG="${IMAGE_TAG:-$(cat build/azure-image-tag.txt 2>/dev/null || true)}"
[[ -n "$TAG" ]] || { echo "No image tag; run 40_build_image.sh first or set IMAGE_TAG." >&2; exit 1; }
IMAGE="${AZ_ACR}.azurecr.io/${IMAGE_NAME}:${TAG}"
IP="${AZ_ALLOWED_IP:-}"
if [[ -z "$IP" ]]; then IP="$(curl -fsS https://api.ipify.org)/32"; fi
[[ "$IP" == */* ]] || IP="${IP}/32"

if [[ "${FOUNDRY_AUTH_MODE:-api-key}" == "bearer" ]]; then
  echo "The hosted app needs a long-lived credential; bearer tokens expire in about an hour." >&2
  echo "Use FOUNDRY_AUTH_MODE=api-key for the app, or keep using the local gateway." >&2
  exit 1
fi

log "Log Analytics workspace ${AZ_LOG} (daily cap ${AZ_LOG_DAILY_CAP_GB} GB)"
if ! az monitor log-analytics workspace show -g "$AZ_RG" -n "$AZ_LOG" -o none 2>/dev/null; then
  az monitor log-analytics workspace create -g "$AZ_RG" -n "$AZ_LOG" -l "$AZ_LOCATION" \
    --quota "$AZ_LOG_DAILY_CAP_GB" -o none
fi
LOG_ID="$(az monitor log-analytics workspace show -g "$AZ_RG" -n "$AZ_LOG" --query customerId -o tsv)"
LOG_KEY="$(az monitor log-analytics workspace get-shared-keys -g "$AZ_RG" -n "$AZ_LOG" --query primarySharedKey -o tsv)"

log "Container Apps environment ${AZ_ACA_ENV}"
if ! az containerapp env show -n "$AZ_ACA_ENV" -g "$AZ_RG" -o none 2>/dev/null; then
  az containerapp env create -n "$AZ_ACA_ENV" -g "$AZ_RG" -l "$AZ_LOCATION" \
    --logs-workspace-id "$LOG_ID" --logs-workspace-key "$LOG_KEY" -o none
fi
unset LOG_KEY

ACR_USER="$(az acr credential show -n "$AZ_ACR" --query username -o tsv)"
ACR_PASS="$(az acr credential show -n "$AZ_ACR" --query 'passwords[0].value' -o tsv)"
FOUNDRY_KEY="$(foundry_credential)"
ENV_VARS=(
  RAG_GATEWAY_LLM_PROVIDER=azure_foundry
  "FOUNDRY_BASE_URL=$(foundry_base_url)"
  "FOUNDRY_MODEL=${AZ_APP_MODEL}"
  FOUNDRY_API_KEY=secretref:foundry-key
  FOUNDRY_AUTH_MODE=api-key
  "FOUNDRY_REASONING_EFFORT=${FOUNDRY_REASONING_EFFORT:-low}"
  "FOUNDRY_MAX_OUTPUT_TOKENS=${FOUNDRY_MAX_OUTPUT_TOKENS:-2048}"
  RAG_UI_ATTACHMENTS_ENABLED=false
)

if az containerapp show -n "$AZ_APP" -g "$AZ_RG" -o none 2>/dev/null; then
  log "Updating ${AZ_APP} to ${IMAGE}"
  az containerapp secret set -n "$AZ_APP" -g "$AZ_RG" --secrets "foundry-key=${FOUNDRY_KEY}" -o none
  az containerapp registry set -n "$AZ_APP" -g "$AZ_RG" --server "${AZ_ACR}.azurecr.io" \
    --username "$ACR_USER" --password "$ACR_PASS" -o none
  az containerapp update -n "$AZ_APP" -g "$AZ_RG" --image "$IMAGE" \
    --min-replicas "$AZ_MIN_REPLICAS" --max-replicas 1 --set-env-vars "${ENV_VARS[@]}" -o none
else
  log "Creating ${AZ_APP} from ${IMAGE}"
  az containerapp create -n "$AZ_APP" -g "$AZ_RG" --environment "$AZ_ACA_ENV" --image "$IMAGE" \
    --registry-server "${AZ_ACR}.azurecr.io" --registry-username "$ACR_USER" --registry-password "$ACR_PASS" \
    --ingress external --target-port 8088 --cpu 1.0 --memory 2.0Gi \
    --min-replicas "$AZ_MIN_REPLICAS" --max-replicas 1 \
    --secrets "foundry-key=${FOUNDRY_KEY}" --env-vars "${ENV_VARS[@]}" -o none
fi
unset ACR_PASS FOUNDRY_KEY

log "Restricting ingress to ${IP}"
az containerapp ingress access-restriction set -n "$AZ_APP" -g "$AZ_RG" \
  --rule-name operator --ip-address "$IP" --action Allow -o none

FQDN="$(az containerapp show -n "$AZ_APP" -g "$AZ_RG" --query properties.configuration.ingress.fqdn -o tsv)"
echo
echo "App: https://${FQDN}/ui   (health: https://${FQDN}/health)"
echo "Only ${IP} can reach it. If your IP changes, rerun this script or set AZ_ALLOWED_IP."
if [[ "$AZ_MIN_REPLICAS" == "0" ]]; then echo "Scale-to-zero is on: the first request after idle takes 30-60 s."; fi
