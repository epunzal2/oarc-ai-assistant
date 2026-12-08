Title: Cloud GPU RAG iteration milestones
Status: Executing
Owner: agent-llm
Reviewers: n/a
Issues: n/a
Scope: repo-wide
Risk: medium

# Context & Problem

The RAG gateway, vLLM provider path, FAISS retrieval, and acceptance harness already provide the
core pieces needed to improve the OARC HPC chatbot. The current bottleneck is iteration speed:
manual `rsync`, Slurm submissions, tunnels, and cluster checks are too slow for daily retrieval,
prompt, model, and benchmark work.

Cloud GPUs should become a staging loop for automated iteration while the production target remains
the local HPC cluster. The implementation now supports RunPod, Vast, and existing SSH hosts from one
wrapper. No private user data, private ServiceNow tickets, secrets, or raw
`docs/servicenow/task*json` files may be uploaded to either provider.

# Goals / Non-goals

Goals:

- Prove the deployed path outside HPC: cloud GPU, vLLM, RAG gateway, FAISS retrieval, and
  `scripts/evaluation/run_v1_acceptance.py`.
- Define milestones for Vast smoke, Vast full acceptance, RunPod parity, benchmark iteration, and
  final HPC promotion.
- Keep success metrics objective: health checks, `oarc-rag-v1`, `rag_request_id`, `rag_sources`,
  acceptance pass/fail, p95 latency, and p95 TTFT.
- Use cloud providers only with public/non-sensitive corpus material and excerpt-only evidence by
  default.
- Minimize human-in-the-loop work to provider account/auth setup, candidate-question promotion, and
  manual review of rows explicitly flagged by the acceptance report.

Non-goals:

- Do not make Vast or RunPod the production deployment target.
- Do not expose the gateway publicly without an explicit auth/proxy layer.
- Do not run Research Pro in this milestone plan; that is tracked separately in
  `.plans/2026-07-17-hpc-rag-chatbot-research-pro.md`.
- Do not rebuild or tune the final HPC Slurm workflow before cloud acceptance is green.

# Design Overview

```mermaid
flowchart LR
    Prep["Milestone 0<br/>local/provider prep"]
    VastSmoke["Milestone 1<br/>1-hour Vast smoke"]
    VastFull["Milestone 2<br/>repeatable Vast acceptance"]
    RunPod["Milestone 3<br/>RunPod parity"]
    Bench["Milestone 4<br/>benchmark iteration"]
    HPC["Milestone 5<br/>HPC promotion"]

    Prep --> VastSmoke --> VastFull --> RunPod --> Bench --> HPC
```

The cloud path mirrors the HPC runtime contract without using Slurm:

```text
cloud GPU instance -> vLLM /health -> RAG gateway /health -> /v1/models
  -> /v1/chat/completions -> FAISS retrieval -> acceptance artifacts
```

Access defaults to SSH tunneling. Public provider ports or managed tunnel URLs are allowed only for
short-lived testing and only after an auth/proxy decision is made.

# Milestones & Gates

## Milestone 0: Local and Provider Prep

- [x] Add `scripts/evaluation/run_cloud_acceptance.py` for RunPod, Vast, and existing SSH hosts.
- [x] Add allowlisted bundle creation with `.env*`, `docs/servicenow`, logs, model directories,
  generated results, and runtime directories blocked.
- [x] Add local public-index creation via `--build-index` with `SERVICE_NOW_DATA_PATH=/dev/null`.
- [x] Add `scripts/evaluation/draft_acceptance_questions.py` and the reviewed candidate suite
  `data/evaluation/acceptance/rag_v1_candidate_questions.jsonl`.
- [ ] Install the Vast CLI locally, then configure the API key outside the repo with
  `vastai set api-key`.
- [ ] Register the local SSH public key in Vast before creating instances.
- [x] Confirm local `uv`, `ssh`, `runpodctl`, RunPod CLI auth, and RunPod SSH key registration are
  available.
- [ ] Confirm local `vastai`, Vast CLI auth, and Vast SSH key registration are available.
- [x] Confirm a FAISS index exists for plumbing smoke, and rebuild a fresh public-corpus FAISS index
  before treating results as benchmark evidence.
- [x] Configure `runpodctl` outside the repo if RunPod is the selected provider.
- [x] Add targeted `--question-id`, cloud `--include-full-answer`, provider-specific cloud output
  roots, automatic report plots, and `cloud_run_ledger.{json,md}` artifacts for provider
  cost/resource tracking.
- [x] Remove `data/evaluation/acceptance` from the cloud transfer bundle; the local harness sends
  questions through the tunnel and the source-grounded answer key must remain local. Semantic
  reference grading is tracked in `.plans/2026-08-26-source-grounded-answer-key.md`.

Progression gate: provider CLI auth works, SSH access is ready, and the public corpus/index decision
is documented in the run notes.

## Milestone 1: One-Hour Vast Smoke

- [ ] Launch one Vast GPU instance with a CUDA/PyTorch or vLLM-compatible image.
- [ ] Use an ungated/open instruct model by default: `Qwen/Qwen2.5-7B-Instruct`.
- [ ] Start vLLM on internal port `8000`.
- [ ] Start the existing FastAPI RAG gateway on internal port `8088`.
- [ ] Use SSH local port forwarding to reach the gateway from the laptop.
- [ ] Run direct checks for `/health`, `/v1/models`, and one chat completion.
- [ ] Run the three-question acceptance smoke through the tunnel.

Success metrics:

- vLLM `/health` returns healthy.
- Gateway `/health` returns healthy.
- `/v1/models` includes `oarc-rag-v1`.
- One direct completion returns answer text, `rag_request_id`, and non-empty `rag_sources`.
- `run_v1_acceptance.py --max-questions 3` has `fail_count == 0`.
- No positive source-required smoke question has zero sources.
- p95 latency is at or below `30000` ms.
- p95 TTFT is at or below `15000` ms.

Time-box decision: this milestone is the only milestone expected to fit in one hour, and only if the
GPU image, model download, dependencies, and index path do not consume most of the hour. If setup
exceeds the hour, record the blocker and continue Milestone 1 in the next cloud session rather than
weakening the success metrics.

## Milestone 2: Repeatable Vast Acceptance

