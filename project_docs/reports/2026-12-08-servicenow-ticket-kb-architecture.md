# ServiceNow Ticket Knowledge-Base Architecture Note & `hpcGPT` Review

Architectural review of the `hpcGPT` (SC26 / HUST Workshop) ticket-distillation approach and a
recommended two-repository design for safely incorporating OARC ServiceNow knowledge into
`oarc-ai-assistant` as future work.

- **Date:** 2026-12-08
- **Status:** Architecture Note (Future Work — Do Not Disrupt Active Amarel `v2` Track)
- **Compliance Note:** Prepared strictly from public sources and non-ServiceNow repository files.
  Zero files or directories under `docs/servicenow/` were accessed, listed, or inspected.

---

## 1. Executive Summary

ServiceNow support tickets contain high-value operational resolutions for recurring Amarel issues
(environments, modules, storage quotas, Slurm batch/GPU errors), yet **indexing raw tickets is
architecturally unsafe and operationally brittle**. Raw tickets mix personal identifiers, private
project paths, internal `work_notes`, account-specific state, and obsolete workarounds from older
OS/Slurm versions.

Based on our review of the `hpcGPT` presentation (NCSA, OSC, **Rutgers**, SDSC, TACC; Nov. 15,
2026) and the current `oarc-ai-assistant` codebase:

1. **ServiceNow tickets are not currently used in `oarc-ai-assistant` retrieval.** They are blocked
   fail-closed in `src/rag/knowledge_profile.py` and `src/rag/data_loader.py` and excluded from all
   Amarel sync bundles.
2. **Ticket distillation is a distinct engineering problem with a different trust boundary, runtime
   cadence, and dependency stack** than the online RAG assistant.
3. **Recommended split:** Build the offline ServiceNow-to-KB distillation pipeline in a **separate
   private/on-prem repository** (e.g., `oarc-ticket-kb`) that runs exclusively on Amarel compute
   nodes over operator-owned `0700` storage, and publishes only **SME-approved, zero-PII Markdown
   Q&A articles** into `oarc-ai-assistant` (`docs/corpus/curated_kb/amarel/`) via a strict artifact
   contract.
4. **Shared future payoff:** That exact same curated Markdown KB can feed both `oarc-ai-assistant`'s
   hybrid FAISS + BM25 gateway and any future Rutgers `hpcGPT` MCP Knowledge Base server without
   duplicating curation effort.

---

## 2. Article & Presentation Review: `hpcGPT` (`hpcGPT-SC-Slides.pdf`)

- **Reference:** *hpcGPT* — HUST Workshop / SC26 Presentation (`hpcGPT-SC-Slides.pdf`, Nov. 15,
  2026; 15 slides; NCSA, OSC, Rutgers, SDSC, TACC; NSF CISE/OAC 2411295;
  `https://hust-workshop.github.io/2026_presentations/hpcGPT-SC-Slides.pdf`).

### 2.1 Directly Observed Architecture & Findings

1. **Problem Framing (Slides 4, 5, 9):**
   - Historical ticket analyses show support volume concentrates heavily in recurring operational
     categories: **accounts, software environments, storage, and batch/GPU jobs**.
   - Institutional knowledge remains locked inside staff ticket queues because **PII makes direct
     search over raw tickets unsafe**.
   - Core privacy mandate (Slide 5): *"Preserve Privacy by removing personal and project
     identifiers from ticket-derived data."*
2. **Ticketing Backend Nuance (Slides 6, 12, 14):**
   - The slides do not name ServiceNow explicitly; they reference a generic *"Ticketing System
     (Current & Historical Issues)"* and note *"Built in support for Jira and email based ticket
     systems"* (matching NCSA Delta's Jira deployment).
   - **Rutgers is a named partner institution** (Slides 1, 14, 15: *"Peer centers (SDSC, OSC, TACC,
     Rutgers) rolling out deployments to users soon"*), where Rutgers OARC's ticketing backend is
     ServiceNow.
