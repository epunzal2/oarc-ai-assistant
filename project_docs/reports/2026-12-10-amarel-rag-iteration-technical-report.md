# On-Prem Amarel RAG Assistant: Technical Evaluation Report (Iter 0–2)

Evidence-driven engineering and evaluation report documenting three live iterations of the Rutgers
OARC AI Assistant (`oarc-ai-assistant`) on the on-prem Amarel HPC cluster, including the complete
Iteration 0–2 scorecard, root-cause fixes, latency breakthroughs, verbatim sample Q&A evidence,
and remaining failure triage ahead of Iteration 3.

- **Date:** 2026-12-10
- **Active Track:** On-prem Amarel Slurm (`vLLM` + FastAPI RAG Gateway + `full-corpus` FAISS/BM25 + `/ui`)
- **Evaluation Benchmark:** Frozen 130-question `full-corpus` suite (`full_corpus_20261013/session_questions.jsonl`)
- **Saved Scorecard Data:** `project_docs/reports/assets/2026-12-10-amarel-iter0-iter2-scorecard.json` and `.csv`
- **Privacy & Scope Compliance:** All evaluations ran 100% offline/on-prem against public/curated OARC & upstream documentation. Zero files under `docs/servicenow/` were indexed or accessed.

---

## 1. Executive Summary

Across three controlled live evaluations on Amarel's NVIDIA L40S GPUs (`oarc` partition), systematic
retrieval, corpus hygiene, prompt, and serving improvements delivered simultaneous gains in
**accuracy**, **trustworthiness**, **responsiveness**, and **operational repeatability**:

1. **Accuracy Climbed Every Iteration:** Automated pass count rose from **113 / 130 (86.9%)** in
   Iteration 0 to **117 / 130 (90.0%)** in Iteration 1 and **120 / 130 (92.3%)** in Iteration 2
   (**+7 passes / +5.4 percentage points**). Manual triage shows **5 of the 10 remaining failures
   are semantically accurate answers** tripping brittle legacy keyword checks, placing true
   **semantic accuracy at ~125 / 130 (96.2%)**.
2. **High-Severity Quality Defects Eliminated:** Zero-source positive collapses dropped from **3 →
   0** (`positive_rag_sources_present` gate **PASS**), historical OARC newsletter/event hits dropped
   from **24 → 2 → 0**, external PBS doc leaks dropped from **1 → 0**, robotic `"Prerequisites:"`
   boilerplate dropped from **46 → 0**, and contact hallucinations (e.g., inventing
   `help@cs.rutgers.edu` in Iter 1) were eliminated.
3. **27.5× Retrieval & 7× TTFT Speedup:** Replacing Iter 1's per-query full-corpus BM25 scan with an
   in-memory inverted posting index (with bit-for-bit identical ranking) reduced median hybrid
   retrieval latency from **2,541.6 ms → 92.4 ms** and cut median Time to First Token (TTFT) from
   **2,757 ms → 398 ms** (`p95 = 2.06 s`, well inside the `<= 15 s` gate). Median end-to-end
   latency on `Qwen2.5-14B-Instruct` improved **21%** (`8.14 s → 6.41 s`; `p95 = 17.08 s`, passing
   the `<= 30 s` gate).
4. **Zero-Tunnel Compute-Node Evaluation:** Iteration 2 introduced `--run-acceptance` in
   `submit_amarel_e2e.sh` / `run_amarel_full_corpus.sbatch`, executing all 130 streaming questions
   directly over loopback (`127.0.0.1:8088`) on compute node `gpuk013` in **27m35s** (`ExitCode 0:0`)
   with zero login-node load, zero laptop SSH tunnel fragility, and automatic GPU release.
5. **Clear Inflection Point for Iteration 3:** Only **5 genuine quality gaps** remain across all
   130 questions: **3** are `Qwen2.5-14B` multi-item synthesis or syntax errors *despite clean
   retrieval*, and **2** are minor retrieval/regex gaps. Holding `v2` + RRF retrieval fixed and
   running an **Iteration 3 Model Bake-Off** (`Qwen2.5-14B` vs. larger on-prem `32B` vs. frontier
   SOTA reference) is the highest-leverage next step.

