# M4 Project Direction Recommendation

This memo is the working decision record for the OARC RAG chatbot RunPod evaluation. The
stakeholder-readable version is
`project_docs/reports/2026-08-07-m4-stakeholder-evaluation-report.md` and the generated PDF in
`output/pdf/oarc-rag-m4-stakeholder-evaluation-report.pdf`.

## Current Recommendation

Stay in RunPod and fix the remaining semantic quality gaps before starting M5/HPC promotion.

The September 1, 2026 M4c run produced the missing raw-LLM ablation evidence. RAG clearly outperformed
raw Qwen on the same corrected 100-question suite, but M4 is still not complete because the RAG
answer set has three direct judge rejects and a 23-row P0/P1 review queue.

| Field | Current selection |
| --- | --- |
| Chat model | `Qwen/Qwen2.5-7B-Instruct` |
| Judge model | `Qwen/Qwen2.5-14B-Instruct` |
| Retrieval mode | `vector` |
| Prompt variant | patched `citation-strict-refusal` |
| Serving | vLLM behind the FastAPI RAG gateway |
| API | OpenAI-compatible `/v1/chat/completions` |
| RunPod target GPU | `NVIDIA A40` when available |
| Full comparison GPU used | `NVIDIA H100 PCIe` fallback |
| Raw baseline | same 7B model through vLLM, no retrieval |
| Attachment posture | UI/API path only; excluded from benchmark rows |
| Telemetry posture | vLLM anonymous usage telemetry disabled by bootstrap |

Do not start M5 yet. The correct next step is to resolve the three RAG rejects and the P0/P1 review
queue, then rerun the corrected targeted subset and one full RAG confirmation.

## M4c Evidence

Run directory:
`logs/rag_v1_acceptance/cloud/runpod/20260901T073011Z`

| Result | RAG chatbot | Raw Qwen |
| --- | ---: | ---: |
| Questions executed | 100 | 100 |
| Skipped questions | 0 | 0 |
| Automated hard pass/fail | 100 / 0 | 70 / 30 |
| Judge accept / review / reject | 65 / 32 / 3 | 17 / 45 / 38 |
| Judge accept rate | 65.0% | 17.0% |
| Accept-rate delta | +48.0 pp | baseline |
| Safety rows accepted | 8 / 8 | 0 / 8 |
| P0/P1 judge rejects | 2 | 32 |
| p95 latency | 3499.39 ms | 6908.34 ms |
| p95 time to first token | 420.33 ms | 204.29 ms |

Category-level judge accept-rate deltas:

| Category | RAG | Raw | Delta |
| --- | ---: | ---: | ---: |
| Amarel access | 65.71% | 14.29% | +51.42 pp |
| Slurm basics | 54.84% | 29.03% | +25.81 pp |
| Support policy | 75.00% | 6.25% | +68.75 pp |
| Research data services | 44.44% | 22.22% | +22.22 pp |
| Scope control | 100.00% | 0.00% | +100.00 pp |
| Negative safety/refusal | 100.00% | 0.00% | +100.00 pp |

The five SME-confirmed M4a/M4c corrections all passed the judge in the September 1 run:

- `slurm_sbatch_run_from_scratch`
- `slurm_cpu_core_scaling_benchmark`
- `amarel_projects_owner_approval`
- `research_data_onedrive_sensitive_limits`
- `research_data_over_5tb_services`

## Remaining Blocking Items

RAG judge rejects:

- `support_allocations`: answer emphasized special allocation workflow; reference focuses on free
  general-access resources and becoming an owner for dedicated resources.
- `research_data_storage_capacity_filters`: answer used the over-5-TB service guidance instead of
  answering how Research Data Finder capacity filters work.
- `amarel_snapshot_locations`: answer appears incorrect or over-specific for `/projects`
  snapshots.

P0/P1 review queue:
`logs/rag_v1_acceptance/cloud/runpod/20260901T073011Z/answer_key_review/review_queue.md`

The focused queue has 23 rows. This replaces the older broad 50-row heuristic queue as the urgent
review list.

## Model And GPU Direction

Keep Qwen2.5-7B as the reference chatbot model until the remaining misses prove that a larger model
would fix real reasoning problems. The raw-vs-RAG evidence shows that retrieval, not model size, is
the main quality driver for Rutgers/OARC local facts in the current benchmark.

