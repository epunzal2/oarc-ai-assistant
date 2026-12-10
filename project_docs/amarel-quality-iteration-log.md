# Amarel RAG Quality Iteration Log

Tracks live on-prem Amarel evaluation runs, root causes of poor answers, code/retrieval/model
changes per iteration, and measurable before/after results so progress stays evidence-driven.

---

## Iteration 0 — First Live `full-corpus` Baseline on Amarel (2026-12-08)

### Configuration
- **Host / Slurm Job:** `gpuk004.amarel.rutgers.edu` (partition `oarc`, job `64947886`, 1× NVIDIA L40S 46 GB VRAM)
- **Model:** `/scratch/ep523/deid-local/models/llm/Llama-3.1-8B-Instruct` via `vLLM 0.10.2` (`max_model_len=8192`, `temperature=0.0`, `max_tokens=768`)
- **Corpus / Index:** `RAG_CORPUS_PROFILE=full-corpus`, `vector_index/full_corpus_20261013_v1` (`1,126` sources, `27,274` chunks, `all-MiniLM-L6-v2`)
- **Retrieval:** `RAG_RETRIEVAL_MODE=vector`, `RAG_FINAL_TOP_K=4`, `max_context_chars=12000`, `max_context_tokens=8192`
- **Prompt:** `citation-strict-refusal` (v1 rigid command/steps template)

### Results
- **5-question smoke (`20261208T165844Z`):** **5 / 5 passed**, p50 latency `2.61 s` (p95 `4.48 s`), p50 TTFT `67.4 ms` (p95 `190.7 ms`), provider health `1.59 ms` HTTP 200.
- **130-question full-corpus suite (`20261208T170049Z`):**
  - **Executed:** 130 / 130 (0 skipped)
  - **Pass / Fail:** **113 passed / 17 failed** (`Promotion ready: False`)
  - **Latency / TTFT:** p50 `3.01 s`, p95 `6.01 s` (gate `<= 30 s` **PASS**); p50 TTFT `153.6 ms`, p95 `2.67 s` (gate `<= 15 s` **PASS**)
  - **Zero-source positives (3):** `research_data_globus_connect`, `slurm_requeue_preempted_job`, `slurm_job_time_limit_behavior`
  - **Failures by category:** `slurm_basics: 7`, `support_policy: 4`, `amarel_access: 3`, `research_data_services: 2`, `scope_control: 1`
  - **Coverage gap:** `28` positive rows returned zero Rutgers/OARC local sources in top results.
- **Operator Chat UI review:** Live UI & streaming worked cleanly, but answers felt robotic and frequently cited noisy/stale pages.

### Root Causes Diagnosed

1. **Offline 4× context-budget overcount (Severe — caused all 3 zero-source failures):**
   - `src/rag/knowledge_profile.py:format_evidence()` evaluated `len(candidate)` (characters) as tokens whenever `encoding is None` (offline Amarel compute nodes cannot fetch `cl100k_base.tiktoken`).
   - Any retrieved parent section larger than the token cap in *characters* (e.g., `cluster_user_guide.md` and `research-data-finder.md` sections > 8,192 chars ≈ 2,000 tokens) was silently dropped. When all 4 candidates exceeded the cap, `admitted` became empty and triggered `"The saved corpus does not establish an answer..."`.
2. **Corpus & retrieval noise flooding top-K (High — directly visible in UI & 17 failures):**
   - Old OARC website newsletters (`pages/communications-archive-2017..2022.md`) and past events (`events/event-*.md`) received the exact same Tier 0 `local` authority boost as active guides (`help-and-support.md`, `cluster_user_guide.md`), winning on `support_helpdesk` and `slurm_maintenance_status_check`.
   - Non-procedural Slurm pages (`testimonials.md`, `job_submit_plugins.md`, `api.md`) crowded out `sbatch`/`srun` manuals; NCAR PBS docs (`__pbs__`) leaked into Slurm debugging (`slurm_debug_failed_batch`).
   - Pure dense vector search (`RAG_RETRIEVAL_MODE=vector`) missed exact CLI commands (`sstat`, `sinfo -R`, `scancel <jobid>_<taskid>`, `--requeue`).
   - Meanwhile, `RAG_RETRIEVAL_MODE=hybrid` in `src/rag/rag_pipeline.py` previously tried to scan Markdown files on disk instead of building BM25 from the loaded FAISS docstore, blocking hybrid mode on Amarel.
3. **Rigid prompt boilerplate (Medium — degraded Chat UI answer quality):**
   - `src/rag/prompting.py` instructed the model to emit direct command + prerequisites + steps + caveats + verification on every turn. `Llama-3.1-8B-Instruct` obeyed literally even for contact/policy questions (wrapping `https://oarc.rutgers.edu/contact-oarc/` in a `bash` code block and adding `"Prerequisites: You must have access to the internet"`).
