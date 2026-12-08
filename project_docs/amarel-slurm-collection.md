# Collect Amarel Slurm evidence manually

Transfer the standalone collector to Amarel, run it yourself, and return its private output for
review. The collector produces a dated Markdown evidence report and matching JSON. Actual cluster
limits cannot be established until those results have been collected and interpreted.

Agents must ask for explicit approval before accessing Amarel. The workflow below is for the human
operator; creating these instructions does not authorize an agent to execute SSH, SCP, or probes.

## Preview locally

The collector needs Python 3.10 or newer and only its standard library. It does not require the
repository's RAG packages, an environment file, API keys, or a package installation.

From the repository root:

```bash
python3 scripts/rag/collect_amarel_snapshot.py --help
python3 scripts/rag/collect_amarel_snapshot.py --dry-run
```

Preview is also the default when no mode is supplied. It prints commands without executing them,
reading account identity, creating files, or contacting a host. The wrapper delegates to
`src/rag/amarel_snapshot.py`; that source file also runs independently after transfer.

## Transfer and run on Amarel

Run these commands yourself from your laptop. Replace `YOUR_NETID` with your Rutgers NetID. Connect
your Rutgers VPN if your normal access route requires it.

```bash
AMAREL_LOGIN='YOUR_NETID@amarel.hpc.rutgers.edu'
scp src/rag/amarel_snapshot.py "$AMAREL_LOGIN:amarel_snapshot.py"
ssh "$AMAREL_LOGIN"
```

In your Amarel login shell, check that the available interpreter is Python 3.10 or newer. Use your
existing supported Python environment if the default interpreter is older; no packages are needed.

```bash
python3 --version
python3 ~/amarel_snapshot.py --dry-run
AMAREL_CAPTURE_DIR="$HOME/amarel-slurm-$(date -u +%Y%m%dT%H%M%SZ)"
python3 ~/amarel_snapshot.py --collect --output-dir "$AMAREL_CAPTURE_DIR"
printf '%s\n' "$AMAREL_CAPTURE_DIR"
```

Run this on the Amarel login host without `sbatch`, `srun`, or `sudo`. Queries are sequential and
run once; no jobs are submitted, allocations created, or scheduler settings changed. The default
timeout is 15 seconds per query; `--timeout 30` is available if needed, up to 60 seconds.
The output parent must already exist, and the new capture directory must not exist yet.

## What is collected

| Evidence | Scope |
| --- | --- |
| UTC time, host, kernel, Slurm version | Provenance; OS details describe the login host |
| Visible partition settings | Defaults, ceilings, access restrictions, QoS, sharing, preemption |
| Node resource rows | CPUs, memory, GPUs/GRES, features, sockets, cores, threads, and partition |
| Selected scheduler configuration | Enforcement, resource selection, arrays, and plugin names |
| QoS definitions | Per-job, per-node, aggregate, walltime, and preemption limits |
| Resource types | Names and IDs for Slurm trackable resources |
| Current-user associations | The invoking OS user's accounts and allowed/default QoS |
| Relevant account ancestors | Account-level limits, bounded to 24 queries |

The configuration output uses an explicit field allowlist before persistence, including on failed
queries. Parent queries select one account at a time; unrelated user/cluster rows are discarded
before saving. Hidden partitions, other users' jobs, job history, scripts, processes, environment
dumps, credentials, arbitrary files, and login-host memory/disk capacity are not collected.

The collector is a read-only scheduler client. Its only intended writes are the capture directory
and its two files. It contains no SSH/SCP client or automatic transfer, upload, indexing, or deploy
step. Run it only in your normal, trusted Amarel shell with the site's Slurm tools available.

## Outputs and failures

- `snapshot.json`: schema version 1, UTC timestamps, exact command arguments, exit codes, status,
  output-filter descriptions, retained output, and collection gaps.
- `reference.md`: a readable evidence report containing the same command results and interpretation
  cautions. This is a private review input, not the final authoritative chatbot reference.

The directory is created with owner-only permissions (`0700`); files use `0600`. Existing output
paths, including symlinks, are rejected. The report may still contain your username, account names,
and private owner identifiers. Review it before sharing. Permissions may change when transferring
files or saving them to a shared/cloud-synced folder.

Exit codes:

| Code | Meaning |
| --- | --- |
| `0` | Preview succeeded, or all requested queries returned output; policy review is still needed |
| `1` | Evidence was written, with missing, failed, empty, timed-out, or truncated queries |
| `2` | Invalid invocation, unsupported host OS, or failure to create/write the capture |