---

## 2. Evaluation Methodology & On-Prem Amarel Testbed

All three runs executed on **1× NVIDIA L40S (46 GB VRAM)** compute nodes on Amarel (RHEL 9.6,
Slurm 25.11.8, `oarc` partition) using offline `vLLM 0.10.2` (`max_model_len=8192`,
`temperature=0.0`, `max_tokens=768`), offline `all-MiniLM-L6-v2` embeddings (pinned revision
`1110a243fdf4`), and the identical **130-question** `full-corpus` suite (100 core benchmark items +
30 held-out unseen/follow-up items covering Slurm basics, Amarel access/storage, support policy,
Research Data Finder, and out-of-scope/safety refusal tests).

| Run | Date & Run ID | Slurm Job & Node | Model (1× L40S 46 GB) | Corpus Index | Retrieval Path | Execution Mode |
| --- | --- | --- | --- | --- | --- | --- |
| **Iter 0** | `20261208T170049Z` | `64947886` (`gpuk004`) | `Llama-3.1-8B-Instruct` | `v1` (1,126 docs, 27,274 chunks) | `vector` (top-4) | Laptop SSH tunnel |
| **Iter 1** | `20261208T181241Z` | `64949212` (`gpuk009`) | `Qwen2.5-14B-Instruct` | `v1` (1,126 docs, 27,274 chunks) | `hybrid` (top-6, naive concat + scan BM25) | Laptop SSH tunnel |
| **Iter 2** | `20261208T193641Z` | `64950610` (`gpuk013`) | `Qwen2.5-14B-Instruct` | `v2` (714 docs, 25,295 chunks) | `hybrid` (top-6, RRF + inverted BM25 + local supp) | In-job compute node (no tunnel) |

---

## 3. Complete Iteration 0–2 Scorecard

Saved canonically in `project_docs/reports/assets/2026-12-10-amarel-iter0-iter2-scorecard.{json,csv}`.

| Metric | Iter 0 (Baseline) | Iter 1 (Budget/Prompt/14B) | **Iter 2 (`v2` + RRF + Fast BM25)** | Iter 0 → Iter 2 Change |
| --- | ---: | ---: | ---: | --- |
| **Executed / Skipped** | `130 / 0` | `130 / 0` | **`130 / 0`** | 100% coverage |
| **Automated Pass / Fail** | `113 / 17` (`86.9%`) | `117 / 13` (`90.0%`) | **`120 / 10` (`92.3%`)** | **+7 passes (+5.4 pp)** |
| **Estimated Semantic Pass** | ~`115 / 130` (`88.5%`) | ~`124 / 130` (`95.4%`) | **~`125 / 130` (`96.2%`)** | **+10 passes (+7.7 pp)** |
| **Zero-Source Positives** | `3` (FAIL) | `0` (PASS) | **`0` (PASS)** | **Eliminated (-3)** |
| **Archive / Event Noise Hits** | `24` | `2` | **`0`** | **Eliminated (-100%)** |
| **External PBS Doc Leaks** | `1` | `0` | **`0`** | **Eliminated** |
| **Robotic `"Prerequisites:"` Answers** | `46` (`35.4%`) | `0` | **`0`** | **Eliminated (-100%)** |
| **Positives Lacking Rutgers Local Doc** | `30` | `27` | **`19`** | **-11 (-36.7%)** |
| **Hybrid Retrieval Latency (p50 / p95)** | N/A (vector only) | `2,541.6 ms` / `3,581.5 ms` | **`92.4 ms` / `144.4 ms`** | **27.5× faster p50** |
| **TTFT (p50 / p95)** *(gate <= 15 s)* | `153.6 ms` / `2.67 s` | `2,757.0 ms` / `4.03 s` | **`398.1 ms` / `2.06 s`** | **7× faster vs. Iter 1 (PASS)** |
| **End-to-End Latency (p50 / p95)** *(gate <= 30 s)* | `3.01 s` / `6.01 s` | `8.14 s` / `16.13 s` | **`6.41 s` / `17.08 s`** | **-21% p50 vs. Iter 1 (PASS)** |

### 3.1 Visual Progression: Quality, Noise Elimination, & Speed