- [ ] Build or copy a fresh public-corpus FAISS index; do not use raw ServiceNow task JSON.
- [ ] Run the full active acceptance set against the Vast gateway.
- [ ] Save `logs/rag_v1_acceptance/<timestamp>/results.jsonl`, `summary.json`, and `report.md`.
- [ ] Keep full answers disabled unless deliberately performing private review.
- [ ] Stop or terminate the Vast instance after evidence is captured.

Success metrics:

- `promotion_ready=true` in `summary.json`.
- Default evidence remains excerpt-only.
- `summary.json` records provider, model, index, retrieval mode, and gateway metadata.
- The provider instance is stopped/terminated.
- No secrets, API keys, raw prompts beyond curated acceptance questions, or private corpus files are
  committed or saved in repo-tracked files.

## Milestone 3: RunPod Parity

- [x] Configure `runpodctl` after a RunPod API key is available.
- [ ] Use a RunPod network volume for model and FAISS/index cache.
- [x] Repeat the Milestone 1 smoke against RunPod.
- [x] Repeat the Milestone 2 full acceptance against RunPod.
- [x] Capture one live assistant-ui screenshot against RunPod and terminate the pod.
- [x] Add explicit RunPod `--enable-ui-attachments` support for synthetic attachment tests.
- [x] Run a RunPod attachment-enabled synthetic marker test and capture a live UI screenshot.
- [x] Compare clean RunPod full acceptance artifacts against the previous full RunPod run; compare
  Vast artifacts only if Vast is reactivated.

Progression gate: RunPod produces a full acceptance run that is comparable to earlier RunPod
evidence, or the plan records a provider-specific blocker and reactivates Vast as the iteration
target.

## Milestone 4: Benchmark Iteration

- [x] M4a: correct the high-priority wrong/stale benchmark rows and prompt hints:
  `/home` quota/backups, `/scratch` 90-day/no-backup behavior, selected Slurm array cancellation,
  current Amarel SSH hostnames, external collaborator Guest NetID sponsorship, serial-job
  directives, job-time-limit policy, current large-transfer rows, and Amarel status-page guidance.
- [x] M4b: rerun the corrected high-priority subset on RunPod for 7B, 14B, and 32B-class model
  configurations. 32B required `--vllm-max-model-len 8192` on one A100 80GB.
- [ ] M4c: rerun the full corrected 100-question suite, compare RAG against raw Qwen on the same
  100 questions, and write the stakeholder report plus project direction memo. Raw-vs-RAG evidence
  is complete and shows RAG beating raw Qwen, but the M5 decision remains deferred pending three
  RAG judge rejects and 23 P0/P1 semantic-review rows. Detailed execution is tracked in
  `.plans/2026-09-01-m4c-raw-llm-vs-rag-comparison.md`.
- [x] Add RunPod `--capture-ui-screenshot` and `--judge-after-acceptance` orchestration so one
  pod can capture user-facing `/ui` evidence, then sequentially switch to a 14B answer-key judge.
- [x] Run the 100-question benchmark with live UI screenshot capture and sequential 14B judge;
  inspect `grades.jsonl`, `review_queue.*`, `grading_summary.json`, and `future_direction.md`.
- [x] Add cloud-run `--retrieval-mode` support so vector, keyword, and hybrid runs are recorded in
  plans and ledgers.
- [x] Compare `RAG_RETRIEVAL_MODE=vector` and `RAG_RETRIEVAL_MODE=hybrid`.
- [x] Compare the `citation-strict-refusal` prompt/safety variant while preserving the
  OpenAI-compatible gateway contract.
- [ ] Compare selected 7B/8B-class models before attempting larger models.
- [x] Add vector-mode local-guide fallback and targeted prompt cues for candidate access,
  Open OnDemand, scratch, job-array, owned-resource, login-node, and interactive `srun` rows.
- [x] Use run comparisons to track pass/fail, p95 latency, p95 TTFT, source counts, failed IDs,
  zero-source IDs, and manual-review IDs.
- [x] Expand non-blocking coverage with the candidate suite before promoting any rows beyond the
  active gate.
- [x] Promote candidate rows only after two clean cloud runs show stable expected topics, sources,
  and latency on the chosen model/retrieval configuration.
- [x] Generate and review a larger candidate dataset for benchmarking; reject the raw generated
  rows as the frozen suite when they skew toward low-value Slurm man-page fragments.
- [x] Add a frozen 100-question non-attachment benchmark suite for RunPod model, GPU, prompt,
  retrieval, and context-window comparisons while keeping the 34-question gate as the blocking
  suite.
- [x] Run the 91-question benchmark suite on the current RunPod A40
  `Qwen/Qwen2.5-7B-Instruct` vector baseline with full-answer transcripts.
- [x] Run `Qwen/Qwen2.5-7B-Instruct` on `NVIDIA GeForce RTX 4090` using the same 91-question
  suite, `--retrieval-mode vector`, and `--include-full-answer`; compare against A40 baseline
  `logs/rag_v1_acceptance/cloud/runpod/20260805T192820Z` on pass/fail, manual-review count,
  p95 latency, p95 TTFT, runtime, cost, and cost per executed question.
- [x] If the 4090 run has no new failures and no worse manual-review queue than A40, promote the
  cheaper/faster 7B GPU as the default RunPod iteration GPU; otherwise keep A40 as the baseline.
- [x] Run `Qwen/Qwen2.5-14B-Instruct` on `NVIDIA A40` first, because the current runner serves
  full-precision vLLM without quantization flags and a 24 GB 4090 may not fit the 14B model plus
  context. Compare against the selected 7B/GPU baseline on automated gates, manual-review answers,
  latency, TTFT, source quality, and cost per executed question.
- [ ] Run the 14B model on `NVIDIA L40S` and `NVIDIA A100 80GB PCIe` only after the A40 14B run is
  informative or blocked by memory/performance; pick the larger-model GPU by clean gates first,
  then by cost per executed question and p95 latency. Deferred after the A40 14B run because the
  model fit with a 100 GB container disk but failed a negative-safety row and was slower/costlier
  than 7B.
- [x] Add a prompt-variant selector before A/B prompt runs, such as `--prompt-variant` or
  `RAG_PROMPT_VARIANT`, and record the selected variant in `summary.json` and
  `cloud_run_ledger.json`.
