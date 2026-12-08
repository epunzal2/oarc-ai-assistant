# Azure workflow (OARC Sandbox, single operator)

Runs the RAG gateway against GPT-5.6 Luna and Terra in Microsoft Foundry, first from your laptop
(bake-off), then as an Azure Container App that only your IP address can reach.

**Access used:** your existing Contributor and Foundry User roles on the OARC Sandbox Azure
subscription. No role assignments, no Entra app registration, no IT request:

| Need | How it works without new IAM |
|---|---|
| Model access | Foundry resource key (`api-key`), or your own Entra token (`FOUNDRY_AUTH_MODE=bearer`) |
| Image pull | Container Registry admin user, stored as an app registry credential |
| Model key in the app | Container Apps secret `foundry-key` |
| Who can reach the app | Ingress IP allowlist (your IP only); no sign-in yet |

## One-time setup (macOS)

```bash
brew install azure-cli
az login
cp scripts/deployment/azure/azure.env.example scripts/deployment/azure/azure.env
# edit azure.env: set unique AZ_FOUNDRY and AZ_ACR names
```

## Steps

| Step | Command | Creates | Cost |
|---|---|---|---|
| 0 | `bash scripts/deployment/azure/00_preflight.sh` (add `--register` if providers show NotRegistered) | nothing | free |
| 1 | `bash scripts/deployment/azure/10_foundry.sh` | resource group, Foundry resource, Luna + Terra deployments | $0 until called |
| 2 | `bash scripts/deployment/azure/20_smoke.sh` | nothing | cents |
| 3 | `bash scripts/deployment/azure/30_bakeoff_local.sh rejects`, then `... full` | local reports | a few dollars |
| 4 | `bash scripts/deployment/azure/40_build_image.sh` | Container Registry (Basic), image | about $5/month |
| 5 | `bash scripts/deployment/azure/50_deploy_app.sh` | log workspace (capped), Container Apps environment and app | about $0-25/month |
| — | `bash scripts/deployment/azure/90_teardown.sh app` or `all` | removes them | — |

Bake-off reports land in `logs/rag_v1_acceptance/azure/<model>/<rejects|full>/<timestamp>/`.
They record hard checks, latency and full answers for SME review; no semantic judge runs here.

## What is in the image

`40_build_image.sh` copies an allowlist into `build/azure-context/` and builds only that:
`src/`, `configs/`, `docs/google_sites_guide/`, one FAISS index (`IMAGE_INDEX`), `pyproject.toml`,
`uv.lock`. It refuses to build if any path contains `servicenow` or a `.env` file. The file list is
written to `build/azure-context.manifest.txt`. See `Dockerfile.azure` for the CPU-only torch install
and the pinned MiniLM embedding model.

## Notes

- Sizing: the app runs at 1 vCPU / 2 GiB. With the full-corpus index the gateway peaked at about
  1 GB in a local end-to-end test (first request about 10 s while models and the index load).
  Before the `KeywordRetriever` cache fix in `src/rag/vector_store.py` it exceeded 5 GB.

- `FOUNDRY_AUTH_MODE=bearer` works for the local bake-off if resource keys are disabled by
  policy; tokens last about an hour, so long runs fetch a fresh one per model. The hosted app needs
  `api-key` mode.
- GPT-5.6 models are reasoning models: the `azure_foundry` provider sends
  `max_completion_tokens` and `reasoning_effort` and never sends `temperature`.
- `AZ_MIN_REPLICAS=0` scales the app to zero when idle; set `1` for always on (about $20/month).
- Your public IP can change (home, VPN). Rerun `50_deploy_app.sh` or set `AZ_ALLOWED_IP`.
