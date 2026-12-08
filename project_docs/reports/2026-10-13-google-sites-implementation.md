# Google Sites accuracy implementation and RunPod validation handoff

The operator-phase implementation is ready for live validation. RunPod rejected the launch with
`Unauthorized`; no pod was created and observed spend was $0.00. Live model accuracy and the
manual testing window remain unverified. This is not production approval for a team service.

## Implemented

- Added the explicit `google-sites` profile. Loading, keyword fallback, source admission and
  index validation enforce the six saved Google Sites Markdown files. No prohibited directory
  was read. Legacy chunk IDs/index behavior remain available for historical evaluation.
- Built a separate index with 269 token-bounded children and complete parent sections. Plain
  export headings, commands, `<x>` placeholders and policy exceptions survive. Whole-section
  admission prevents citations to text omitted from the model context.
- Removed legacy canned facts from this profile and corrected the capacity regex globally:
  `1 to 5 TB` no longer triggers the `over 5 TB` answer. Missing-source answers must state a
  limitation. The profile prompt calls for direct useful answers, source sections, clarification
  when needed, and explicit handling of conflicting guidance.
- Passed recent conversation through normal and streaming API paths: three complete exchanges,
  at most 4,000 serialized characters. Prior assistant text is not retrieval evidence; history
  is request-local and is not added to normal telemetry.
- Preserved the historical 100-row benchmark and prepared a derivative track: 70 Google rows,
  21 outside rows, one mixed row and eight safety rows, plus 30 frozen new prompts/four follow-ups.
  Limitation cases remain in the score. Scope results and pending human review are explicit.
- Added fresh quote/balance preflight, $2 cap/$0.40 reserve, at-most-90-minute provider expiry,
  local cleanup timer, private SSH access, zero volume disk, pinned model/embedding revisions,
  bounded manual window and verified cleanup. Partial evaluation answers survive interruption.

## Frozen identity

| Item | Value |
| --- | --- |
| Model | Qwen/Qwen2.5-7B-Instruct |
| Model commit | `a09a35458c702b33eeacc393d103063234e8bc28` |
| Embedding | all-MiniLM-L6-v2, 256-token maximum |
| Embedding commit | `1110a243fdf4706b3f48f1d95db1a4f5529b4d41` |
| Chunker | `google-sections-v2` |
| Index directory | `vector_index/google_sites_20261013_v3` |
| Index hash | `21e1c4d46b736ee534e7857b2ab772843a8cbbdd6be099736dcced8a0792f402` |
| Corpus hash | `4e68045b596f9af74f28ef3fd9a96564c57311a38c464495221ff6db64ee0686` |
| Unseen suite hash | `77ff0f8e4057903e2dc28211a0467672bed1482a1bfee4bd941646d941327eb6` |

`knowledge_manifest.json` beside the index records source byte hashes, artifact hashes and
embedding/tokenizer identity. Original source URLs/capture dates were not available and remain
null. The saved corpus does not establish freshness against the new authenticated guide.
The new prompts were frozen by the implementing agent before tuning; independent SME curation
and review are still needed. The old benchmark itself was not changed in this implementation.

## Accuracy review still required

| Item | Implementation/evidence status | Remaining gate |
| --- | --- | --- |
| Allocations | Owner Guide Overview retrieved; canned facts disabled. | Review 7B answer. |
| Snapshots | Snapshot sections retain the symbolic-link warning. | Review 7B answer. |
| Capacity filters | Matcher fixed; outside-corpus limitation case. | Verify abstention. |
| Priority queue | 18 in scope; five mixed/outside limitation cases. | Live and human review. |
| New questions | 30 frozen prompts including four follow-ups. | At least 29/30 human accepted. |

The source files conflict about `/projects` performance: Owner Guide Data Storage compares it to
`/scratch`, while Cluster User Guide `/projects` discourages active-job I/O there. This is an
unresolved source issue, not a fact to choose by model confidence. The prompt requires identifying
conflicts when retrieved; SME reconciliation remains necessary. Historical hardware pricing and
current-state questions also require freshness caution.

## RunPod attempt

At 13:51 UTC on October 13, read-only balance/GPU queries worked. Fresh Secure Cloud quotes selected
an available A40 at $0.59/hour; 80 GB ephemeral disk added a conservative $0.011905/hour estimate.
The planned 90-minute maximum was $0.902857, below the $1.60 working allowance. Creation failed
immediately with `failed to create pod: graphql error: Unauthorized`.

The subsequent pod list was empty, balance stayed $4.9499966914, and hourly spend remained zero.
The error establishes an authorization failure; it does not identify whether the cause is the
API key scope, account role or another provider policy. Do not work around access controls.
The operator has been asked to check the CLI credential/account's Pod create/delete permissions.