3. **Inbound Flow — 5-Stage Ticket Knowledge Base Pipeline (Slides 6, 7, 9):**
   Instead of indexing raw tickets, `hpcGPT` distills resolved tickets into a **privacy-aware Q&A
   Knowledge Base**:
   1. **Prep Ticket Prompts:** Normalize raw ticket text and format for distillation.
   2. **LLM Summarization:** Convert resolved tickets into generalized **Q/A pairs**, stripping PII
      during summarization.
   3. **PII Check:** Run an **LLM-as-Judge** verification pass specifically to detect residual PII.
   4. **Duplicate Removal:** Cluster Q/A pairs by topic and collapse duplicates.
   5. **FTS5 / BM25 Index:** Store the abstracted Q/A pairs in a **SQLite FTS5 + BM25** database.
   - **Architectural Separation (Slides 6–8):** The Ticket Q&A KB is served through a dedicated
     **Knowledge Base MCP server** (`FastMCP` over Streamable HTTP, hosted off login nodes), kept
     separate from the **Documentation MCP server** (which runs RAG over official site guides,
     Slurm, and CUDA docs).
   - **On-Prem, Inference-Only Security (Slides 8, 11):** Retrieval runs purely at inference time
     against on-prem OpenAI-compatible LLMs (NCSA Lumen; Slide 2 & 13 demos use `qwen3.8-27b`). No
     model fine-tuning occurs on tickets or user prompts, so institutional data never leaves
     on-prem infrastructure.
4. **Outbound Flow — User-Consented Escalation (`/report`, Slides 6, 7, 12, 14):**
   - Escalation is designed as *"a feature, not a failure mode — no endless chat trap"* (Slide 12).
   - With explicit user confirmation, `/report` creates a ticket pre-populated with **conversation
     history and environment context** (user, host, working directory) so staff see what the user
     already tried.

### 2.2 Gaps & Open Questions Not Specified in the Slides

To meet Rutgers OARC's security and accuracy standards, four areas left unspecified in the slides
must be explicitly engineered:

| Area | What `hpcGPT` Slides Show | Hardening Required for Rutgers OARC |
| --- | --- | --- |
| **Pre-LLM Scrubbing** | LLM summarization + LLM-as-Judge PII check only | Run **deterministic pre-scrubbing (`deid-local` / Presidio + Rutgers regexes)** *before* raw text reaches any LLM, plus deterministic post-audit. |
| **Human Approval Gate** | Continuous automated ingestion described | Require **human OARC SME review & sign-off** before any distilled Q&A enters the published KB. |
| **Conflict & Staleness Control** | Topic clustering for dedup; no expiration policy shown | Rank curated KB **below canonical OARC policy docs**, audit against `amarel_snapshot.py` (EL9.6 / Slurm 25.11.8), and decay stale entries past `review_by`. |
| **ServiceNow Queue Scoping** | Jira / email examples only | Restrict ingestion to **closed technical queues**; exclude `work_notes`, account/access/password resets, and HIPAA/FERPA/HR-sensitive tickets at Stage 0. |

---

## 3. Current State in `oarc-ai-assistant`

Verified strictly outside `docs/servicenow/`:

- **Runtime & Index Isolation:** `FULL_CORPUS_ROOTS` in `src/rag/knowledge_profile.py` allowlists
  only 7 public/curated Markdown roots. `source_path()`, `profile_files()`,
  `validate_index_manifest()`, and `expand_sections()` all reject any path containing `servicenow`
  fail-closed.
- **Loader & Deployment Isolation:** In versioned profiles (`full-corpus`, `google-sites`),
  `src/rag/data_loader.py` never invokes `load_servicenow_documents()`. Amarel Slurm launchers set
  `SERVICE_NOW_DATA_PATH=/dev/null`, and `scripts/deployment/hpc/sync_to_amarel.sh` excludes
  `docs/servicenow/`.
- **Legacy Raw-Ticket Scripts (Do Not Revive):** Existing unused scripts under
  `scripts/rag/servicenow/{clean,prepare}.py` follow an older *raw-ticket-to-JSONL* pattern that
  uses fragile Title-Case regex redaction (corrupting terms like `Open OnDemand` and stripping
  public URLs) while preserving raw `work_notes`, `comments`, and `incident_number`. Production
  integration should follow the `hpcGPT`-inspired **distill-to-curated-KB** architecture instead.

