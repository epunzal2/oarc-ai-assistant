Title: Amarel Slurm resource reference from live observations
Status: Abandoned
Owner: agent-llm
Reviewers: OARC subject-matter reviewer
Issues: n/a
Scope: Amarel corpus documentation
Risk: medium

# Amarel Slurm resource reference

Capture dated, read-only Amarel scheduler observations and turn them into a source-grounded
reference for resource requests, partition differences, and Slurm usage. This agent-executed
collection plan is superseded by the
[operator-run collector plan](2026-10-27-operator-amarel-collector.md). The user requires explicit
approval before any agent access to Amarel; the current task authorizes local scripts only.

## Outcome and scope

The reference must answer which CPU, node, memory, GPU, and walltime requests are supported for a
specified partition and account/QoS class. Distinguish configured ceilings from node capacity,
defaults, aggregate quotas, and momentary availability. Missing or inaccessible values remain
unknown. A collector account's permissions do not establish permissions for every Amarel user.

Use the existing Slurm manuals for command semantics. Local command output establishes observed
Amarel configuration at a specific time, not permanent policy or undocumented submission rules.
An OARC review is needed to resolve private-owner exceptions and custom submission-plugin rules.

## Collection boundaries

- Use the existing SSH identity and verified host keys; no authentication or network bypasses.
- Execute each query once with a timeout. Do not poll, submit jobs, allocate compute nodes, change
  configuration, install software, run benchmarks, or use administrative privileges.
- Collect visible partition configuration, node resource classes, applicable QoS definitions,
  scoped association limits, selected scheduler settings, and minimal OS/version provenance.
- Do not collect other users' jobs, job names, scripts, process lists, shell history, environment
  variables, credentials, home contents, full configuration files, or private project data.
- Do not enumerate hidden partitions. Review owner/account identifiers before any corpus inclusion.
  Preserve relevant restrictions in an anonymized or general-access summary where possible.
- Do not inspect `docs/servicenow/`; use explicit allowed paths for local searches and loading.
- Login-node OS information is provenance only. Do not use its CPU count, RAM, disk free space,
  or shell limits as the resources or policy available to a compute job.

## Command inventory

Run these on Amarel after SSH access is restored. Record UTC time, exact command, exit status,
scope, and sanitized output for every query. Verify field availability against the installed
Slurm version and its local manuals; unsupported fields are collection gaps, not empty limits.

| Purpose | Read-only command | Interpretation |
| --- | --- | --- |
| Capture time | `date -u +%Y-%m-%dT%H:%M:%SZ` | Timestamp of the observation |
| Host identity | `hostname -f` | Login endpoint, not a compute allocation |
| OS provenance | `uname -srm` | Login-host kernel and architecture only |
| Slurm version | `sinfo --version` | Version of the installed client |
| Partition limits | `scontrol -o show partition` | Visible partition configuration |
| Node resources | `sinfo -N -e` with the format below | Per-node resources and features |
| QoS | `sacctmgr -P show qos format=Name,Flags,MaxWall,MaxTRESPerJob` | Initial fields |
| User scope | `sacctmgr -P show assoc where user="$USER"` | Applicable associations |

Use this explicit node format to collect partition, CPUs, memory, GRES, and features:

```bash
sinfo -N -e -h -o '%P|%c|%m|%G|%f'
```

Retain enough node-class information to avoid combining a CPU maximum from one class with the
memory maximum of another class into a nonexistent configuration.

Expand the QoS query's explicit format fields to include supported `MaxTRESPerNode`,
`MaxTRESPerUser`, `MaxTRESPerAccount`, `MinTRES`, `GrpTRES`, `GrpTRESMins`, `GrpTRESRunMins`,
`MaxJobsPerUser`, `MaxSubmitJobsPerUser`, `LimitFactor`, `Preempt`, `PreemptMode`, and `GraceTime`.
Retain QoS definitions relevant to the documented partitions and account classes.

For associations, explicitly select supported `Cluster`, `Account`, `User`, `Partition`,
`ParentName`, `QOS`, `DefaultQOS`, `MaxWall`, `MaxTRESPerJob`, `MaxTRESPerNode`, `GrpTRES`,
`GrpTRESMins`, `GrpTRESRunMins`, `GrpJobs`, `GrpSubmitJobs`, `MaxJobs`, and `MaxSubmitJobs`.
Query only the relevant account records and their parent chain if needed; do not export all user
associations. Strip personal identifiers from the shared reference. Restricted parent information
requires an administrator's policy summary.

