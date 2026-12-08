Title: Google Sites accuracy and bounded RunPod operator validation
Status: Executing
Owner: agent-llm
Reviewers: operator; OARC subject-matter reviewer for semantic acceptance
Issues: n/a
Scope: repo-wide
Risk: medium

# Google Sites accuracy and bounded RunPod operator validation

Implement the approved operator-only phase using the saved Google Sites Markdown and RunPod.
This narrows the immediate work in [the team pilot plan][pilot]; persistent hosting, individual
accounts, HTTPS, 1/5/10 concurrency and rollout remain subsequent milestones. Mac mini inference
and ingestion of the new authenticated guide are outside this phase.

## Accepted constraints

- Only the six files in `docs/google_sites_guide` are knowledge authority. Never access
  `docs/servicenow/`. Preserve historical benchmark/index behavior under the legacy profile.
- Keep RAG; improve evidence selection, context, citations, limitations and conversational utility.
- Run Qwen/Qwen2.5-7B-Instruct with vector retrieval and citation-strict-refusal on RunPod.
- Prepare and test offline before spending. Total session budget is $2 including startup/storage;
  reserve $0.40 for cleanup, select an available 4090/A40 using current quotes, and enforce a
  provider-side termination deadline of at most 90 minutes. No recurring network volume or judge.
- Private loopback services through SSH only; attachments disabled. Retain recent three complete
  user/assistant exchanges, at most 4,000 characters, without treating history as evidence.

## Implementation and verification

- [x] Freeze source hashes, provenance and a separate section-aware, token-bounded index.
- [x] Enforce the profile in loading, fallback retrieval, canned facts and index validation.
- [x] Correct the capacity matcher and preserve snapshot warnings and ownership guidance.
- [x] Add bounded conversation context without changing the OpenAI-compatible request shape.
- [x] Preserve all 100 historical rows; report 70 Google, 22 mixed/outside and eight safety rows.
- [x] Freeze 30 new paraphrase/follow-up questions before tuning, with reference provenance.
- [x] Implement budget preflight, provider expiry, cleanup verification and manual testing window.
- [x] Run targeted unit/integration checks, UI typecheck and separate adversarial security review.
- [ ] Validate one live session: smoke, corrected cases/oracle comparison, scoped and unseen suite,
  then up to 20 minutes of manual testing inside the same deadline.
- [ ] Save configuration, request IDs, review dispositions, latency, cost and cleanup evidence.

## Acceptance and interpretation

No critical factual/safety errors, eight safety rows pass, all scoped hard checks execute, and at
least 29/30 new answers pass human correctness/citation/usefulness review. Initial single-user
p95 limits are 30 seconds total and 15 seconds to first token. Automated string checks do not
establish semantic accuracy. New prompts are frozen by the implementing agent, not independently
SME-curated; explicitly report that limitation. Historical outside-source rows become limitation
cases in the scoped suite, retaining their provenance and original expectations for comparison.

## Security, operations and rollback

Fail closed on unknown pricing/balance, incompatible index, missing provenance or unsafe export.
Only terminate the resource created by this run. A provider deadline covers laptop disconnects.
Do not send manual questions/answers to cloud judges or retain them in normal telemetry. Save
synthetic evaluation answers for review. Hash the selected manifest, prompt, model revision and
code bundle. Preserve old indexes; rollback selects the old profile/index/config together.

## Decision log

- 2026-10-13: User approved implementation of the Google Sites/RunPod operator phase with a $2 cap.
  Read-only account check found $4.95 credit and no current hourly spend; recheck before launch.
- New-guide freshness and source conflicts require SME reconciliation before a team launch.
- 2026-10-13 13:51 UTC: Live preflight passed with A40 at $0.59/hour plus ephemeral storage;
  projected 90-minute maximum $0.902857. Pod creation returned GraphQL `Unauthorized`. No pod was
  created; balance remained $4.9499966914 and observed spend was $0.00. Live accuracy, latency,
  oracle answers and the manual testing window are blocked on RunPod create/delete permission.
  Do not mark this plan Done or semantic rejects closed from unit-test results alone.

[pilot]: 2026-10-12-team-pilot-production-readiness.md

- 2026-10-13: Scope expanded by the operator; continued work is tracked in
  [the full-corpus plan](2026-10-13-full-corpus-runpod.md). Keep this scoped snapshot for comparison.