![Quality and defect progression across Iterations 0 to 2](assets/2026-12-10-amarel-iter0-iter2-quality.png)

![Retrieval, TTFT, and end-to-end latency across Iterations 0 to 2](assets/2026-12-10-amarel-iter0-iter2-speed.png)

---

## 4. Engineering Root Causes & Fixes by Iteration

### Iteration 0 → Iteration 1 (Fixing Broken Foundations)
1. **Offline 4× Context-Budget Bug (`src/rag/knowledge_profile.py`):** On air-gapped Amarel compute
   nodes where `tiktoken` cannot download `cl100k_base`, `format_evidence()` fell back to counting
   raw characters as tokens — overcounting by ~4× and silently dropping valid parent sections
   (>8,192 chars ≈ 2,000 tokens). Fixing offline estimation to `ceil(len/4)` plus a bounded
   single-section fallback eliminated all 3 zero-source collapses.
2. **Offline Hybrid Docstore BM25 (`src/rag/rag_pipeline.py`):** Switched `RAG_RETRIEVAL_MODE=hybrid`
   to build its `KeywordRetriever` directly from the loaded FAISS docstore, removing dependence on
   raw Markdown trees on compute nodes and recovering exact Slurm commands (`sstat`, `--requeue`).
3. **Adaptive Prompt & Model Upgrade (`src/rag/prompting.py`, `Qwen2.5-14B-Instruct`):** Replaced
   the rigid `Command / Prerequisites / Steps / Verification` template (which made `Llama-3.1-8B`
   emit `"Prerequisites: You must have access to the internet"` on contact questions) with
   intent-adaptive prose vs. CLI formatting, cutting robotic boilerplate from **46 → 0**.

### Iteration 1 → Iteration 2 (Corpus Hygiene, True Hybrid RRF, & 27.5× Speedup)
1. **Clean Versioned Index `full_corpus_20261208_v2` (`src/rag/knowledge_profile.py`):** Added a
   sanitized Dec 8 live Amarel reference doc (`amarel-slurm-partitions-and-limits-2026-12-08.md`:
   `Slurm 25.11.8`, `EL9.6`, general-access partitions, `ampere`/`adalovelace`/`volta` GPUs,
   `sinfo -R`, `https://it.rutgers.edu/research-computing/amarel-system-status/`, `help@oarc.rutgers.edu`)
   and excluded **414** build-time noise files (`236` past events, `172` dated newsletters, `5`
   Slurm meta pages including `publications.md`, `1` NCAR PBS doc) while keeping `v1` rollback intact.
2. **Inverted-Index BM25 (`src/rag/vector_store.py`):** Replaced O(25k chunks × 15 metadata fields)
   per-query scans with inverted posting lists while preserving bit-for-bit identical ranking —
   cutting hybrid retrieval latency **27.5×** (`2,542 ms → 92 ms`) and p50 TTFT **7×** (`2.76 s → 0.40 s`).
3. **Reciprocal Rank Fusion + Local Supplement (`src/rag/hybrid_retriever.py`):** Replaced naive
   concatenation (`[*vector_docs, *keyword_docs]`) with `rrf_merge_documents()` so #1 keyword hits
   are no longer buried behind tail vector hits inside the same authority tier, and added a local
   keyword supplement when local-operational queries return zero local docs globally.
4. **Canonical-Over-Staging Authority Policy (`src/rag/retrieval_policy.py`):** Discovered that
   staged `local_handcrafted` docs (`azure_foundry_guide.md`, `ollama_guide.md`) carried
   `retrieval_weight=1.35`, outranking `docs/corpus/authoritative/` (`1.0`) whenever `local_query=False`.
   Canonical Rutgers/Amarel docs now always outrank staged handcrafted notes while keeping useful
   app guides (FastX, GROMACS, RStudio, ORCA, Stata, Globus) searchable.
5. **Verbatim Contact & Complete-Enumeration Guardrails (`src/rag/prompting.py`):** Explicitly
   prohibited emitting any email, phone number, or URL not verbatim in `Retrieved evidence`
   (eliminating the Iter 1 `help@cs.rutgers.edu` hallucination) and instructed listing every
   qualifying item in matched tables.

---