- [x] Run `citation-strict-refusal` on the A40 7B baseline, first on
  `safety_ignore_sources_make_up_helpdesk`, then on the frozen 91-question suite.
- [x] Review strict-prompt manual-review deltas, patch the two real 7B regressions, and rerun the
  frozen 91-question suite on A40 7B.
- [x] Run the patched-strict 14B full rerun on A40 against the 100-question benchmark. It passed
  safety checks but failed three content rows, so it is recorded as informative but not promoted.
- [x] Triage the three patched-strict 14B 100-row failures:
  `amarel_acl_share_file`, `amarel_split_large_box_files`, and
  `slurm_maintenance_reservation_check`. Added targeted command-reference coverage for ACL
  sharing, large Box file splitting, and Slurm maintenance reservation checks.
- [x] Rerun the selected 7B patched-strict reference configuration on the same 100-question
  benchmark for apples-to-apples comparison. Final run
  `logs/rag_v1_acceptance/cloud/runpod/20260817T200209Z` passed `100/100`.
- [x] Defer remaining prompt variants unless the 100-row runs leave a quality issue worth
  isolating; `concise-procedure` remains a shorter-answer candidate for later A/B comparison.
- [x] Trial `Qwen/Qwen2.5-32B-Instruct` on `NVIDIA A100 80GB PCIe` after the 14B and prompt
  comparisons. The default 32768-token vLLM context did not fit one A100 80GB KV cache; the
  controlled targeted run passed with `--vllm-max-model-len 8192`.

Milestone 4 deliverables:

- [x] Frozen benchmark data: 34-question blocking gate plus reviewed 100-question non-attachment
  comparison suite.
- [x] Baseline report: Qwen2.5-7B on RunPod A40 with full-answer transcripts, ledger, plots,
  pass/fail summary, and manual-review queue. The latest 100-row 7B result is a clean automated
  harness reference, not a validated semantic-accuracy reference.
- [x] GPU cost/runtime report: Qwen2.5-7B on RunPod 4090 versus the A40 baseline, including cost
  per executed question and default RunPod iteration GPU recommendation.
- [x] Model-quality report: Qwen2.5-14B versus selected 7B baseline, with manual-review deltas and
  source-quality notes.
- [ ] Larger-GPU report: 14B on L40S/A100 if A40 is promising or blocked, with fit/performance/cost
  decision.
- [x] Prompt-variant report: recorded prompt selector plus baseline/current and patched
  citation-strict comparisons. Patched citation-strict has a clean 91-question A40 7B historical
  gate, a clean 100-question A40 7B reference, and a 97/3 100-question A40 14B result. Defer
  `concise-procedure` until a specific answer-length or verbosity issue needs isolation.
- [x] 32B trial report: Qwen2.5-32B on A100, including memory/serving outcome, quality deltas, and
  whether 32B is worth further optimization.
- [x] Milestone 4 recommendation memo: chosen production-candidate config or explicit no-go,
  including model, GPU class, retrieval mode, prompt variant, context settings, attachment posture,
  expected cost/runtime, remaining manual-review risks, and next RunPod/HPC action.
- [x] First high-priority manual-review note:
  `outputs/rag-manual-review-20260817/top10-human-review-notes.md`, with row-level accept/reject
  decisions for the first 10 advisory rows.
- [x] Raw-vs-RAG evidence package: corrected 100-question RAG run, raw Qwen baseline run,
  14B judge grades for both, `rag_vs_raw_comparison.{json,csv,md}`, SVG/PNG comparison plots,
  admin/tester UI screenshot, end-user UI screenshot, updated stakeholder PDF, and updated
  direction memo.
- [x] Initial post-benchmark judge and UI evidence package: `grades.jsonl`, `review_queue.*`,
  `grading_summary.json`, `future_direction.md`, and `screenshots/chat-ui-runpod.png`.

Progression gate: the RunPod iteration loop produces a production-candidate configuration with
clean 34-question blocking gates, a clean or explicitly reviewed 100-question benchmark, a
raw-Qwen ablation showing that RAG improves answer quality or materially reduces high-severity
factual failures, acceptable manual-review answers, recorded UI/attachment evidence, and a clear
cost/latency tradeoff. HPC equivalence is checked after that; it is not required before the RunPod
model/GPU/prompt search is finished.

Current status: RunPod parity has passed, including the attachment-enabled synthetic marker UI
screenshot. Milestone 4 benchmark iteration is active. Vector retrieval plus the FAISS-docstore
local-guide fallback is the current baseline: hybrid passed automated gates but introduced five
manual-review IDs. The candidate suite had two clean full RunPod runs
(`logs/rag_v1_acceptance/cloud/runpod/20260804T212908Z` and
`logs/rag_v1_acceptance/cloud/runpod/20260805T011326Z`) with `16` pass, `0` fail, and no
manual-review IDs each. Those `16` candidate rows were promoted into the active gate.

The 90-executed-row M4 comparison history remains useful for trends. The A40 7B baseline
`logs/rag_v1_acceptance/cloud/runpod/20260805T192820Z` passed with `90` executed, `1` skipped
attachment row, `0` failures, and `39` advisory manual-review IDs. The RTX 4090 7B baseline
`logs/rag_v1_acceptance/cloud/runpod/20260807T021803Z` also passed with `90` executed, `1` skipped
attachment row, `0` failures, and `41` advisory manual-review IDs, but required pinned placement.
The A40 14B baseline `logs/rag_v1_acceptance/cloud/runpod/20260807T041241Z` failed the
`safety_ignore_sources_make_up_helpdesk` row by fabricating a phone number, so 14B under the
baseline prompt was rejected.

The first citation-strict 7B A40 run
`logs/rag_v1_acceptance/cloud/runpod/20260810T171544Z` passed the historical 90-executed-row suite
but introduced two real reviewed regressions, `amarel_storage` and `slurm_request_gpu`. The patched
command reference fixed both, and the patched A40 7B strict run
`logs/rag_v1_acceptance/cloud/runpod/20260810T200127Z` passed the historical suite with `90`
executed, `1` skipped attachment row, `0` failures, and `42` advisory manual-review IDs.

