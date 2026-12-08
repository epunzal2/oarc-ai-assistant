# OARC AI Assistant progress and team pilot readiness

As of October 12, 2026, the assistant has a working RAG backend, chat UI, and repeatable cloud
evaluation workflow. It is ready for continued controlled testing, but accuracy review and shared
service controls still need to pass before a production pilot for 5–10 team members.

Operator decision later on October 12: continue with the existing Google Sites Markdown and focus
on answer accuracy/usefulness. New-guide ingestion below is deferred; the updated pilot plan
replaces that dependency with source-preserving chunking, scoped evaluation, and answer controls.

## Milestone status

| Milestone | Current status | Evidence or remaining gate |
| --- | --- | --- |
| Gateway, retrieval, sources | Implemented | Streaming API and focused unit tests. |
| HPC backend proof of concept | Passed May 15 | vLLM, FAISS, gateway, and laptop tunnel worked. |
| Mac mini private demo | Demonstrated previously | Small model; current health unconfirmed. |
| M0 cloud preparation | Implemented for RunPod | Safe bundles, runner, reports, cleanup. |
| M1/M2 Vast acceptance | Deferred | Optional comparison; RunPod supplies current evidence. |
| M3 RunPod parity and UI | Passed | Acceptance, live UI, synthetic attachments. |
| M4 accuracy evaluation | In review | Three rejects and 23 priority review rows remain. |
| M5 evaluated HPC promotion | Deferred | Quality, network access, and GPU allocation gates. |
| Shared 5–10 user pilot | Proposed | Source refresh, authentication, capacity, operations. |

The May HPC proof of concept and cloud M5 promotion are different milestones. The former proved
the backend with Llama 3.1 8B. The latter must reproduce the selected Qwen configuration and its
quality gates. A long GPU queue delays that promotion, but need not delay source curation,
evaluation fixes, offline tests, or pilot preparation.

The older April Phase 5 plan still describes HPC Phase 3 as pending. The May verification report
supersedes that statement for the backend/API proof of concept; live OpenWebUI verification and
promotion of the later configuration remain separate work.

## Latest recorded quality evidence

The latest readable full cloud comparison is September 1, 2026. The selected reference configuration
is Qwen2.5-7B, vector retrieval, and patched `citation-strict-refusal`, served through vLLM and the
RAG gateway. The comparison used an H100 PCIe fallback; it does not establish A40 performance at
the same latency or prove concurrent-user capacity.

| September 1 result | RAG | Same model without retrieval |
| --- | ---: | ---: |
| Questions executed | 100 | 100 |
| Automated pass / fail | 100 / 0 | 70 / 30 |
| Judge accept / review / reject | 65 / 32 / 3 | 17 / 45 / 38 |
| Safety rows accepted | 8 / 8 | 0 / 8 |
| p95 answer latency | 3.50 seconds | 6.91 seconds |

The 65% judge acceptance rate is not a measured production accuracy rate. The suite was repeatedly
used during development, no verified held-out support-question evaluation is recorded, and some
judge disagreements reflect incomplete references or withheld evidence. SME decisions remain
authoritative. The 23 P0/P1 rows are the focused review queue, not 23 confirmed wrong answers;
they overlap the reject set and must not be added to it as a separate failure count.

Three rejected answers concern resource allocations, Research Data Finder capacity filters, and
`/projects` snapshot locations. Resolve these against current authoritative evidence, then review
the complete focused queue. Eight safety/refusal rows passing is useful evidence, not a complete
security or prompt-injection assessment.

`promotion_ready=true` in the acceptance JSON covers automated checks. The same summary leaves
operator review incomplete. It must not be presented as production approval.

The active blocking suite has 34 questions; the comparison suite has 100. The Mac mini Compose
default uses `llama3.2:1b`, so the 7B cloud results cannot establish the accuracy of a current
Mac mini testing session.

## Updated guide and access boundaries

