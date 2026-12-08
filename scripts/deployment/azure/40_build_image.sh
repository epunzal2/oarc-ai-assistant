#!/usr/bin/env bash
# Stage 2a: stage an allowlisted build context and build the image in Azure Container Registry.
# No local Docker needed: `az acr build` uploads the staged folder and builds in the cloud.
source "$(dirname "$0")/common.sh"
cd "$REPO_ROOT"

TAG="${IMAGE_TAG:-$(date -u +%Y%m%d-%H%M)}"
CTX="build/azure-context"
[[ -f "$IMAGE_INDEX/knowledge_manifest.json" ]] || { echo "Index not found: $IMAGE_INDEX" >&2; exit 1; }

log "Staging allowlisted build context in ${CTX}"
rm -rf "$CTX"; mkdir -p "$CTX/docs" "$CTX/vector_index"
cp Dockerfile.azure "$CTX/Dockerfile"
cp pyproject.toml uv.lock README.md LICENSE "$CTX/"
rsync -a --exclude '__pycache__' --exclude '*.pyc' --exclude 'ui_app/' --exclude '*.egg-info' src/ "$CTX/src/"
rsync -a configs/ "$CTX/configs/"
rsync -a docs/google_sites_guide/ "$CTX/docs/google_sites_guide/"
rsync -a "$IMAGE_INDEX/" "$CTX/vector_index/active/"

# Fail closed if anything restricted or secret slipped in.
if find "$CTX" -ipath '*servicenow*' -o -name '.env' -o -name '*.env' -o -name 'azure.env' | grep -q .; then
  echo "Refusing to build: restricted or secret files found in ${CTX}:" >&2
  find "$CTX" -ipath '*servicenow*' -o -name '.env' -o -name '*.env' >&2
  exit 1
fi
du -sh "$CTX" | awk '{print "Context size: " $1}'
(cd "$CTX" && find . -type f | sort) > build/azure-context.manifest.txt
echo "File list: build/azure-context.manifest.txt ($(wc -l < build/azure-context.manifest.txt | tr -d ' ') files)"

if az acr show -n "$AZ_ACR" -g "$AZ_RG" -o none 2>/dev/null; then
  log "Registry ${AZ_ACR} exists"
else
  log "Creating registry ${AZ_ACR} (Basic, admin user on: no role assignment needed)"
  az acr create -n "$AZ_ACR" -g "$AZ_RG" -l "$AZ_LOCATION" --sku Basic --admin-enabled true -o none
fi
az acr update -n "$AZ_ACR" --admin-enabled true -o none

log "Building ${IMAGE_NAME}:${TAG} in ACR (takes several minutes: CPU torch + model download)"
az acr build -r "$AZ_ACR" -t "${IMAGE_NAME}:${TAG}" -t "${IMAGE_NAME}:latest" "$CTX"
echo "$TAG" > build/azure-image-tag.txt
echo "Image: ${AZ_ACR}.azurecr.io/${IMAGE_NAME}:${TAG}   Next: bash 50_deploy_app.sh"
