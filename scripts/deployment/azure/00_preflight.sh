#!/usr/bin/env bash
# Read-only readiness check for the OARC Sandbox subscription.
#   bash 00_preflight.sh            # check only
#   bash 00_preflight.sh --register # also register missing resource providers (Contributor can)
source "$(dirname "$0")/common.sh"
REGISTER=false; [[ "${1:-}" == "--register" ]] && REGISTER=true

log "Subscription"
az account show --query "{subscription:name, user:user.name, tenantId:tenantId}" -o table
SUB_ID="$(az account show --query id -o tsv)"
az rest --method get --url "https://management.azure.com/subscriptions/${SUB_ID}?api-version=2022-12-01" \
  --query "subscriptionPolicies.{offer:quotaId, spendingLimit:spendingLimit}" -o table

log "Your role assignments on this subscription (need Contributor at subscription scope)"
az role assignment list --assignee "$(az ad signed-in-user show --query id -o tsv 2>/dev/null)" \
  --scope "/subscriptions/${SUB_ID}" --include-inherited --include-groups \
  --query "[].{role:roleDefinitionName, scope:scope}" -o table 2>/dev/null \
  || echo "(could not list; check portal: Access control (IAM) > View my access)"

log "Resource providers"
for ns in Microsoft.CognitiveServices Microsoft.ContainerRegistry Microsoft.App Microsoft.OperationalInsights; do
  state="$(az provider show -n "$ns" --query registrationState -o tsv 2>/dev/null || echo unknown)"
  printf '%-32s %s\n' "$ns" "$state"
  if [[ "$state" == "NotRegistered" && "$REGISTER" == true ]]; then
    az provider register -n "$ns" --wait && echo "  registered $ns"
  fi
done

log "Policy assignments that could block resources (allowed types/locations, local auth)"
az policy assignment list --disable-scope-strict-match \
  --query "[].{policy:displayName, enforcement:enforcementMode}" -o table

log "Requested models in ${AZ_LOCATION} (need ${AZ_DEPLOY_SKU})"
for pair in $AZ_MODELS; do
  name="${pair%%:*}"; version="${pair#*:}"
  skus="$(az cognitiveservices model list -l "$AZ_LOCATION" \
    --query "[?model.name=='${name}' && model.version=='${version}'].model.skus[].name" -o tsv 2>/dev/null | sort -u | tr '\n' ' ')"
  printf '%-16s %-11s %s\n' "$name" "$version" "${skus:-NOT FOUND in this region}"
done

log "Your quota for those models in ${AZ_LOCATION} (limit 0 = request quota in the Foundry portal)"
az cognitiveservices usage list -l "$AZ_LOCATION" \
  --query "[?contains(name.value,'gpt-5.6')].{quota:name.value, used:currentValue, limit:limit}" -o table 2>/dev/null \
  || echo "(usage list unavailable)"

log "Existing resource groups"
az group list --query "[].{group:name, location:location}" -o table
printf '\nDone. Nothing was created%s.\n' "$([[ $REGISTER == true ]] && echo ' (providers may have been registered)')"
