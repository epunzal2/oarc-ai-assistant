Title: Full corpus accuracy and private RunPod authentication
Status: Executing
Owner: agent-llm
Reviewers: operator; OARC subject-matter reviewer
Issues: n/a
Scope: repo-wide
Risk: medium

# Full corpus accuracy and private RunPod authentication

The operator expanded the [Google Sites phase](2026-10-13-runpod-google-sites-accuracy.md)
to the entire available corpus and authorized opaque use of the repository RunPod key.
Keep the existing $2 session cap, private SSH access, pinned model and staged team rollout.

## Design and boundaries

Add an explicit `full-corpus` profile covering saved Google Sites, Slurm Markdown, Rutgers
captures, imported official/external/local documentation and onboarding. Exclude corpus management
README/manifests/reports, duplicate Google exports, symlinks and the prohibited ServiceNow tree.
Preserve authority metadata: Rutgers establishes local policy; vendor manuals establish generic
software behavior; external institutions provide labeled examples. Saved dates are not current
verification. Preserve historical indexes and benchmarks.

Load credentials only in the provider subprocess environment. Never print, upload, serialize or
place API keys in command arguments. Missing credentials may use the CLI's configured credential;
successful account reads do not prove create/delete permission. Do not create a pod until the
new index and tests pass, and keep provider expiry and owned-resource cleanup.

## Implementation and verification

- [x] Add full-corpus loading, metadata, versioned section index and strict grounding.
- [x] Derive a full-corpus acceptance suite without changing historical/frozen questions.
- [x] Support opaque repo credentials and redact provider subprocess output.
- [x] Verify corpus boundaries, index integrity, authority and credential handling offline.
- [x] Build the index and record coverage/version identifiers.
- [ ] Run live acceptance and manual testing if RunPod authorization permits.
- [ ] Review live answers semantically; retain pending statuses until supported by evidence.

## Risks, rollout and rollback

More documents can reduce relevance. Keep local authority filtering and inspect retrieved evidence
for the three historical rejects. Imported admin examples must not become user instructions.
No new source crawl or authenticated Rutgers guide capture is included. Team HTTPS/authentication,
limits, capacity and recovery remain the next phase after single-user accuracy is measured.
Rollback selects the previous profile/index/config together; no source or historical index deletion.

## Decision log

- 2026-11-29: Operator reaffirmed full-corpus instructions and retrieval for the deferred
  larger-model Slurm trial. Guide-only local results remain diagnostic comparisons. The
  [HPC procedure](../project_docs/phase3_hpc_openwebui_report.md#next-operator-session-full-corpus)
  pins the full profile/index, checks prompt scope and manifest integrity, and retains the Amarel
  explicit-approval boundary. Live model, index staging and answer quality await the VPN session.

- 2026-10-13: User expanded corpus scope and authorized private repository-key use. Root `.env`
  has no RunPod variable; requested only the credential file path while continuing offline work.

- 2026-10-13: Full index built offline from 1,126 documents with 27,274 embedding children.
  All 174 regression tests passed; RunPod reads remain authenticated with zero Pods/spend.
  Live create authorization still awaits an identified credential or operator permission repair.

- Final offline retrieval probes passed all three prior reject cases; this establishes evidence
  availability only. See [handoff](../project_docs/reports/2026-10-13-full-corpus-runpod-handoff.md)
  for versions, commands, security review and the unresolved live authorization gate.

- 2026-10-16: RunPod keys found October 15 in macOS login Keychain under service
  `kx-compute-prices` (intended write account `RUNPOD_WRITE_API_KEY` for create/delete and account
  `RUNPOD_API_KEY`) recorded now. Noted that read authentication does not prove create/delete
  permission and `src/evaluation/runpod_auth.py` requires explicit integration. Superseded by
  follow-on plan [quality and pilot plan](2026-10-16-rag-quality-and-runpod-pilot.md) for safe
  credential selection, full-corpus generation validation, and protected pilot staging.