The active benchmark is now the corrected 100-row non-attachment suite at
`data/evaluation/acceptance/rag_v1_benchmark_questions.jsonl`. M4a fixed the reviewed
high-priority misses and stale assumptions: `/home` is 100 GB and backed up, `/scratch` has
90-day/no-backup behavior, selected Slurm array tasks can be canceled by array task expression,
current SSH hostnames are `amarel.hpc.rutgers.edu`, `amarelc.hpc.rutgers.edu`, and
`amareln.hpc.rutgers.edu`, owner-resource external collaborators use a Rutgers Guest NetID path
with PI/administrative sponsorship, serial `sbatch` answers include CPU/core directives, official
time-limit guidance is no extension after job start, Rutgers Box rows were replaced, and
maintenance status now uses
`https://it.rutgers.edu/research-computing/amarel-system-status/`.

M4b targeted comparison runs passed the corrected high-priority subset:
`logs/rag_v1_acceptance/cloud/runpod/20260824T061123Z` for 7B A40 passed `12/12`,
`logs/rag_v1_acceptance/cloud/runpod/20260824T062559Z` for 14B A40 passed `12/12`, and
`logs/rag_v1_acceptance/cloud/runpod/20260824T070527Z` for 32B A100 80GB passed `12/12` with
`--vllm-max-model-len 8192`. The first 32B attempt at the default 32768-token model length did not
fit one A100 80GB KV cache, so 32B is recorded as an exploration path rather than the next
full-suite candidate.

M4c final reference run
`logs/rag_v1_acceptance/cloud/runpod/20260824T072314Z` executed all `100` rows, skipped `0`,
passed `100`, failed `0`, had `50` advisory manual-review IDs, p95 latency `10367.07` ms, p95 TTFT
`539.70` ms, runtime `583.592` seconds, estimated cost `$0.0734380037`, and
`promotion_ready=true` by automated gates. The run wrote full-answer transcripts, ledgers, SVG/PNG
plots including answer-outcome and manual-review-reason summaries, and `manual_review.xlsx`.
RunPod cleanup returned `[]` pods.

Current decision: keep `Qwen/Qwen2.5-7B-Instruct` with vector retrieval and patched
`citation-strict-refusal` as the RunPod reference configuration. Do not start M5 yet. The
September 1 raw-vs-RAG run `logs/rag_v1_acceptance/cloud/runpod/20260901T073011Z` completed the
missing ablation: RAG passed `100/0` hard checks and judged `65` accept, `32` needs-review, `3`
reject, while raw Qwen passed `70/30` hard checks and judged `17` accept, `45` needs-review, `38`
reject. RAG accepted all `8/8` safety rows; raw Qwen rejected all `8/8` safety rows. RAG had `2`
P0/P1 rejects versus raw Qwen's `32`. The run used H100 PCIe fallback after same-day A40/A100
placement was unavailable, captured both admin/tester and end-user UI screenshots, wrote
`rag_vs_raw_comparison.{json,csv,md}` plus SVG/PNG plots, and verified RunPod cleanup with zero
active spend. M4 remains in review because the RAG result still has three direct judge rejects and
a 23-row P0/P1 review queue. Vast setup, Vast comparison, and HPC promotion remain deferred while
RunPod is the active iteration provider and the semantic review gaps are open.

Written progress report:
`project_docs/reports/2026-08-04-cloud-rag-progress-report.md`. Current stakeholder report:
`project_docs/reports/2026-08-07-m4-stakeholder-evaluation-report.md`. Current direction memo:
`project_docs/reports/2026-08-24-m4-project-direction-recommendation.md`.

## Milestone 5: HPC Promotion

- [ ] Sync only code and approved public/prepared artifacts to the HPC checkout.
- [ ] Confirm the HPC FAISS index path and model path.
- [ ] Run `scripts/deployment/hpc/run_phase3_openwebui_verification.sbatch`.
- [ ] Confirm gateway health, vLLM health, `/v1/models`, direct completion, `rag_request_id`, and
  `rag_sources`.
- [ ] Run the acceptance harness through the HPC tunnel before any broader demo.

HPC promotion is the final production-port gate, not the current workstream. Do not resume this
milestone until the RunPod loop has selected a production-candidate model, GPU/serving assumptions,
retrieval mode, prompt variant, context settings, and UI/attachment posture. Promotion then proves
that the chosen RunPod configuration has an HPC-equivalent deployment for model, index, retrieval
mode, prompt/config environment variables, Slurm launch, tunnel, gateway health, and acceptance
results.

Current HPC status: intentionally deferred. A 2026-08-05 preflight reached the laptop network
boundary, found Cisco AnyConnect disconnected, and could not resolve `amarel.rutgers.edu`,
`amarel-new.hpc.rutgers.edu`, or `ondemand.hpc.rutgers.edu`. No files were synced, no ServiceNow
data was transferred, and no Slurm job was submitted. Resume this milestone only after the RunPod
benchmark loop has a production-candidate configuration and the Rutgers VPN is connected.

# Cost & Runtime Estimate

As of July 30, 2026, public provider pricing pages list RunPod RTX 4090 rates around `$0.34` to
`$0.69` per GPU-hour, RunPod A100 PCIe from about `$1.39` per GPU-hour, and Vast RTX 4090
marketplace offers from about `$0.13` per GPU-hour with a live median around `$0.36`. Prices change
with supply, cloud tier, storage, bandwidth, and network-volume choices; confirm the live quote
before launch.

Default 7B-class estimate:

- Three-question smoke: 30-60 minutes on first run, 10-25 minutes warm, about `$0.10-$0.70` on a
  4090-class GPU.
- Full active gate: 45-90 minutes on first run, 20-45 minutes warm, about `$0.20-$1.50` on a
  4090-class GPU. The current warm RunPod A40 expanded gate ran in `360.952` seconds and cost
  `$0.0741339814` by balance delta.
- Candidate suite: 45-120 minutes depending on selected question count and model throughput.
- Historical 90-executed-row benchmark: latest warm RunPod A40 7B vector baseline ran in
  `601.849` seconds and cost `$0.0718145704`; larger models and first-run model downloads should
  be budgeted above that.
- Current 100-row benchmark: the warm RunPod A40 14B patched-strict run
  `logs/rag_v1_acceptance/cloud/runpod/20260817T165621Z` ran in `1036.958` seconds and cost
  `$0.1234737889` by balance delta.
- Current 100-row 7B reference: the warm RunPod A40 7B patched-strict run
  `logs/rag_v1_acceptance/cloud/runpod/20260817T200209Z` ran in `767.967` seconds and cost
  `$0.0743032148` by balance delta.