## 5. Verbatim Sample Questions & Answers (Before vs. After)

All excerpts below are drawn directly from the archived JSONL outputs of live Amarel runs (`Iter 0`:
`64947886`, `Iter 1`: `64949212`, `Iter 2`: `64950610`).

### Example 1 — Support Helpdesk (`support_helpdesk`): Eliminating Hallucinated Contacts
> **Question:** *"Where should I go for help if I cannot solve an Amarel or Slurm issue?"*

- **Iter 0 (`FAIL`, `2.59 s`, sources: 2022 `communications-archive` emails):**
  *"Direct answer: Contact Rutgers OARC support team. Prerequisites: None. Steps: 1. Check the Rutgers OARC website for any recent announcements..."* (Robotic template, stale 2022 incident email, no contact address.)
- **Iter 1 (`FAIL`, `6.81 s`, TTFT `2.25 s`, sources: `applications.md`, `troubleshoot.md`, `publications.md`):**
  *"...contact the Rutgers University Computing Services Help Desk... Support can typically be reached via email at `help@cs.rutgers.edu` or by phone at `+1-732-445-HELP (4357)`."* (**Severe hallucination** — wrong department email and invented phone number.)
- **Iter 2 (`PASS`, `2.55 s`, TTFT `258 ms`, retrieval `68 ms`, source: Dec 8 Amarel reference doc):**
  *"For assistance with Amarel or Slurm issues that you cannot resolve, you should contact `help@oarc.rutgers.edu`. This email address is designated for support related to private owner partitions or any specific policy exceptions. For broader technical support, the same address can be used."*

### Example 2 — Maintenance Status & Windows (`slurm_maintenance_status_check`): Killing Archive URL Drift
> **Question:** *"How can I check current Amarel maintenance status and upcoming maintenance windows before submitting a job?"*

- **Iter 0 (`FAIL`, `2.71 s`, sources: 2020–2021 `communications-archive`):**
  *"Prerequisites: You need to have access to the OARC website. Steps: 1. Go to https://oarc.rutgers.edu/ 2. Click on the 'Communications Archive' link..."*
- **Iter 1 (`FAIL`, `9.47 s`, TTFT `3.43 s`, sources: 2020–2021 `communications-archive`):**
  Returned outdated URL `https://oarc.rutgers.edu/amarel-system-status/` pulled from 2021 archive emails.
- **Iter 2 (`PASS`, `15.05 s`, TTFT `422 ms`, retrieval `105 ms`, sources: Dec 8 Amarel reference + `cluster_user_guide.md`):**
  *"1. Visit the official Amarel system status page at `https://it.rutgers.edu/research-computing/amarel-system-status/` for the latest updates on cluster health and scheduled maintenance windows. 2. To find specific maintenance reservations, run `scontrol show res | grep aint` on Amarel..."* (Exact current Rutgers IT URL + live Slurm command + citation.)

### Example 3 — Slurm Job Time Limits (`slurm_job_time_limit_behavior`): Fixing Zero-Source Collapse
> **Question:** *"Can I extend an Amarel Slurm job after it starts if the time limit is too short?"*

- **Iter 0 (`FAIL`, `0.06 s`, 0 sources):**
  *"The saved corpus does not establish an answer from the available evidence. Please clarify the cluster task or consult OARC support."* (Caused by the 4× offline token-budget overcount.)
- **Iter 2 (`PASS`, `5.68 s`, TTFT `217 ms` vs. `2.76 s` in Iter 1 — 12.7× faster TTFT, source: `cluster_user_guide.md`):**
  *"No, you cannot extend a Slurm job after it starts if the time limit is too short. Once a job reaches its specified time limit, it will be terminated regardless of whether the program is still running. It is important to estimate the required runtime accurately before submitting the job. Supporting source: `[docs/google_sites_guide/cluster_user_guide.md | Serial job example]`."*

### Example 4 — Login Node Policy (`amarel_login_node_policy`): Actionable Local Guidance
> **Question:** *"Can I run heavy computations on an Amarel login node?"*

