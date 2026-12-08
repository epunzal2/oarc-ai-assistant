#!/usr/bin/env bash
# Remove what the other scripts created.
#   bash 90_teardown.sh app   # delete the container app + environment + logs (stops compute costs)
#   bash 90_teardown.sh all   # delete the whole resource group, Foundry and registry included
source "$(dirname "$0")/common.sh"
case "${1:-}" in
  app)
    az containerapp delete -n "$AZ_APP" -g "$AZ_RG" --yes -o none 2>/dev/null || true
    az containerapp env delete -n "$AZ_ACA_ENV" -g "$AZ_RG" --yes -o none 2>/dev/null || true
    az monitor log-analytics workspace delete -g "$AZ_RG" -n "$AZ_LOG" --yes --force -o none 2>/dev/null || true
    echo "Container app, environment and log workspace deleted. Foundry and registry kept." ;;
  all)
    read -r -p "Delete resource group ${AZ_RG} and everything in it? Type the name to confirm: " answer
    [[ "$answer" == "$AZ_RG" ]] || { echo "Cancelled."; exit 1; }
    az group delete -n "$AZ_RG" --yes --no-wait
    echo "Deleting ${AZ_RG} in the background. A deleted Foundry resource is soft-deleted;"
    echo "purge it to reuse the same name: az cognitiveservices account purge -n ${AZ_FOUNDRY} -g ${AZ_RG} -l ${AZ_LOCATION}" ;;
  *) echo "usage: bash 90_teardown.sh app|all" >&2; exit 2 ;;
esac