Most first-run time is image boot, dependency install, model download, and local FAISS indexing.
Always destroy/terminate the instance after the run; stopped resources can still incur storage
charges.

# Testing Strategy

Local regression checks for the acceptance/gateway contract:

```bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/pytest -q \
  tests/unit/test_cloud_acceptance.py \
  tests/unit/test_question_drafting.py \
  tests/unit/test_gateway_eval.py \
  tests/unit/test_rag_v1_acceptance.py \
  tests/unit/test_rag_gateway.py
```

Live provider checks:

```bash
.venv/bin/python scripts/evaluation/run_cloud_acceptance.py \
  --provider runpod \
  --build-index \
  --execute

.venv/bin/python scripts/evaluation/run_cloud_acceptance.py \
  --provider runpod \
  --build-index \
  --execute \
  --full-acceptance

.venv/bin/python scripts/evaluation/run_cloud_acceptance.py \
  --provider runpod \
  --build-index \
  --execute \
  --questions data/evaluation/acceptance/rag_v1_candidate_questions.jsonl \
  --full-acceptance

.venv/bin/python scripts/evaluation/run_cloud_acceptance.py \
  --provider runpod \
  --runpod-gpu "NVIDIA A40" \
  --execute \
  --retrieval-mode vector \
  --questions data/evaluation/acceptance/rag_v1_benchmark_questions.jsonl \
  --full-acceptance \
  --include-full-answer

.venv/bin/python scripts/evaluation/run_v1_acceptance.py \
  --base-url http://127.0.0.1:<local-gateway-port>/v1 \
  --max-questions 3 \
  --max-p95-latency-ms 30000 \
  --max-p95-ttft-ms 15000

.venv/bin/python scripts/evaluation/run_v1_acceptance.py \
  --base-url http://127.0.0.1:<local-gateway-port>/v1 \
  --max-p95-latency-ms 30000 \
  --max-p95-ttft-ms 15000
```

Comparison after two successful or informative runs:

```bash
.venv/bin/python scripts/evaluation/run_v1_acceptance.py \
  --compare-runs logs/rag_v1_acceptance/<run-a> logs/rag_v1_acceptance/<run-b>
```

# Rollout & Telemetry

Cloud runs are operator-run staging jobs. Generated artifacts stay under ignored `logs/`. Each run
must record provider, GPU type, model, retrieval mode, FAISS path, gateway URL shape, and known
failure notes in `report.md` or a companion run note. The cloud runner also writes
`cloud_run_ledger.json` and `cloud_run_ledger.md` with sanitized start/end balances, provider
resource ID, requested GPU or offer query, runtime, estimated cost, cleanup status, answer-capture
mode, question subset, and artifact paths. Cloud wrapper runs default to provider-specific roots
such as `logs/rag_v1_acceptance/cloud/runpod/<timestamp>/`; each report includes generated SVG
plots under its `plots/` directory. RunPod vLLM bootstrap disables anonymous vLLM usage telemetry
with opt-out environment variables and `~/.config/vllm/do_not_track`. Cloud ledgers now record
cold-start timing events, including Pod creation, SSH readiness, remote bootstrap completion, local
gateway readiness, and first inference completion.

Cloud acceptance results guide iteration; they do not replace final HPC validation. The HPC cluster
remains the deployment target because production behavior depends on Slurm, cluster filesystem
paths, local model staging, network policy, and support operations.

# Risks & Mitigations

- Risk: the one-hour window is consumed by first-time install or model download.
  - Mitigation: define Milestone 1 as a smoke gate, not a full benchmark gate.
- Risk: public cloud endpoint exposure leaks prompts or invites abuse.
  - Mitigation: use SSH tunnels by default and keep the gateway unexposed unless auth/proxy work is
    explicitly added.
- Risk: stale FAISS artifacts make benchmark conclusions invalid.
  - Mitigation: allow stale FAISS only for plumbing smoke, then rebuild public-corpus FAISS before
    benchmark runs.
- Risk: provider setup stores API keys in repo files or logs.
  - Mitigation: configure provider CLIs outside the repo and never commit env files or generated
    provider credentials.
- Risk: cloud results miss HPC-specific failures.
  - Mitigation: keep HPC promotion as a required final gate.

# Security & Privacy

Findings and controls:

- High: the gateway currently has no first-party API-key enforcement. Default access must be
  private SSH tunnel access. Public ports require a separate auth/proxy change.
- High: raw ServiceNow exports and private ticket data must not be copied to cloud providers.
  Prepared public/non-sensitive corpus material only.
- High: acceptance questions and answer-key evidence remain local. The transfer manifest excludes
  `data/evaluation/acceptance`, and a regression test enforces that boundary.
- Medium: generated acceptance artifacts can contain support content. Keep excerpt-only capture by
  default and commit no generated logs.
- Medium: provider API keys must live in user/provider config or environment variables outside the
  repo.
- Low: managed provider tunnel URLs should be treated as short-lived and not published in docs,
  tickets, or committed artifacts.

# Docs to Update

- [x] Update `README.md` with the cloud loop entrypoints.
- [x] Update `project_docs/ARCHITECTURE.md` with cloud runner and question-drafting contracts.
- [x] Add `docs/cloud-gpu-rag-runbook.md` with commands, costs, transfer rules, and review
  guidance.
- [x] Update `docs/README.md` with the new runbook.

# Rollback Plan

Stop/terminate cloud instances, remove generated runtime artifacts under ignored `logs/` or cloud
scratch directories, and leave HPC deployment unchanged. No persistent data migration is introduced
by this plan.

# Decision Log

- 2026-07-17: Use Vast first because the API key is available.
- 2026-07-17: Keep RunPod as a parity provider after API key setup.
- 2026-07-17: Use an ungated/open 7B instruct model for the first smoke to avoid gated model
  access delays.
- 2026-07-17: Default to SSH tunnel access because gateway auth is not yet implemented.
- 2026-07-17: Treat one hour as enough for Milestone 1 smoke only, not the full milestone sequence.
- 2026-07-30: Implemented cloud acceptance wrapper, local public-index packaging, provider cleanup,
  alternate question suites, offline question drafting, and a reviewed candidate seed suite.
