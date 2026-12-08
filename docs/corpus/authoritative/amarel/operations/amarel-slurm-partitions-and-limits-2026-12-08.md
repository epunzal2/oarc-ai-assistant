---
title: Amarel Slurm Partitions, Hardware Classes, and Submission Reference
source_id: amarel_slurm_observed_reference
source_title: Rutgers OARC Amarel Observed Slurm Configuration (2026-12-08)
source_group: local
trust_tier: Tier 0
organization_or_maintainer: Rutgers OARC
captured_at: "2026-12-08"
authority_scope:
  - local_policy
  - partitions
  - hardware_classes
  - resource_limits
  - slurm_submission
topic_tags:
  - amarel
  - slurm
  - gpu
  - partitions
  - qos
  - limits
---

# Amarel Slurm Partitions, Hardware Classes, and Submission Reference

**Observed snapshot date:** 2026-12-08 (UTC `2026-12-08T15:35:36Z`)
**Cluster:** `amarel` (`amarel.hpc.rutgers.edu` / SSH alias `amarel`)
**Observed Slurm version:** `25.11.8` on Red Hat Enterprise Linux 9.6 (`el9_6`, `x86_64`)

> **Freshness note:** Values below reflect read-only Slurm scheduler output captured on
> 2026-12-08 (`scontrol`, `sinfo`, `sacctmgr`). Momentary idle capacity and site policies can
> change; verify live node availability with `sinfo` or `scontrol show partition`, and consult
> `help@oarc.rutgers.edu` for private owner partitions or policy exceptions.

## General-Access Partitions (Observed 2026-12-08)

All general-access partitions allow `general` accounts (`AllowGroups=ALL`), use `PreemptMode=REQUEUE`
(`preempt/partition_prio`), have a `00:02:00` default walltime if `--time` is omitted, and enforce
a **3-day (`3-00:00:00`) maximum walltime** per job:

| Partition | Purpose | Nodes | Total CPUs | Max Walltime | Partition QoS & Observed Caps |
| --- | --- | ---: | ---: | --- | --- |
| `main` (default) | General CPU compute nodes (Piscataway) | 509 | 29,392 | `3-00:00:00` | `QoS=main` (`MaxTRESPU=cpu=6720`, `MaxSubmitPU=500`) |
| `gpu` | General GPU compute nodes (Piscataway) | 55 | 2,064 | `3-00:00:00` | `QoS=gpu` (`MinTRES=gres/gpu=1`, `MaxSubmitPU=200`) |
| `mem` | High-memory CPU nodes (1–2 TB RAM, Piscataway) | 13 | 760 | `3-00:00:00` | `QoS=mem` (`MaxJobsPU=100`, `MaxSubmitPU=100`) |
| `cmain` | General CPU compute nodes (Camden) | 80 | 3,316 | `3-00:00:00` | `QoS=cmain` (`MaxTRESPU=cpu=1280`, `MaxJobsPU=100`, `MaxSubmitPU=250`) |
| `cgpu` | GPU compute nodes (Camden) | 4 | 184 | `3-00:00:00` | `QoS=cgpu` (`MinTRES=gres/gpu=1`, `MaxSubmitPU=10`) |
| `cmem` | High-memory CPU node (1.5 TB RAM, Camden) | 1 | 52 | `3-00:00:00` | `QoS=mem` (`MaxJobsPU=100`, `MaxSubmitPU=100`) |
| `nonpre` | Non-preemptible CPU compute nodes | 10 | 320 | `3-00:00:00` | `QoS=main` |
| `graphical` | Shared interactive graphical node (`OverSubscribe=FORCE:5`) | 1 | 64 | `3-00:00:00` | `QoS=sirius_1` (`MaxTRESPU=cpu=64,mem=128G`, `DefMemPerCPU=1024`, `MaxMemPerCPU=2048`) |

Note: The former `gpu-redhat` transition partition has been replaced by the standard `gpu` partition
following Amarel's RHEL 9 migration.

## Scheduler Defaults and Cluster-Wide Limits (Observed 2026-12-08)

