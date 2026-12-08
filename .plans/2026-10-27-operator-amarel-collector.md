Title: Operator-run Amarel Slurm evidence collector
Status: Done
Owner: agent-llm
Reviewers: operator
Issues: n/a
Scope: Amarel collection tooling and documentation
Risk: medium

# Operator-run Amarel Slurm evidence collector

Provide a portable collector that the human transfers to Amarel and runs. The agent performs
local development and synthetic tests only. This replaces the execution approach in the
[earlier reference plan](2026-10-27-amarel-slurm-reference.md), retaining its evidence requirements.

## Design and boundaries

The standard-library module `src/rag/amarel_snapshot.py` runs standalone after transfer; a thin
`scripts/rag/collect_amarel_snapshot.py` wrapper supports the normal repository CLI layout.
Preview is the default. Explicit `--collect` executes local, fixed read-only commands on Linux,
with timeouts and bounded retained output. Neither entry point connects to another host.

Capture visible partitions, node resources, filtered scheduler configuration, QoS, and the
invoking OS user's associations. Read only relevant account records and their parent chain,
with a bounded query count. Filter unrelated association rows before writing. Record failures
without replacing them with inferred limits. Existing output directories must not be overwritten.

Write a private JSON snapshot and Markdown evidence report to a new output directory. Report
configuration and per-node capacity, not a fabricated effective maximum. Personal/account and
owner identifiers can remain in this private evidence; review and curate it before ingestion.
Do not write the report into an active corpus, upload it, rebuild an index, or deploy a service.

No dependencies, migrations, or runtime gateway changes. Rollback removes the new tooling and
documentation; existing corpus snapshots and unrelated working-tree edits remain intact.

## Implementation and verification

- [x] Record explicit Amarel access approval in repository `AGENTS.md`.
- [x] Implement standalone collector and thin CLI wrapper.
- [x] Cover preview isolation, command failures/timeouts, filtering, account scope, parent bounds,
  private output permissions, non-overwrite behavior, and partial-report semantics with fixtures.
- [x] Add manual transfer/run/return instructions and architecture/corpus-index links.
- [x] Perform separate adversarial security review and cleanup.
- [x] Run targeted tests, lint, and offline CLI checks; record exact results.

## Later operator steps

The human runs the collector and returns the results. Only then can we reconcile actual limits,
prepare the authoritative Amarel reference, and test retrieval. Cluster ACLs, Slurm field support,
custom job-submit plugins, and real scheduler values remain unverified by offline tests.

## Decision log

- 2026-10-27: User explicitly prohibited agent access without asking first and requested scripts
  for manual execution and transfer. No further access checks or network changes are authorized.

## Outcome and handoff

Implemented the standalone collector, repository wrapper, 24 synthetic tests, and
[transfer guide](../project_docs/amarel-slurm-collection.md). Updated repository instructions,
README, architecture, and corpus-index guidance. Added a narrow ignore rule for private returned
captures and allowlisted the new project documentation. Preserved unrelated working-tree changes.

Verification on 2026-10-27:

```bash
.venv/bin/python -m pytest tests/unit/test_amarel_snapshot.py -q
.venv/bin/python -m ruff check src/rag/amarel_snapshot.py \
  scripts/rag/collect_amarel_snapshot.py tests/unit/test_amarel_snapshot.py
.venv/bin/python -m ruff format --check src/rag/amarel_snapshot.py \
  scripts/rag/collect_amarel_snapshot.py tests/unit/test_amarel_snapshot.py
python3 src/rag/amarel_snapshot.py --dry-run
python3 scripts/rag/collect_amarel_snapshot.py --help
git diff --check -- .gitignore README.md docs/README.md project_docs/ARCHITECTURE.md
git check-ignore -v scratch/amarel-captures/example/snapshot.json
```

Results: 24 tests passed; lint and format checks passed; preview/help succeeded without executing
queries; whitespace checks passed; the private return path is ignored. A temporary standalone copy
also passed `python3 -I <copy> --dry-run` without repository imports and was removed afterward.

Separate security review found and corrected configuration-diagnostic retention on failure paths
and missing Git protection for returned captures. Tests cover both stdout/stderr filtering,
read-only command inventory, explicit hidden-partition exclusion, unsafe account selectors,
parent-query bounds, and rejection of existing paths/symlinks. No unresolved high-severity findings
were identified. Captured account/owner identifiers still require review; retained-output
caps do not bound subprocess pipe memory; real ACLs and command-field support require operator runs.

No agent has accessed Amarel during this implementation. No live capture, authoritative policy
document, index rebuild, or chatbot answer evaluation was performed. Next step: the human transfers
and runs the collector, then returns its private evidence for interpretation and corpus preparation.

## Follow-up: partition versus QoS questions

On 2026-10-27, the user supplied concrete questions about the partition excerpt and a user's
simultaneous CPU allowance. Added:

- `docs/corpus/reference/slurm/23.02.7/amarel-resource-limit-interpretation.md`: versioned generic
  interpretation with explicit unknown Amarel values and primary manual links.
- `data/evaluation/acceptance/amarel_slurm_limits_v1.jsonl`: eight development cases with reference
  answers, primary evidence, and manual semantic review criteria; not an independent holdout.
- `LLN` preservation in the collector's partition allowlist and a synthetic regression test.
- Collection-guide, corpus-index, and architecture documentation for ingestion and later evaluation.

Repeated the pytest and Ruff commands above: **25 tests passed**, lint passed, and all three Python
files passed format checks. Python checks using `load_questions` validated eight unique cases and
matched every evidence excerpt to its explicitly scoped vendored manual. The source-path allowlist
and metadata loader retained `reference`, `Tier 1`, and `cluster_specific: false`. Markdown checks
verified one H1, 100-character wrapping, whitespace, and all reference-style local links in the new
reference and updated guide. Initial overlong lines were corrected and the checks passed again.

Separate adversarial review of this follow-up checked authority mislabeling, fabricated live values,
private account data, and expansion of collector access. The source contains only generic rules
and labeled examples; no private capture is present. `LLN` adds one public configuration field to
the existing filter and no query, execution, transfer, or upload behavior. No unresolved findings.

The development suite requires semantic review: the existing harness does not automatically grade
the additional `review_criteria`. No Amarel access, index rebuild, gateway call, or deployment was
performed. Current Amarel limits and deployed chatbot behavior remain unverified. Next step remains
the human-run capture, followed by reviewed policy curation and full-answer evaluation.