---

## 4. Why a Separate Repository? (Two-Repo Architecture Boundary)

Keeping ServiceNow distillation in a separate repository (e.g., `oarc-ticket-kb`) and integrating
with `oarc-ai-assistant` via versioned, SME-approved Markdown artifacts provides five decisive
advantages:

| Dimension | `oarc-ticket-kb` (Proposed Offline Distillation Repo) | `oarc-ai-assistant` (Online RAG Gateway & `/ui`) |
| --- | --- | --- |
| **Data Classification** | Handles private raw ServiceNow exports on `0700` Amarel `/scratch` (never committed to git) | Public + SME-approved curated Markdown only (`docs/servicenow/` remains permanently blocked) |
| **Execution Pattern** | Batch offline Slurm jobs (monthly/quarterly distillation, PII audit, clustering) | Always-on/on-demand interactive service (vLLM + FastAPI + FAISS/BM25 + `/ui`) |
| **Dependencies** | `deid-local`, NER/Presidio, topic clustering, LLM-as-Judge audit harness | Lean online serving stack (`fastapi`, `faiss`, `sentence-transformers`, OpenAI-compatible client) |
| **Governance** | Automated privacy gates + SME review queue generating PR-ready Markdown | Standard Git PR review + immutable `knowledge_manifest.json` SHA-256 index build |
| **Multi-Consumer Reuse** | Single canonical curated KB source | Consumed by `oarc-ai-assistant` **and** future Rutgers `hpcGPT` FastMCP KB server |

---

## 5. Architecture Diagrams & Side-by-Side Comparison

### 5.1 Exact `hpcGPT` Reference Architecture (Slides 6 & 9 of `hpcGPT-SC-Slides.pdf`)

Verbatim component structure from Slide 6 (*System Architecture*) and Slide 9 (*Ticket Knowledge
overview*). Source: `project_docs/diagrams/hpcgpt_reference_architecture.mmd`

```mermaid
flowchart TB
    subgraph B1["Band 1: Interaction & Agent Orchestration"]
        U["User"] --> CLI["OpenCode CLI<br/>hpcGPT site module"]
        CLI --> AM["Agent Mode<br/>Support | Debug | Learning"]
        AM --> LLM["Hosted LLM Endpoint (Remote)<br/>reasoning and generation"]
    end

    subgraph B2["Band 2: MCP Tool Interfaces (FastMCP over Streamable HTTP)"]
        M1["Slurm<br/>Query Cluster & Job Status"]
        M2["Documentation<br/>Query System Documentation"]
        M3["Reporting<br/>Escalate unresolvable issues to staff"]
        M4["Knowledge Base<br/>Query DB for similar issues"]
    end

    subgraph B3["Band 3: External Knowledge Sources"]
        E1["Slurm CLI<br/>Scheduler & Account Information"]
        E2["User Documentation<br/>Resource-curated content"]
        E3["Ticketing System<br/>Current & Historical Issues (Jira / Email)"]
        E4["Q&A Knowledge Base<br/>SQLite FTS5 + BM25"]
        BR["Ticket Knowledge Base Pipeline"]
        E3 --> BR --> E4
    end

    subgraph B4["Band 4: Ticket Knowledge Base Pipeline (Expanded — Slide 6 & Slide 9)"]
        P1["1. Prep Ticket Prompts<br/>normalize ticket data & convert to prompts"]
        P2["2. LLM Summarization<br/>Q/A Pair format removing PII"]
        P3["3. PII Check<br/>LLM as Judge to detect remaining PII"]
        P4["4. Duplicate Removal<br/>Cluster Q/A pairs by topic & dedup"]
        P5["5. FTS5/BM25 Index<br/>privacy-aware abstraction"]
        P1 --> P2 --> P3 --> P4 --> P5
    end

    CLI --> M1 & M2 & M3 & M4
    M1 --> E1
    M2 --> E2
    M3 --> E3
    M4 --> E4
    BR -.->|"Expanded"| B4
```