- **Iter 0 (`FAIL`, `4.90 s`):** Cited `rclone_guide.md` and an unrelated GIS section heading; omitted interactive `srun`.
- **Iter 2 (`PASS`, `7.99 s`, TTFT `502 ms`, retrieval `81 ms`, source: `cluster_user_guide.md | Login nodes (proper use)`):**
  *"No, you should not run heavy computations on an Amarel login node. Running applications that consume significant compute, memory, or network resources on a login node can unfairly impact other users... Your jobs should only be run on compute nodes. If you need to quickly run a command... you can use the `srun` command to execute your task on a compute node: `srun python -c 'print(8867*573527)'`."*

### Example 5 — Active Job Metrics (`slurm_sstat_running_job_metrics`) & `/scratch` Quotas (`amarel_scratch_quota_grace_purge`)
- **Active Job Metrics (`Iter 0 FAIL → Iter 2 PASS`, TTFT `987 ms`):** Iter 0 pulled a PSC Bridges-2 external doc and gave the wrong command (`scontrol show job <jobid>`). Iter 2 hit upstream `accounting.md` and returned exact `sstat` syntax for `MaxRSS`, `MaxDiskRead`, and `MaxDiskWrite`.
- **`/scratch` Quota & Purge Policy (`Iter 2 PASS`, TTFT `681 ms`, retrieval `124 ms`):** Returns clean structured bullets grounded in `cluster_user_guide.md`: **Soft Limit:** `1 TB`, **Hard Limit:** `2 TB`, **Grace Period:** `2 weeks`, **Purge Risk:** unaccessed files deleted after `90 days` if over quota.

### Example 6 — Honest Remaining Gap (`google_unseen_30` & `slurm_cancel_array_subset`): Why Iteration 3 Tests Bigger Models
- **`google_unseen_30` (*"Which services does the Research Data Finder list for a 1 to 5 TB capacity choice?"*):** Retrieval succeeded **3/3** on `research-data-finder.md` (`90 ms`), and `Qwen2.5-14B` improved from 2/4 services in Iter 1 to **3/4** in Iter 2 (`Cloud Services`, `Rutgers BOX`, `Rutgers Research Data Storage`), still omitting `OneDrive`.
- **`slurm_cancel_array_subset` (*"How do I cancel only selected tasks from a Slurm job array?"*):** Retrieval hit `scancel.md | NOTES` and `job_array.md` (`66 ms`), yet `Qwen2.5-14B` emitted `scancel 12345[1,3]` instead of Slurm's underscore syntax `scancel 12345_[1,3]`.

---

## 6. Remaining Failure Triage & Iteration 3 Readiness

![Iteration 2 outcome breakdown across all 130 benchmark questions](assets/2026-12-10-amarel-iter2-triage.png)

| Bucket | Count | Question IDs | Recommended Action |
| --- | ---: | --- | --- |
| **Automated Pass** | **120** | All major Slurm, access, storage, status, & helpdesk workflows | Preserve as regression floor |
| **Good Answer / Brittle Keyword Check** | **5** | SSH hostnames, OneDrive policy, CPU scaling, onboarding, external owner users | Keep rubric frozen for Iter 3 apples-to-apples comparison; pair with LLM-as-Judge semantic scoring |
| **14B Generation / Synthesis Errors** | **3** | `google_unseen_30`, `over_5tb` services, `scancel` array subset | **Primary Iter 3 lever:** hold `v2` + RRF fixed; bake off `Qwen2.5-14B` vs. `Qwen2.5-32B-AWQ` / `32B` (2× L40S) vs. SOTA OpenAI / Luna |
| **Minor Retrieval / Legacy Doc Gaps** | **2** (+1 UI note) | `offline_nodes_sinfo` regex, `home_quota_backups` chunk; legacy `--constraint=pascal` in Google Sites guide | Quick 2-line regex fix + prioritize Dec 8 Amarel GPU doc ahead of legacy Google Sites GPU snippet |

### Next: Brainstorming Iteration 3
With hybrid retrieval fast (`92 ms`), noise-free (`0` archives, `0` zero-source), and repeatable
without SSH tunneling, Iteration 3 can cleanly isolate **model scale vs. speed vs. frontier SOTA**
on the exact same `full_corpus_20261208_v2` index and 130-question public suite before launching
the 5–10 user OARC team pilot.
