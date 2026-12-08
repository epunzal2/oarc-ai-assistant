# Docs Index and Corpus Audit

This directory is primarily for RAG corpus material and a small number of supporting runbooks. The
canonical project architecture guide lives in
[`project_docs/ARCHITECTURE.md`](../project_docs/ARCHITECTURE.md), not in this directory.

Never read, search, inspect or use anything under `docs/servicenow/`, in any format. Repository
searches must exclude that directory explicitly. The current `full-corpus` profile includes
Google Sites, Slurm Markdown, authoritative/reference/external corpus trees, the existing
`staging/hpc_all_configured_sources_full` capture, and onboarding. It excludes management
README/manifests/reports, `_template` scaffolds, symlinks and exact duplicate content. No fresh crawl occurs.
The `google-sites` profile remains available as a six-file comparison snapshot.

Amarel scheduler snapshots follow the
[manual collection workflow](../project_docs/amarel-slurm-collection.md). Returned captures stay
outside the corpus until account identifiers, configuration scope, and missing evidence are
reviewed. Only the resulting curated reference belongs under `corpus/authoritative/amarel/`.
The [Slurm limit interpretation reference][limit-interpretation] explains partition/QoS scopes
using Slurm 23.02.7 semantics and explicitly unverified examples. It belongs to the reference tier;
it does not establish current Amarel limits.

[limit-interpretation]: corpus/reference/slurm/23.02.7/amarel-resource-limit-interpretation.md

## Architecture-Relevant Supporting Docs

- `docs/cloud-gpu-rag-runbook.md`: operational runbook for short-lived Vast/RunPod RAG acceptance
  loops. It documents safe transfer rules, local public-index creation, provider cleanup, cost
  estimates, and candidate question handling.
- `docs/hpc-vllm-runbook.md`: operational runbook for hosted vLLM on HPC. This supports the
  deployment flow documented in `project_docs/ARCHITECTURE.md`.

## Corpus Material

- `docs/google_sites_guide/`: OARC/Amarel Google Sites guide Markdown used by default as
  `DATA_PATH`.
- `docs/slurm-23.02.7/`: vendored official Slurm 23.02.7 corpus.
  - `markdown/`: RAG-ready Markdown root.
  - `markdown/html/`: converted Slurm web docs.
  - `markdown/man/`: converted Slurm manpages.
  - `markdown/pdf/`: converted PDF companions.
  - `upstream/`: exact extracted upstream files for provenance and inspection.
  - `rendered/`: SSI-expanded browseable HTML, not the Markdown ingestion tree.
- `docs/corpus/`: authority-tiered future corpus layout.
  - `authoritative/`: Rutgers OARC and Amarel-specific materials.
  - `authoritative/rutgers/research-data-finder.md`: Rutgers Research Data Storage and Compute
    Environment Finder content, including filter-to-service mappings.
  - `authoritative/rutgers/oarc-website/`: sitemap capture of the Rutgers OARC website, converted
    to Markdown for RAG ingestion.
  - `reference/`: upstream software documentation such as Slurm.
  - `external/`: non-Rutgers examples and supplementary references.
  - `staging/`: temporary generated corpus builds.
  - `staging/hpc_additional_docs_first_pass/`: optional Research Pro first-pass imports when
    explicitly generated.

## Miscellaneous or Supporting Docs

- `docs/onboarding/`: user-facing HPC onboarding material. Preserve it, but do not treat it as the
  canonical code architecture source.

If a document appears important but its relationship to the codebase is unclear, leave it in place
and add an audit note here instead of deleting or moving it.

## Recommended RAG Roots

- OARC guide only: `docs/google_sites_guide`
- Slurm 23.02.7 full corpus: `docs/slurm-23.02.7/markdown`
- Slurm web docs only: `docs/slurm-23.02.7/markdown/html`
- Slurm manpages only: `docs/slurm-23.02.7/markdown/man`
- Slurm PDF companions only: `docs/slurm-23.02.7/markdown/pdf`
- Rutgers Research Data Finder only:
  `docs/corpus/authoritative/rutgers/research-data-finder.md`
- Rutgers OARC website only: `docs/corpus/authoritative/rutgers/oarc-website`
- Reviewed Research Pro first-pass imports:
  `docs/corpus/staging/hpc_additional_docs_first_pass`

The current loader in `src/rag/data_loader.py` ingests Markdown from `DATA_PATH`, which can be a
single path or an `os.pathsep`-separated path list in legacy mode. Explicit versioned profiles
select their own allowlisted roots and never call the support-record loader. Do not use
`SERVICE_NOW_DATA_PATH` to access the prohibited directory.

## Optional Research Pro Sources

`configs/rag_sources/hpc_research_pro_sources.json` records official upstream/vendor docs and
external HPC-center examples from the Research Pro manifest. These sources are opt-in and dry-run by
default:

```bash
python scripts/rag/import_hpc_sources.py \
  --manifest configs/rag_sources/hpc_research_pro_sources.json \
  --group hpc_additional_docs_first_pass \
  --dry-run
```

The importer writes reports under `logs/rag_source_imports/<run-id>/` and skips license-pending or
manual-review sources unless the operator explicitly overrides that behavior. External HPC-center
content must remain example-only for local operational questions.

## Do Not Use These Paths As `DATA_PATH`

- `docs/slurm-23.02.7/upstream`: exact upstream source files, not the ingestion tree.
- `docs/slurm-23.02.7/rendered`: browseable rendered HTML, not the ingestion tree.
- `docs/servicenow`: prohibited in every format; never access or ingest it.
- `docs/`: do not mix operational runbooks, corpus management files and source evidence.
  Use `RAG_CORPUS_PROFILE=full-corpus` for the supported broad snapshot.

## Future Documentation Placement

- Project architecture, script contracts, test strategy, and maintenance policy:
  `project_docs/ARCHITECTURE.md`.
- Product and implementation plans: `.plans/`.
- Corpus provenance and RAG source placement: local README files under `docs/`.
- Operational runbooks that directly support corpus/runtime operations may remain in `docs/`, but
  should link back to `project_docs/ARCHITECTURE.md` rather than duplicating architecture details.

## Recommended Local Test Environment

Primary workflow:

```bash
uv sync --extra dev
source .venv/bin/activate
python -m pytest tests/unit/test_slurm_docs.py -q
python -m ruff check src/rag/slurm_docs.py scripts/rag/import_slurm_docs.py tests/unit/test_slurm_docs.py
```

If you already maintain a separate conda environment for local validation, treat that as a fallback
rather than the default workflow.
