---
source_id: slurm_2302_amarel_resource_limit_interpretation
source_title: Slurm resource-limit interpretation for Amarel questions
source_group: reference
trust_tier: "Tier 1"
authority_scope: [scheduler_behavior, slurm_syntax]
cluster_specific: false
example_only: false
slurm_version: "23.02.7"
prepared_at: "2026-10-27"
---

# Interpreting Slurm resource limits for Amarel questions

This reference explains scheduler fields using the vendored Slurm 23.02.7 manuals. It does not
establish current Amarel limits. Numerical examples below are hypothetical or supplied for
interpretation, not verified Amarel configuration. Match semantics to the installed Slurm version
and use dated, reviewed Amarel evidence for actual values.

## Does scontrol show partition give accurate request limits?

`scontrol show partition <name>` reports that partition's configuration when queried. It does not
by itself establish the effective limits for a particular user's job. Partition QoS, job QoS,
user/account associations and ancestors, enforcement settings, eligible hardware, and site plugins
can also affect a request. A partition QoS and the QoS selected by a job are distinct policy inputs.

Consider this supplied example, which has not been verified on Amarel:

```text
MaxNodes=UNLIMITED MaxTime=3-00:00:00 MinNodes=0 LLN=NO
MaxCPUsPerNode=UNLIMITED MaxCPUsPerSocket=UNLIMITED
```

- `MaxNodes=UNLIMITED`: this partition field sets no numerical ceiling on nodes per job. Eligible
  nodes and other policy limits still constrain allocations.
- `MaxTime=3-00:00:00`: the configured partition time ceiling is 72 hours. Effective walltime also
  depends on applicable QoS/association limits and permitted override flags.
- `MinNodes=0`: this is the minimum-node field, not a maximum or evidence that an ordinary compute
  job can run without nodes.
- `LLN=NO`: the partition's least-loaded-node scheduling preference is disabled. It is not a quota.
- `MaxCPUsPerNode=UNLIMITED` and `MaxCPUsPerSocket=UNLIMITED`: those partition fields add no CPU
  ceiling per node/socket. When set, they constrain CPUs allocated to all jobs in the partition on
  that node/socket; they are not the user's aggregate CPU entitlement.

The excerpt has no memory limit and no per-user CPU cap. It also does not identify the partition or
capture time. Do not assert that it describes all of Amarel's main partitions without that evidence.
See the [scontrol manual][scontrol] for field definitions.

## Can QoS limit a user's CPUs across running jobs?

Yes. Slurm tracks resources such as `cpu`, `mem`, and `node` as TRES. The following limits have
different scopes; confusing them changes the answer to a resource request:

| Field | Scope |
| --- | --- |
| QoS `MaxTRESPerJob=cpu=N` | CPU cap for one job |
| QoS `MaxTRESPerUser=cpu=N` (`MaxTRESPU`) | Each user's simultaneous CPU use under that QoS |
| QoS `MaxTRESPerAccount=cpu=N` | Each account's simultaneous CPU allocations under that QoS |
| QoS `GrpTRES=cpu=N` | Shared simultaneous CPU cap across jobs subject to that QoS |
| Association `GrpTRES=cpu=N` | Shared cap for the association and its descendants |
| `MaxTRESPerNode` | TRES cap per node within a job allocation |
| `MaxWall` | Maximum walltime per job at the QoS/association layer |

Hypothetical example, not Amarel policy: a QoS permits 128 CPUs per user and 96 CPUs per job. Two
running jobs allocate 48 and 64 CPUs, totaling 112. A third 32-CPU job satisfies the per-job cap but
cannot run alongside them under the same QoS: 144 exceeds 128. It normally waits for resources to
be released; submission rules can independently reject requests. Passing a cap never guarantees an
immediate start.

Do not assume a separate quota for each partition or that one QoS value is a universal cap across
all QoSes. Identify which jobs and associations share each policy scope. Slurm CPU units also need
not mean physical cores: use the node topology and resource-selection configuration when explaining
CPU counts. See [resource limits][limits] and [sacctmgr][sacctmgr].

## How do partition, QoS, and association policies interact?

Do not calculate every effective limit by taking the smallest number in all configuration rows.
Slurm defines precedence and exceptions. In 23.02.7, the usual order is partition QoS, job QoS,
user association, account ancestors, cluster/root association, and partition. The first defined
limit in that order applies for many fields. `OverPartQOS` reverses the partition/job QoS order.
Aggregate group limits remain constraints on their own scope.

Partition time/node bounds normally still apply. The QoS flags `PartitionTimeLimit`,
`PartitionMaxNodes`, and `PartitionMinNodes` can override their respective partition bounds.
Inspect `AccountingStorageEnforce`, applicable associations, QoS `Flags`, and site job-submit
policies before presenting an effective value. A blank, unavailable, or inaccessible field does
not prove unrestricted resources. See [resource limits][limits] and [QoS][qos].

## What evidence supports maximum CPUs, memory, and walltime per job on Amarel?

A current answer needs named partition records, eligible node resources, applicable partition/job
QoS definitions, the requesting user's associations and relevant account ancestors, and scheduler
enforcement settings. Capture dates and missing-query statuses matter. A snapshot for one user's
accounts cannot establish every Amarel user's entitlement.

For memory, distinguish `DefMemPerCPU`/`DefMemPerNode` defaults from `MaxMemPerCPU`/`MaxMemPerNode`
ceilings and TRES memory limits at job, user, and group scope. `sinfo` memory describes node
capacity, not a universal per-job allowance; do not sum unlike or ineligible nodes. In `sbatch`,
`--mem` is a per-node request and `--mem-per-cpu` is per usable allocated CPU, not total cluster
memory. See [sbatch][sbatch] and [sinfo][sinfo].

If reviewed current values are missing, explain the fields and identify the missing evidence.
Do not invent a CPU/memory/walltime table from the supplied excerpt or an old example. If a query
is denied or unsupported, preserve that gap and request the relevant policy information from
Amarel Support. Custom submission rules may require administrator clarification.

## Source provenance

Prepared from these vendored official manuals, with the corresponding upstream pages linked for
reference. The upstream pages can describe newer releases; the local version boundary is 23.02.7.

- [scontrol][scontrol] ([upstream](https://slurm.schedmd.com/scontrol.html))
- [sacctmgr][sacctmgr] ([upstream](https://slurm.schedmd.com/sacctmgr.html))
- [Resource limits][limits] ([upstream](https://slurm.schedmd.com/resource_limits.html))
- [QoS][qos] ([upstream](https://slurm.schedmd.com/qos.html))
- [sbatch][sbatch] ([upstream](https://slurm.schedmd.com/sbatch.html))
- [sinfo][sinfo] ([upstream](https://slurm.schedmd.com/sinfo.html))

[scontrol]: ../../../../slurm-23.02.7/markdown/man/man1/scontrol.md
[sacctmgr]: ../../../../slurm-23.02.7/markdown/man/man1/sacctmgr.md
[limits]: ../../../../slurm-23.02.7/markdown/html/resource_limits.md
[qos]: ../../../../slurm-23.02.7/markdown/html/qos.md
[sbatch]: ../../../../slurm-23.02.7/markdown/man/man1/sbatch.md
[sinfo]: ../../../../slurm-23.02.7/markdown/man/man1/sinfo.md
