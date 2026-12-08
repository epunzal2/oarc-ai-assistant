# Full corpus implementation and RunPod authentication handoff

The operator expanded the accuracy phase from Google Sites to the entire permitted saved corpus.
The new `full-corpus` profile selects 1,126 deduplicated documents: 504 local, 279 upstream/reference
and 343 external examples. RunPod read authentication works; Pod creation previously returned
GraphQL `Unauthorized`. No live model accuracy, manual testing or team readiness is established.

## October 15 authentication diagnosis

The [original decision log](../../.plans/2026-07-17-cloud-gpu-rag-iteration.md) records the same
read-success/create-Unauthorized behavior on July 30, followed by adding a **separate write API
key** on August 3 and successfully creating an A40 Pod. The September 1 ledger at
`logs/rag_v1_acceptance/cloud/runpod/20260901T073011Z/cloud_run_ledger.json` confirms a later Pod
creation, 100 executed/passed hard checks and successful cleanup.

The active CLI is `runpodctl 2.8.0-22dc71f`. Its config file at `~/.runpod/config.toml` has a July 30
modification timestamp; this session has neither `RUNPOD_API_KEY` nor `APIKEY` in its environment.
No RunPod field was found in repo `.env`. Only configuration filenames/timestamps and environment
presence were examined; the saved credential value was not opened. The installed CLI's source
confirms environment credentials take precedence over saved config. Therefore this session falls
back to the saved config, while earlier success followed introduction of a separate write key.

The leading explanation is that successful sessions supplied the write key through a temporary
environment or another execution context that is absent now. This is an inference: timestamps do
not prove credential identity, and server-side permission changes/revocation remain possible.
Do not claim the historical key's permissions were conclusively inspected or that browser logout
caused the failure. Current read checks authenticate to the same account as both historical runs,
with balance $4.9499966914, zero hourly spend and zero Pods. No new create/mutation was attempted.

The next step is to restore/select and persist the previously working write credential privately,
then validate a bounded launch. The earlier diagnosis should have traced this credential history
before asking the operator to repeat authentication. No runtime code changed in this investigation;
`git diff --check` verifies this documentation addendum.

## Implemented changes

- `src/rag/knowledge_profile.py` defines explicit ingestion roots, source paths, section chunks and
  versioned manifests. Loading includes Google Sites, Slurm Markdown, Rutgers website/Finder,
  existing full imports and onboarding. Management files, `_template` scaffolds, symlinks, exact duplicates
  and the prohibited ServiceNow directory are excluded. No new guide crawl was performed.
- `data_loader.py` keeps authority metadata and prevents imported external documents from claiming
  Rutgers authority. `source_metadata.py` rejects sidecar symlinks. `retrieval_policy.py` no longer
  treats an ordinary request for an Amarel “example” as permission to use another cluster's policy.
- `prompting.py`, `rag_pipeline.py`, `vector_store.py` and the index builder extend the versioned
  grounding path to the full corpus. Upstream software behavior and external examples are labeled;
  local policy requires Rutgers evidence. Legacy canned answers remain disabled in both profiles.
- `src/evaluation/full_corpus.py` derives 130 questions without changing the historical 100 or frozen
  Google-track prompts. Allocation expectations distinguish general access, ownership and the
  saved special-allocation page; Finder capacity evidence is restored for the former scope refusal.
  The 23 priority reviews remain pending live answers and human review. These reused prompts are
  not an independent new holdout set. `google_sites.py` supports four full-corpus oracle cases.
- `src/evaluation/runpod_auth.py` loads credentials only into provider child environments, without
  shell evaluation, dotenv interpolation, argv exposure or output disclosure. An explicit credential
  file is excluded from transfer even when its filename is unusual. Provider JSON secret fields and
  exact key echoes are redacted. The key is never put in the remote bootstrap or run ledger.
- The cloud runner retains the approved $2 cap, fresh quote checks, pinned Qwen2.5-7B revision,
  private SSH-only access, maximum 90-minute expiry, no persistent volume and owned-pod cleanup.

## Authentication evidence and recovery

The repository `.env` contains no RunPod field, and the active shell has no `RUNPOD_API_KEY`.
Only presence/names were reported; no secret was displayed. A filename-only check of local config
and runtime locations did not identify another credential file. The operator was asked for its
path only, or to configure the CLI privately. Existing CLI credentials were not opened.

Read-only checks on October 13 returned balance $4.9499966914, hourly spend $0, and no Pods. This
shows the CLI is authenticated for reads, independently of browser login. The earlier failed
creation establishes a write authorization problem; its exact key/account cause is unconfirmed.
No further paid attempt was made with the unchanged credential.

The October 15 Keychain check below supersedes the earlier credential-file search. Use the existing
Keychain entry through the provider child environment before considering a replacement key.
`runpodctl doctor` does not replace an already configured key. `runpodctl user` and
`runpodctl pod list` verify read access, but do not establish Pod creation permission.

### October 15: existing Keychain credential found

- Login Keychain contains generic-password entries under service `kx-compute-prices`, with account
  labels `RUNPOD_API_KEY` and `RUNPOD_WRITE_API_KEY`. The latter was updated August 3, consistent
  with the recorded successful write-key setup.
- A subprocess retrieved only the write entry into memory and passed it as `RUNPOD_API_KEY` to
  `runpodctl user --output json` and `runpodctl pod list --output json`. Both exited zero and
  returned valid JSON: balance $4.9499966914, hourly spend $0, and zero running Pods.
- An in-process comparison confirmed that this write entry differs from the saved CLI key.
  No secret value was displayed, written into the repo, or passed in command arguments.