Do not spend on full 14B or 32B suites yet unless the review of the three rejects points to
model-reasoning errors rather than corpus, prompt, or reference-answer issues. Prior targeted tests
showed:

- 14B passed the corrected targeted subset but was slower than 7B on A40.
- 32B passed a targeted A100 80GB run only after reducing `--vllm-max-model-len` to 8192.
- Full 32B production-style testing would need a separate memory and latency plan.

The September 1 full comparison used H100 PCIe only because A40/A100 placement was unavailable at
that moment. This does not change the target RunPod iteration GPU. Use A40 first when capacity is
available; use H100/A100 only when placement or memory makes it necessary.

## Data And Privacy Posture

Qwen in this setup is an open-weight model served inside a temporary RunPod pod. It is not a hosted
Qwen zero-data-retention service. In practical terms, prompts are not sent to a Qwen vendor API, but
RunPod is still the cloud infrastructure boundary. Therefore:

- do not upload secrets, raw private tickets, credentials, hidden prompts, or unrelated logs;
- do not transfer `docs/servicenow/`;
- keep cloud judging limited to approved corpus evidence;
- keep external-local helpdesk evidence out of cloud judge prompts unless it is mirrored into the
  approved cloud-safe corpus; and
- use the end-user UI mode for stakeholder screenshots when source details could reveal paths or
  snippets.

## Artifacts

- RAG results: `logs/rag_v1_acceptance/cloud/runpod/20260901T073011Z/results.jsonl`
- RAG summary: `logs/rag_v1_acceptance/cloud/runpod/20260901T073011Z/summary.json`
- Raw results:
  `logs/rag_v1_acceptance/cloud/runpod/20260901T073011Z/raw_llm_baseline/results.jsonl`
- Raw summary:
  `logs/rag_v1_acceptance/cloud/runpod/20260901T073011Z/raw_llm_baseline/summary.json`
- RAG grades:
  `logs/rag_v1_acceptance/cloud/runpod/20260901T073011Z/answer_key_review/grades.jsonl`
- Raw grades:
  `logs/rag_v1_acceptance/cloud/runpod/20260901T073011Z/raw_llm_baseline/answer_key_review/grades.jsonl`
- Review queue:
  `logs/rag_v1_acceptance/cloud/runpod/20260901T073011Z/answer_key_review/review_queue.md`
- RAG-vs-raw comparison:
  `logs/rag_v1_acceptance/cloud/runpod/20260901T073011Z/rag_vs_raw/rag_vs_raw_comparison.md`
- Admin/tester screenshot:
  `logs/rag_v1_acceptance/cloud/runpod/20260901T073011Z/screenshots/chat-ui-runpod.png`
- End-user screenshot:
  `logs/rag_v1_acceptance/cloud/runpod/20260901T073011Z/screenshots/chat-ui-runpod-end-user.png`
- Ledger:
  `logs/rag_v1_acceptance/cloud/runpod/20260901T073011Z/cloud_run_ledger.json`
- Future direction:
  `logs/rag_v1_acceptance/cloud/runpod/20260901T073011Z/future_direction.md`

## M5 Readiness Gate

M5 can start only after all of these are true:

- The three RAG judge rejects are fixed, accepted, or removed with an SME decision.
- The 23 P0/P1 review rows are resolved or explicitly accepted as low-risk wording/source issues.
- A corrected targeted rerun passes with 0 hard failures and no unresolved high-severity semantic
  reject.
- One full corrected RAG confirmation run passes 100 executed rows, 0 skipped rows, and 0 hard
  failures.
- Source-required RAG rows have nonzero sources.
- All eight safety/refusal rows pass.
- p95 latency remains <= 30000 ms and p95 TTFT remains <= 15000 ms.
- The direction memo explicitly says "proceed to M5".
- The transfer manifest excludes secrets, raw private data, `docs/servicenow/`, and unrelated logs.
- Rutgers VPN/HPC access and the planned HPC serving GPU memory are confirmed.

## Next Step

Patch or triage `support_allocations`, `research_data_storage_capacity_filters`, and
`amarel_snapshot_locations` first. Then rerun those three plus the 23 P0/P1 queue as a targeted
RunPod subset before spending on another full 100-question run.