Filter `scontrol show config` on the remote host before returning output. Allow only relevant
settings: `ClusterName`, `AccountingStorageEnforce`, `SelectType`, `SelectTypeParameters`,
`SchedulerType`, `SchedulerParameters`, `EnforcePartLimits`, `DefMemPerCPU`, `DefMemPerNode`,
`MaxMemPerCPU`, `MaxMemPerNode`, `MaxArraySize`, `MaxJobCount`, `MaxStepCount`, `MaxTasksPerNode`,
`JobSubmitPlugins`, `PreemptType`, `PreemptMode`, and `TaskPlugin`. Review the returned values
before corpus inclusion. Plugin names indicate that additional site rules may exist; they do not
reveal what those rules enforce.

## Reference structure and interpretation

Publish the completed, reviewed Markdown reference under
`docs/corpus/authoritative/amarel/operations/` with explicit local-source metadata and capture time.
Do not put an empty template or failed collection report in the active corpus.

1. Scope, capture date, installed version, visibility, and freshness limitations.
2. Partition table: access class, default/max walltime, min/max nodes, CPU caps, memory defaults
   and maxima with their scope/units, QoS, GPU/features, sharing, and preemption.
3. Hardware classes: CPUs and scheduler-configured memory per node, GPUs, features, and partitions.
4. QoS/account policy: applicable caps, inheritance, aggregate constraints, overrides, and unknowns.
5. Resource-request guidance: single-node versus distributed jobs, CPUs versus tasks/threads,
   `--mem` per node versus `--mem-per-cpu`, and supported resource combinations.
6. Slurm command reference: submission, monitoring, accounting, arrays, dependencies, and failure
   reasons using the installed manual. Commands that change jobs are examples, not collection steps.
7. Exact sanitized command evidence and links to the supporting Slurm manual sections.
8. Explicit answer to the user's maximum-CPU/memory/walltime question, including conditions.

Apply Slurm's documented precedence and QoS flags; do not simply take the minimum of every field.
Do not interpret blank, inherited, `UNLIMITED`, or zero values without the field-specific semantics.
Per-user/account/group caps cover concurrent jobs and are not necessarily per-job maxima. A large
multi-node allocation does not give a single process one shared memory pool across those nodes.
Current idle-node counts or job history cannot establish permitted maximum job size.

## Implementation and verification

- [x] Inspect existing corpus, source-authority metadata, and versioned ingestion boundaries.
- [x] Verify a bounded command inventory against the saved Slurm command manuals.
- [x] Check SSH/DNS/VPN readiness without changing network configuration.
- [ ] Restore approved Amarel access and capture dated command output.
- [ ] Resolve QoS, account inheritance, and custom-policy gaps; summarize unresolved limits.
- [ ] Review for private identifiers, unsafe commands, and misleading policy conclusions.
- [ ] Write the Amarel-only reference and update corpus provenance/index documentation.
- [ ] Verify local-source metadata, complete table retrieval, and source citations offline.
- [ ] Rebuild a versioned index if required; preserve the existing index and runtime settings.
- [ ] Evaluate the exact user question and variants covering inherited limits and missing evidence.

No new dependencies or runtime code changes are planned. Rollback removes the new reference from
the next index build or selects the prior versioned index. Do not overwrite historical indexes.

## Access evidence and handoff

- 2026-10-27: `ssh -G amarel-new` resolved the saved alias to
  `amarel-new.hpc.rutgers.edu` with the existing user identity.
- 2026-10-27: A noninteractive SSH check with strict host-key checking failed with exit 255:
  `Could not resolve hostname amarel-new.hpc.rutgers.edu`.
- 2026-10-27: DNS checks for `amarel.hpc.rutgers.edu` and `amarel.rutgers.edu` also failed.
- 2026-10-27: `/opt/cisco/secureclient/bin/vpn state` reported `Disconnected`.
- 2026-10-27: User corrected the access boundary: ask before accessing Amarel; create scripts for
  the user to run and transfer. Do not resume access checks. No scheduler commands have run on
  Amarel, no live limits are verified, and no corpus or index has been changed.
