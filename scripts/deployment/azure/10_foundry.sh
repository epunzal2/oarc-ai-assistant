#!/usr/bin/env bash
# Stage 1: create the resource group, one Microsoft Foundry resource and the model deployments.
# A deployment costs nothing until it is called (pay per token).
source "$(dirname "$0")/common.sh"

log "Resource group ${AZ_RG} (${AZ_LOCATION})"
az group create -n "$AZ_RG" -l "$AZ_LOCATION" -o none

if az cognitiveservices account show -n "$AZ_FOUNDRY" -g "$AZ_RG" -o none 2>/dev/null; then
  log "Foundry resource ${AZ_FOUNDRY} already exists"
else
  log "Creating Foundry resource ${AZ_FOUNDRY} (kind AIServices)"
  az cognitiveservices account create -n "$AZ_FOUNDRY" -g "$AZ_RG" -l "$AZ_LOCATION" \
    --kind AIServices --sku S0 --custom-domain "$AZ_FOUNDRY" --yes -o none
fi

for pair in $AZ_MODELS; do
  name="${pair%%:*}"; version="${pair#*:}"
  if az cognitiveservices account deployment show -n "$AZ_FOUNDRY" -g "$AZ_RG" \
      --deployment-name "$name" -o none 2>/dev/null; then
    log "Deployment ${name} already exists"
    continue
  fi
  log "Deploying ${name} ${version} (${AZ_DEPLOY_SKU}, ${AZ_MODEL_CAPACITY}K tokens/min)"
  az cognitiveservices account deployment create -n "$AZ_FOUNDRY" -g "$AZ_RG" \
    --deployment-name "$name" --model-name "$name" --model-version "$version" \
    --model-format OpenAI --sku-name "$AZ_DEPLOY_SKU" --sku-capacity "$AZ_MODEL_CAPACITY" -o none
done

log "Deployments"
az cognitiveservices account deployment list -n "$AZ_FOUNDRY" -g "$AZ_RG" \
  --query "[].{deployment:name, model:properties.model.name, version:properties.model.version, sku:sku.name, ktpm:sku.capacity}" -o table
printf '\nOpenAI-compatible base URL: %s\n' "$(foundry_base_url)"
echo "Next: bash 20_smoke.sh"
