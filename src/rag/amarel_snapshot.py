"""Collect private Amarel Slurm evidence locally; standalone Python 3.10+, no SSH.

The operator transfers and invokes this file. Preview never runs commands. Reports are
review inputs, not automatically trusted corpus material or effective-limit calculations.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import platform
import pwd
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

MAX_OUTPUT = 1024 * 1024
MAX_ACCOUNT_QUERIES = 24
SAFE_NAME = re.compile(r"[A-Za-z0-9_.-]+\Z")
CONFIG_FIELDS = frozenset(
    """
ClusterName AccountingStorageEnforce SelectType SelectTypeParameters SchedulerType
SchedulerParameters EnforcePartLimits DefMemPerCPU DefMemPerNode MaxMemPerCPU
MaxMemPerNode MaxArraySize MaxJobCount MaxStepCount MaxTasksPerNode JobSubmitPlugins
PreemptType PreemptMode TaskPlugin
""".split()
)
PARTITION_FIELDS = frozenset(
    """
PartitionName AllowGroups AllowAccounts DenyAccounts AllowQos DenyQos Default DefaultTime
MaxTime MinNodes MaxNodes MaxCPUsPerNode MaxCPUsPerSocket DefMemPerCPU DefMemPerNode
MaxMemPerCPU MaxMemPerNode QOS QoS JobDefaults TotalCPUs TotalNodes State OverSubscribe
PreemptMode GraceTime PriorityTier ExclusiveUser ReqResv LLN
""".split()
)
ASSOC_FIELDS = (
    "Cluster,Account,User,Partition,ParentName,QOS,DefaultQOS,MaxWall,MaxTRESPerJob,"
    "MaxTRESPerNode,GrpTRES,GrpTRESMins,GrpTRESRunMins,GrpJobs,GrpSubmitJobs,MaxJobs,MaxSubmitJobs"
)


@dataclass(frozen=True)
class Query:
    """A fixed local command and optional output filter; never shell source."""

    name: str
    argv: tuple[str, ...]
    filter_kind: str = ""


def _format(fields: str) -> str:
    # Wide fields avoid sacctmgr's small default display widths, including with -P.
    return "format=" + ",".join(field + "%512" for field in fields.split(","))


def base_queries() -> list[Query]:
    """Return bounded read-only queries; no job, process, environment, or file dumps."""
    return [
        Query("capture_time", ("date", "-u", "+%Y-%m-%dT%H:%M:%SZ")),
        Query("login_host", ("hostname", "-f")),
        Query("login_os", ("uname", "-srm")),
        Query("slurm_version", ("sinfo", "--version")),
        Query("scheduler_policy", ("scontrol", "show", "config"), "config"),
        Query(
            "partitions",
            ("scontrol", "--local", "--hide", "-o", "show", "partition"),
            "partitions",
        ),
        Query(
            "node_resources",
            (
                "sinfo",
                "--local",
                "--hide",
                "-N",
                "-e",
                "-h",
                "-o",
                "%P|%c|%m|%G|%f|%X|%Y|%Z",
            ),
        ),
        Query(
            "qos_job_limits",
            (
                "sacctmgr",
                "-P",
                "show",
                "qos",
                _format(
                    "Name,Flags,MaxWall,MaxTRESPerJob,MaxTRESPerNode,MinTRES,LimitFactor"
                ),
            ),
        ),
        Query(
            "qos_aggregate_limits",
            (
                "sacctmgr",
                "-P",
                "show",
                "qos",
                _format(
                    "Name,GrpTRES,GrpTRESMins,GrpTRESRunMins,MaxTRESPerUser,MaxTRESPerAccount,"
                    "MaxJobsPerUser,MaxJobsPerAccount,MaxSubmitJobsPerUser,MaxSubmitJobsPerAccount"
                ),
            ),
        ),
        Query(
            "qos_preemption",
            (
                "sacctmgr",
                "-P",
                "show",
                "qos",
                _format("Name,Preempt,PreemptMode,GraceTime,PreemptExemptTime"),
            ),
        ),
        Query(
            "resource_types", ("sacctmgr", "-P", "show", "tres", "format=Type,Name,ID")
        ),
    ]


def _utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _text(value: str | bytes | None) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value or ""


def _partition_rows(text: str) -> list[dict[str, str]]:
    pattern = r"(?:^|\s)([A-Za-z][A-Za-z0-9_]*)=(.*?)(?=\s+[A-Za-z][A-Za-z0-9_]*=|$)"
    return [
        dict(re.findall(pattern, line)) for line in text.splitlines() if line.strip()
    ]


def _filter_output(kind: str, text: str) -> str:
    if kind == "config":
        return "\n".join(
            line.strip()
            for line in text.splitlines()
            if line.partition("=")[0].strip() in CONFIG_FIELDS
        )
    if kind == "partitions":
        return "\n".join(
            " ".join(
                f"{key}={value}"
                for key, value in row.items()
                if key in PARTITION_FIELDS
            )
            for row in _partition_rows(text)
            if "PartitionName" in row
        )
    return text


def run_query(query: Query, timeout: int) -> dict:
    """Run one query without a shell; retain status and filter before any persistence."""
    started = _utc()
    status, code, stdout, stderr = "ok", None, "", ""
    environment = {**os.environ, "LC_ALL": "C"}
    environment.pop("SLURM_CLUSTERS", None)
    try:
        result = subprocess.run(
            query.argv,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            check=False,
            env=environment,
        )
        code, stdout, stderr = result.returncode, result.stdout, result.stderr
        if code:
            status = "failed"
    except subprocess.TimeoutExpired as exc:
        status, stdout, stderr = "timeout", _text(exc.stdout), _text(exc.stderr)
    except OSError as exc:
        status, stderr = "unavailable", str(exc)
    if len(stdout) > MAX_OUTPUT or len(stderr) > MAX_OUTPUT:
        status = "truncated"
    if (
        status == "ok"
        and query.argv[0] == "sacctmgr"
        and any(
            cell.rstrip().endswith("+")
            for line in stdout.splitlines()[1:]
            for cell in line.split("|")
        )
    ):
        status = "truncated"
    stdout = _filter_output(query.filter_kind, stdout[:MAX_OUTPUT])
    if query.filter_kind == "config" and stderr:
        # Configuration diagnostics are not safe to retain verbatim on error paths.
        stderr = "Configuration diagnostics omitted; inspect the status and exit code."
    if status == "ok" and not stdout.strip():
        status = "empty"
    return {
        "name": query.name,
        "command": list(query.argv),
        "started_at": started,
        "finished_at": _utc(),
        "status": status,
        "exit_code": code,
        "stdout": stdout,
        "stderr": stderr[:MAX_OUTPUT],
        "output_filter": query.filter_kind or "none",
    }


def _rows(text: str) -> list[dict[str, str]]:
    rows = list(csv.DictReader(io.StringIO(text), delimiter="|"))
    if any(None in row or any(value is None for value in row.values()) for row in rows):
        return []
    return [
        {key.strip().lower(): value.strip() for key, value in row.items()}
        for row in rows
    ]


def _scope_associations(
    record: dict, cluster: str, *, user: str = "", account: str = ""
) -> list[dict]:
    """Keep only this user, or a named account's own records, before saving the result."""
    rows = _rows(record["stdout"])
    selected = [
        row
        for row in rows
        if {"cluster", "account", "user", "parentname"} <= row.keys()
        and row["cluster"] == cluster
        and row["user"] == user
        and (not account or row.get("account") == account)
    ]
    stream = io.StringIO()
    if selected:
        writer = csv.DictWriter(
            stream, fieldnames=list(selected[0]), delimiter="|", lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(selected)
    record["stdout"] = stream.getvalue()
    record["output_filter"] = (
        "current-user associations" if user else "named account records only"
    )
    if not selected and record["status"] == "ok":
        record["status"] = "empty"
    return selected if record["status"] == "ok" else []


def collect_records(username: str, timeout: int) -> tuple[list[dict], list[str]]:
    """Collect invoking-user evidence and at most 24 relevant account/parent records."""
    if not SAFE_NAME.fullmatch(username):
        raise ValueError(
            "OS username cannot be safely expressed as a Slurm query selector"
        )
    records = [run_query(query, timeout) for query in base_queries()]
    gaps = []
    config = next(record for record in records if record["name"] == "scheduler_policy")
    settings = dict(
        (key.strip(), value.strip())
        for line in config["stdout"].splitlines()
        for key, separator, value in [line.partition("=")]
        if separator
    )
    cluster = settings.get("ClusterName", "")
    if config["status"] != "ok" or not SAFE_NAME.fullmatch(cluster):
        return records, ["ClusterName unavailable; account queries were not run."] + [
            f"{record['name']}: {record['status']}"
            for record in records
            if record["status"] != "ok"
        ]
    query = Query(
        "current_user_associations",
        (
            "sacctmgr",
            "-P",
            "show",
            "assoc",
            "where",
            f"Clusters={cluster}",
            f"Users={username}",
            _format(ASSOC_FIELDS),
        ),
    )
    own = run_query(query, timeout)
    rows = _scope_associations(own, cluster, user=username)
    records.append(own)
    pending = {row["account"] for row in rows if row.get("account")}
    visited: set[str] = set()
    while pending and len(visited) < MAX_ACCOUNT_QUERIES:
        account = min(pending)
        pending.remove(account)
        if account in visited:
            continue
        visited.add(account)
        if not SAFE_NAME.fullmatch(account):
            gaps.append(
                "An account selector was unsupported; its parent limits remain unknown."
            )
            continue
        query = Query(
            f"account_{len(visited)}",
            (
                "sacctmgr",
                "-P",
                "show",
                "account",
                "where",
                f"Name={account}",
                f"Clusters={cluster}",
                "WithAssoc",
                _format(ASSOC_FIELDS),
            ),
        )
        record = run_query(query, timeout)
        parents = _scope_associations(record, cluster, account=account)
        records.append(record)
        pending.update(
            row["parentname"]
            for row in parents
            if row.get("parentname") and row["parentname"] not in visited
        )
    if pending:
        gaps.append("Account query bound reached; some parent limits remain unknown.")
    gaps.extend(
        f"{record['name']}: {record['status']}"
        for record in records
        if record["status"] != "ok"
    )
    return records, gaps


def _fence(text: str) -> str:
    # Scheduler output is data, including any Markdown fence sequences it contains.
    width = (
        max((len(match.group()) for match in re.finditer(r"`+", text)), default=0) + 1
    )
    marker = "`" * max(3, width)
    return f"{marker}text\n{text.rstrip()}\n{marker}"


def render_report(snapshot: dict) -> str:
    """Render dated evidence without equating hardware capacity with effective job limits."""
    lines = [
        "# Amarel Slurm collected evidence",
        "",
        "Private review input. Not approved for chatbot ingestion or public sharing.",
        "",
        f"Captured: {snapshot['captured_at']}",
        "",
        "## Coverage and limitations",
        "",
        "A successful query is an observation, not verification of all effective job limits. "
        "Account/QoS restrictions, parent limits, access rules, and custom submission plugins "
        "must be reconciled before answering a maximum-resource question. The report may contain "
        "the invoking user's account and private owner identifiers; review before sharing.",
        "",
        "- Partition TotalCPUs/TotalNodes are capacities, not per-job permissions.",
        "- Node memory and CPUs are per node; CPU topology and constraints matter.",
        "- --mem requests memory per node; aggregate memory is not one shared memory pool.",
        "- Blank, zero, inherited, and UNLIMITED values require field-specific interpretation.",
        "- Group/user/account limits may constrain concurrent jobs rather than a single job.",
        "- QoS precedence and override flags must be applied; do not take a naive minimum.",
        "- hostname/uname describe the login host, not a compute-node allocation.",
        "- No jobs, hidden partitions, user files, environment dumps, or processes were queried.",
        "- No current job availability or historical usage was collected.",
        "",
        "## Collection gaps",
        "",
    ]
    lines.extend(f"- {gap}" for gap in snapshot["gaps"])
    if not snapshot["gaps"]:
        lines.append(
            "All requested queries returned output; policy interpretation still needs review."
        )
    lines.extend(
        [
            "",
            "## Node resource columns",
            "",
            "The node_resources output has no header: partition | CPUs/node | memory MB/node | "
            "GRES | features | sockets | cores/socket | threads/core. It has one row per node per "
            "partition; the same node may belong to several partitions. Memory is reported "
            "verbatim in sinfo's units; no decimal/binary unit conversion is performed.",
            "",
            "## Command evidence",
            "",
        ]
    )
    for record in snapshot["records"]:
        lines.extend(
            [
                f"### {record['name']}",
                "",
                f"Status: {record['status']}; exit code: {record['exit_code']}; "
                f"started: {record['started_at']}; finished: {record['finished_at']}.",
                "",
                f"Saved-output filter: {record['output_filter']}.",
                "",
                _fence(shlex.join(record["command"])),
                "",
                _fence(record["stdout"] or "No output retained."),
                "",
            ]
        )
        if record["stderr"]:
            lines.extend(["Diagnostics:", "", _fence(record["stderr"]), ""])
    return "\n".join(lines)


def write_snapshot(output_dir: Path, records: list[dict], gaps: list[str]) -> None:
    """Write private files into an already-created, empty private output directory."""
    snapshot = {
        "schema_version": 1,
        "captured_at": _utc(),
        "records": records,
        "gaps": gaps,
    }
    contents = {
        "snapshot.json": json.dumps(snapshot, indent=2) + "\n",
        "reference.md": render_report(snapshot),
    }
    for name, content in contents.items():
        descriptor = os.open(
            output_dir / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
        )
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(content)


def main(argv: list[str] | None = None) -> int:
    """Preview by default; only the operator's explicit --collect invokes local queries."""
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--collect",
        action="store_true",
        help="Run read-only queries on this Amarel host",
    )
    mode.add_argument(
        "--dry-run", action="store_true", help="Print commands only (the default)"
    )
    parser.add_argument(
        "--output-dir", type=Path, help="New private directory; required for --collect"
    )
    parser.add_argument(
        "--timeout", type=int, default=15, help="Seconds per query, 1-60 (default: 15)"
    )
    args = parser.parse_args(argv)
    if not 1 <= args.timeout <= 60:
        parser.error("--timeout must be between 1 and 60 seconds")
    if not args.collect:
        for query in base_queries():
            print(f"{query.name}: {shlex.join(query.argv)}")
        print(
            "Then: invoking OS user's associations in ClusterName; up to 24 account/parent queries."
        )
        print("Preview only: no commands executed, no files created, no host accessed.")
        return 0
    if platform.system() != "Linux":
        parser.error(
            "Collection must be run by the operator on Amarel/Linux; use --dry-run here"
        )
    if args.output_dir is None:
        parser.error("--output-dir is required with --collect")
    try:
        # Refuse accidental reuse before running any Slurm commands.
        args.output_dir.mkdir(mode=0o700, parents=False, exist_ok=False)
        username = pwd.getpwuid(os.getuid()).pw_name
        records, gaps = collect_records(username, args.timeout)
        write_snapshot(args.output_dir, records, gaps)
    except (OSError, ValueError) as exc:
        print(f"Collection failed: {exc}", file=sys.stderr)
        return 2
    print(
        f"Private evidence written to {args.output_dir}; review before sharing or ingestion."
    )
    if gaps:
        print(
            f"Partial collection: {len(gaps)} gap(s); see reference.md.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