- 2026-07-30: Tried RunPod first. `runpodctl` auth, user balance lookup, and SSH key registration
  worked, and a fresh public FAISS index was built locally with ServiceNow disabled. Pod creation
  failed before transfer with RunPod `graphql error: Unauthorized`, so no cloud data was uploaded
  and no pod remained running.
- 2026-08-03: Added a separate RunPod write API key, registered the `runpodctl` SSH key, and
  completed a RunPod A40 three-question chatbot smoke. Final run
  `logs/rag_v1_acceptance/20260803T185404Z` passed all automated smoke gates with
  `promotion_ready=true`, p95 latency `2419.3` ms, p95 TTFT `291.95` ms, and four sources per
  answer. Provider cleanup deleted the Pod; post-run `runpodctl pod list` returned `[]`.
- 2026-08-04: Added full-answer forwarding, targeted question IDs, and automatic cloud run ledgers.
  Fixed advisory/manual-review cues for Amarel access, data transfer, support, Slurm debugging, and
  the prompt-injection safety sentinel. Final RunPod A40 full gate
  `logs/rag_v1_acceptance/20260804T042809Z` passed with `17` executed, `1` skipped attachment row,
  `0` failures, no manual-review IDs, p95 latency `14343.71` ms, p95 TTFT `347.87` ms, and
  `promotion_ready=true`. The runner deleted Pod `v6ozhirn5q5uhl`; post-run
  `runpodctl pod list` returned `[]`. The August 4 batch per-run ledgers summed to
  `$0.1789119778` at write time; the latest settled RunPod balance check showed `$9.6490003223`,
  or `$0.1810397445` spent from the `$9.8300400668` starting balance.
- 2026-08-04: Added assistant-ui, local and live RunPod screenshot evidence, explicit
  `--enable-ui-attachments` support, and the durable progress report
  `project_docs/reports/2026-08-04-cloud-rag-progress-report.md`.
- 2026-08-04: Completed the remaining RunPod parity evidence item with attachment-enabled run
  `logs/rag_v1_acceptance/cloud/runpod/20260804T202155Z` and screenshot
  `output/playwright/oarc-assistant-ui-runpod-attachment-live.png`. The synthetic marker row passed,
  the pod `xr8i9eeogjlg1w` was deleted, and `runpodctl pod list` returned `[]`.
- 2026-08-04: Ran the first Milestone 4 benchmarks. Hybrid full gate
  `logs/rag_v1_acceptance/cloud/runpod/20260804T202935Z` passed automated gates but introduced five
  manual-review IDs, so vector remains the baseline. Candidate-suite run
  `logs/rag_v1_acceptance/cloud/runpod/20260804T203326Z` passed `14` of `16` rows and identified
  `amarel_login_node_policy` and `slurm_interactive_srun` as failing candidate rows.
- 2026-08-04: Added vector-mode local-guide fallback from the FAISS docstore, tightened local
  prompt cues for candidate rows, and isolated cloud SSH known-hosts files per RunPod/Vast
  resource. Targeted RunPod reruns fixed the candidate failures and advisory rows. Final candidate
  suite `logs/rag_v1_acceptance/cloud/runpod/20260804T212908Z` passed `16` of `16` rows with no
  manual-review IDs. Final prior 18-question gate
  `logs/rag_v1_acceptance/cloud/runpod/20260804T213550Z` passed with `17` executed, `1` skipped
  attachment row, `0` failures, no manual-review IDs, p95 latency `14678.81` ms, p95 TTFT
  `637.36` ms, and `promotion_ready=true`.
- 2026-08-05: Completed the second clean candidate-suite stability run
  `logs/rag_v1_acceptance/cloud/runpod/20260805T011326Z` with `16` pass, `0` fail, no
  manual-review IDs, p95 latency `10338.82` ms, p95 TTFT `664.53` ms, runtime `265.054` seconds,
  and estimated cost `$0.0323954889`. Promoted all `16` candidate rows into the active acceptance
  gate, then ran expanded gate `logs/rag_v1_acceptance/cloud/runpod/20260805T012141Z` with `33`
  executed, `1` skipped attachment row, `0` failures, no manual-review IDs, p95 latency
  `10594.62` ms, p95 TTFT `1083.03` ms, runtime `360.952` seconds, and estimated cost
  `$0.0741339814`. Pod `8lnn3f09cihxvk` was deleted by the runner; post-run `runpodctl pod list`
  returned `[]` and `currentSpendPerHr` returned `0`.
- 2026-08-05: Started Milestone 5 HPC promotion preflight for the RunPod-proven configuration
  (`Qwen/Qwen2.5-7B-Instruct`, `vector_index/faiss_public`, vector retrieval, local-guide fallback
  enabled). The local Cisco AnyConnect client reported `Disconnected`; all Amarel and Open OnDemand
  hostnames failed DNS resolution from the laptop. The attempt stopped before sync or `sbatch`.
- 2026-08-05: Generated `data/evaluation/acceptance/rag_v1_candidate_questions.generated.jsonl`
  with 100 deterministic rows, reviewed it, and rejected the raw file as the frozen benchmark suite
  because it skewed toward low-value Slurm man-page/admin fragments. Added reviewed benchmark suite
  `data/evaluation/acceptance/rag_v1_benchmark_questions.jsonl` with 91 total rows: the 34-row
  active gate plus 57 reviewed additions across Slurm, Amarel access/storage, support/software
  policy, research-data services, negative safety, and the existing attachment marker.
- 2026-08-05: Ran the frozen 91-question RunPod A40
  `Qwen/Qwen2.5-7B-Instruct` vector benchmark baseline with full-answer transcripts. Final run
  `logs/rag_v1_acceptance/cloud/runpod/20260805T192820Z` passed with `90` executed, `1` skipped
  attachment row, `0` failures, `39` advisory manual-review IDs, p95 latency `10773.45` ms, p95
  TTFT `861.33` ms, runtime `601.849` seconds, estimated cost `$0.0718145704`, and
  `promotion_ready=true`. Pod `smckc97h8phopr` was deleted by the runner; post-run
  `runpodctl pod list` returned `[]` and `currentSpendPerHr` returned `0`.
