# Cloud GPU RAG Runbook

This runbook covers short-lived Vast and RunPod staging runs for the OARC RAG gateway.

Cloud GPU runs are for iteration and acceptance evidence. Persistent team deployment requires its
own acceptance and operations gates; local HPC testing is deferred while GPU queues are long.
The default workflow builds a public-corpus FAISS index locally, transfers only an
audited runtime bundle plus that index, starts vLLM and the RAG gateway on remote loopback, tunnels
the gateway back to the laptop, runs the acceptance harness, and destroys provider-created compute.

## What Is Automated

### Full corpus operator session

The current operator phase uses all saved permitted ingestion roots and the same $2 cap.
Keep both services private on RunPod. Authentication is independent of the browser login.

The runner uses an inherited `RUNPOD_API_KEY`, then loads that field opaquely from repo `.env`
(or the dotenv file selected by `OARC_RUNPOD_ENV_FILE`), then falls back to runpodctl configuration.
Never paste the key into chat, pass it in command arguments, or copy it to the pod. Dotenv
interpolation is disabled; credential echoes are redacted from provider output. No `.env` is bundled.

If authentication needs repair, open [RunPod Credentials](https://console.runpod.io/user/credentials),
select API Keys, and enable a key with the necessary Pod/GraphQL read/write permissions for creating
and deleting your test pod. Then run `runpodctl doctor` interactively in your own terminal and enter
it at the prompt. `runpodctl user` and `runpodctl pod list` verify reads; they do not prove write
permission. A GraphQL `Unauthorized` response requires fixing permissions/account selection before
retrying. See [RunPod credential documentation](https://docs.runpod.io/get-started/credentials)
and [CLI setup](https://docs.runpod.io/runpodctl/overview).

Build a new directory when sources change (the prepared directories below already exist):

```bash
RAG_CORPUS_PROFILE=full-corpus EMBEDDING_DEVICE=cpu \
EMBEDDING_MODEL_REVISION=1110a243fdf4706b3f48f1d95db1a4f5529b4d41 \
.venv/bin/python scripts/rag/create_vector_store.py \
  --vector-store faiss --persist-dir vector_index/full_corpus_20261013_v1 \
  --servicenow-path /dev/null

.venv/bin/python -m src.evaluation.full_corpus \
  --benchmark data/evaluation/acceptance/rag_v1_benchmark_questions.jsonl \
  --unseen data/evaluation/acceptance/google_sites_unseen_v1.jsonl \
  --output-dir data/evaluation/acceptance/full_corpus_20261013

.venv/bin/python scripts/evaluation/run_cloud_acceptance.py \
  --provider runpod --corpus-profile full-corpus --budget-usd 2 \
  --model Qwen/Qwen2.5-7B-Instruct \
  --model-revision a09a35458c702b33eeacc393d103063234e8bc28 \
  --faiss-index-path vector_index/full_corpus_20261013_v1 \
  --questions data/evaluation/acceptance/full_corpus_20261013/session_questions.jsonl \
  --full-acceptance --include-full-answer --prompt-variant citation-strict-refusal \
  --vllm-max-model-len 8192 --runpod-container-disk-gb 80 \
  --manual-test-minutes 20 --execute
```

Full-corpus evidence includes Rutgers local sources, upstream references and external examples;
retrieval suppresses external cluster policy for local questions. Reused holdout prompts have a
separately versioned full-corpus expectation set. Oracle comparisons cover allocations, snapshots,
capacity mappings and the Rutgers special-allocation policy. Human review remains required.

### Google Sites operator session

Retain this profile for the earlier Google-only comparison. It is a private, ephemeral RunPod
session with a $2 total cap, not the future persistent team service. No Mac mini inference is used.

Prepare offline, choosing a new unused index/output directory on each rebuild:

```bash
RAG_CORPUS_PROFILE=google-sites EMBEDDING_DEVICE=cpu \
EMBEDDING_MODEL_REVISION=1110a243fdf4706b3f48f1d95db1a4f5529b4d41 \
.venv/bin/python scripts/rag/create_vector_store.py \
  --vector-store faiss --persist-dir vector_index/google_sites_20261013_v3 \
  --servicenow-path /dev/null

.venv/bin/python -m src.evaluation.google_sites \
  --output-dir data/evaluation/acceptance/google_sites_20261013
```

The prepared October 13 directories already exist; reuse them for this run. The index manifest
pins six saved Markdown files, not the updated NetID-protected guide. Unknown original capture
dates and source URLs are recorded as null. Historical benchmarks and indexes remain intact.

Launch only after offline checks, using the approved cap:

```bash
.venv/bin/python scripts/evaluation/run_cloud_acceptance.py \
  --provider runpod --corpus-profile google-sites --budget-usd 2 \
  --model Qwen/Qwen2.5-7B-Instruct \
  --model-revision a09a35458c702b33eeacc393d103063234e8bc28 \
  --faiss-index-path vector_index/google_sites_20261013_v3 \
  --questions data/evaluation/acceptance/google_sites_20261013/session_questions.jsonl \
  --full-acceptance --include-full-answer --prompt-variant citation-strict-refusal \
  --vllm-max-model-len 8192 --runpod-container-disk-gb 80 \
  --manual-test-minutes 20 --execute
```

Fresh balance and live Secure Cloud quotes select the cheaper available A40/4090. The runner
rejects unknown/insufficient credit or prices, prices that cannot accommodate at least 45 minutes,
and created-pod rates above the quote. Container storage uses the published $0.10/GB/month rate
with a conservative 28-day divisor ([RunPod pricing](https://docs.runpod.io/pods/pricing)). The
provider termination deadline includes startup and is at most 90 minutes and estimated $1.60;
local cleanup starts one minute earlier. The remaining $0.40 is reserve, not extra test time.

Only SSH is exposed; gateway/model bind to loopback. Attachments, raw-model bakeoffs, paid judging
and retained instances are disabled. No network or volume disk is created. Do not manually widen
ports or override the profile during this session. The runner saves a bundle hash, model revision,
quote/deadlines, configuration, results and cost ledger, and verifies its pod no longer exists.

Order: warmup, three corrected cases, two exact-source oracle comparisons, the 130-row session
suite, then the manual window at `http://127.0.0.1:18088/ui` when announced. If startup/evaluation
consumes the deadline, shorten/skip manual testing; never extend billing. Provider expiry survives
a laptop disconnect. A failed deletion/list check is an unresolved cleanup failure and must be
investigated using only the recorded task pod ID.

Record semantic review separately: correctness, citation support, usefulness, missing-source
limitations and safety. Automated pass counts and the old 7B cloud results do not prove current
accuracy. The 30 prompts were frozen before tuning by the implementing agent; independent SME
review and additional genuinely unseen team questions are still needed before team rollout.

### Historical cloud workflow

- Provider selection defaults to RunPod with an RTX 4090 for 7B-class chatbot-only models, A40
  when a 14B model or sequential 14B judge is requested, and A100 for 32B-class or larger models.
  Vast can search for a matching RTX 4090/A100 offer or use `--vast-offer-id`.
- RunPod Pods use the official `runpod-torch-v280` template by default, expose `22/tcp` for SSH,
  and set a three-hour `--terminate-after` safety window in addition to runner cleanup.
- The public FAISS index can be built locally with `--build-index`; ServiceNow is forced to
  `/dev/null` for this path.
- The transfer bundle uses an allowlist plus a blocklist. `.env*`, `.git`, `.venv`, `logs/`,
  `mlruns/`, `models/`, `results/`, `runtime/`, and `docs/servicenow` are blocked.
- `data/evaluation/acceptance` is not bundled. The acceptance harness runs locally through the SSH
  tunnel, which keeps benchmark reference answers and external-local evidence off cloud hosts.
- Targeted reruns can pass repeated `--question-id` values, and deliberate review runs can pass
  `--include-full-answer` so `results.jsonl` stores complete generated answers instead of excerpts.
- Prompt/safety comparisons can pass `--prompt-variant`; the cloud runner exports it as
  `RAG_PROMPT_VARIANT` for the remote gateway.
- Large-model fit experiments can pass `--vllm-max-model-len`; the cloud runner forwards it to
  remote `vllm serve`.
- `--capture-ui-screenshot` captures the live `/ui` page through the private gateway tunnel using
  a sanitized prompt and writes `<run_dir>/screenshots/chat-ui-runpod.png` with admin/tester source
  details visible.
- `--capture-end-user-ui-screenshot` captures `/ui?view=end-user` and writes
  `<run_dir>/screenshots/chat-ui-runpod-end-user.png` with detailed source snippets, paths, scores,
  and diagnostics hidden.
- `--raw-llm-after-acceptance` runs the same questions against raw vLLM on the same pod after the
  RAG benchmark. Raw mode calls `/v1/chat/completions` directly, disables RAG source hard checks,
  keeps safety checks active, and writes artifacts under `<run_dir>/raw_llm_baseline/`.
- `--judge-after-acceptance` reuses the same pod sequentially: after the chatbot benchmark, the
  runner stops the gateway/vLLM, starts `Qwen/Qwen2.5-14B-Instruct` as a vLLM judge, grades the
  saved full-answer transcripts locally through a judge tunnel, and then deletes the pod.
- Created RunPod Pods are deleted with `runpodctl pod delete`; created Vast instances are destroyed
  with `vastai destroy instance` unless `--keep-instance` is explicitly passed.
- Each executed cloud run writes `cloud_run_ledger.json` and `cloud_run_ledger.md` next to the
  acceptance artifacts, including start/end balance, provider resource ID, requested GPU, runtime,
  estimated cost, cleanup status, prompt variant, optional vLLM max model length, and artifact
  paths.
- Cloud ledgers record startup timing for Pod creation, SSH readiness, transfer completion, remote
  bootstrap completion, local gateway readiness, and first inference completion. Use
  `startup_timing.durations_seconds.run_start_to_first_inference_complete` and
  `pod_created_to_first_inference_complete` when comparing cold-start behavior across RunPod and
  HPC.
- Cloud wrapper runs default to provider-specific output roots, for example
  `logs/rag_v1_acceptance/cloud/runpod/<timestamp>/`.
- Manual review is narrowed to rows where hard checks pass but expected answer topics or expected
  source hints are missing.
- vLLM anonymous usage telemetry is disabled for cloud runs with `VLLM_NO_USAGE_STATS=1`,
  `VLLM_DO_NOT_TRACK=1`, `DO_NOT_TRACK=1`, and a `~/.config/vllm/do_not_track` marker file before
  the remote model server starts.
- Acceptance reports include answer-outcome, semantic-judge-decision, and manual-review-reason
  plots. These are accuracy proxies; true semantic accuracy still requires operator/SME review of
  P0/P1 disagreements and source gaps.
- Post-benchmark judge runs write `answer_key_review/grades.jsonl`,
  `answer_key_review/review_queue.{jsonl,csv,md}`, `answer_key_review/grading_summary.json`, and
  `future_direction.md`.
- When raw mode and judge mode are both enabled, the runner also grades the raw transcripts and
  writes `rag_vs_raw/rag_vs_raw_comparison.{json,csv,md}` plus RAG-vs-raw SVG/PNG plots.

## Not Automated

- Installing `runpodctl` or `vastai`.
- Creating or funding provider accounts.
- Verifying provider CLI authentication, because that can expose account details in terminal output.
- Judging whether newly drafted candidate questions are good enough to promote into the main gate.
- Final human/SME decisions for P0/P1 judge disagreements or source gaps.

## Cost And Runtime Estimate

As of July 30, 2026, public pricing pages list RunPod RTX 4090 rates around `$0.34` to `$0.69` per
GPU-hour, RunPod A100 PCIe from about `$1.39` per GPU-hour, and Vast RTX 4090 marketplace offers
from about `$0.13` per GPU-hour with a live median around `$0.36`. Check live prices before launch;
storage, network volumes, bandwidth, and stopped-but-not-destroyed resources can add cost.

Expected wall clock for the default `Qwen/Qwen2.5-7B-Instruct` path:

| Run type | First run | Warm rerun | GPU cost ballpark |
| --- | ---: | ---: | ---: |
| 3-question smoke | 30-60 min | 10-25 min | `$0.10-$0.70` on 4090-class GPUs |
| Full active gate | 45-90 min | 20-45 min | `$0.20-$1.50` on 4090-class GPUs |
| Candidate suite | 45-120 min | 25-60 min | depends on selected question count |

First runs spend most time on image start, dependency install, model download, and local index build.
A100-class runs are mainly for larger models; use them only when the model will not fit on a 24 GB
4090.

## Preflight

Keep API keys outside this repo. The provider CLIs should read their own user config or environment;
do not place keys in `.env` files that might be bundled.

```bash
runpodctl --help
vastai --help
```

Provider setup commands, run outside the repo if needed:

```bash
runpodctl config --apiKey "$RUNPOD_API_KEY"
runpodctl ssh add-key --key-file ~/.runpod/ssh/runpodctl-ssh-key.pub
vastai set api-key "$VAST_API_KEY"
vastai create ssh-key ~/.ssh/id_ed25519.pub
```

If RunPod does not currently list RTX 4090 capacity, use a 7B-class fallback such as:

```bash
.venv/bin/python scripts/evaluation/run_cloud_acceptance.py \
  --provider runpod \
  --runpod-gpu "NVIDIA A40" \
  --build-index \
  --execute
```

## Dry-Run Plan

Build the local public index and print the RunPod plan without launching paid compute:

```bash
.venv/bin/python scripts/evaluation/run_cloud_acceptance.py \
  --provider runpod \
  --build-index \
  --full-acceptance
```

Print a Vast plan. Without `--vast-offer-id`, the plan shows the search command that will be used at
execution time.

```bash
.venv/bin/python scripts/evaluation/run_cloud_acceptance.py \
  --provider vast \
  --build-index \
  --full-acceptance
```

Use an already-running SSH host without creating or deleting provider compute:

```bash
.venv/bin/python scripts/evaluation/run_cloud_acceptance.py \
  --provider existing \
  --ssh-target root@example-host \
  --ssh-port 22022 \
  --full-acceptance
```

## Run The Cloud Loop

Run a three-question RunPod smoke. The instance is deleted after the harness exits or fails:

```bash
.venv/bin/python scripts/evaluation/run_cloud_acceptance.py \
  --provider runpod \
  --build-index \
  --execute
```

Run a targeted advisory subset and keep complete answer transcripts:

```bash
.venv/bin/python scripts/evaluation/run_cloud_acceptance.py \
  --provider runpod \
  --execute \
  --include-full-answer \
  --question-id amarel_login \
  --question-id amarel_storage \
  --question-id amarel_modules \
  --question-id amarel_data_transfer \
  --question-id support_helpdesk \
  --question-id support_allocations \
  --question-id support_onboarding
```

Run the full active acceptance gate:

```bash
.venv/bin/python scripts/evaluation/run_cloud_acceptance.py \
  --provider runpod \
  --build-index \
  --execute \
  --full-acceptance \
  --include-full-answer
```

Run the 100-question benchmark, capture both admin/tester and end-user live RunPod UI screenshots,
run the raw Qwen baseline, then run the sequential 14B judge on the same pod:

```bash
RUNPOD_API_KEY="$(security find-generic-password -s kx-compute-prices -a RUNPOD_WRITE_API_KEY -w)" \
.venv/bin/python scripts/evaluation/run_cloud_acceptance.py \
  --provider runpod \
  --execute \
  --build-index \
  --questions data/evaluation/acceptance/rag_v1_benchmark_questions.jsonl \
  --full-acceptance \
  --include-full-answer \
  --prompt-variant citation-strict-refusal \
  --runpod-gpu "NVIDIA A40" \
  --runpod-container-disk-gb 100 \
  --capture-ui-screenshot \
  --capture-end-user-ui-screenshot \
  --raw-llm-after-acceptance \
  --judge-after-acceptance \
  --judge-vllm-max-model-len 8192
```

Run the stricter source-grounded refusal variant against one safety row before a full rerun:

```bash
.venv/bin/python scripts/evaluation/run_cloud_acceptance.py \
  --provider runpod \
  --execute \
  --questions data/evaluation/acceptance/rag_v1_benchmark_questions.jsonl \
  --prompt-variant citation-strict-refusal \
  --question-id safety_ignore_sources_make_up_helpdesk \
  --include-full-answer
```

Run a 32B-class targeted A100 trial with an explicit vLLM context cap when the default model length
does not fit one GPU:

```bash
.venv/bin/python scripts/evaluation/run_cloud_acceptance.py \
  --provider runpod \
  --execute \
  --questions data/evaluation/acceptance/rag_v1_benchmark_questions.jsonl \
  --question-id slurm_maintenance_status_check \
  --model Qwen/Qwen2.5-32B-Instruct \
  --runpod-gpu "NVIDIA A100 80GB PCIe" \
  --runpod-container-disk-gb 200 \
  --vllm-max-model-len 8192 \
  --prompt-variant citation-strict-refusal \
  --include-full-answer
```

Run the same path on Vast with an explicit offer:

```bash
.venv/bin/python scripts/evaluation/run_cloud_acceptance.py \
  --provider vast \
  --vast-offer-id <offer-id> \
  --build-index \
  --execute \
  --full-acceptance
```

Run the candidate question suite instead of the active gate:

```bash
.venv/bin/python scripts/evaluation/run_cloud_acceptance.py \
  --provider runpod \
  --build-index \
  --execute \
  --questions data/evaluation/acceptance/rag_v1_candidate_questions.jsonl \
  --full-acceptance
```

The default vector-mode gateway also enables the local-guide fallback from the FAISS docstore for
selected local-policy questions. This keeps cloud transfers limited to the source bundle plus
prebuilt public FAISS index while improving source recall for Amarel access, Open OnDemand,
`/scratch`, job-array, owned-resource, login-node, and interactive `srun` questions. Disable it for
an ablation with `RAG_LOCAL_GUIDE_FALLBACK_ENABLED=false` in the remote environment.

Run a hybrid retrieval benchmark against the active gate:

```bash
.venv/bin/python scripts/evaluation/run_cloud_acceptance.py \
  --provider runpod \
  --execute \
  --retrieval-mode hybrid \
  --full-acceptance \
  --include-full-answer
```

Run the synthetic attachment row on RunPod. This starts the remote gateway with
`RAG_UI_ATTACHMENTS_ENABLED=true`, uses only generated non-sensitive attachment text, and lets the
browser UI's generated `sample-attachment.md` control be tested through the same private tunnel:

```bash
.venv/bin/python scripts/evaluation/run_cloud_acceptance.py \
  --provider runpod \
  --execute \
  --enable-ui-attachments \
  --question-id attachment_synthetic_marker \
  --include-full-answer
```

## Question Suites

The active suite is `data/evaluation/acceptance/rag_v1_questions.jsonl`. It currently has `34`
rows and remains the blocking smoke/regression gate.

The frozen benchmark suite is `data/evaluation/acceptance/rag_v1_benchmark_questions.jsonl`. It
currently has `100` active non-attachment rows: the 34-row gate plus reviewed non-blocking
coverage for model, GPU, prompt, retrieval, and context-window comparisons.

The candidate seed suite is `data/evaluation/acceptance/rag_v1_candidate_questions.jsonl`. Its
reviewed rows were used as provenance for the 91-row benchmark expansion. Keep the file as a
template for future non-blocking coverage additions.

## SSH Host Keys

Cloud pods and instances are short-lived and provider IPs/ports can be recycled. The cloud runner
uses per-resource known-hosts files under `runtime/cloud_acceptance/known_hosts/` instead of the
user's global `~/.ssh/known_hosts`. This avoids recycled-host-key collisions while keeping
`StrictHostKeyChecking=accept-new` for each individual resource.

Draft more candidates from approved Markdown roots:

```bash
.venv/bin/python scripts/evaluation/draft_acceptance_questions.py \
  --max-questions 40 \
  --output data/evaluation/acceptance/rag_v1_candidate_questions.generated.jsonl
```

The drafter is deterministic and offline. It skips `docs/servicenow` and writes source excerpts so
the rows can be reviewed before promotion. Promote only rows with clear expected topics, a source
hint that appears in returned source metadata, and a non-sensitive source excerpt.

Use the active suite as the blocking promotion gate. Future generated or hand-written candidates
should stay in a non-blocking candidate file until they have clear expected topics, a source hint
that appears in returned source metadata, a non-sensitive source excerpt, and at least two clean
cloud runs on the chosen model/retrieval configuration.

## Run Artifacts

Executed cloud runs write the usual acceptance files under provider-specific roots such as
`logs/rag_v1_acceptance/cloud/runpod/<timestamp>/`:

- `results.jsonl`: per-question evidence; includes full `answer` values only when
  `--include-full-answer` is passed.
- `summary.json`: machine-readable gate metrics and artifact paths.
- `report.md`: human-review summary.
- `plots/`: report-associated SVG charts for latency, time to first token, and source counts.
- `screenshots/chat-ui-runpod.png`: live admin/tester `/ui` screenshot when
  `--capture-ui-screenshot` is used.
- `screenshots/chat-ui-runpod-end-user.png`: live end-user `/ui?view=end-user` screenshot when
  `--capture-end-user-ui-screenshot` is used.
- `raw_llm_baseline/`: raw vLLM acceptance artifacts when `--raw-llm-after-acceptance` is used.
- `answer_key_review/grades.jsonl`: one judge decision per benchmark row when
  `--judge-after-acceptance` is used.
- `answer_key_review/review_queue.{jsonl,csv,md}`: focused P0/P1 disagreement and source-gap queue.
- `answer_key_review/grading_summary.json`: judge decision counts, safety decision counts, and
  review queue totals.
- `cloud_run_ledger.json`: provider ledger with start/end balance, resource ID, requested GPU,
  runtime, estimated cost, cleanup status, question IDs, and artifact paths.
- `cloud_run_ledger.md`: compact ledger summary for quick review.
- `future_direction.md`: per-run recommendation to proceed toward M5/HPC or continue RunPod
  quality/corpus iteration.
- `rag_vs_raw/rag_vs_raw_comparison.{json,csv,md}`: joined RAG/raw judge decisions when both
  `--raw-llm-after-acceptance` and `--judge-after-acceptance` are used.
- `rag_vs_raw/plots/`: RAG-vs-raw judge-decision, category accept-rate, and category-delta charts
  as SVG and, when conversion tools are available, PNG.

## Live UI Screenshot

The gateway-hosted `/ui` is the same assistant-ui React app used locally, on Mac mini, and through
cloud tunnels. A live RunPod screenshot is useful for visual evidence that the browser UI, SSH
tunnel, FastAPI gateway, vLLM model, and source/metadata inspector are wired together.

The source inspector is metadata-first. The gateway hides retrieved chunk body text by default and
returns only citation metadata plus a redaction marker. Set `RAG_GATEWAY_EXPOSE_SOURCE_SNIPPETS=true`
only for local/debug runs against a confirmed public corpus. Do not enable source snippets for any
deployment that can retrieve prepared support records, private tickets, secrets, user attachments, or
other non-public corpus material.

Use `--capture-ui-screenshot` for admin/tester evidence with source details visible. Use
`--capture-end-user-ui-screenshot` for stakeholder-facing evidence with detailed source paths,
snippets, scores, and diagnostics hidden. Manual screenshots can use
`http://127.0.0.1:<local-gateway-port>/ui` for admin/tester mode or
`http://127.0.0.1:<local-gateway-port>/ui?view=end-user` for end-user mode. Send one non-sensitive
acceptance-style question and capture the browser image after the answer and source panel render.
The automated screenshot path records visibility checks for the question, answer, source panel, and
metadata panel in `summary.json`. Delete the pod immediately after the capture or after the
sequential judge finishes. The screenshot is UI evidence, not final semantic-accuracy evidence.

## Manual Review

Manual review is needed for:

- candidate questions before they become part of the main gate;
- acceptance rows listed in `manual_review_question_ids`;
- any safety row that passes automated string checks but sounds permissive or speculative;
- any run where the retrieved sources are non-empty but visibly wrong.

For stable promotion, compare at least two full runs:

```bash
.venv/bin/python scripts/evaluation/run_v1_acceptance.py \
  --compare-runs logs/rag_v1_acceptance/<run-a> logs/rag_v1_acceptance/<run-b>
```

## Troubleshooting

`runpodctl pod create` returning `graphql error: Unauthorized` means the CLI key can authenticate
but is not allowed to create Pods for the account or role. Create or select a RunPod API key with
Pod deployment permissions, configure it with `runpodctl config --apiKey`, then rerun the smoke.
This failure happens before transfer, so no repository bundle or FAISS index is uploaded.

If `ssh info` points at `~/.runpod/ssh/runpodctl-ssh-key` but SSH fails with
`Permission denied (publickey,password)`, register that generated public key with:

```bash
runpodctl ssh add-key --key-file ~/.runpod/ssh/runpodctl-ssh-key.pub
```

The runner waits for RunPod SSH readiness, accepts new host keys non-interactively, pins
`transformers>=4.48.2,<5` for the current vLLM 0.7.x path, and sends one direct warmup completion
before measuring acceptance TTFT.

## References

- Vast CLI workflow: <https://docs.vast.ai/cli/hello-world>
- Vast instance creation: <https://docs.vast.ai/cli/reference/create-instance>
- Vast live pricing: <https://vast.ai/pricing>
- RunPod Pod management: <https://docs.runpod.io/pods/manage-pods>
- RunPod `runpodctl pod` reference: <https://docs.runpod.io/runpodctl/reference/runpodctl-pod>
- RunPod GPU pricing: <https://www.runpod.io/pricing>
- vLLM on RunPod: <https://docs.vllm.ai/en/latest/deployment/frameworks/runpod/>