4. **Model headroom unused on 46 GB L40S (Medium — next lever after #1–#3):**
   - `Llama-3.1-8B-Instruct` (~16 GB BF16) uses ~35% of the L40S 46 GB VRAM and is weaker at strict citation synthesis than `Qwen2.5-14B-Instruct` (~29.5 GB BF16) or quantized `Qwen2.5-32B-Instruct-AWQ` (~19 GB INT4).

---

## Iteration 1 — Offline Budget, Retrieval Hygiene, Hybrid Docstore, & Adaptive Prompt (2026-12-08)

### Changes Implemented
1. **`src/rag/knowledge_profile.py`:** Fixed offline token estimation (`math.ceil(len(candidate) / 4)` when `encoding is None`) and added a bounded single-section fallback when *every* retrieved parent section exceeds the cap so valid retrieval never collapses to 0 sources.
2. **`src/rag/retrieval_policy.py`:**
   - Demoted historical OARC newsletters/events (`communications-archive-*`, `/events/event-*`) by `-140` unless the query explicitly asks about archives/events/years.
   - Demoted non-procedural Slurm pages (`testimonials.md`, `news.md`, `team.md`, `coding_style.md`, `job_submit_plugins.md`, `api.md`) by `-120` unless explicitly asked.
   - Suppressed PBS/Torque-only external docs (`__pbs__`, `/pbs/`) unless the user asks about PBS.
3. **`src/rag/rag_pipeline.py`:** Updated `hybrid` retrieval mode to build its BM25 `KeywordRetriever` from the loaded FAISS docstore (`get_docstore_keyword_retriever`) first, making `RAG_RETRIEVAL_MODE=hybrid` 100% self-contained and offline-safe on Amarel.
4. **`src/rag/prompting.py`:** Updated the `full-corpus` / `google-sites` format instruction to adapt naturally to question intent (plain prose/bullets for policy/contact/conceptual questions; concise commands + steps only for CLI/procedural tasks; no invented prerequisites or URLs in `bash` blocks).
5. **`scripts/deployment/hpc/submit_amarel_e2e.sh` & `run_amarel_full_corpus.sbatch`:** Set repeatable defaults to `RAG_RETRIEVAL_MODE=hybrid`, `RAG_FINAL_TOP_K=6`, `RAG_MAX_CONTEXT_TOKENS=4000`, `RAG_MAX_CONTEXT_CHARS=16000`.

### Results — Iteration 1 (`20261208T181241Z`, `gpuk009`, `Qwen2.5-14B-Instruct` + `hybrid` top-6 on `v1`)
- **Executed:** 130 / 130 (0 skipped)
- **Pass / Fail:** **117 passed / 13 failed** (+4 net over Iter 0; **5 failures fixed**: `amarel_data_transfer`, `research_data_globus_connect`, `slurm_job_time_limit_behavior`, `slurm_requeue_preempted_job`, `slurm_sstat_running_job_metrics`; 1 keyword regression: `google_unseen_30`)
- **Zero-source positives:** **0** (down from 3 — **`positive_rag_sources_present` gate PASSED**)
- **Latency / TTFT:** p50 `8.14 s`, p95 `16.13 s` (gate `<= 30 s` **PASS**); p95 TTFT `4.03 s` (gate `<= 15 s` **PASS**; pure-Python BM25 adds ~1.7 s retrieval latency on 27k chunks)
- **Qualitative Chat UI check:** Much more natural prose and accurate `--partition=gpu --gres=gpu:1` guidance; exposed stale `--constraint="pascal|volta"` in handcrafted `Using Ollama on Amarel` doc and remaining `communications-archive` noise in `v1` (`slurm_maintenance_status_check`).

---

## Iteration 2 — `full_corpus_20261208_v2` + Inverted-Index BM25 + RRF + Ranking & Prompt Fixes (2026-12-08)

### Changes Implemented
- **Authoritative Dec 8 Amarel doc** (`docs/corpus/authoritative/amarel/operations/amarel-slurm-partitions-and-limits-2026-12-08.md`): `Slurm 25.11.8`, `EL9.6`, general-access partitions, `ampere`/`adalovelace`/`volta` GPUs, clean GPU `sbatch`/`srun` examples, `sinfo -R` offline-node inspection, `https://it.rutgers.edu/research-computing/amarel-system-status/` maintenance check (`scontrol show res | grep aint`), and `help@oarc.rutgers.edu` (zero NetIDs or private owner queues).
- **Corpus noise filtering (`src/rag/knowledge_profile.py`):** Excluded **414** build-time noise files (`236` past OARC events, `172` dated `communications-archive` newsletters, `5` Slurm meta pages including `publications.md`, `1` NCAR PBS doc) in `profile_files()` while preserving `v1` manifest rollback validation.
- **Inverted-index BM25 (`src/rag/vector_store.py`):** Replaced per-query full-corpus scans in `KeywordRetriever` with inverted posting lists while preserving bit-for-bit identical ranking.
- **Reciprocal Rank Fusion + local supplement (`src/rag/hybrid_retriever.py`):** Replaced naive concatenation (`[*vector_docs, *keyword_docs]`) with `rrf_merge_documents()`, plus local-group keyword supplementation when local-operational queries return zero local candidates globally.
- **Authority ranking (`src/rag/retrieval_policy.py`):** Added `gpu`/`gpus`/`gres`/`offline nodes`/`maintenance`/`system status`/`research data`/help-request intents to `LOCAL_OPERATIONAL_RE`; boosted canonical Rutgers/Amarel docs unconditionally above staged `local_handcrafted` guides; added `/publications.md` to low-signal Slurm demotions.
- **Anti-hallucination & full-enumeration prompt guards (`src/rag/prompting.py`):** Forbade inventing any email/phone/URL not present verbatim in Retrieved evidence and instructed enumerating every qualifying service/option from matched tables/lists.
- **Zero-tunnel in-job acceptance mode (`scripts/deployment/hpc/submit_amarel_e2e.sh` & `run_amarel_full_corpus.sbatch`):** Added `--run-acceptance` so 130-Q runs execute directly on the GPU compute node over loopback (`127.0.0.1:8088`) and release the GPU automatically on exit.

### Results — Iteration 2 (`20261208T193641Z`, Job `64950610` on `gpuk013`, `Qwen2.5-14B-Instruct` + `v2` + RRF + fast BM25)
- **Executed:** 130 / 130 (0 skipped; zero SSH tunnel; completed cleanly in `27m35s`, `ExitCode 0:0`)
- **Pass / Fail:** **120 passed / 10 failed** (+3 net over Iter 1, +7 over Iter 0; **4 failures fixed**: `support_helpdesk`, `slurm_maintenance_status_check`, `amarel_login_node_policy`, `support_owner_purchase_contact`; 1 regression: `amarel_home_quota_backups`)
- **Zero-source positives:** **0** (**PASS**)
- **Noise eliminated:** **0** archive/event hits (down from `24` → `2` → **`0`**), **0** PBS hits, **0** robotic `"Prerequisites:"` boilerplate, and positive rows lacking a Rutgers local source dropped from `30` → `27` → **`19`**.
- **Speed breakthrough:**
  - **Hybrid retrieval latency (p50):** **`92.4 ms`** (down **27.5×** from `2,541.6 ms` in Iter 1!)
  - **TTFT (p50 / p95):** **`398 ms` / `2.06 s`** (down **7×** from `2.77 s` / `4.03 s` in Iter 1 — **PASS** `<= 15 s`)
  - **End-to-end latency (p50 / p95):** **`6.41 s` / `17.08 s`** (down 21% p50 from `8.16 s` — **PASS** `<= 30 s`)
- **Remaining 10 failures triage:**
  - **5 semantically accurate answers failing brittle keyword checks:** `amarel_ssh_hostname_variants`, `research_data_onedrive_sensitive_limits`, `slurm_cpu_core_scaling_benchmark`, `support_onboarding`, `support_owned_resources_external_users`.
  - **3 generation/synthesis errors on `Qwen2.5-14B` despite clean retrieval (target for Iter 3 model bake-off):** `google_unseen_30` (listed 3/4 services, omitted `OneDrive`), `research_data_over_5tb_services` (retrieved `research-data-finder.md` 3/3, omitted `Cloud Services`), `slurm_cancel_array_subset` (emitted `scancel 12345[1,3]` instead of `scancel 12345_[1,3]`).
  - **2 minor retrieval/wording gaps:** `slurm_offline_nodes_sinfo` (`"nodes are offline"` didn't match `\boffline nodes?\b`), `amarel_home_quota_backups` (missed `100 GB`/weekly snapshot chunk); plus legacy `docs/google_sites_guide/cluster_user_guide.md` still contains an old `#SBATCH --constraint=pascal` snippet that surfaced on `slurm_request_gpu`.

---

## Comparison Table

| Iteration | Date | Model (1× L40S 46 GB) | Index & Retrieval | Pass / 130 | Zero-Source | Archive Hits | p50 Retrieval | p50 / p95 TTFT | p50 / p95 Latency |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- | --- |
| Iter 0 | 2026-12-08 | `Llama-3.1-8B-Instruct` | `v1` + `vector` (top 4) | `113 / 130` | `3` | `24` | N/A | `154 ms / 2.67 s` | `3.01 s / 6.01 s` |
| Iter 1 | 2026-12-08 | `Qwen2.5-14B-Instruct` | `v1` + `hybrid` (top 6) | `117 / 130` | `0` | `2` | `2,542 ms` | `2.77 s / 4.03 s` | `8.16 s / 16.13 s` |
| **Iter 2** | **2026-12-08** | **`Qwen2.5-14B-Instruct`** | **`v2` (714 docs) + RRF + fast BM25** | **`120 / 130`** | **`0`** | **`0`** | **`92.4 ms`** | **`398 ms / 2.06 s`** | **`6.41 s / 17.08 s`** |