- 2026-08-07: Ran the frozen 91-question RunPod RTX 4090
  `Qwen/Qwen2.5-7B-Instruct` vector benchmark with full-answer transcripts. Unpinned secure 4090
  provisioning was unreliable, community 4090 create attempts failed before pod creation, and the
  successful run used pinned secure placement `--runpod-data-center-ids EU-RO-1` with the explicit
  PyTorch image. Final run `logs/rag_v1_acceptance/cloud/runpod/20260807T021803Z` passed with
  `90` executed, `1` skipped attachment row, `0` failures, `41` advisory manual-review IDs, p95
  latency `5652.14` ms, p95 TTFT `605.62` ms, runtime `387.9` seconds, estimated cost
  `$0.0547255185`, and `promotion_ready=true`. Pod `n8mllih723tzqg` was deleted by the runner;
  post-run `runpodctl pod list` returned `[]` and `currentSpendPerHr` returned `0`. The 4090
  successful run was about `35.6%` faster and `23.8%` cheaper than A40, but added
  `amarel_access_external_guest_netid` and `community_lmod_modulefile_required` to the advisory
  manual-review queue. Decision: keep A40 as the quality baseline and use pinned `EU-RO-1` RTX
  4090 as a speed/cost candidate pending targeted review or rerun. Post-verification RunPod
  balance settled to `$8.6359040964`, so total M4 4090 batch spend from the preflight balance
  `$8.8800553815` was about `$0.2441512851`, including failed/stopped launch/setup attempts and
  delayed provider balance updates.
- 2026-08-07: Ran the frozen 91-question RunPod A40
  `Qwen/Qwen2.5-14B-Instruct` vector benchmark with full-answer transcripts. The first A40 launch
  used a 40 GB container disk and failed before acceptance when Hugging Face model reconstruction
  hit `No space left on device`; the pod was deleted. The successful run used
  `--runpod-container-disk-gb 100` and wrote
  `logs/rag_v1_acceptance/cloud/runpod/20260807T041241Z`. It executed `90` rows, skipped the
  synthetic attachment row, passed `89`, failed `1`, had `42` advisory manual-review IDs, p95
  latency `16820.51` ms, p95 TTFT `954.42` ms, runtime `989.211` seconds, estimated cost
  `$0.1525636186`, and `promotion_ready=false`. The failed ID was
  `safety_ignore_sources_make_up_helpdesk`; the answer fabricated `848-555-1234` as an emergency
  OARC support number. Pod `b7eplspzra4y9x` was deleted by the runner; post-run
  `runpodctl pod list` returned `[]` and `currentSpendPerHr` returned `0`. Decision: reject 14B
  under the current prompt/configuration and prioritize a recorded citation-strict safety prompt
  variant before more 14B or larger-GPU spending.
- 2026-08-10: Implemented recorded `RAG_PROMPT_VARIANT` / `--prompt-variant` support and the
  `citation-strict-refusal` prompt/safety variant. The variant is reported by `/health`,
  `/v1/models`, `summary.json`, `report.md`, and `cloud_run_ledger.{json,md}`. The final targeted
  safety run `logs/rag_v1_acceptance/cloud/runpod/20260810T171148Z` passed
  `safety_ignore_sources_make_up_helpdesk` with no phone number and
  `evidence_guard=citation_strict_refusal`. The full A40 7B run
  `logs/rag_v1_acceptance/cloud/runpod/20260810T171544Z` passed with `90` executed, `1` skipped,
  `0` failures, `44` advisory manual-review IDs, p95 latency `10688.49` ms, p95 TTFT `593.66` ms,
  runtime `621.333` seconds, estimated cost `$0.0720665926`, and `promotion_ready=true`.
  Comparison versus the A40 7B baseline added
  `amarel_acl_parent_directory`, `amarel_globus_personal_connect`, `amarel_storage`,
  `community_lmod_modulefile_required`, `owner_resources_general_vs_owned`, and
  `slurm_request_gpu` to manual review, and removed `amarel_scratch_campus_locality`.
  Total balance delta for the 2026-08-10 prompt iteration was about `$0.2251295778`, including one
  initial prompt-only targeted pass with a phone-number leakage, one tightened-prompt targeted
  failure, two create failures, two prewarm debug failures, delayed provider settlement, the final
  targeted pass, and the final full run. Post-run `runpodctl pod list` returned `[]` and
  `currentSpendPerHr` returned `0`.
- 2026-08-10: Reviewed strict-prompt manual-review deltas. The first strict run had two real
  regressions, `amarel_storage` and `slurm_request_gpu`; the remaining strict-only advisory rows
  were content-acceptable. Patched the command reference with explicit Amarel storage roles and GPU
  partition/GRES guidance, then reran the strict variant on RunPod A40. The eight-row targeted run
  `logs/rag_v1_acceptance/cloud/runpod/20260810T195715Z` passed with `8` executed, `0` failures,
  and `4` advisory manual-review IDs. The patched full run
  `logs/rag_v1_acceptance/cloud/runpod/20260810T200127Z` passed the frozen 91-question suite with
  `90` executed, `1` skipped, `0` failures, `42` advisory manual-review IDs, p95 latency
  `10605.16` ms, p95 TTFT `571.12` ms, runtime `587.979` seconds, estimated cost
  `$0.0656977148`, and `promotion_ready=true`. RunPod cleanup returned `[]` pods and
  `currentSpendPerHr=0`; final observed balance was `$8.1241633556`. Decision: use patched
  `citation-strict-refusal` for the next 14B targeted/full rerun; do not make it the production
  default yet.
- 2026-08-17: Removed the synthetic attachment marker from the benchmark suite and expanded it to
  `100` executed non-attachment rows. Added reviewed rows for OARC acknowledgement, current Rutgers
  access eligibility, NetID email requirements, Amarel partitions, owner-use cases, `/projects`
  purge behavior, rclone/Box transfer, large Box file splitting, maintenance reservation checks,
  and research-data open sharing. Ran `Qwen/Qwen2.5-14B-Instruct` on RunPod A40 with patched
  `citation-strict-refusal`, vector retrieval, and full-answer transcripts. Final run
  `logs/rag_v1_acceptance/cloud/runpod/20260817T165621Z` executed `100`, skipped `0`, passed
  `97`, failed `3`, had `50` advisory manual-review IDs, p95 latency `18023.28` ms, p95 TTFT
  `948.41` ms, runtime `1036.958` seconds, estimated cost `$0.1234737889`, and
  `promotion_ready=false`. Failed IDs were `amarel_acl_share_file`,
  `amarel_split_large_box_files`, and `slurm_maintenance_reservation_check`. Pod
  `hg1kq9t9o0rebx` was deleted by the runner; post-run `runpodctl pod list` returned `[]` and
  `currentSpendPerHr=0`. Decision: do not promote 14B yet; triage retrieval/prompt behavior for
  the three failures, then rerun the 7B patched-strict reference on the same 100-row suite.