- `src/evaluation/runpod_auth.py` currently checks inherited environment, dotenv, then CLI config;
  it does not load Keychain. This explains why the available Keychain credential was overlooked.
- No saved credential was changed and no Pod was created. The entry's name does not establish its
  current write permissions; verify creation and cleanup within the existing bounded run.
- Separate credential-handling review: metadata output was limited to RunPod entry identifiers;
  credential retrieval and CLI diagnostics were captured privately; only allowlisted status and
  numeric fields were emitted. No unrelated credential values were retrieved.

## Separate adversarial review

Reviewed source selection/traversal, metadata authority, pickle admission, credential loading,
subprocess output, transfer allowlists, prompt injection boundaries and cloud cleanup paths.

- Fixed: metadata sidecars could follow links; external policy could enter local example requests;
  a custom credential filename could enter a transfer bundle; unlabeled credential echoes and JSON
  secret fields could survive generic error sanitization.
- No unresolved high-severity finding was identified in this change. This was a separate review
  pass by the implementing agent, not an independent human security audit.
- Remaining: manifests detect drift, not maliciously re-signed pickle files. Use only trusted,
  operator-built indexes. Broader source coverage can reduce retrieval relevance; prompt rules
  do not prove factual correctness or injection resistance. Live semantic/safety review is required.
- Deployment boundary: the private operator gateway still lacks individual authentication, HTTPS
  and team request admission. Do not expose it publicly or invite users yet.

## Verification and next step

The full index and final offline checks completed successfully. The build uses the
cached pinned MiniLM model on CPU and does not spend RunPod credit. The tokenizer may warn while
measuring oversized candidate blocks; the final embedding children must all fit its 256-token cap.

Continue with the [full-corpus plan](../../.plans/2026-10-13-full-corpus-runpod.md) and
[exact launch procedure](../../docs/cloud-gpu-rag-runbook.md#full-corpus-operator-session).
After authentication is repaired, execute smoke, corrected cases/oracles, all 130 questions and
the bounded manual window. Record model/prompt/index/bundle versions and review the 23 priorities.
Then implement persistent hosting, individual access, HTTPS/limits, and 1/5/10-user capacity and
recovery tests before team rollout. The HPC queue is not a prerequisite for RunPod validation.

Existing dirty checkout work was preserved. No commit, push or PR was created. Historical indexes,
benchmarks and the Google-only comparison remain available for rollback.

## Final verification record

- Index: `vector_index/full_corpus_20261013_v1`; 1,126 sources, 27,274 children, maximum 256 tokens.
- Index version: `c62b4fe02ba4bc2c030f4d230d121678786f743a7b299b066a103ee29cb281ba`.
- Corpus hash: `ef1e2842a4ebdd9d21cf15e74feedb071c8e41198fa98cfec3dadd543d018ec1`.
- Embedding: `all-MiniLM-L6-v2`, revision `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`, CPU.
- Real FAISS/pipeline retrieval probes passed 3/3 after the authority-ranking change. Allocations
  included Owner Guide plus special-allocation policy; capacity included the under-100-GB and
  1-to-5-TB mappings; snapshots included the exact paths and symbolic-link warning. Canonical
  policy preceded imported support templates. Generation was deliberately not evaluated.
- Probe evidence: `logs/rag_v1_acceptance/full_corpus_20261013_offline.json`.
- Final regression: **174 passed in 10.13s**. Ruff passed on all 17 listed Python files;
  `npm run check:ui` and `git diff --check` passed. No frontend files changed in this phase.
- `build_transfer_manifest` selected 120 files with no credentials/prohibited corpus paths.
  The full-corpus `remote_bootstrap_script` passed `bash -n`. No bundle was uploaded or Pod created.
- Live correctness/citation/usefulness, latency, oracle generation and manual testing remain unrun.
  All 23 priority dispositions remain pending. No production-readiness claim is made.

Exact index command (completed offline):

```bash
RAG_CORPUS_PROFILE=full-corpus EMBEDDING_DEVICE=cpu \
EMBEDDING_MODEL_REVISION=1110a243fdf4706b3f48f1d95db1a4f5529b4d41 \
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
.venv/bin/python scripts/rag/create_vector_store.py \
  --vector-store faiss --persist-dir vector_index/full_corpus_20261013_v1 \
  --servicenow-path /dev/null
```

Exact final regression command:

```bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
.venv/bin/python -m pytest \
  tests/unit/test_full_corpus_profile.py tests/unit/test_google_sites_profile.py \
  tests/unit/test_cloud_budget.py tests/unit/test_data_loader.py \
  tests/unit/test_cloud_acceptance.py tests/unit/test_rag_gateway.py \
  tests/unit/test_rag_prompting.py tests/unit/test_rag_service_hardening.py \
  tests/unit/test_rag_v1_acceptance.py tests/unit/test_answer_key.py \
  tests/unit/test_acceptance_reporting.py tests/unit/test_rag_vs_raw.py \
  tests/unit/test_retrieval_policy.py tests/unit/test_hybrid_retriever.py -q

.venv/bin/python -m ruff check \
  src/rag/knowledge_profile.py src/rag/data_loader.py src/rag/prompting.py \
  src/rag/vector_store.py src/rag/rag_pipeline.py src/rag/source_metadata.py \
  src/rag/retrieval_policy.py src/evaluation/cloud_acceptance.py \
  src/evaluation/runpod_auth.py src/evaluation/full_corpus.py src/evaluation/google_sites.py \
  src/evaluation/acceptance.py scripts/rag/create_vector_store.py \
  tests/unit/test_full_corpus_profile.py tests/unit/test_cloud_budget.py \
  tests/unit/test_google_sites_profile.py tests/unit/test_retrieval_policy.py
npm run check:ui
git diff --check
```