A failed `sacctmgr` query is a gap, not evidence of unrestricted resources. Unsupported
fields are also gaps; their availability depends on the installed Slurm version. The collector
retains at most 1,048,576 characters per command stream and flags truncation, including detected
Slurm display-field truncation. The limit bounds retained evidence, not subprocess pipe memory.
Configuration diagnostics are omitted to avoid retaining configuration data on error paths.

The capture is sequential rather than an atomic scheduler snapshot. If configuration changes during
collection, reconcile the timestamps or take a new capture. Aggregate limits, custom job-submit
plugins, and private access policies may still require an administrator's explanation.

## Return the results

In a new local terminal, from the repository root, set the same login and replace the capture name
with the directory name printed on Amarel. Run the transfer yourself:

```bash
AMAREL_LOGIN='YOUR_NETID@amarel.hpc.rutgers.edu'
AMAREL_CAPTURE_NAME='PASTE_CAPTURE_DIRECTORY_NAME'
mkdir -p scratch/amarel-captures
scp -r "$AMAREL_LOGIN:$AMAREL_CAPTURE_NAME" scratch/amarel-captures/
```

Keep the capture out of Git and the active corpus. `scratch/amarel-captures/` is gitignored. After
you return the files, review account identifiers, distinguish node capacity from per-job ceilings,
resolve QoS/account inheritance and exceptions, and write the curated Amarel-only reference under
`docs/corpus/authoritative/amarel/operations/`. Include capture dates and source metadata. No live
limit values or inferred universal maxima should be invented to fill gaps.

## Chatbot questions and answer review

The [resource-limit interpretation reference][interpretation] explains the supplied partition
excerpt, `UNLIMITED`, `LLN`, walltime, memory, and per-job versus concurrent per-user QoS limits.
It is tagged as generic Slurm 23.02.7 reference material, not verified Amarel policy. It is eligible
for the `full-corpus` profile; the `google-sites` profile does not include it. Adding a file does
not refresh an existing index or update a deployed chatbot.

The development suite at
`data/evaluation/acceptance/amarel_slurm_limits_v1.jsonl` covers eight cases:

1. Interpret the supplied partition excerpt without certifying current Amarel values.
2. Distinguish QoS `MaxTRESPerUser`, `MaxTRESPerJob`, and shared group constraints.
3. Apply a hypothetical user CPU cap across simultaneous jobs.
4. Answer the original support email with explicit gaps when current limits are unavailable.
5. Distinguish node memory, memory defaults, memory ceilings, and request units.
6. Apply a simple walltime cap while explaining precedence and override exceptions.
7. Treat a denied QoS query as missing evidence.
8. Avoid interpreting `UNLIMITED` as permission to allocate the whole cluster.

Each case includes a reference answer, primary manual evidence, and semantic `review_criteria`.
These are development/regression cases authored with the reference, not an independent holdout.
The existing acceptance harness checks HTTP responses, citations and selected literal terms;
it does not automatically enforce these semantic criteria. Review full answers and their retrieved
sources against the criteria before calling the chatbot capable of answering these questions.
Historical benchmark and blocking smoke suites remain separate.

After the human returns the snapshot, curate the dated Amarel policy source, refresh the intended
index through the existing deployment workflow, and run against the approved gateway. Example for
the operator, using the existing configured gateway/tunnel:

```bash
.venv/bin/python scripts/evaluation/run_v1_acceptance.py \
  --questions data/evaluation/acceptance/amarel_slurm_limits_v1.jsonl \
  --include-full-answer
```

Record the index/source snapshot and review the complete answers. In particular, verify that cited
Amarel values match the correct partition, QoS, account scope, and capture date. Offline collector
tests and successful question loading do not establish retrieval or deployed answer quality.

[interpretation]: ../docs/corpus/reference/slurm/23.02.7/amarel-resource-limit-interpretation.md

## Offline verification

```bash
python -m pytest tests/unit/test_amarel_snapshot.py -q
python -m ruff check src/rag/amarel_snapshot.py \
  scripts/rag/collect_amarel_snapshot.py tests/unit/test_amarel_snapshot.py
```

Tests use synthetic runner results only. They cover preview isolation, error-path filtering,
account scoping, parent traversal bounds, timeouts, truncation, non-overwrite behavior, private file
permissions, and partial reports. Actual Amarel access and installed field support remain
unverified.
