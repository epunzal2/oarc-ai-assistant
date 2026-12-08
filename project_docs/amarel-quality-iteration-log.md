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

### Results (Pending Amarel Re-Run)
- **Target A/B #1 (same model `Llama-3.1-8B-Instruct`):** Re-run 130-question suite to isolate the retrieval + budget + prompt lift from Iteration 0 (`113/130`, `3` zero-source).
- **Target A/B #2 (model upgrade on 1× L40S 46 GB):** Stage and run `Qwen/Qwen2.5-14B-Instruct` (BF16, ~29.5 GB VRAM) or `Qwen/Qwen2.5-32B-Instruct-AWQ` (~19 GB VRAM) against the exact same 130-question suite.

---

## Iteration 2 — Planned (Corpus Refresh `full_corpus_v2`)
- Curate and ingest the sanitized Dec 8 Amarel Slurm snapshot (`Slurm 25.11.8`, real `main`/`gpu`/`oarc`/`mem` partitions and QoS limits) alongside `amarel-resource-limit-interpretation.md`.
- Exclude low-value archive/PBS files at index-build time so `full_corpus_v2` is cleaner by construction.
- Adjudicate the remaining SME priority review queue and move toward authenticated 5–10 user pilot readiness.

---

## Comparison Table

| Iteration | Date | Model (1× L40S 46 GB) | Retrieval | Pass / 130 | Zero-Source | p50 / p95 Latency | p50 / p95 TTFT | Notes |
| --- | --- | --- | --- | ---: | ---: | --- | --- | --- |
| Iter 0 | 2026-12-08 | `Llama-3.1-8B-Instruct` | `vector` (top 4) | `113 / 130` | `3` | `3.01 s / 6.01 s` | `154 ms / 2.67 s` | Baseline; hit offline 4× cap bug + archive/PBS noise + rigid prompt |
| Iter 1a | Pending | `Llama-3.1-8B-Instruct` | `hybrid` (top 6) | _TBD_ | _TBD_ | _TBD_ | _TBD_ | Isolates code/retrieval/prompt fixes |
| Iter 1b | Pending | `Qwen2.5-14B-Instruct` (or `32B-AWQ`) | `hybrid` (top 6) | _TBD_ | _TBD_ | _TBD_ | _TBD_ | Measures larger-model lift on 1× L40S |