### 5.2 Top-vs-Bottom Comparison: `hpcGPT` SC26 vs. Proposed Rutgers OARC Architecture

Directly contrasts the `hpcGPT` multi-MCP pattern (top) against our hardened two-repository OARC
architecture (`oarc-ticket-kb` → `oarc-ai-assistant`, bottom), highlighting the four institutional
hardening deltas. Source: `project_docs/diagrams/hpcgpt_vs_oarc_comparison.mmd`

```mermaid
flowchart TB
    subgraph TOP["TOP: hpcGPT Reference Architecture (SC26 / HUST Workshop — Slides 6–9, 12)"]
        H_UI["OpenCode CLI (Login-Node Client)<br/>Modes: Support / Debug / Learning"]
        H_MCP["4 Separate FastMCP Servers (Dedicated Host)<br/>Slurm | Documentation (RAG) | Reporting (/report) | Knowledge Base"]
        H_PIPE["5-Stage Continuous Ticket Pipeline (LLM-Only Privacy)<br/>Prep Prompts -> LLM Q/A Summary -> LLM-as-Judge PII -> Topic Dedup -> SQLite FTS5/BM25"]
        H_LLM["Hosted OpenAI-Compatible LLM (On-Prem Lumen, Inference-Only)"]
        H_UI --> H_MCP --> H_LLM
        H_PIPE -->|"Feeds KB MCP Server"| H_MCP
    end

    subgraph BOT["BOTTOM: Proposed Rutgers OARC Two-Repo Architecture (oarc-ticket-kb -> oarc-ai-assistant)"]
        O_PRIV["Repo 1: oarc-ticket-kb (Private Amarel /scratch 0700 — Never in Git)<br/>Stage 0 Filter -> Stage 1 deid-local Deterministic Pre-Scrub -> Stage 2 On-Prem vLLM Q&A<br/>-> Stage 3 Dual Privacy Gate (Regex/NER + Judge) -> Stage 4 Clustering + amarel_snapshot.py Conflict Audit"]
        O_GATE["Governance Contract: Stage 5 OARC SME Review Queue<br/>Approved Zero-PII Markdown (YAML Tier 0.5, review_by expiry, zero INC/NetIDs)"]
        O_SERVE["Repo 2: oarc-ai-assistant (Public Online Serving — Web /ui + OpenAI API)<br/>Unified Hybrid Retrieval (FAISS + Inverted BM25 + RRF) + Authority Stack (Tier 0 > Tier 0.5 > Tier 1)<br/>-> On-Prem Amarel vLLM (Qwen2.5-14B / 32B-AWQ) + Consent-Based Draft Support Request"]
        O_MCP["Optional Future Convergence: Rutgers hpcGPT FastMCP KB Server (Shared Curated KB)"]
        O_PRIV -->|"Zero-PII Staged PR"| O_GATE
        O_GATE -->|"SHA-256 Manifest"| O_SERVE
        O_GATE -.->|"Zero Duplicate Curation"| O_MCP
    end

    TOP -.->|"Hardened for Rutgers OARC:<br/>+2-Repo Isolation  +deid-local Pre-Scrub  +SME Gate  +Tier 0>0.5 & Staleness Decay"| BOT
```

### 5.3 Detailed Rutgers OARC Two-Repository Distillation Pipeline

Source: `project_docs/diagrams/servicenow_ticket_kb_architecture.mmd`