The saved attempt ledger is under
`logs/rag_v1_acceptance/cloud/runpod/cloud_run_ledger/oarc-rag-20261013T135145Z/`.
Its attempted bundle hash is `cb154b0e67675d3e76744351bc81d2fd18bd44f60f36c433b60b223d412a5067`.
Additional offline failure-reporting tests/metadata were completed after that rejected attempt;
the next execution must build and record a fresh bundle.

No live generation, oracle comparison, latency measurement or manual user test ran. No active
service link exists. The new guide's Rutgers login and local HPC queue were not involved.

## Separate adversarial review

- Critical/High: no unresolved findings in the implemented private session changes.
- Medium, deployment boundary: the gateway has no individual authentication/request admission;
  keep both services on loopback through SSH. Public/team hosting remains deferred.
- Medium, model behavior: prompt rules cannot guarantee correct abstention or defeat every
  injection. Live safety/semantic review is required before expanding access.
- Low: manifests detect drift, not a maliciously replaced manifest plus pickle. Only load indexes
  built by the operator; the new profile verifies scope and artifact hashes before unpickling.
- Remediated: export symlinks could redirect reads; transfer now rejects them. Front matter cannot
  redirect source provenance. Zero MLflow sampling is honored. History is bounded/isolated, and
  a failed creation never authorizes deleting unrelated pods.

No credential files were selected by the transfer manifest. Only source/configuration and the
selected Google index were selected; benchmark references and other corpora were not transferred.

## Verification and changed files

Runtime changes: `src/rag/{knowledge_profile,conversation,data_loader,vector_store,prompting,
rag_pipeline,api,service,config}.py`; index wrapper `scripts/rag/create_vector_store.py`.
Evaluation changes: `src/evaluation/{google_sites,cloud_budget,cloud_acceptance,acceptance}.py`,
the new scoped/held-out fixtures, two new test modules and relevant existing gateway/cloud tests.
Docs: README, architecture, docs index/runbook, current plan and this handoff. Existing unrelated
checkout changes were preserved; no commit or push was made.

Final validation commands:

```bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
.venv/bin/python -m pytest \
  tests/unit/test_google_sites_profile.py tests/unit/test_cloud_budget.py \
  tests/unit/test_data_loader.py tests/unit/test_cloud_acceptance.py \
  tests/unit/test_rag_gateway.py tests/unit/test_rag_prompting.py \
  tests/unit/test_rag_service_hardening.py tests/unit/test_rag_v1_acceptance.py \
  tests/unit/test_answer_key.py tests/unit/test_acceptance_reporting.py \
  tests/unit/test_rag_vs_raw.py tests/unit/test_retrieval_policy.py \
  tests/unit/test_hybrid_retriever.py -q

.venv/bin/ruff check \
  src/rag/knowledge_profile.py src/rag/conversation.py src/rag/data_loader.py \
  src/rag/vector_store.py src/rag/prompting.py src/rag/rag_pipeline.py \
  src/rag/api.py src/rag/service.py src/rag/config.py \
  src/evaluation/cloud_budget.py src/evaluation/google_sites.py \
  src/evaluation/cloud_acceptance.py src/evaluation/acceptance.py \
  scripts/rag/create_vector_store.py tests/unit/test_google_sites_profile.py \
  tests/unit/test_cloud_budget.py tests/unit/test_rag_v1_acceptance.py \
  tests/unit/test_cloud_acceptance.py tests/unit/test_rag_gateway.py

npm run check:ui
git diff --check
```

Results: **158 tests passed in 17.40 seconds**; Ruff, UI typecheck and `git diff --check` passed.
The generated remote bootstrap was passed to `bash -n` and passed. The index built entirely with
cached embedding weights (`HF_HUB_OFFLINE=1`,
`TRANSFORMERS_OFFLINE=1`); all 269 embedded chunks are at most 256 tokens. No local generation model
was run. Browser/live integration, remote package/model startup and real cleanup of a created pod
could not be verified because creation was denied. The existing UI assets were not rebuilt because
this change does not edit frontend source. Test failures found during implementation were corrected
before the final pass; they included an outdated last-message-only assertion and new fixture setup.

## Resume

After RunPod permissions are fixed, run the exact bounded command in the
[cloud runbook](../../docs/cloud-gpu-rag-runbook.md#google-sites-operator-session).
The rejected attempt spent nothing, so the approved $2 allowance remains available. Recheck live
credit/quotes; do not reuse an old deadline. Follow the same one-session order: smoke, three
corrected cases, oracle comparison, 130-row scoped/unseen suite, then up to 20 minutes of manual
testing inside the deadline. Review answers by request ID and complete the priority dispositions.
Do not mark semantic rejects closed merely because a hard check passed.

Persistent RunPod hosting, invited accounts, HTTPS, request limits, recovery/rollback and 1/5/10
concurrency are subsequent team milestones. The Mac mini is not the selected inference host.