- **Resource allocation:** `SelectType=select/cons_tres`, `SelectTypeParameters=CR_CPU_MEMORY`, `TaskPlugin=task/cgroup`
- **Default memory if `--mem` is omitted:** `DefMemPerCPU=1024` MB (1 GB per CPU)
- **Array & job caps:** `MaxArraySize=1001`, `MaxJobCount=10000`, `MaxStepCount=40000`, `MaxTasksPerNode=512`
- **Accounting & limits:** `AccountingStorageEnforce=associations,limits,qos`, `EnforcePartLimits=ANY`
- **Scheduling & preemption:** `SchedulerType=sched/backfill`, `PreemptType=preempt/partition_prio`, `PreemptMode=REQUEUE`

## Observed GPU and CPU Hardware Classes

### `gpu` Partition (Piscataway, 55 nodes)

- **Ada Lovelace GPUs (`adalovelace`, e.g., NVIDIA L40S 46 GB):**
  - 32 CPUs, ~515 GB RAM, `gpu:3` per node (NDR InfiniBand)
  - 32 CPUs, 250 GB RAM, `gpu:4` per node (HDR InfiniBand)
- **Ampere GPUs (`ampere`, e.g., NVIDIA A100):**
  - 52 CPUs, 1,500 GB RAM, `gpu:4` per node
  - 64 CPUs, 250 GB RAM, `gpu:2` or `gpu:4` per node
  - 32 CPUs, 250 GB RAM, `gpu:4` per node
  - 24 CPUs, 190 GB RAM, `gpu:4` per node
- **Volta GPUs (`volta`):**
  - 40 CPUs, 192 GB RAM, `gpu:2` per node

Note: Older Pascal GPU nodes are no longer present in the observed `gpu` partition; do not require
`--constraint="pascal"` on current Amarel jobs.

### `main` and `mem` Partitions

- **`main`:** 32–64 CPUs per node and ~192–515 GB RAM (`skylake`, `cascadelake`, `icelake`,
  `sapphirerapids`, `emeraldrapids`).
- **`mem`:** 40–64 CPUs per node and 1,000–2,063 GB RAM (`cascadelake`, `icelake`,
  `sapphirerapids`).

## Requesting a GPU on Amarel (`sbatch` and `srun`)

To request a GPU on Amarel, specify `--partition=gpu` and `--gres=gpu:<count>`. The `gpu` QoS
requires at least one GPU (`MinTRES=gres/gpu=1`). You do **not** need `--constraint` unless your
workload specifically requires a particular GPU architecture (such as `ampere` or `adalovelace`).

### Batch GPU Job Example (`sbatch`)

```bash
#!/bin/bash
#SBATCH --job-name=my_gpu_job
#SBATCH --partition=gpu
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=4
#SBATCH --mem=32G
#SBATCH --time=04:00:00
#SBATCH --output=logs/%x_%j.out
#SBATCH --error=logs/%x_%j.err

# Optional: add only if you need a specific GPU architecture:
# #SBATCH --constraint="ampere|adalovelace"

nvidia-smi
python my_script.py
```

Submit with `sbatch my_gpu_job.sh`.

### Interactive GPU Session (`srun`)

```bash
srun --partition=gpu --gres=gpu:1 --cpus-per-task=4 --mem=16G --time=01:00:00 --pty bash
```

### Checking Live GPU Availability and Features

```bash
sinfo -p gpu -o "%P %a %t %D %c %m %G %f"
```

## Checking Offline Nodes, System Status, Maintenance Windows, and Support

- **Offline or drained compute nodes:** Run `sinfo -R` (equivalent to `sinfo --list-reasons`) to list offline/down/drained nodes and the reason recorded by Slurm or OARC staff.
- **Amarel system status & scheduled maintenance:** Check `https://it.rutgers.edu/research-computing/amarel-system-status/` for current cluster health and monthly maintenance windows (typically starting the third Tuesday of each month, from 08:00 ET on the first day through 23:59 ET on the second day). On Amarel, inspect active maintenance reservations before submitting long jobs with:
  ```bash
  scontrol show res | grep aint
  ```
- **OARC Helpdesk & Support:** Email `help@oarc.rutgers.edu` for cluster support, troubleshooting, private owner partition questions, or account/project authorization.