```mermaid
flowchart TB
    subgraph PRIV["Trust Zone 1: Private On-Prem Amarel Storage (0700, Never in Git)"]
        RAW["ServiceNow Resolved Ticket Export<br/>(Closed Technical Queues Only)"]
        S0["Stage 0: Scope & Sensitivity Filter<br/>Drop work_notes, access/password, HIPAA/FERPA/HR"]
        S1["Stage 1: Deterministic Pre-Scrub (deid-local)<br/>Mask NetIDs, names, emails, /home/*, /projects/f_*, INC IDs<br/>Preserve amarel.rutgers.edu, modules, Slurm flags, errors"]
        S2["Stage 2: On-Prem vLLM Q&A Distillation<br/>Qwen2.5-14B / 32B-AWQ (offline, temp=0)<br/>Extract generalized Q&A + reusability score (1-5)"]
        S3["Stage 3: Dual Fail-Closed Privacy Gate<br/>(a) Regex/NER zero-PII audit<br/>(b) Independent LLM-as-Judge re-ID check"]
        S4["Stage 4: Clustering, Dedup & Conflict Check<br/>Offline MiniLM clustering + canonical synthesis<br/>Audit against live amarel_snapshot.py (EL9.6 / Slurm 25.11.8)"]
        RAW --> S0 --> S1 --> S2 --> S3 --> S4
    end

    subgraph GATE["Trust Zone 2: Human Governance & Artifact Contract"]
        SME["Stage 5: OARC SME Review Queue<br/>Verify technical accuracy, privacy, & review_by date"]
        ART["Approved Curated Markdown KB Artifacts<br/>YAML front matter (Tier 0.5, ticket_count, zero PII/INC IDs)"]
        SME --> ART
    end

    subgraph SERVE["Trust Zone 3: Online Serving Consumers (Zero Raw Ticket Access)"]
        OARC["oarc-ai-assistant Repo<br/>docs/corpus/curated_kb/amarel/<br/>FAISS + Inverted BM25 + RRF + /ui"]
        MCP["Future Rutgers hpcGPT MCP Stack<br/>FastMCP Knowledge Base Server<br/>(SQLite FTS5 / BM25)"]
    end

    S4 -->|"Staged PR / Review Bundle"| SME
    ART -->|"Immutable knowledge_manifest.json"| OARC
    ART -.->|"Shared KB Source (Future)"| MCP
```

### 5.4 Online Authority Ranking Hierarchy & User Escalation Flow

Source: `project_docs/diagrams/servicenow_kb_serving_tiers.mmd`

```mermaid
flowchart LR
    Q["User Query<br/>(/ui or API)"] --> RET["Hybrid Retrieval<br/>FAISS Vector + Inverted BM25 + RRF"]
    RET --> POL["Authority & Freshness Policy"]

    subgraph TIERS["Authority Ranking Hierarchy"]
        T0["Tier 0: Canonical OARC & Amarel Docs<br/>docs/corpus/authoritative/ & google_sites_guide/<br/>(+330 to +345 on local queries)"]
        T05["Tier 0.5: Curated Ticket Q&A KB (local_kb)<br/>docs/corpus/curated_kb/amarel/<br/>(+285 local / +200 general; -80 if expired)"]
        T1["Tier 1: Upstream Slurm & Official Docs<br/>(+260 Slurm / +210 official)"]
        T2["Tier 2: External HPC Examples<br/>(Suppressed on local queries)"]
        T0 --> T05 --> T1 --> T2
    end

    POL --> TIERS
    TIERS --> LLM["On-Prem Amarel vLLM<br/>(Qwen2.5-14B / 32B-AWQ)<br/>Strict Citation & Refusal Prompt"]
    LLM --> ANS["Grounded Answer + Citations"]
    ANS -.->|"Unresolved / Account-Specific<br/>(User-Consented)"| ESC["Draft Support Request<br/>(Sanitized Summary -> OARC ServiceNow)"]
```

---

## 6. Artifact Contract & Integration Into `oarc-ai-assistant`

When SME-approved articles are exported from `oarc-ticket-kb` into `oarc-ai-assistant`, they land
under a dedicated root (`docs/corpus/curated_kb/amarel/`) added explicitly to `FULL_CORPUS_ROOTS`.

### 6.1 Required YAML Front Matter & Section Structure

Compatible out of the box with `src/rag/source_metadata.py` (`split_front_matter`) and
`src/rag/knowledge_profile.py` (`corpus-sections-v1` parent-section chunking):