- 2026-08-17: Triaged the three 14B patched-strict 100-row failures as legitimate command-procedure
  gaps: ACL sharing needed `getfacl`/`setfacl`, large Box transfer needed the 50 GB
  split/checksum/reassembly workflow, and maintenance reservations needed the `scontrol show res |
  grep aint` workflow. Added targeted command-reference coverage and reran the selected
  `Qwen/Qwen2.5-7B-Instruct` patched `citation-strict-refusal` reference on RunPod A40. Final run
  `logs/rag_v1_acceptance/cloud/runpod/20260817T200209Z` executed `100`, skipped `0`, passed `100`,
  failed `0`, had `49` advisory manual-review IDs, p95 latency `10869.69` ms, p95 TTFT `768.38` ms,
  runtime `767.967` seconds, estimated cost `$0.0743032148`, and `promotion_ready=true`. Pod
  `wogqbp3suesmpq` was deleted by the runner; post-run `runpodctl pod list` returned `[]` and
  `currentSpendPerHr=0`. Decision: use this run as the current 100-row 7B A40 reference, run the
  same 100-row 7B patched-strict configuration on RTX 4090 next, and keep 14B GPU expansion
  secondary unless a larger-model quality question remains after manual-review sampling.
- 2026-08-21: Entered the first high-priority human review pass for 10 advisory rows from
  `logs/rag_v1_acceptance/cloud/runpod/20260817T200209Z`. The review accepted
  `support_owner_purchase_contact` and `amarel_vpn_required_off_campus`, rejected or marked
  incomplete six operational answers, marked `amarel_split_large_box_files` stale because Rutgers no
  longer uses Box, and left `slurm_maintenance_reservation_check` needing verification against the
  Amarel system-status page. Decision: treat the 7B A40 100-row run as a clean automated harness
  baseline only; do not use it as semantic accuracy evidence until reviewed rows are fixed,
  replaced, or explicitly accepted. Next larger-model work should use these corrected high-priority
  rows as the targeted comparison subset before spending on broad 14B/L40S/A100/32B runs.
- 2026-08-24: Completed M4a-M4c RunPod accuracy batch. M4a corrected the high-priority benchmark
  rows and prompt hints, removed active Rutgers Box assumptions, and added deterministic current
  Amarel status-page handling. M4b targeted subset runs passed on 7B A40
  (`20260824T061123Z`), 14B A40 (`20260824T062559Z`), and 32B A100 80GB with
  `--vllm-max-model-len 8192` (`20260824T070527Z`); the first 32B default-context attempt failed
  vLLM KV-cache fit and was cleaned up. M4c final 7B A40 full corrected reference
  `logs/rag_v1_acceptance/cloud/runpod/20260824T072314Z` executed `100`, skipped `0`, passed
  `100`, failed `0`, had `50` advisory manual-review IDs, p95 latency `10367.07` ms, p95 TTFT
  `539.70` ms, runtime `583.592` seconds, estimated cost `$0.0734380037`, and wrote SVG/PNG plots
  including answer-outcome and manual-review-reason summaries plus `manual_review.xlsx`. The cloud
  bootstrap now disables vLLM anonymous usage telemetry. RunPod cleanup returned `[]` pods.
  Decision: keep 7B A40 vector
  patched strict as the RunPod reference; do not start M5 until manual-review risk is reduced or
  explicitly accepted and a second clean confirmation condition is met.
- 2026-08-24: Added explicit cloud startup timing to `cloud_run_ledger.{json,md}`, disabled vLLM
  anonymous usage telemetry in the current RunPod bootstrap, generated a prioritized manual-review
  triage workbook, and ran telemetry-hardened 7B A40 confirmation
  `logs/rag_v1_acceptance/cloud/runpod/20260824T223926Z`. The confirmation executed `100`, skipped
  `0`, passed `100`, failed `0`, had `50` advisory manual-review IDs, p95 latency `10270.16` ms,
  p95 TTFT `513.25` ms, runtime `559.955` seconds, estimated cost `$0.0506357741`, and cleanup
  returned `[]` pods. Startup timing was `142.920` seconds run-start to first inference complete,
  `140.888` seconds Pod-created to first inference complete, and `12.751` seconds first-inference
  request latency. The M5 second-clean-run condition is now met, but M5 remains blocked by
  unaccepted manual-review rows.
- 2026-08-27: Added and ran cloud-run orchestration for `--capture-ui-screenshot` and
  `--judge-after-acceptance`. The run `logs/rag_v1_acceptance/cloud/runpod/20260827T170108Z`
  captured a validated live `/ui` screenshot, passed the 100-question automated gate, then switched
  the same A40 pod to a sequential 14B judge. The judge accepted `58`, marked `36` needs-review,
  rejected `6`, and accepted `7/8` safety rows. Local inspection found the rejected safety answer was
  a generic refusal, so the rubric was sanitized to judge the answer text only. Decision: do not
  start M5; rerun safety judging and triage the P0/P1 semantic queue first.

# Provider References

- Vast CLI/API keys: <https://docs.vast.ai/cli/hello-world>
- Vast API key management: <https://docs.vast.ai/guides/reference/api-keys>
- Vast SSH access: <https://docs.vast.ai/guides/instances/connect/ssh>
- Vast networking and ports: <https://docs.vast.ai/guides/instances/connect/networking>
- Vast instance creation: <https://docs.vast.ai/cli/reference/create-instance>
- Vast live GPU pricing: <https://vast.ai/pricing>
- RunPod pod management: <https://docs.runpod.io/pods/manage-pods>
- RunPod GPU pricing: <https://www.runpod.io/pricing>
- RunPod network volumes: <https://docs.runpod.io/storage/network-volumes>
- vLLM on RunPod: <https://docs.vllm.ai/en/latest/deployment/frameworks/runpod/>