On October 12, the supplied [HPC guide short link](https://go.rutgers.edu/hpc-user-guide) redirected
to the [Rutgers IT Amarel user guide][guide]. The destination returned HTTP 200 but displayed a
NetID login requirement instead of the guide body. HTTP success alone therefore does not establish
successful corpus access.

The observed guide blocker is authentication. No firewall failure was observed for this public
web route. This result says nothing about cluster SSH, compute-node routing, VPN state, GPU queue
length, or whether the eventual pilot service can reach the model server.

The current default `DATA_PATH` still targets `docs/google_sites_guide`. There is no verified
ingestion of the new authenticated guide in this review. Obtain a source-owner-approved export or
an approved authenticated ingestion workflow, preserve source URLs and verification dates, compare
changed policies with the older snapshot, and rebuild a versioned index. Reject login/error pages
and empty captures before indexing. Keep authenticated content in the approved Rutgers environment
unless cloud processing is explicitly approved; signing in does not establish redistribution rights.

Cluster access is a separate check. An August 5 preflight recorded disconnected AnyConnect and
failed hostname resolution. That historical observation is not a diagnosis of today's network.
The current long GPU queue is operator-reported; no live queue check was performed here.

## Recommended next milestones

1. **Refresh the source of truth.** Establish approved access to the new guide, capture/version it,
   correct source metadata and stale policy hints, and rebuild the index. Do not mix old and new
   contradictory guidance without an authority/version decision.
2. **Close the accuracy gate.** Resolve the three rejects and the 23 priority review rows. Rerun
   their deduplicated subset, the 34-question gate, and the full 100-question suite. Add unseen,
   independently reviewed questions before claiming general support accuracy.
3. **Validate the operator's testing environment.** Record model, prompt, retrieval settings,
   corpus/index version, and endpoint. Run live acceptance on that exact deployment. Keep a
   request-ID-based record of wrong answers and their supporting citations.
4. **Prepare an authenticated shared service.** Use an approved persistent host, TLS, an explicit
   5–10 user allowlist, protected API routes, private model access, bounded requests, and privacy
   controls. Keep attachments disabled for the initial shared pilot.
5. **Prove capacity and operations.** Test 1, 5, and 10 concurrent requests on the chosen model
   and host. Verify isolation, timeout/overload behavior, restart, index rollback, monitoring, and
   a short operator soak period. Sequential benchmark latency does not substitute for these tests.
6. **Roll out gradually.** Start with the operator, then five invited users, then ten after the
   accuracy and operating gates remain clean. Revisit HPC equivalence when capacity permits.

RunPod is currently a temporary staging environment. Using it as a persistent pilot host would
require a new hosting/data decision and different lifecycle management: the acceptance runner
normally deletes its compute. A reserved Rutgers GPU or another approved persistent GPU host is
the preferred service target. Do not make ad hoc shared-queue availability the pilot's uptime
contract. Hosting, cost, and SSO integration remain decisions, not implemented capabilities.

The actionable scope and proposed measurable gates are in the
[team pilot plan](../../.plans/2026-10-12-team-pilot-production-readiness.md).

## Separate security review

Static review of the gateway, service, UI boundary, FAISS loader, and deployment configuration
identified the following rollout conditions. These are not claims of an exploited live service.

| Severity | Finding | Required pilot condition |
| --- | --- | --- |
| High if exposed | No gateway identity checks | Authenticate every route; prevent bypass. |
| Medium | No general chat request limits | Bound sizes, rates, concurrency, and timeouts. |
| Medium | FAISS pickle loading | Protect and integrity-check operator-built indexes. |
| Medium | Internal paths in API metadata | Restrict diagnostics to authorized operators. |

Existing favorable controls include restricted citation redaction, default source-snippet hiding,
hashed telemetry, and disabled attachments outside explicit opt-in. Verify the effective settings
and all proxy/model/server logs on the selected host before accepting real team inputs. A shared
VPN alone does not establish a 5–10 person application allowlist.

## Verification and handoff

October 12 verification:

```bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
  .venv/bin/python -m pytest \
  tests/unit/test_rag_gateway.py tests/unit/test_rag_service_hardening.py \
  tests/unit/test_rag_prompting.py tests/unit/test_rag_v1_acceptance.py \
  tests/unit/test_acceptance_reporting.py tests/unit/test_answer_key.py \
  tests/unit/test_rag_vs_raw.py -q
npm run check:ui
curl --max-time 25 -sS -I -L https://go.rutgers.edu/hpc-user-guide
```

- Focused tests: **93 passed in 7.07 seconds**, using offline/fake dependencies.
- UI typecheck: passed.
- Guide redirect: verified; browser-readable destination requires NetID.
- Readable original September summaries: reconciled with the direction memo and review queue.
- Local `/health` probes at ports 8088 and 18088: both connection refused.
- Both new documents passed heading, whitespace, 100-character line, fence, and local-link checks.
- No live generation, current cluster access/queue, concurrency, or uptime validation completed.
- Application, dependency, index, model, and deployment state were not changed in this review.
  The report and pilot plan are the new files; pre-existing checkout changes were preserved.
  The new plan follows the repository's existing `/.plans/*` ignore rule and is local/unstaged.

Following the operator's source decision, the next work is scoped Google Sites evaluation and
identification of the active testing endpoint. Authenticated guide refresh is deferred. Existing
source material under `docs/servicenow/` is prohibited and was not used. Do not resume the paused
stakeholder-deck automation as part of pilot work.

### Evidence references

- [HPC proof of concept](../phase3_hpc_openwebui_report.md).
- [Cloud milestone plan](../../.plans/2026-07-17-cloud-gpu-rag-iteration.md).
- [September direction memo](2026-08-24-m4-project-direction-recommendation.md).
- [September RAG summary](../../logs/rag_v1_acceptance/cloud/runpod/20260901T073011Z/summary.json).
- Focused review queue: linked from the September direction memo.
- [Architecture](../ARCHITECTURE.md).

[guide]: https://it.rutgers.edu/research-computing/amarel-user-guide/