```yaml
---
source_id: oarc_curated_kb
source_group: local_kb
source_type: curated_support_kb
trust_tier: Tier 0.5
derived_from: servicenow_distilled
verified_at: "2026-12-15"
review_by: "2027-06-15"
ticket_count: 14
topic_tags: [amarel, gpu, slurm, cuda]
cluster_specific: true
example_only: false
---

# Amarel Troubleshooting KB: <Generalized Problem Title>

## Question / Symptoms
Exact error message(s) and generalized symptom description.

## Cause
Root cause on Amarel (EL9.6 / Slurm 25.11.8).

## Verified Resolution
Self-contained commands and steps (kept intact inside one parent section).

## Caveats / When to Contact OARC
Scope boundaries and when to email help@oarc.rutgers.edu.
```

**Hard schema prohibitions:** Never store `incident_number`, `sys_id`, requester/staff names,
NetIDs, private owner partition names, `/projects/f_*` paths, or raw ticket timestamps in front
matter or body.

### 6.2 Authority Scoring & Freshness Decay

In `src/rag/retrieval_policy.py`:

- **Tier 0 (`local`, canonical `docs/corpus/authoritative/` & `docs/google_sites_guide/`):**
  `+330` to `+345` on local operational queries. Official policy, partition limits, and current
  snapshots always win over ticket workarounds.
- **Tier 0.5 (`local_kb`, `docs/corpus/curated_kb/`):** `+285` on local queries / `+200` on general
  queries — outranks generic Slurm docs (`+260` / `+150`) and upstream references (`+210`) for
  Amarel-specific error troubleshooting, without overriding Tier 0 policy.
- **Staleness Penalty:** Apply `-80` automatically if `review_by` has elapsed, preventing outdated
  workarounds from silently crowding out fresh docs after OS or Slurm upgrades.

---

## 7. Evaluation Gates & Phased Roadmap

### Blocking Verification Gates Before Production Exposure

1. **Hard Privacy Gate (Blocking):** Automated regex + NER audit over every staged KB file
   asserting 0 emails (except public `help@oarc.rutgers.edu`), 0 NetIDs, 0 `INC`/`RITM`/`TASK` IDs,
   0 `/projects/f_*` or `/home/<user>` paths, and 0 private owner queues — plus red-team extraction
   tests in `data/evaluation/acceptance/`.
2. **Zero-Regression Gate:** Full 130-question `full-corpus` suite (`run_v1_acceptance.py`) confirms
   zero regressions in accuracy, zero-source count, or latency/TTFT budgets.
3. **Held-Out Troubleshooting Lift Suite:** Curate 25–30 de-identified recurring user issues from a
   **held-out time window** (not used during distillation) and measure `Recall@6`, grounded
   LLM-as-Judge accuracy, and SME Tier-1 deflection scores **without KB vs. with KB**.

### Phased Rollout Plan

- **Phase 0 (Current Active Track — Complete First):** Finish `oarc-ai-assistant` Iteration 2
  (`full_corpus_20261208_v2`, inverted-index BM25, RRF, ranking/prompt fixes) and Iteration 3 model
  bake-off (`Qwen2.5-14B` vs. `Qwen2.5-32B-AWQ` vs. SOTA OpenAI reference).
- **Phase 1 (Offline Pilot in `oarc-ticket-kb` — Top 25–50 High-Impact Q&As):** Build the 6-stage
  Amarel Slurm distillation pipeline (`deid-local` + on-prem vLLM + dual PII gate + clustering),
  have OARC SMEs approve only the top 25–50 highest-frequency troubleshooting Q&As, commit them to
  `docs/corpus/curated_kb/amarel/`, and measure lift on the held-out suite.
- **Phase 2 (Operationalization & Quarterly Refresh):** Automate watermarked quarterly Slurm runs,
  `review_by` staleness decay, and conflict checks against live `amarel_snapshot.py` outputs.
- **Phase 3 (User Escalation UX & Rutgers `hpcGPT` Convergence):** Add a consent-based **"Draft
  Support Request"** button in `/ui` (sanitized summary ready for OARC ServiceNow with zero
  privileged API credentials on the gateway) and optionally expose the same curated Markdown/FTS5
  KB via a `FastMCP` server if Rutgers deploys the partner `hpcGPT` stack.
