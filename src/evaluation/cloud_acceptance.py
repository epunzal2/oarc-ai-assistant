"""Cloud GPU acceptance orchestration for the RAG gateway.

The runner is intentionally conservative: it transfers an allowlisted runtime
bundle plus a prebuilt FAISS index, blocks secrets and private ServiceNow data,
and tears down provider-created compute by default after the acceptance run.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tarfile
import time
import threading
import hashlib
import math
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from fnmatch import fnmatch
from pathlib import Path, PurePosixPath
from typing import Any, Mapping, Sequence
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from src.rag.prompting import (
    DEFAULT_PROMPT_VARIANT,
    SUPPORTED_PROMPT_VARIANTS,
    normalize_prompt_variant,
)
from src.rag.knowledge_profile import (
    GOOGLE_PROFILE, GOOGLE_ROOT, FULL_PROFILE, VERSIONED_PROFILES, FULL_CORPUS_ROOTS,
    validate_index_manifest,
)
from src.evaluation.cloud_budget import SessionBudget, plan_session

DEFAULT_PROVIDER = "runpod"
DEFAULT_MODEL = "Qwen/Qwen2.5-7B-Instruct"
DEFAULT_RUNPOD_IMAGE = "runpod/pytorch:2.8.0-py3.11-cuda12.8.1-cudnn-devel-ubuntu22.04"
DEFAULT_RUNPOD_TEMPLATE_ID = "runpod-torch-v280"
DEFAULT_RUNPOD_GPU_7B = "NVIDIA GeForce RTX 4090"
DEFAULT_RUNPOD_GPU_14B = "NVIDIA A40"
DEFAULT_RUNPOD_GPU_LARGE = "NVIDIA A100 80GB PCIe"
DEFAULT_VAST_IMAGE = "pytorch/pytorch:2.4.0-cuda12.4-cudnn9-runtime"
DEFAULT_VAST_QUERY_7B = (
    "gpu_name=RTX_4090 num_gpus=1 verified=true direct_port_count>=1 rentable=true"
)
DEFAULT_VAST_QUERY_LARGE = (
    "gpu_name=A100 num_gpus=1 gpu_ram>=40 verified=true direct_port_count>=1 rentable=true"
)
DEFAULT_REMOTE_DIR = "/workspace/oarc-rag-cloud"
DEFAULT_LOCAL_TUNNEL_PORT = 18088
DEFAULT_REMOTE_GATEWAY_PORT = 8088
DEFAULT_REMOTE_VLLM_PORT = 8000
DEFAULT_JUDGE_MODEL = "Qwen/Qwen2.5-14B-Instruct"
DEFAULT_JUDGE_LOCAL_TUNNEL_PORT = 18089
DEFAULT_JUDGE_VLLM_MAX_MODEL_LEN = 8192
DEFAULT_RAW_LLM_LOCAL_TUNNEL_PORT = 18090
DEFAULT_RAW_LLM_OUTPUT_DIR_NAME = "raw_llm_baseline"
DEFAULT_UI_SCREENSHOT_PROMPT = (
    "Which hostnames should I use for command-line SSH access to Amarel, Amarel-C, "
    "and Amarel-N?"
)
DEFAULT_UI_SCREENSHOT_FILENAME = "chat-ui-runpod.png"
DEFAULT_END_USER_UI_SCREENSHOT_FILENAME = "chat-ui-runpod-end-user.png"
UI_SCREENSHOT_MODE_ADMIN = "admin"
UI_SCREENSHOT_MODE_END_USER = "end_user"
DEFAULT_JUDGE_EXTERNAL_ROOTS = (
    Path("../../amarel_ep523/helpdesk_user_docs/hpc_guide"),
    Path("../../amarel_ep523/helpdesk_user_docs"),
)
DEFAULT_FAISS_INDEX = "vector_index/faiss_public"
DEFAULT_QUESTIONS_PATH = Path("data/evaluation/acceptance/rag_v1_questions.jsonl")
DEFAULT_ACCEPTANCE_OUTPUT = "logs/rag_v1_acceptance"
DEFAULT_CLOUD_ACCEPTANCE_OUTPUT = Path(DEFAULT_ACCEPTANCE_OUTPUT) / "cloud"
DEFAULT_BUNDLE_PATH = Path("runtime/cloud_acceptance/oarc-rag-cloud-bundle.tar.gz")
MANIFEST_NAME = "cloud_transfer_manifest.json"

DEFAULT_TRANSFER_PATHS = (
    "src",
    "scripts",
    "configs",
    "pyproject.toml",
    "uv.lock",
    "README.md",
    "LICENSE",
)

PUBLIC_CORPUS_PATHS = (
    "docs/google_sites_guide",
    "docs/slurm-23.02.7/markdown",
    "docs/corpus/authoritative/rutgers",
)

BLOCKED_TRANSFER_PATTERNS = (
    ".env",
    ".env.*",
    "**/.env",
    "**/.env.*",
    "**/*credential*",
    "**/*secret*",
    "**/*.key",
    "**/*.pem",
    "**/*.p12",
    "**/*.pfx",
    "**/id_ed25519",
    "**/id_rsa",
    ".git/**",
    ".venv/**",
    "**/__pycache__/**",
    ".pytest_cache/**",
    ".ruff_cache/**",
    "docs/servicenow",
    "docs/servicenow/**",
    "logs/**",
    "mlruns/**",
    "models/**",
    "results/**",
    "runtime/**",
    "env_check/**",
    "research/**",
    "tmp/**",
    "todo/**",
    "verification/**",
    "repo_export.out",
    "*.log",
)
SILENT_SKIP_TRANSFER_PATTERNS = (
    "**/__pycache__/**",
    "**/*.pyc",
    ".pytest_cache/**",
    ".ruff_cache/**",
)


@dataclass(frozen=True)
class SSHConnection:
    """SSH connection settings used for transfer, remote setup, and tunneling."""

    target: str
    port: int | None = None
    identity_file: str | None = None
    known_hosts_file: str | None = None

    def ssh_base_args(self) -> list[str]:
        args = ["ssh", *_ssh_noninteractive_options()]
        if self.known_hosts_file:
            args.extend(["-o", f"UserKnownHostsFile={self.known_hosts_file}"])
        if self.port is not None:
            args.extend(["-p", str(self.port)])
        if self.identity_file:
            args.extend(["-i", self.identity_file])
        args.append(self.target)
        return args

    def scp_base_args(self) -> list[str]:
        args = ["scp", *_ssh_noninteractive_options()]
        if self.known_hosts_file:
            args.extend(["-o", f"UserKnownHostsFile={self.known_hosts_file}"])
        if self.port is not None:
            args.extend(["-P", str(self.port)])
        if self.identity_file:
            args.extend(["-i", self.identity_file])
        return args


@dataclass(frozen=True)
class CloudRunConfig:
    """Operator-configurable cloud acceptance run inputs."""

    repo_root: Path
    provider: str = DEFAULT_PROVIDER
    model: str = DEFAULT_MODEL
    faiss_index_path: Path = Path(DEFAULT_FAISS_INDEX)
    bundle_path: Path = DEFAULT_BUNDLE_PATH
    remote_dir: str = DEFAULT_REMOTE_DIR
    local_tunnel_port: int = DEFAULT_LOCAL_TUNNEL_PORT
    remote_gateway_port: int = DEFAULT_REMOTE_GATEWAY_PORT
    remote_vllm_port: int = DEFAULT_REMOTE_VLLM_PORT
    vllm_max_model_len: int | None = None
    questions_path: Path = DEFAULT_QUESTIONS_PATH
    acceptance_output_dir: Path | None = None
    max_questions: int | None = 3
    question_ids: tuple[str, ...] = ()
    include_full_answer: bool = False
    max_p95_latency_ms: float = 30_000.0
    max_p95_ttft_ms: float = 15_000.0
    retrieval_mode: str = "vector"
    prompt_variant: str = DEFAULT_PROMPT_VARIANT
    ui_attachments_enabled: bool = False
    ui_diagnostics_enabled: bool = False
    capture_ui_screenshot: bool = False
    capture_end_user_ui_screenshot: bool = False
    ui_screenshot_prompt: str = DEFAULT_UI_SCREENSHOT_PROMPT
    ui_screenshot_filename: str = DEFAULT_UI_SCREENSHOT_FILENAME
    end_user_ui_screenshot_filename: str = DEFAULT_END_USER_UI_SCREENSHOT_FILENAME
    raw_llm_after_acceptance: bool = False
    raw_llm_local_tunnel_port: int = DEFAULT_RAW_LLM_LOCAL_TUNNEL_PORT
    raw_llm_output_dir_name: str = DEFAULT_RAW_LLM_OUTPUT_DIR_NAME
    judge_after_acceptance: bool = False
    judge_model: str = DEFAULT_JUDGE_MODEL
    judge_local_tunnel_port: int = DEFAULT_JUDGE_LOCAL_TUNNEL_PORT
    judge_vllm_max_model_len: int | None = DEFAULT_JUDGE_VLLM_MAX_MODEL_LEN
    judge_external_roots: tuple[Path, ...] = field(
        default_factory=lambda: DEFAULT_JUDGE_EXTERNAL_ROOTS
    )
    allow_public_corpus: bool = False
    build_index: bool = False
    keep_instance: bool = False
    execute: bool = False
    ssh: SSHConnection | None = None
    run_name: str = field(default_factory=lambda: f"oarc-rag-{_timestamp()}")
    runpod_image: str = DEFAULT_RUNPOD_IMAGE
    runpod_template_id: str | None = DEFAULT_RUNPOD_TEMPLATE_ID
    runpod_gpu: str | None = None
    runpod_cloud_type: str | None = None
    runpod_data_center_ids: str | None = None
    runpod_public_ip: bool = False
    runpod_global_networking: bool = False
    runpod_container_disk_gb: int = 40
    runpod_terminate_after_hours: int = 3
    corpus_profile: str = "legacy"
    budget_usd: float | None = None
    session_budget: SessionBudget | None = None
    manual_test_minutes: int = 0
    model_revision: str | None = None
    vast_image: str = DEFAULT_VAST_IMAGE
    vast_offer_id: int | None = None
    vast_offer_query: str | None = None
    vast_disk_gb: int = 40
    vast_search_limit: int = 1

    def __post_init__(self) -> None:
        if self.corpus_profile not in {"legacy", *VERSIONED_PROFILES}:
            raise ValueError("Unknown corpus profile")
        if self.corpus_profile in VERSIONED_PROFILES and self.budget_usd is None:
            raise ValueError("Versioned RunPod sessions require an explicit budget")
        if self.manual_test_minutes and self.budget_usd is None:
            raise ValueError("Manual testing requires a budgeted termination deadline")
        if self.budget_usd is not None:
            if self.provider != "runpod" or self.ssh or self.keep_instance:
                raise ValueError("Budget requires a newly created, automatically deleted RunPod")
            if self.judge_after_acceptance or self.raw_llm_after_acceptance or self.ui_attachments_enabled:
                raise ValueError("Budget sessions disable judges, raw bakeoffs and attachments")
            if self.runpod_cloud_type not in {None, "SECURE"}:
                raise ValueError("Budget quotes currently support Secure Cloud only")
            if not 0 <= self.manual_test_minutes <= 20:
                raise ValueError("Manual testing window must be 0-20 minutes")
            if self.model != DEFAULT_MODEL:
                raise ValueError("This budgeted validation profile uses Qwen2.5-7B-Instruct")
            if self.model_revision and not re.fullmatch(r"[0-9a-f]{40}", self.model_revision):
                raise ValueError("Model revision must be a full Hugging Face commit hash")
        if self.acceptance_output_dir is None:
            object.__setattr__(
                self,
                "acceptance_output_dir",
                default_acceptance_output_dir(self.provider),
            )
        if self.vllm_max_model_len is not None and self.vllm_max_model_len < 1:
            raise ValueError("vllm_max_model_len must be a positive integer")
        if self.judge_vllm_max_model_len is not None and self.judge_vllm_max_model_len < 1:
            raise ValueError("judge_vllm_max_model_len must be a positive integer")
        if self.local_tunnel_port == self.judge_local_tunnel_port and self.judge_after_acceptance:
            raise ValueError("judge_local_tunnel_port must differ from local_tunnel_port")
        if self.judge_after_acceptance and not self.include_full_answer:
            raise ValueError("judge_after_acceptance requires include_full_answer")
        if self.raw_llm_after_acceptance and not self.include_full_answer:
            raise ValueError("raw_llm_after_acceptance requires include_full_answer")
        if self.raw_llm_after_acceptance:
            if self.raw_llm_local_tunnel_port == self.local_tunnel_port:
                raise ValueError("raw_llm_local_tunnel_port must differ from local_tunnel_port")
            if (
                self.judge_after_acceptance
                and self.raw_llm_local_tunnel_port == self.judge_local_tunnel_port
            ):
                raise ValueError(
                    "raw_llm_local_tunnel_port must differ from judge_local_tunnel_port"
                )
    dry_run_commands: bool = False

    @property
    def resolved_index_path(self) -> Path:
        path = self.faiss_index_path
        return path if path.is_absolute() else self.repo_root / path

    @property
    def resolved_bundle_path(self) -> Path:
        path = self.bundle_path
        return path if path.is_absolute() else self.repo_root / path


@dataclass(frozen=True)
class TransferManifest:
    """Auditable transfer manifest for a cloud runtime bundle."""

    repo_root: Path
    included_paths: tuple[str, ...]
    blocked_patterns: tuple[str, ...]
    allow_public_corpus: bool
    faiss_index_path: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "repo_root": str(self.repo_root),
            "included_paths": list(self.included_paths),
            "blocked_patterns": list(self.blocked_patterns),
            "allow_public_corpus": self.allow_public_corpus,
            "faiss_index_path": self.faiss_index_path,
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }


def _ssh_noninteractive_options() -> list[str]:
    """Return SSH options suitable for short-lived cloud hosts in automation."""

    return [
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=accept-new",
        "-o",
        "ServerAliveInterval=30",
        "-o",
        "ServerAliveCountMax=4",
    ]


@dataclass(frozen=True)
class CloudPlan:
    """Dry-run summary of the selected provider, transfer, and checks."""

    provider: str
    model: str
    gpu: str | None
    bundle_path: str
    remote_dir: str
    transfer_file_count: int
    transfer_bytes: int
    question_ids: list[str]
    include_full_answer: bool
    retrieval_mode: str
    prompt_variant: str
    vllm_max_model_len: int | None
    ui_attachments_enabled: bool
    ui_diagnostics_enabled: bool
    capture_ui_screenshot: bool
    capture_end_user_ui_screenshot: bool
    ui_screenshot_prompt: str
    raw_llm_after_acceptance: bool
    raw_llm_local_tunnel_port: int
    raw_llm_output_dir_name: str
    judge_after_acceptance: bool
    judge_model: str
    judge_local_tunnel_port: int
    judge_vllm_max_model_len: int | None
    create_command: list[str] | None
    delete_command_template: list[str] | None
    acceptance_command: list[str]
    raw_llm_acceptance_command: list[str] | None
    budget_usd: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "budget_usd": self.budget_usd,
            "budget_preflight_required": self.budget_usd is not None,
            "provider": self.provider,
            "model": self.model,
            "gpu": self.gpu,
            "bundle_path": self.bundle_path,
            "remote_dir": self.remote_dir,
            "transfer_file_count": self.transfer_file_count,
            "transfer_bytes": self.transfer_bytes,
            "question_ids": self.question_ids,
            "include_full_answer": self.include_full_answer,
            "retrieval_mode": self.retrieval_mode,
            "prompt_variant": self.prompt_variant,
            "vllm_max_model_len": self.vllm_max_model_len,
            "ui_attachments_enabled": self.ui_attachments_enabled,
            "ui_diagnostics_enabled": self.ui_diagnostics_enabled,
            "capture_ui_screenshot": self.capture_ui_screenshot,
            "capture_end_user_ui_screenshot": self.capture_end_user_ui_screenshot,
            "ui_screenshot_prompt": self.ui_screenshot_prompt,
            "raw_llm_after_acceptance": self.raw_llm_after_acceptance,
            "raw_llm_local_tunnel_port": self.raw_llm_local_tunnel_port,
            "raw_llm_output_dir_name": self.raw_llm_output_dir_name,
            "judge_after_acceptance": self.judge_after_acceptance,
            "judge_model": self.judge_model,
            "judge_local_tunnel_port": self.judge_local_tunnel_port,
            "judge_vllm_max_model_len": self.judge_vllm_max_model_len,
            "create_command": self.create_command,
            "delete_command_template": self.delete_command_template,
            "acceptance_command": self.acceptance_command,
            "raw_llm_acceptance_command": self.raw_llm_acceptance_command,
        }


def build_parser() -> argparse.ArgumentParser:
    """Create the cloud acceptance CLI parser."""

    parser = argparse.ArgumentParser(
        description=(
            "Run the RAG gateway acceptance harness on a cloud GPU with a safe "
            "allowlisted transfer bundle."
        )
    )
    parser.add_argument("--provider", choices=("runpod", "vast", "existing"), default=DEFAULT_PROVIDER)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--faiss-index-path", type=Path, default=Path(DEFAULT_FAISS_INDEX))
    parser.add_argument("--bundle-path", type=Path, default=DEFAULT_BUNDLE_PATH)
    parser.add_argument("--remote-dir", default=DEFAULT_REMOTE_DIR)
    parser.add_argument("--local-tunnel-port", type=int, default=DEFAULT_LOCAL_TUNNEL_PORT)
    parser.add_argument("--remote-gateway-port", type=int, default=DEFAULT_REMOTE_GATEWAY_PORT)
    parser.add_argument("--remote-vllm-port", type=int, default=DEFAULT_REMOTE_VLLM_PORT)
    parser.add_argument(
        "--vllm-max-model-len",
        type=int,
        help=(
            "Optional vLLM --max-model-len override for large models that cannot fit their "
            "default context length on the selected GPU."
        ),
    )
    parser.add_argument("--questions", type=Path, default=DEFAULT_QUESTIONS_PATH)
    parser.add_argument(
        "--acceptance-output-dir",
        type=Path,
        default=None,
        help=(
            "Directory for acceptance run artifacts. Defaults to "
            "logs/rag_v1_acceptance/cloud/<provider> for cloud wrapper runs."
        ),
    )
    parser.add_argument(
        "--max-questions",
        type=int,
        default=None,
        help=(
            "Run only the first N questions. Defaults to 3 for untargeted smoke runs and "
            "all requested IDs when --question-id is used."
        ),
    )
    parser.add_argument("--full-acceptance", action="store_true")
    parser.add_argument(
        "--question-id",
        action="append",
        default=[],
        help=(
            "Run only the specified acceptance question ID. May be repeated; selected "
            "questions keep their JSONL order."
        ),
    )
    parser.add_argument(
        "--include-full-answer",
        action="store_true",
        help=(
            "Store complete generated answers in acceptance JSONL evidence. Default "
            "cloud posture stores answer excerpts only."
        ),
    )
    parser.add_argument("--max-p95-latency-ms", type=float, default=30_000.0)
    parser.add_argument("--max-p95-ttft-ms", type=float, default=15_000.0)
    parser.add_argument(
        "--retrieval-mode",
        choices=("vector", "keyword", "hybrid"),
        default="vector",
        help="Remote gateway RAG_RETRIEVAL_MODE for benchmark comparison runs.",
    )
    parser.add_argument(
        "--prompt-variant",
        choices=SUPPORTED_PROMPT_VARIANTS,
        default=DEFAULT_PROMPT_VARIANT,
        help="Remote gateway RAG_PROMPT_VARIANT for prompt/safety benchmark runs.",
    )
    parser.add_argument(
        "--enable-ui-attachments",
        action="store_true",
        help=(
            "Start the remote gateway with RAG_UI_ATTACHMENTS_ENABLED=true so synthetic "
            "attachment acceptance rows and private tunnel UI attachment tests can run."
        ),
    )
    parser.add_argument(
        "--enable-ui-diagnostics",
        action="store_true",
        help=(
            "Start the remote gateway with UI diagnostics/source details enabled for "
            "admin-only private tunnel screenshots."
        ),
    )
    parser.add_argument(
        "--capture-ui-screenshot",
        action="store_true",
        help=(
            "Capture the admin/tester /ui chat page with source details and metadata "
            "after the chatbot gateway is healthy and before any optional judge service."
        ),
    )
    parser.add_argument(
        "--capture-end-user-ui-screenshot",
        action="store_true",
        help=(
            "Capture a sanitized end-user /ui view with source details hidden. This can "
            "be combined with --capture-ui-screenshot in the same live gateway window."
        ),
    )
    parser.add_argument(
        "--ui-screenshot-prompt",
        default=DEFAULT_UI_SCREENSHOT_PROMPT,
        help="Sanitized prompt used for the RunPod chat UI screenshot.",
    )
    parser.add_argument(
        "--ui-screenshot-filename",
        default=DEFAULT_UI_SCREENSHOT_FILENAME,
        help="Filename under <run_dir>/screenshots for the captured chat UI image.",
    )
    parser.add_argument(
        "--end-user-ui-screenshot-filename",
        default=DEFAULT_END_USER_UI_SCREENSHOT_FILENAME,
        help="Filename under <run_dir>/screenshots for the sanitized end-user chat UI image.",
    )
    parser.add_argument(
        "--raw-llm-after-acceptance",
        action="store_true",
        help=(
            "After the RAG benchmark, run the same questions against raw vLLM without "
            "RAG retrieval before starting any sequential judge."
        ),
    )
    parser.add_argument(
        "--raw-llm-local-tunnel-port",
        type=int,
        default=DEFAULT_RAW_LLM_LOCAL_TUNNEL_PORT,
    )
    parser.add_argument(
        "--raw-llm-output-dir-name",
        default=DEFAULT_RAW_LLM_OUTPUT_DIR_NAME,
        help="Directory name under the RAG run directory for raw baseline artifacts.",
    )
    parser.add_argument(
        "--judge-after-acceptance",
        action="store_true",
        help=(
            "After the benchmark, stop the chatbot services and start a sequential "
            "Qwen judge on the same pod to grade saved full-answer transcripts."
        ),
    )
    parser.add_argument("--judge-model", default=DEFAULT_JUDGE_MODEL)
    parser.add_argument(
        "--judge-local-tunnel-port",
        type=int,
        default=DEFAULT_JUDGE_LOCAL_TUNNEL_PORT,
    )
    parser.add_argument(
        "--judge-vllm-max-model-len",
        type=int,
        default=DEFAULT_JUDGE_VLLM_MAX_MODEL_LEN,
        help="Optional vLLM --max-model-len for the sequential judge model.",
    )
    parser.add_argument(
        "--judge-external-root",
        action="append",
        type=Path,
        default=[],
        help=(
            "Approved local root used only for validating external-local answer-key "
            "evidence; these excerpts are not sent to the cloud judge unless the "
            "answer-key CLI is run separately with --allow-external-local."
        ),
    )
    parser.add_argument("--allow-public-corpus", action="store_true")
    parser.add_argument("--build-index", action="store_true")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--keep-instance", action="store_true")
    parser.add_argument("--ssh-target")
    parser.add_argument("--ssh-port", type=int)
    parser.add_argument("--ssh-key")
    parser.add_argument("--runpod-image", default=DEFAULT_RUNPOD_IMAGE)
    parser.add_argument("--runpod-template-id", default=DEFAULT_RUNPOD_TEMPLATE_ID)
    parser.add_argument("--runpod-gpu")
    parser.add_argument(
        "--runpod-cloud-type",
        choices=("SECURE", "COMMUNITY"),
        help="Optional RunPod cloud type passed to `runpodctl pod create`.",
    )
    parser.add_argument(
        "--runpod-data-center-ids",
        help="Optional comma-separated RunPod data center ids passed to pod create.",
    )
    parser.add_argument("--runpod-public-ip", action="store_true")
    parser.add_argument("--runpod-global-networking", action="store_true")
    parser.add_argument("--runpod-container-disk-gb", type=int, default=40)
    parser.add_argument("--runpod-terminate-after-hours", type=int, default=3)
    parser.add_argument("--corpus-profile", choices=("legacy", GOOGLE_PROFILE, FULL_PROFILE), default="legacy")
    parser.add_argument("--budget-usd", type=float, help="Ephemeral session cap, at most $2")
    parser.add_argument("--manual-test-minutes", type=int, default=0)
    parser.add_argument("--model-revision", help="Pinned Hugging Face model commit")
    parser.add_argument("--vast-image", default=DEFAULT_VAST_IMAGE)
    parser.add_argument("--vast-offer-id", type=int)
    parser.add_argument("--vast-offer-query")
    parser.add_argument("--vast-disk-gb", type=int, default=40)
    parser.add_argument("--vast-search-limit", type=int, default=1)
    return parser


def default_acceptance_output_dir(provider: str) -> Path:
    """Return the default cloud-wrapper output root for one provider."""

    normalized = str(provider or DEFAULT_PROVIDER).strip().lower()
    return DEFAULT_CLOUD_ACCEPTANCE_OUTPUT / normalized


def _resolve_cli_max_questions(
    *,
    full_acceptance: bool,
    max_questions: int | None,
    question_ids: Sequence[str],
) -> int | None:
    if full_acceptance:
        return None
    if max_questions is not None:
        return max_questions
    if question_ids:
        return None
    return 3


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point used by `scripts/evaluation/run_cloud_acceptance.py`."""

    args = build_parser().parse_args(argv)
    repo_root = Path.cwd().resolve()
    ssh = (
        SSHConnection(args.ssh_target, port=args.ssh_port, identity_file=args.ssh_key)
        if args.ssh_target
        else None
    )
    config = CloudRunConfig(
        repo_root=repo_root,
        provider=args.provider,
        model=args.model,
        model_revision=args.model_revision,
        corpus_profile=args.corpus_profile,
        budget_usd=args.budget_usd,
        manual_test_minutes=args.manual_test_minutes,
        faiss_index_path=args.faiss_index_path,
        bundle_path=args.bundle_path,
        remote_dir=args.remote_dir,
        local_tunnel_port=args.local_tunnel_port,
        remote_gateway_port=args.remote_gateway_port,
        remote_vllm_port=args.remote_vllm_port,
        vllm_max_model_len=args.vllm_max_model_len,
        questions_path=args.questions,
        acceptance_output_dir=args.acceptance_output_dir
        or default_acceptance_output_dir(args.provider),
        max_questions=_resolve_cli_max_questions(
            full_acceptance=args.full_acceptance,
            max_questions=args.max_questions,
            question_ids=args.question_id,
        ),
        question_ids=tuple(args.question_id),
        include_full_answer=args.include_full_answer,
        max_p95_latency_ms=args.max_p95_latency_ms,
        max_p95_ttft_ms=args.max_p95_ttft_ms,
        retrieval_mode=args.retrieval_mode,
        prompt_variant=normalize_prompt_variant(args.prompt_variant),
        ui_attachments_enabled=args.enable_ui_attachments,
        ui_diagnostics_enabled=args.enable_ui_diagnostics or args.capture_ui_screenshot,
        capture_ui_screenshot=args.capture_ui_screenshot,
        capture_end_user_ui_screenshot=args.capture_end_user_ui_screenshot,
        ui_screenshot_prompt=args.ui_screenshot_prompt,
        ui_screenshot_filename=args.ui_screenshot_filename,
        end_user_ui_screenshot_filename=args.end_user_ui_screenshot_filename,
        raw_llm_after_acceptance=args.raw_llm_after_acceptance,
        raw_llm_local_tunnel_port=args.raw_llm_local_tunnel_port,
        raw_llm_output_dir_name=args.raw_llm_output_dir_name,
        judge_after_acceptance=args.judge_after_acceptance,
        judge_model=args.judge_model,
        judge_local_tunnel_port=args.judge_local_tunnel_port,
        judge_vllm_max_model_len=args.judge_vllm_max_model_len,
        judge_external_roots=tuple(args.judge_external_root) or DEFAULT_JUDGE_EXTERNAL_ROOTS,
        allow_public_corpus=args.allow_public_corpus,
        build_index=args.build_index,
        keep_instance=args.keep_instance,
        execute=args.execute,
        ssh=ssh,
        runpod_image=args.runpod_image,
        runpod_template_id=args.runpod_template_id,
        runpod_gpu=args.runpod_gpu,
        runpod_cloud_type=args.runpod_cloud_type,
        runpod_data_center_ids=args.runpod_data_center_ids,
        runpod_public_ip=args.runpod_public_ip,
        runpod_global_networking=args.runpod_global_networking,
        runpod_container_disk_gb=args.runpod_container_disk_gb,
        runpod_terminate_after_hours=args.runpod_terminate_after_hours,
        vast_image=args.vast_image,
        vast_offer_id=args.vast_offer_id,
        vast_offer_query=args.vast_offer_query,
        vast_disk_gb=args.vast_disk_gb,
        vast_search_limit=args.vast_search_limit,
    )
    if config.execute:
        return run_cloud_acceptance(config)
    if config.build_index:
        build_local_faiss_index(config)

    manifest = build_transfer_manifest(config)
    plan = build_cloud_plan(config, manifest)
    print(json.dumps(plan.as_dict(), indent=2, sort_keys=True))
    return 0


def choose_runpod_gpu(model: str, *, judge_model: str | None = None) -> str:
    """Return a conservative default GPU for the requested model set."""

    lowered = " ".join(item.lower() for item in (model, judge_model or ""))
    if any(token in lowered for token in ("32b", "70b", "mixtral", "gpt-oss-20b")):
        return DEFAULT_RUNPOD_GPU_LARGE
    if "14b" in lowered:
        return DEFAULT_RUNPOD_GPU_14B
    return DEFAULT_RUNPOD_GPU_7B


def default_vast_offer_query(model: str) -> str:
    """Return the default Vast marketplace query for the requested model."""

    lowered = model.lower()
    if any(token in lowered for token in ("14b", "32b", "70b", "mixtral", "gpt-oss-20b")):
        return DEFAULT_VAST_QUERY_LARGE
    return DEFAULT_VAST_QUERY_7B


def build_transfer_manifest(config: CloudRunConfig) -> TransferManifest:
    """Build and validate the allowlisted transfer manifest."""

    repo_root = config.repo_root.resolve()
    include_roots: list[Path] = [repo_root / path for path in DEFAULT_TRANSFER_PATHS]
    include_roots.append(config.resolved_index_path)
    if config.allow_public_corpus:
        paths = ((str(GOOGLE_ROOT),) if config.corpus_profile == GOOGLE_PROFILE else
                 tuple(map(str, FULL_CORPUS_ROOTS)) if config.corpus_profile == FULL_PROFILE else
                 PUBLIC_CORPUS_PATHS)
        include_roots.extend(repo_root / path for path in paths)
    if config.corpus_profile in VERSIONED_PROFILES:
        validate_index_manifest(config.resolved_index_path, profile=config.corpus_profile)

    included: list[str] = []
    for root in include_roots:
        if not root.exists():
            if root == config.resolved_index_path:
                raise FileNotFoundError(
                    f"FAISS index path does not exist: {config.resolved_index_path}"
                )
            continue
        included.extend(_iter_relative_files(repo_root, root))

    credential_file = os.environ.get("OARC_RUNPOD_ENV_FILE")
    credential_path = (Path(credential_file) if credential_file else repo_root / ".env")
    if not credential_path.is_absolute():
        credential_path = repo_root / credential_path
    if ".." in credential_path.parts or any(part.lower() == "servicenow" for part in credential_path.parts):
        raise ValueError("Credential path is prohibited")
    unique = tuple(sorted({path for path in included if not _is_silent_skip(path)
                           and repo_root / path != credential_path}))
    blocked = blocked_transfer_paths(unique)
    if blocked:
        detail = ", ".join(blocked[:8])
        raise ValueError(f"blocked transfer path(s) selected: {detail}")
    if not any(path.startswith(_rel_posix(repo_root, config.resolved_index_path)) for path in unique):
        raise ValueError(f"FAISS index path has no files: {config.resolved_index_path}")

    return TransferManifest(
        repo_root=repo_root,
        included_paths=unique,
        blocked_patterns=BLOCKED_TRANSFER_PATTERNS,
        allow_public_corpus=config.allow_public_corpus,
        faiss_index_path=_rel_posix(repo_root, config.resolved_index_path),
    )


def blocked_transfer_paths(paths: Sequence[str]) -> list[str]:
    """Return transfer paths that match secret/private/generated block rules."""

    blocked: list[str] = []
    for path in paths:
        normalized = str(PurePosixPath(path))
        if any(_matches_pattern(normalized, pattern) for pattern in BLOCKED_TRANSFER_PATTERNS):
            blocked.append(normalized)
    return blocked


def create_transfer_bundle(config: CloudRunConfig, manifest: TransferManifest) -> Path:
    """Write the compressed tar bundle described by `manifest`."""

    bundle = config.resolved_bundle_path
    bundle.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(bundle, "w:gz") as archive:
        for rel_path in manifest.included_paths:
            archive.add(config.repo_root / rel_path, arcname=rel_path, recursive=False)
        manifest_bytes = json.dumps(manifest.as_dict(), indent=2, sort_keys=True).encode("utf-8")
        info = tarfile.TarInfo(MANIFEST_NAME)
        info.size = len(manifest_bytes)
        info.mtime = int(time.time())
        archive.addfile(info, io.BytesIO(manifest_bytes))
    return bundle


def build_cloud_plan(config: CloudRunConfig, manifest: TransferManifest) -> CloudPlan:
    """Return a dry-run plan without provider or network side effects."""

    transfer_bytes = sum((config.repo_root / rel_path).stat().st_size for rel_path in manifest.included_paths)
    gpu = None
    create_command = None
    delete_template = None
    if config.provider == "runpod":
        gpu = config.runpod_gpu or choose_runpod_gpu(
            config.model,
            judge_model=config.judge_model if config.judge_after_acceptance else None,
        )
        if config.budget_usd is not None and config.session_budget is None:
            gpu = None  # Selected only from fresh quotes during execution.
        else:
            create_command = runpod_create_command(config, gpu)
        delete_template = ["runpodctl", "pod", "delete", "<pod-id>"]
    elif config.provider == "vast":
        gpu = config.vast_offer_query or default_vast_offer_query(config.model)
        create_command = (
            vast_create_command(config, config.vast_offer_id)
            if config.vast_offer_id is not None
            else vast_search_command(config)
        )
        delete_template = ["vastai", "destroy", "instance", "<instance-id>", "--raw"]
    return CloudPlan(
        provider=config.provider,
        budget_usd=config.budget_usd,
        model=config.model,
        gpu=gpu,
        bundle_path=str(config.resolved_bundle_path),
        remote_dir=config.remote_dir,
        transfer_file_count=len(manifest.included_paths),
        transfer_bytes=transfer_bytes,
        question_ids=list(config.question_ids),
        include_full_answer=config.include_full_answer,
        retrieval_mode=config.retrieval_mode,
        prompt_variant=normalize_prompt_variant(config.prompt_variant),
        vllm_max_model_len=config.vllm_max_model_len,
        ui_attachments_enabled=config.ui_attachments_enabled,
        ui_diagnostics_enabled=config.ui_diagnostics_enabled,
        capture_ui_screenshot=config.capture_ui_screenshot,
        capture_end_user_ui_screenshot=config.capture_end_user_ui_screenshot,
        ui_screenshot_prompt=config.ui_screenshot_prompt,
        raw_llm_after_acceptance=config.raw_llm_after_acceptance,
        raw_llm_local_tunnel_port=config.raw_llm_local_tunnel_port,
        raw_llm_output_dir_name=config.raw_llm_output_dir_name,
        judge_after_acceptance=config.judge_after_acceptance,
        judge_model=config.judge_model,
        judge_local_tunnel_port=config.judge_local_tunnel_port,
        judge_vllm_max_model_len=config.judge_vllm_max_model_len,
        create_command=create_command,
        delete_command_template=delete_template,
        acceptance_command=acceptance_command(config),
        raw_llm_acceptance_command=(
            raw_llm_acceptance_command(config) if config.raw_llm_after_acceptance else None
        ),
    )


def run_cloud_acceptance(config: CloudRunConfig) -> int:
    """Execute the cloud acceptance workflow and always clean up created compute."""

    start_time = datetime.now(timezone.utc)
    start_monotonic = time.monotonic()
    startup_timing: dict[str, Any] = {"events_utc": {}, "offsets_seconds": {}}
    _record_timing_event(
        startup_timing,
        "run_started",
        start_monotonic=start_monotonic,
        timestamp=start_time,
    )
    start_account = provider_account_snapshot(config)
    _record_timing_event(startup_timing, "account_snapshot_ready", start_monotonic=start_monotonic)
    provider_resource_snapshot: dict[str, Any] | None = None
    acceptance_result: Any | None = None
    raw_llm_result: Any | None = None
    return_code = 1
    error: str | None = None
    cleanup_error: str | None = None
    cleanup_raise: Exception | None = None
    requested_gpu: str | None = None
    manifest: TransferManifest | None = None
    bundle: Path | None = None
    created_resource_id: str | None = None
    cleanup_timer: threading.Timer | None = None
    ssh = config.ssh
    if config.build_index:
        build_local_faiss_index(config)
    try:
        manifest = build_transfer_manifest(config)
        bundle = create_transfer_bundle(config, manifest)
        _record_timing_event(startup_timing, "bundle_created", start_monotonic=start_monotonic)
        if config.provider == "runpod" and ssh is None:
            if config.budget_usd is not None:
                quote = json.loads(run_checked(["runpodctl", "gpu", "list"], cwd=config.repo_root).stdout)
                fresh_account = provider_account_snapshot(config)
                budget = plan_session(
                    quote, balance=_provider_balance_usd(fresh_account), cap=config.budget_usd,
                    disk_gb=config.runpod_container_disk_gb, gpu=config.runpod_gpu,
                )
                if not config.model_revision:
                    raise ValueError("Pin --model-revision before a budgeted launch")
                config = replace(config, session_budget=budget, runpod_gpu=budget.gpu,
                                 runpod_cloud_type="SECURE", runpod_template_id=None)
                print(json.dumps({"budget_preflight": budget.as_dict()}), flush=True)
            requested_gpu = config.runpod_gpu or choose_runpod_gpu(
                config.model,
                judge_model=config.judge_model if config.judge_after_acceptance else None,
            )
            _record_timing_event(
                startup_timing,
                "provider_create_started",
                start_monotonic=start_monotonic,
            )
            created_resource_id = create_runpod_pod(config)
            if config.session_budget:
                delay = max(0, (datetime.fromisoformat(config.session_budget.cleanup_at)
                                - datetime.now(timezone.utc)).total_seconds())
                cleanup_timer = threading.Timer(
                    delay, cleanup_budget_pod, args=(created_resource_id, config.repo_root)
                )
                cleanup_timer.daemon = True
                cleanup_timer.start()
            _record_timing_event(startup_timing, "provider_created", start_monotonic=start_monotonic)
            provider_resource_snapshot = provider_resource_snapshot_for(
                config,
                resource_id=created_resource_id,
            )
            if config.session_budget:
                actual_rate = _provider_hourly_cost_usd(provider_resource_snapshot)
                if actual_rate is None or not math.isfinite(actual_rate) or actual_rate > (
                    config.session_budget.compute_per_hour + config.session_budget.storage_per_hour
                ):
                    raise ValueError("Created pod has an unknown or higher rate than the approved quote")
            _record_timing_event(startup_timing, "ssh_wait_started", start_monotonic=start_monotonic)
            ssh = get_runpod_ssh_connection(created_resource_id)
            _record_timing_event(startup_timing, "ssh_ready", start_monotonic=start_monotonic)
        elif config.provider == "vast" and ssh is None:
            requested_gpu = config.vast_offer_query or default_vast_offer_query(config.model)
            _record_timing_event(
                startup_timing,
                "provider_create_started",
                start_monotonic=start_monotonic,
            )
            created_resource_id = create_vast_instance(config)
            _record_timing_event(startup_timing, "provider_created", start_monotonic=start_monotonic)
            provider_resource_snapshot = provider_resource_snapshot_for(
                config,
                resource_id=created_resource_id,
            )
            _record_timing_event(startup_timing, "ssh_wait_started", start_monotonic=start_monotonic)
            ssh = get_vast_ssh_connection(created_resource_id)
            _record_timing_event(startup_timing, "ssh_ready", start_monotonic=start_monotonic)
        if ssh is None:
            raise ValueError("--ssh-target is required for provider=existing")

        _record_timing_event(startup_timing, "transfer_started", start_monotonic=start_monotonic)
        transfer_bundle(ssh, bundle, config.remote_dir)
        _record_timing_event(startup_timing, "transfer_complete", start_monotonic=start_monotonic)
        _record_timing_event(
            startup_timing,
            "remote_bootstrap_started",
            start_monotonic=start_monotonic,
        )
        bootstrap_remote_runtime(ssh, config, bundle.name)
        _record_timing_event(
            startup_timing,
            "remote_bootstrap_complete",
            start_monotonic=start_monotonic,
        )
        try:
            startup_timing["remote_markers_utc"] = read_remote_timing_markers(ssh, config)
        except Exception as exc:
            startup_timing["remote_markers_error"] = _sanitize_error(exc)
        tunnel = open_tunnel(ssh, config)
        _record_timing_event(startup_timing, "tunnel_opened", start_monotonic=start_monotonic)
        try:
            wait_for_local_gateway(config)
            _record_timing_event(
                startup_timing,
                "local_gateway_ready",
                start_monotonic=start_monotonic,
            )
            _record_timing_event(
                startup_timing,
                "first_inference_started",
                start_monotonic=start_monotonic,
            )
            first_inference = prewarm_gateway_completion(config)
            startup_timing["first_inference"] = first_inference
            _record_timing_event(
                startup_timing,
                "first_inference_complete",
                start_monotonic=start_monotonic,
            )
            if config.corpus_profile in VERSIONED_PROFILES:
                from src.evaluation.google_sites import run_oracle_comparison

                targeted = replace(config, max_questions=None, question_ids=(
                    "support_allocations", "amarel_snapshot_locations",
                    "research_data_storage_capacity_filters",
                ), acceptance_output_dir=config.acceptance_output_dir / "targeted")
                targeted_result = run_acceptance_harness(targeted)
                oracle_tunnel = open_raw_llm_tunnel(ssh, config)
                try:
                    wait_for_local_raw_llm(config)
                    run_oracle_comparison(
                        repo_root=config.repo_root,
                        model_url=f"http://127.0.0.1:{config.raw_llm_local_tunnel_port}",
                        model=config.model, output_path=targeted_result.run_dir / "oracle_answers.json",
                        profile=config.corpus_profile,
                    )
                finally:
                    oracle_tunnel.terminate()
                    try:
                        oracle_tunnel.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        oracle_tunnel.kill()
            acceptance_result = run_acceptance_harness(config)
            if config.manual_test_minutes:
                if not config.session_budget:
                    raise ValueError("Manual testing requires a budgeted termination deadline")
                remaining = (datetime.fromisoformat(config.session_budget.cleanup_at)
                             - datetime.now(timezone.utc)).total_seconds() - 30
                window = min(config.manual_test_minutes * 60, max(0, remaining))
                print(json.dumps({"manual_testing_url": f"http://127.0.0.1:{config.local_tunnel_port}/ui",
                                  "window_seconds": int(window)}), flush=True)
                end = time.monotonic() + window
                while time.monotonic() < end:
                    if tunnel.poll() is not None:
                        raise RuntimeError("SSH tunnel disconnected during manual testing")
                    time.sleep(min(5, max(0, end - time.monotonic())))
            return_code = 0 if acceptance_result.summary.get("promotion_ready") else 1
            if config.capture_ui_screenshot or config.capture_end_user_ui_screenshot:
                _record_timing_event(
                    startup_timing,
                    "ui_screenshot_started",
                    start_monotonic=start_monotonic,
                )
                screenshots = capture_ui_screenshots(config, acceptance_result.run_dir)
                _update_acceptance_artifacts(
                    config,
                    acceptance_result,
                    {
                        "ui_screenshot_paths": screenshots,
                    },
                )
                if not all(screenshot.get("validated") for screenshot in screenshots):
                    return_code = 1
                _record_timing_event(
                    startup_timing,
                    "ui_screenshot_complete",
                    start_monotonic=start_monotonic,
                )
            if config.raw_llm_after_acceptance:
                _record_timing_event(
                    startup_timing,
                    "raw_llm_tunnel_started",
                    start_monotonic=start_monotonic,
                )
                raw_tunnel = open_raw_llm_tunnel(ssh, config)
                _record_timing_event(
                    startup_timing,
                    "raw_llm_tunnel_opened",
                    start_monotonic=start_monotonic,
                )
                try:
                    wait_for_local_raw_llm(config)
                    _record_timing_event(
                        startup_timing,
                        "raw_llm_ready",
                        start_monotonic=start_monotonic,
                    )
                    raw_llm_result = run_raw_llm_harness(config, acceptance_result.run_dir)
                    _record_timing_event(
                        startup_timing,
                        "raw_llm_acceptance_complete",
                        start_monotonic=start_monotonic,
                    )
                    _update_acceptance_artifacts(
                        config,
                        acceptance_result,
                        {
                            "raw_llm_baseline": _acceptance_artifact_summary(
                                raw_llm_result
                            ),
                        },
                    )
                    if raw_llm_result.summary.get("executed_questions") != (
                        acceptance_result.summary.get("executed_questions")
                    ):
                        return_code = 1
                finally:
                    raw_tunnel.terminate()
                    try:
                        raw_tunnel.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        raw_tunnel.kill()
        finally:
            tunnel.terminate()
            try:
                tunnel.wait(timeout=10)
            except subprocess.TimeoutExpired:
                tunnel.kill()
        if config.judge_after_acceptance and acceptance_result is not None:
            _record_timing_event(
                startup_timing,
                "judge_shutdown_started",
                start_monotonic=start_monotonic,
            )
            stop_remote_chatbot_runtime(ssh, config)
            _record_timing_event(
                startup_timing,
                "judge_shutdown_complete",
                start_monotonic=start_monotonic,
            )
            _record_timing_event(
                startup_timing,
                "judge_vllm_started",
                start_monotonic=start_monotonic,
            )
            start_remote_judge_runtime(ssh, config)
            _record_timing_event(
                startup_timing,
                "judge_vllm_healthy",
                start_monotonic=start_monotonic,
            )
            try:
                startup_timing["remote_markers_utc"] = read_remote_timing_markers(ssh, config)
            except Exception as exc:
                startup_timing["remote_markers_error"] = _sanitize_error(exc)
            judge_tunnel = open_judge_tunnel(ssh, config)
            _record_timing_event(
                startup_timing,
                "judge_tunnel_opened",
                start_monotonic=start_monotonic,
            )
            try:
                wait_for_local_judge(config)
                _record_timing_event(
                    startup_timing,
                    "local_judge_ready",
                    start_monotonic=start_monotonic,
                )
                judge_summary = run_answer_key_judge(config, acceptance_result)
                _update_acceptance_artifacts(
                    config,
                    acceptance_result,
                    {
                        "answer_key_review": judge_summary,
                    },
                )
                if raw_llm_result is not None:
                    raw_judge_summary = run_answer_key_judge(config, raw_llm_result)
                    _update_acceptance_artifacts(
                        config,
                        raw_llm_result,
                        {
                            "answer_key_review": raw_judge_summary,
                        },
                    )
                    comparison = run_rag_vs_raw_comparison(
                        config,
                        acceptance_result,
                        raw_llm_result,
                    )
                    _update_acceptance_artifacts(
                        config,
                        acceptance_result,
                        {
                            "raw_llm_baseline": _acceptance_artifact_summary(
                                raw_llm_result
                            ),
                            "rag_vs_raw_comparison": comparison,
                        },
                    )
                if not _judge_summary_passes_current_run(
                    judge_summary,
                    expected_grade_count=int(
                        acceptance_result.summary.get("executed_questions") or 0
                    ),
                ):
                    return_code = 1
            finally:
                judge_tunnel.terminate()
                try:
                    judge_tunnel.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    judge_tunnel.kill()
    except Exception as exc:
        error = _sanitize_error(exc)
        raise
    finally:
        if cleanup_timer:
            cleanup_timer.cancel()
        if created_resource_id and not config.keep_instance:
            try:
                if config.provider == "runpod":
                    if config.budget_usd is not None:
                        cleanup_budget_pod(created_resource_id, config.repo_root)
                    else:
                        delete_runpod_pod(created_resource_id)
                elif config.provider == "vast":
                    delete_vast_instance(created_resource_id)
            except Exception as exc:
                cleanup_error = _sanitize_error(exc)
                if error is None:
                    cleanup_raise = exc
        end_account = provider_account_snapshot(config)
        try:
            write_cloud_run_ledger(
                config=config,
                start_time=start_time,
                end_time=datetime.now(timezone.utc),
                runtime_seconds=round(time.monotonic() - start_monotonic, 3),
                start_account=start_account,
                end_account=end_account,
                created_resource_id=created_resource_id,
                requested_gpu=requested_gpu,
                provider_resource_snapshot=provider_resource_snapshot,
                cleanup_attempted=bool(created_resource_id and not config.keep_instance),
                cleanup_error=cleanup_error,
                startup_timing=_finalize_startup_timing(startup_timing),
                manifest=manifest,
                bundle=bundle,
                acceptance_result=acceptance_result,
                raw_llm_result=raw_llm_result,
                return_code=return_code,
                error=error,
            )
        except Exception as exc:
            if error is None and cleanup_raise is None:
                raise
            print(
                f"warning: failed to write cloud run ledger: {_sanitize_error(exc)}",
                file=sys.stderr,
            )
        if cleanup_raise is not None:
            raise cleanup_raise
    return return_code


def build_local_faiss_index(config: CloudRunConfig) -> None:
    """Build the public FAISS index locally before packaging."""

    paths = ((str(GOOGLE_ROOT),) if config.corpus_profile == GOOGLE_PROFILE else
                 tuple(map(str, FULL_CORPUS_ROOTS)) if config.corpus_profile == FULL_PROFILE else
                 PUBLIC_CORPUS_PATHS)
    data_path = os.pathsep.join(paths)
    env = {
        **os.environ,
        "DATA_PATH": data_path,
        "EMBEDDING_DEVICE": "cpu",
        "SERVICE_NOW_DATA_PATH": "/dev/null",
        "RAG_CORPUS_PROFILE": config.corpus_profile,
    }
    cmd = [
        sys.executable,
        "scripts/rag/create_vector_store.py",
        "--vector-store",
        "faiss",
        "--persist-dir",
        str(config.resolved_index_path),
        "--servicenow-path",
        "/dev/null",
    ]
    run_checked(cmd, cwd=config.repo_root, env=env)


def provider_account_snapshot(config: CloudRunConfig) -> dict[str, Any]:
    """Return a sanitized provider account snapshot for run ledgers."""

    if config.provider == "runpod":
        return _runpod_account_snapshot(config.repo_root)
    if config.provider == "vast":
        return _vast_account_snapshot(config.repo_root)
    return {"provider": config.provider, "available": False}


def provider_resource_snapshot_for(
    config: CloudRunConfig,
    *,
    resource_id: str,
) -> dict[str, Any] | None:
    """Return provider-visible resource metadata without secrets, best effort."""

    if config.provider != "runpod":
        return None
    try:
        result = run_checked(["runpodctl", "pod", "list"], cwd=config.repo_root)
    except Exception as exc:
        return {"provider": "runpod", "available": False, "error": _sanitize_error(exc)}
    pods = _parse_jsonish(result.stdout)
    if not isinstance(pods, list):
        return {"provider": "runpod", "available": False}
    for pod in pods:
        if isinstance(pod, dict) and pod.get("id") == resource_id:
            return {"provider": "runpod", "available": True, "pod": _sanitize_provider_payload(pod)}
    return {"provider": "runpod", "available": False, "resource_id": resource_id}


def write_cloud_run_ledger(
    *,
    config: CloudRunConfig,
    start_time: datetime,
    end_time: datetime,
    runtime_seconds: float,
    start_account: dict[str, Any],
    end_account: dict[str, Any],
    created_resource_id: str | None,
    requested_gpu: str | None,
    provider_resource_snapshot: dict[str, Any] | None,
    cleanup_attempted: bool,
    cleanup_error: str | None,
    startup_timing: dict[str, Any],
    manifest: TransferManifest | None,
    bundle: Path | None,
    acceptance_result: Any | None,
    raw_llm_result: Any | None,
    return_code: int,
    error: str | None,
) -> tuple[Path, Path]:
    """Persist cloud-run cost/resource evidence next to acceptance artifacts."""

    run_dir = _ledger_run_dir(config, acceptance_result)
    run_dir.mkdir(parents=True, exist_ok=True)
    ledger_path = run_dir / "cloud_run_ledger.json"
    journal_path = run_dir / "cloud_run_ledger.md"

    start_balance = _provider_balance_usd(start_account)
    end_balance = _provider_balance_usd(end_account)
    balance_delta = (
        round(start_balance - end_balance, 10)
        if start_balance is not None and end_balance is not None
        else None
    )
    provider_cost_per_hr = _provider_hourly_cost_usd(provider_resource_snapshot)
    estimated_cost_source = None
    if balance_delta is not None and balance_delta > 0:
        estimated_cost = balance_delta
        estimated_cost_source = "balance_delta"
    elif provider_cost_per_hr is not None:
        estimated_cost = round((runtime_seconds / 3600.0) * provider_cost_per_hr, 10)
        estimated_cost_source = "runtime_x_rate"
    elif balance_delta is not None:
        estimated_cost = max(balance_delta, 0.0)
        estimated_cost_source = "balance_delta"
    else:
        estimated_cost = None
    summary = getattr(acceptance_result, "summary", None)
    if not isinstance(summary, dict):
        summary = {}
    future_direction_path = (
        run_dir / "future_direction.md"
        if acceptance_result is not None
        and (
            config.judge_after_acceptance
            or config.capture_ui_screenshot
            or config.capture_end_user_ui_screenshot
            or config.raw_llm_after_acceptance
        )
        else None
    )
    payload = {
        "provider": config.provider,
        "run_name": config.run_name,
        "model": config.model,
        "model_revision": config.model_revision,
        "corpus_profile": config.corpus_profile,
        "budget": config.session_budget.as_dict() if config.session_budget else None,
        "judge_after_acceptance": config.judge_after_acceptance,
        "judge_model": config.judge_model if config.judge_after_acceptance else None,
        "judge_local_tunnel_port": (
            config.judge_local_tunnel_port if config.judge_after_acceptance else None
        ),
        "judge_vllm_max_model_len": (
            config.judge_vllm_max_model_len if config.judge_after_acceptance else None
        ),
        "requested_gpu": requested_gpu,
        "created_resource_id": created_resource_id,
        "cleanup_attempted": cleanup_attempted,
        "cleanup_verified": (
            bool(created_resource_id and cleanup_attempted and cleanup_error is None)
            if config.budget_usd is not None else None
        ),
        "cleanup_error": cleanup_error,
        "keep_instance": config.keep_instance,
        "return_code": return_code,
        "error": error,
        "started_at": start_time.isoformat(),
        "ended_at": end_time.isoformat(),
        "runtime_seconds": runtime_seconds,
        "start_account": start_account,
        "end_account": end_account,
        "balance_delta_usd": balance_delta,
        "provider_cost_per_hr": provider_cost_per_hr,
        "estimated_cost_usd": estimated_cost,
        "estimated_cost_source": estimated_cost_source,
        "provider_resource_snapshot": provider_resource_snapshot,
        "startup_timing": startup_timing,
        "bundle_path": str(bundle) if bundle else None,
        "bundle_sha256": hashlib.sha256(bundle.read_bytes()).hexdigest() if bundle else None,
        "bundle_bytes": bundle.stat().st_size if bundle and bundle.exists() else None,
        "transfer_file_count": len(manifest.included_paths) if manifest else None,
        "faiss_index_path": str(config.resolved_index_path),
        "questions_path": str(config.questions_path),
        "question_ids": list(config.question_ids),
        "include_full_answer": config.include_full_answer,
        "retrieval_mode": config.retrieval_mode,
        "prompt_variant": normalize_prompt_variant(config.prompt_variant),
        "vllm_max_model_len": config.vllm_max_model_len,
        "ui_attachments_enabled": config.ui_attachments_enabled,
        "ui_diagnostics_enabled": config.ui_diagnostics_enabled,
        "capture_ui_screenshot": config.capture_ui_screenshot,
        "capture_end_user_ui_screenshot": config.capture_end_user_ui_screenshot,
        "ui_screenshot_prompt": (
            config.ui_screenshot_prompt
            if config.capture_ui_screenshot or config.capture_end_user_ui_screenshot
            else None
        ),
        "raw_llm_after_acceptance": config.raw_llm_after_acceptance,
        "raw_llm_local_tunnel_port": config.raw_llm_local_tunnel_port,
        "raw_llm_output_dir_name": config.raw_llm_output_dir_name,
        "acceptance": {
            "run_dir": _optional_summary_path(summary, "run_dir"),
            "results_path": _optional_summary_path(summary, "results_path"),
            "summary_path": _optional_summary_path(summary, "summary_path"),
            "report_path": _optional_summary_path(summary, "report_path"),
            "executed_questions": summary.get("executed_questions"),
            "skipped_questions": summary.get("skipped_questions"),
            "pass_count": summary.get("pass_count"),
            "fail_count": summary.get("fail_count"),
            "promotion_ready": summary.get("promotion_ready"),
            "manual_review_question_ids": summary.get("manual_review_question_ids"),
            "prompt_variant": summary.get("prompt_variant"),
            "ui_screenshot_paths": summary.get("ui_screenshot_paths"),
            "answer_key_review": summary.get("answer_key_review"),
            "future_direction_path": str(future_direction_path) if future_direction_path else None,
        },
        "raw_llm_baseline": _acceptance_artifact_summary(raw_llm_result),
        "ledger_path": str(ledger_path),
        "journal_path": str(journal_path),
        "future_direction_path": str(future_direction_path) if future_direction_path else None,
    }
    ledger_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    journal_path.write_text(_cloud_run_ledger_markdown(payload), encoding="utf-8")
    if future_direction_path is not None:
        write_future_direction(
            config=config,
            run_dir=run_dir,
            summary=summary,
            cleanup_attempted=cleanup_attempted,
            cleanup_error=cleanup_error,
            return_code=return_code,
        )
        _update_acceptance_artifacts(
            config,
            acceptance_result,
            {
                "cloud_run_ledger_paths": {
                    "json": str(ledger_path),
                    "markdown": str(journal_path),
                },
                "future_direction_path": str(future_direction_path),
            },
        )
    return ledger_path, journal_path


def _runpod_account_snapshot(repo_root: Path) -> dict[str, Any]:
    try:
        result = run_checked(["runpodctl", "user"], cwd=repo_root)
        payload = _parse_jsonish(result.stdout)
    except Exception as exc:
        return {"provider": "runpod", "available": False, "error": _sanitize_error(exc)}
    if not isinstance(payload, dict):
        return {"provider": "runpod", "available": False}
    sanitized = _sanitize_provider_payload(payload)
    return {
        "provider": "runpod",
        "available": True,
        "clientBalance": sanitized.get("clientBalance"),
        "currentSpendPerHr": sanitized.get("currentSpendPerHr"),
        "spendLimit": sanitized.get("spendLimit"),
        "payload": sanitized,
    }


def _vast_account_snapshot(repo_root: Path) -> dict[str, Any]:
    try:
        result = run_checked(["vastai", "show", "user", "--raw"], cwd=repo_root)
        payload = _parse_jsonish(result.stdout)
    except Exception as exc:
        return {"provider": "vast", "available": False, "error": _sanitize_error(exc)}
    return {
        "provider": "vast",
        "available": True,
        "payload": _sanitize_provider_payload(payload),
    }


def _sanitize_provider_payload(value: Any) -> Any:
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for key, item in value.items():
            lowered = str(key).lower()
            if any(token in lowered for token in ("email", "token", "key", "secret", "password")):
                sanitized[key] = "[redacted]"
            else:
                sanitized[key] = _sanitize_provider_payload(item)
        return sanitized
    if isinstance(value, list):
        return [_sanitize_provider_payload(item) for item in value]
    return value


def _provider_balance_usd(snapshot: dict[str, Any]) -> float | None:
    for key in ("clientBalance", "balance", "credits"):
        value = snapshot.get(key)
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            try:
                return float(value)
            except ValueError:
                continue
    payload = snapshot.get("payload")
    if isinstance(payload, dict):
        return _provider_balance_usd(payload)
    return None


def _provider_hourly_cost_usd(snapshot: dict[str, Any] | None) -> float | None:
    if not isinstance(snapshot, dict):
        return None
    records = [snapshot]
    nested = snapshot.get("pod") or snapshot.get("instance") or snapshot.get("resource")
    if isinstance(nested, dict):
        records.insert(0, nested)
    for record in records:
        for key in ("costPerHr", "cost_per_hr", "dph", "price_per_hour", "currentSpendPerHr"):
            value = record.get(key)
            if isinstance(value, (int, float)):
                return float(value)
            if isinstance(value, str):
                try:
                    return float(value)
                except ValueError:
                    continue
    return None


def _ledger_run_dir(config: CloudRunConfig, acceptance_result: Any | None) -> Path:
    run_dir = getattr(acceptance_result, "run_dir", None)
    if isinstance(run_dir, Path):
        return run_dir if run_dir.is_absolute() else config.repo_root / run_dir
    fallback = config.acceptance_output_dir
    fallback = fallback if fallback.is_absolute() else config.repo_root / fallback
    return fallback / "cloud_run_ledger" / config.run_name


def _optional_summary_path(summary: dict[str, Any], key: str) -> str | None:
    value = summary.get(key)
    return str(value) if value else None


def _cloud_run_ledger_markdown(payload: dict[str, Any]) -> str:
    start = _provider_balance_usd(payload.get("start_account", {}))
    end = _provider_balance_usd(payload.get("end_account", {}))
    cost = payload.get("estimated_cost_usd")
    cost_source = payload.get("estimated_cost_source") or "unknown"
    acceptance = payload.get("acceptance") if isinstance(payload.get("acceptance"), dict) else {}
    raw_llm = (
        payload.get("raw_llm_baseline")
        if isinstance(payload.get("raw_llm_baseline"), dict)
        else {}
    )

    def money(value: float | None) -> str:
        return "unknown" if value is None else f"${value:.10f}"

    return (
        "# Cloud Run Ledger\n\n"
        f"- Provider: `{payload.get('provider')}`\n"
        f"- Run name: `{payload.get('run_name')}`\n"
        f"- Resource ID: `{payload.get('created_resource_id') or 'n/a'}`\n"
        f"- Requested GPU/query: `{payload.get('requested_gpu') or 'n/a'}`\n"
        f"- Model: `{payload.get('model')}`\n"
        f"- Judge after acceptance: `{payload.get('judge_after_acceptance')}`\n"
        f"- Judge model: `{payload.get('judge_model') or 'n/a'}`\n"
        f"- Runtime seconds: `{payload.get('runtime_seconds')}`\n"
        f"- Start balance: `{money(start)}`\n"
        f"- End balance: `{money(end)}`\n"
        f"- Estimated cost: `{money(cost)}` ({cost_source})\n"
        f"- Retrieval mode: `{payload.get('retrieval_mode')}`\n"
        f"- Prompt variant: `{payload.get('prompt_variant')}`\n"
        f"- vLLM max model length: `{payload.get('vllm_max_model_len') or 'default'}`\n"
        f"- UI attachments enabled: `{payload.get('ui_attachments_enabled')}`\n"
        f"- UI diagnostics enabled: `{payload.get('ui_diagnostics_enabled')}`\n"
        f"- UI screenshot captured: `{payload.get('capture_ui_screenshot')}`\n"
        f"- End-user UI screenshot captured: `{payload.get('capture_end_user_ui_screenshot')}`\n"
        f"- Raw LLM baseline requested: `{payload.get('raw_llm_after_acceptance')}`\n"
        f"- Cleanup attempted: `{payload.get('cleanup_attempted')}`\n"
        f"- Cleanup error: `{payload.get('cleanup_error') or 'none'}`\n"
        f"- Return code: `{payload.get('return_code')}`\n"
        f"- Error: `{payload.get('error') or 'none'}`\n\n"
        "## Startup Timing\n\n"
        f"{_startup_timing_markdown(payload.get('startup_timing'))}\n"
        "## Acceptance Artifacts\n\n"
        f"- Run directory: `{acceptance.get('run_dir')}`\n"
        f"- Results: `{acceptance.get('results_path')}`\n"
        f"- Summary: `{acceptance.get('summary_path')}`\n"
        f"- Report: `{acceptance.get('report_path')}`\n"
        f"- Pass / fail: `{acceptance.get('pass_count')}` / `{acceptance.get('fail_count')}`\n"
        f"- Promotion ready: `{acceptance.get('promotion_ready')}`\n"
        f"- Served prompt variant: `{acceptance.get('prompt_variant')}`\n"
        f"- Manual-review IDs: `{acceptance.get('manual_review_question_ids')}`\n"
        f"- UI screenshots: `{acceptance.get('ui_screenshot_paths')}`\n"
        f"- Answer-key review: `{acceptance.get('answer_key_review')}`\n"
        f"- Future direction: `{acceptance.get('future_direction_path')}`\n"
        "\n## Raw LLM Baseline Artifacts\n\n"
        f"- Run directory: `{raw_llm.get('run_dir')}`\n"
        f"- Results: `{raw_llm.get('results_path')}`\n"
        f"- Summary: `{raw_llm.get('summary_path')}`\n"
        f"- Report: `{raw_llm.get('report_path')}`\n"
        f"- Pass / fail: `{raw_llm.get('pass_count')}` / `{raw_llm.get('fail_count')}`\n"
        f"- Answer-key review: `{raw_llm.get('answer_key_review')}`\n"
    )


def _record_timing_event(
    startup_timing: dict[str, Any],
    name: str,
    *,
    start_monotonic: float,
    timestamp: datetime | None = None,
) -> None:
    """Record a local lifecycle event as UTC plus offset from run start."""

    current_timestamp = timestamp or datetime.now(timezone.utc)
    events = startup_timing.setdefault("events_utc", {})
    offsets = startup_timing.setdefault("offsets_seconds", {})
    if isinstance(events, dict):
        events[name] = current_timestamp.isoformat()
    if isinstance(offsets, dict):
        offsets[name] = round(time.monotonic() - start_monotonic, 3)


def _finalize_startup_timing(startup_timing: dict[str, Any]) -> dict[str, Any]:
    """Add lifecycle duration fields to a startup timing payload."""

    timing = dict(startup_timing)
    offsets = timing.get("offsets_seconds") if isinstance(timing.get("offsets_seconds"), dict) else {}

    def duration(start_key: str, end_key: str) -> float | None:
        start = offsets.get(start_key)
        end = offsets.get(end_key)
        if isinstance(start, (int, float)) and isinstance(end, (int, float)):
            return round(float(end) - float(start), 3)
        return None

    durations = {
        "run_start_to_pod_created": duration("run_started", "provider_created"),
        "run_start_to_ssh_ready": duration("run_started", "ssh_ready"),
        "run_start_to_transfer_complete": duration("run_started", "transfer_complete"),
        "run_start_to_remote_bootstrap_complete": duration(
            "run_started",
            "remote_bootstrap_complete",
        ),
        "run_start_to_local_gateway_ready": duration("run_started", "local_gateway_ready"),
        "run_start_to_first_inference_start": duration("run_started", "first_inference_started"),
        "run_start_to_first_inference_complete": duration(
            "run_started",
            "first_inference_complete",
        ),
        "pod_created_to_first_inference_complete": duration(
            "provider_created",
            "first_inference_complete",
        ),
        "ssh_ready_to_first_inference_complete": duration("ssh_ready", "first_inference_complete"),
        "remote_bootstrap_to_first_inference_complete": duration(
            "remote_bootstrap_started",
            "first_inference_complete",
        ),
        "gateway_ready_to_first_inference_complete": duration(
            "local_gateway_ready",
            "first_inference_complete",
        ),
        "ui_screenshot_duration_seconds": duration(
            "ui_screenshot_started",
            "ui_screenshot_complete",
        ),
        "judge_shutdown_duration_seconds": duration(
            "judge_shutdown_started",
            "judge_shutdown_complete",
        ),
        "judge_vllm_startup_seconds": duration("judge_vllm_started", "judge_vllm_healthy"),
        "judge_start_to_local_ready_seconds": duration(
            "judge_vllm_started",
            "local_judge_ready",
        ),
        "raw_llm_tunnel_open_seconds": duration("raw_llm_tunnel_started", "raw_llm_tunnel_opened"),
        "raw_llm_start_to_ready_seconds": duration("raw_llm_tunnel_started", "raw_llm_ready"),
        "raw_llm_acceptance_seconds": duration(
            "raw_llm_ready",
            "raw_llm_acceptance_complete",
        ),
    }
    first_inference = timing.get("first_inference")
    if isinstance(first_inference, dict):
        latency = first_inference.get("latency_seconds")
        if isinstance(latency, (int, float)):
            durations["first_inference_latency_seconds"] = round(float(latency), 3)
    timing["durations_seconds"] = {
        key: value for key, value in durations.items() if value is not None
    }
    return timing


def _startup_timing_markdown(startup_timing: Any) -> str:
    if not isinstance(startup_timing, dict):
        return "- Timing unavailable.\n"
    durations = startup_timing.get("durations_seconds")
    first_inference = startup_timing.get("first_inference")
    remote_markers = startup_timing.get("remote_markers_utc")
    lines: list[str] = []
    if isinstance(durations, dict) and durations:
        labels = (
            ("run_start_to_pod_created", "Run start to provider resource created"),
            ("run_start_to_ssh_ready", "Run start to SSH ready"),
            ("run_start_to_remote_bootstrap_complete", "Run start to remote bootstrap complete"),
            ("run_start_to_local_gateway_ready", "Run start to local gateway ready"),
            ("run_start_to_first_inference_complete", "Run start to first inference complete"),
            ("pod_created_to_first_inference_complete", "Pod created to first inference complete"),
            ("first_inference_latency_seconds", "First inference request latency"),
            ("ui_screenshot_duration_seconds", "UI screenshot capture duration"),
            ("raw_llm_tunnel_open_seconds", "Raw LLM tunnel open"),
            ("raw_llm_start_to_ready_seconds", "Raw LLM tunnel to health ready"),
            ("raw_llm_acceptance_seconds", "Raw LLM acceptance run"),
            ("judge_shutdown_duration_seconds", "Chatbot shutdown before judge"),
            ("judge_vllm_startup_seconds", "Judge vLLM startup"),
            ("judge_start_to_local_ready_seconds", "Judge start to local endpoint ready"),
        )
        for key, label in labels:
            if key in durations:
                lines.append(f"- {label}: `{durations[key]}` seconds")
    if isinstance(first_inference, dict):
        lines.append(f"- First inference HTTP status: `{first_inference.get('http_status')}`")
    if isinstance(remote_markers, dict) and remote_markers:
        rendered = ", ".join(f"{key}={value}" for key, value in sorted(remote_markers.items()))
        lines.append(f"- Remote markers UTC: `{rendered}`")
    if not lines:
        lines.append("- Timing unavailable.")
    return "\n".join(lines) + "\n\n"


def runpod_create_command(config: CloudRunConfig, gpu: str | None = None) -> list[str]:
    """Return the documented `runpodctl pod create` command."""

    if config.budget_usd is not None and config.session_budget is None:
        raise ValueError("Budgeted create commands require a fresh preflight and deadline")

    command = [
        "runpodctl",
        "pod",
        "create",
        "--name",
        config.run_name,
        "--gpu-id",
        gpu
        or config.runpod_gpu
        or choose_runpod_gpu(
            config.model,
            judge_model=config.judge_model if config.judge_after_acceptance else None,
        ),
        "--container-disk-in-gb",
        str(config.runpod_container_disk_gb),
        "--ports",
        "22/tcp",
    ]
    if config.runpod_template_id:
        command.extend(["--template-id", config.runpod_template_id])
    else:
        command.extend(["--image", config.runpod_image])
    if config.runpod_cloud_type:
        command.extend(["--cloud-type", config.runpod_cloud_type])
    if config.runpod_data_center_ids:
        command.extend(["--data-center-ids", config.runpod_data_center_ids])
    if config.runpod_public_ip:
        command.append("--public-ip")
    if config.runpod_global_networking:
        command.append("--global-networking")
    if config.session_budget:
        command.extend(["--volume-in-gb", "0", "--gpu-count", "1", "--terminate-after",
                        config.session_budget.terminate_at])
    elif config.runpod_terminate_after_hours > 0:
        command.extend(
            [
                "--terminate-after",
                _future_utc_iso(hours=config.runpod_terminate_after_hours),
            ]
        )
    return command


def create_runpod_pod(config: CloudRunConfig) -> str:
    """Create a RunPod pod and return its ID."""

    if config.budget_usd is not None and config.session_budget is None:
        raise ValueError("A fresh budget preflight is required before creating a pod")
    result = run_checked(runpod_create_command(config), cwd=config.repo_root)
    pod_id = _extract_runpod_pod_id(result.stdout)
    if not pod_id:
        raise RuntimeError("runpodctl pod create did not return a pod id")
    return pod_id


def delete_runpod_pod(pod_id: str) -> None:
    """Terminate a RunPod pod; errors are surfaced to the caller."""

    run_checked(["runpodctl", "pod", "delete", pod_id], cwd=Path.cwd())


def verify_runpod_deleted(pod_id: str, repo_root: Path) -> None:
    """Require positive list evidence that the task's pod no longer exists."""
    payload = json.loads(run_checked(["runpodctl", "pod", "list"], cwd=repo_root).stdout)
    if not isinstance(payload, list):
        raise RuntimeError("Could not verify RunPod cleanup")
    if any(pod.get("id") == pod_id for pod in payload):
        raise RuntimeError("Task pod still exists after deletion; provider expiry remains the backstop")


def cleanup_budget_pod(pod_id: str, repo_root: Path) -> None:
    """Handle expiry/watchdog races idempotently, but never treat a failed list as deletion."""
    try:
        delete_runpod_pod(pod_id)
    except Exception:
        # Expiry or the watchdog may already have deleted this exact pod.
        verify_runpod_deleted(pod_id, repo_root)
    else:
        verify_runpod_deleted(pod_id, repo_root)


def get_runpod_ssh_connection(
    pod_id: str,
    *,
    timeout_s: int = 900,
    poll_s: int = 15,
) -> SSHConnection:
    """Wait for RunPod SSH connection info and parse it into SSH arguments."""

    deadline = time.monotonic() + timeout_s
    last_output = ""
    while time.monotonic() < deadline:
        result = run_checked(["runpodctl", "ssh", "info", pod_id], cwd=Path.cwd())
        last_output = result.stdout
        try:
            return _with_ephemeral_known_hosts(
                parse_ssh_command(result.stdout),
                provider="runpod",
                resource_id=pod_id,
            )
        except ValueError as exc:
            if not _runpod_ssh_info_not_ready(result.stdout):
                raise exc
        time.sleep(poll_s)
    raise TimeoutError(
        f"timed out waiting for RunPod SSH info for {pod_id}; last output={last_output[:160]}"
    )


def _runpod_ssh_info_not_ready(output: str) -> bool:
    """Return true for RunPod SSH info responses that mean the Pod is still booting."""

    lowered = output.lower()
    return "pod not ready" in lowered or '"status": "running"' in lowered


def vast_search_command(config: CloudRunConfig) -> list[str]:
    """Return the documented Vast offer-search command used for auto-selection."""

    return [
        "vastai",
        "search",
        "offers",
        "--raw",
        "--limit",
        str(config.vast_search_limit),
        config.vast_offer_query or default_vast_offer_query(config.model),
        "-o",
        "dlperf_usd-",
    ]


def vast_create_command(config: CloudRunConfig, offer_id: int | None) -> list[str]:
    """Return the documented Vast instance-create command."""

    if offer_id is None:
        raise ValueError("offer_id is required to build a Vast create command")
    return [
        "vastai",
        "create",
        "instance",
        str(offer_id),
        "--image",
        config.vast_image,
        "--disk",
        str(config.vast_disk_gb),
        "--ssh",
        "--direct",
        "--onstart-cmd",
        "sleep infinity",
        "--raw",
    ]


def create_vast_instance(config: CloudRunConfig) -> str:
    """Create a Vast instance and return its instance ID."""

    offer_id = config.vast_offer_id
    if offer_id is None:
        search = run_checked(vast_search_command(config), cwd=config.repo_root)
        offer_id = _extract_vast_offer_id(search.stdout)
    if offer_id is None:
        raise RuntimeError("vastai search offers did not return an offer id")

    result = run_checked(vast_create_command(config, offer_id), cwd=config.repo_root)
    instance_id = _extract_vast_instance_id(result.stdout)
    if instance_id is None:
        raise RuntimeError("vastai create instance did not return an instance id")
    wait_for_vast_instance(instance_id, config.repo_root)
    return str(instance_id)


def wait_for_vast_instance(instance_id: str, repo_root: Path, *, timeout_s: int = 600) -> None:
    """Wait for a Vast instance to report `running` before SSH discovery."""

    deadline = time.monotonic() + timeout_s
    last_status = "unknown"
    while time.monotonic() < deadline:
        result = run_checked(["vastai", "show", "instance", instance_id, "--raw"], cwd=repo_root)
        last_status = _extract_status(result.stdout) or last_status
        if last_status == "running":
            return
        if last_status in {"exited", "offline", "unknown"}:
            raise RuntimeError(f"vastai instance {instance_id} entered terminal status {last_status}")
        time.sleep(15)
    raise TimeoutError(f"timed out waiting for vastai instance {instance_id}; last status={last_status}")


def get_vast_ssh_connection(instance_id: str) -> SSHConnection:
    """Read Vast SSH connection info and parse it into SSH arguments."""

    result = run_checked(["vastai", "ssh-url", instance_id], cwd=Path.cwd())
    return _with_ephemeral_known_hosts(
        parse_ssh_command(result.stdout),
        provider="vast",
        resource_id=instance_id,
    )


def delete_vast_instance(instance_id: str) -> None:
    """Destroy a Vast instance so provider billing stops."""

    run_checked(["vastai", "destroy", "instance", instance_id, "--raw"], cwd=Path.cwd())


def parse_ssh_command(output: str) -> SSHConnection:
    """Parse a provider-printed `ssh user@host -p port -i key` command."""

    json_command = _json_ssh_command(output)
    if json_command:
        output = json_command

    url_match = re.search(r"ssh://[^\s]+", output)
    if url_match:
        parsed = urlparse(url_match.group(0))
        if parsed.hostname and parsed.username:
            return SSHConnection(
                target=f"{parsed.username}@{parsed.hostname}",
                port=parsed.port,
            )

    match = re.search(r"\bssh\s+(.+)", output)
    raw = match.group(0) if match else output.strip()
    parts = shlex.split(raw)
    if not parts or parts[0] != "ssh":
        raise ValueError(f"could not parse ssh command from output: {output[:120]}")
    target: str | None = None
    port: int | None = None
    identity_file: str | None = None
    index = 1
    while index < len(parts):
        token = parts[index]
        if token == "-p" and index + 1 < len(parts):
            port = int(parts[index + 1])
            index += 2
            continue
        if token == "-i" and index + 1 < len(parts):
            identity_file = parts[index + 1]
            index += 2
            continue
        if not token.startswith("-") and target is None:
            target = token
        index += 1
    if not target:
        raise ValueError(f"ssh target missing from output: {output[:120]}")
    return SSHConnection(target=target, port=port, identity_file=identity_file)


def _with_ephemeral_known_hosts(
    ssh: SSHConnection,
    *,
    provider: str,
    resource_id: str,
) -> SSHConnection:
    """Attach an isolated known-hosts file for a short-lived cloud resource."""

    safe_resource_id = re.sub(r"[^a-zA-Z0-9_.-]+", "_", resource_id).strip("._-")
    if not safe_resource_id:
        safe_resource_id = "resource"
    known_hosts_file = Path("runtime/cloud_acceptance/known_hosts") / (
        f"{provider}-{safe_resource_id}.known_hosts"
    )
    known_hosts_file.parent.mkdir(parents=True, exist_ok=True)
    known_hosts_file.touch(mode=0o600, exist_ok=True)
    return replace(ssh, known_hosts_file=str(known_hosts_file))


def _json_ssh_command(output: str) -> str | None:
    """Return a provider JSON `ssh_command` field when present."""

    try:
        payload = json.loads(output)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    for key in ("ssh_command", "sshCommand", "ssh"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def transfer_bundle(ssh: SSHConnection, bundle: Path, remote_dir: str) -> None:
    """Copy the audited bundle to the remote host using SSH/SCP."""

    run_checked(ssh.ssh_base_args() + ["mkdir", "-p", remote_dir], cwd=bundle.parent)
    remote_path = f"{ssh.target}:{_remote_join(remote_dir, bundle.name)}"
    run_checked(ssh.scp_base_args() + [str(bundle), remote_path], cwd=bundle.parent)


def bootstrap_remote_runtime(ssh: SSHConnection, config: CloudRunConfig, bundle_name: str) -> None:
    """Extract the bundle and start vLLM plus the RAG gateway on loopback."""

    script = remote_bootstrap_script(config, bundle_name)
    run_checked(ssh.ssh_base_args() + ["bash", "-se"], cwd=config.repo_root, input_text=script)


def remote_bootstrap_script(config: CloudRunConfig, bundle_name: str) -> str:
    """Return the remote setup script used after transfer."""

    rel_index = _rel_posix(config.repo_root, config.resolved_index_path)
    ui_attachments_enabled = "true" if config.ui_attachments_enabled else "false"
    ui_diagnostics_enabled = "true" if config.ui_diagnostics_enabled else "false"
    retrieval_mode = shlex.quote(config.retrieval_mode)
    prompt_variant = shlex.quote(normalize_prompt_variant(config.prompt_variant))
    revision_arg = f"  --revision {shlex.quote(config.model_revision)} \\\n" if config.model_revision else ""
    profile_env = ""
    bundle_hash = (hashlib.sha256(config.resolved_bundle_path.read_bytes()).hexdigest()
                   if config.resolved_bundle_path.exists() else "")
    if config.corpus_profile in VERSIONED_PROFILES:
        manifest = validate_index_manifest(config.resolved_index_path, profile=config.corpus_profile)
        revision = manifest.get("embedding_revision")
        if not revision:
            raise ValueError("Versioned index must record its embedding revision")
        profile_env = (
            f"export EMBEDDING_MODEL_REVISION={shlex.quote(revision)}\n"
            "export EMBEDDING_DEVICE=cpu\nexport RAG_FINAL_TOP_K=8\n"
        )
    vllm_max_model_len_arg = (
        f"  --max-model-len {config.vllm_max_model_len} \\\n"
        if config.vllm_max_model_len is not None
        else ""
    )
    return f"""\
set -euo pipefail
cd {shlex.quote(config.remote_dir)}
tar -xzf {shlex.quote(bundle_name)}
mkdir -p logs runtime
date -u +"%Y-%m-%dT%H:%M:%S.%NZ" > runtime/bootstrap-started.utc
if ! command -v uv >/dev/null 2>&1; then
  python3 -m pip install --user uv
  export PATH="$HOME/.local/bin:$PATH"
fi
uv sync --frozen --extra dev --extra vllm
uv pip install 'transformers==4.57.6'
uv pip freeze > runtime/runtime-packages.txt
pkill -f 'vllm serve {shlex.quote(config.model)}' >/dev/null 2>&1 || true
pkill -f 'uvicorn src.rag.api:app' >/dev/null 2>&1 || true
export VLLM_NO_USAGE_STATS=1
export VLLM_DO_NOT_TRACK=1
export DO_NOT_TRACK=1
export HF_HUB_DISABLE_TELEMETRY=1
export HF_HUB_DISABLE_XET=1
mkdir -p "$HOME/.config/vllm"
touch "$HOME/.config/vllm/do_not_track"
date -u +"%Y-%m-%dT%H:%M:%S.%NZ" > runtime/vllm-started.utc
nohup uv run --no-sync vllm serve {shlex.quote(config.model)} \
  --host 127.0.0.1 \
  --port {config.remote_vllm_port} \
{vllm_max_model_len_arg}\
{revision_arg}\
  > logs/vllm.log 2>&1 &
vllm_ready=false
for _ in $(seq 1 240); do
  if curl -fsS http://127.0.0.1:{config.remote_vllm_port}/health >/dev/null 2>&1; then
    vllm_ready=true
    break
  fi
  sleep 5
done
if [ "$vllm_ready" != "true" ]; then
  echo "vLLM did not become healthy within the bootstrap timeout." >&2
  tail -n 200 logs/vllm.log >&2 || true
  exit 1
fi
date -u +"%Y-%m-%dT%H:%M:%S.%NZ" > runtime/vllm-healthy.utc
export PYTHONPATH="$PWD"
export DATA_PATH=""
export SERVICE_NOW_DATA_PATH="/dev/null"
export RAG_CORPUS_PROFILE={shlex.quote(config.corpus_profile)}
export RAG_MODEL_REVISION={shlex.quote(config.model_revision or '')}
export RAG_CODE_BUNDLE_HASH={shlex.quote(bundle_hash)}
{profile_env}\
export RAG_MAX_CONTEXT_TOKENS="4000"
export MLFLOW_ENABLED="false"
export MLFLOW_RUNTIME_SAMPLE_P="0"
export FAISS_INDEX_PATH={shlex.quote(rel_index)}
export RAG_GATEWAY_LLM_PROVIDER="vllm"
export RAG_GATEWAY_VECTOR_STORE="faiss"
export RAG_RETRIEVAL_MODE={retrieval_mode}
export RAG_PROMPT_VARIANT={prompt_variant}
export RAG_UI_ATTACHMENTS_ENABLED="{ui_attachments_enabled}"
export RAG_UI_DIAGNOSTICS_ENABLED="{ui_diagnostics_enabled}"
export VLLM_BASE_URL="http://127.0.0.1:{config.remote_vllm_port}"
export VLLM_HEALTH_URL="http://127.0.0.1:{config.remote_vllm_port}/health"
export VLLM_MODEL={shlex.quote(config.model)}
export VLLM_TEMPERATURE="0"
export VLLM_MAX_TOKENS="768"
export VLLM_TIMEOUT="120"
export VLLM_MAX_RETRIES="2"
date -u +"%Y-%m-%dT%H:%M:%S.%NZ" > runtime/gateway-started.utc
nohup uv run --no-sync uvicorn src.rag.api:app \
  --host 127.0.0.1 \
  --port {config.remote_gateway_port} \
  > logs/gateway.log 2>&1 &
gateway_ready=false
for _ in $(seq 1 60); do
  if curl -fsS http://127.0.0.1:{config.remote_gateway_port}/health >/dev/null 2>&1; then
    gateway_ready=true
    break
  fi
  sleep 2
done
if [ "$gateway_ready" != "true" ]; then
  echo "RAG gateway did not become healthy; inspect logs/gateway.log and logs/vllm.log" >&2
  tail -n 200 logs/gateway.log >&2 || true
  tail -n 200 logs/vllm.log >&2 || true
  exit 1
fi
date -u +"%Y-%m-%dT%H:%M:%S.%NZ" > runtime/gateway-healthy.utc
"""


def stop_remote_chatbot_runtime(ssh: SSHConnection, config: CloudRunConfig) -> None:
    """Stop the remote chatbot gateway and vLLM server before sequential judging."""

    script = f"""\
set -euo pipefail
cd {shlex.quote(config.remote_dir)}
pkill -f 'uvicorn src.rag.api:app' >/dev/null 2>&1 || true
pkill -f 'vllm serve ' >/dev/null 2>&1 || true
sleep 5
date -u +"%Y-%m-%dT%H:%M:%S.%NZ" > runtime/chatbot-stopped.utc
"""
    run_checked(ssh.ssh_base_args() + ["bash", "-se"], cwd=config.repo_root, input_text=script)


def start_remote_judge_runtime(ssh: SSHConnection, config: CloudRunConfig) -> None:
    """Start the sequential remote judge vLLM server on the existing pod."""

    script = remote_judge_script(config)
    run_checked(ssh.ssh_base_args() + ["bash", "-se"], cwd=config.repo_root, input_text=script)


def remote_judge_script(config: CloudRunConfig) -> str:
    """Return the remote script that starts Qwen judge serving through vLLM."""

    vllm_max_model_len_arg = (
        f"  --max-model-len {config.judge_vllm_max_model_len} \\\n"
        if config.judge_vllm_max_model_len is not None
        else ""
    )
    return f"""\
set -euo pipefail
cd {shlex.quote(config.remote_dir)}
mkdir -p logs runtime
export VLLM_NO_USAGE_STATS=1
export VLLM_DO_NOT_TRACK=1
export DO_NOT_TRACK=1
export HF_HUB_DISABLE_TELEMETRY=1
export HF_HUB_DISABLE_XET=1
mkdir -p "$HOME/.config/vllm"
touch "$HOME/.config/vllm/do_not_track"
date -u +"%Y-%m-%dT%H:%M:%S.%NZ" > runtime/judge-vllm-started.utc
nohup uv run --no-sync vllm serve {shlex.quote(config.judge_model)} \
  --host 127.0.0.1 \
  --port {config.remote_vllm_port} \
{vllm_max_model_len_arg}\
  > logs/judge-vllm.log 2>&1 &
judge_ready=false
for _ in $(seq 1 240); do
  if curl -fsS http://127.0.0.1:{config.remote_vllm_port}/health >/dev/null 2>&1; then
    judge_ready=true
    break
  fi
  sleep 5
done
if [ "$judge_ready" != "true" ]; then
  echo "Judge vLLM did not become healthy within the bootstrap timeout." >&2
  tail -n 200 logs/judge-vllm.log >&2 || true
  exit 1
fi
date -u +"%Y-%m-%dT%H:%M:%S.%NZ" > runtime/judge-vllm-healthy.utc
"""


def read_remote_timing_markers(ssh: SSHConnection, config: CloudRunConfig) -> dict[str, str]:
    """Read UTC lifecycle marker files written by the remote bootstrap script."""

    script = (
        f"cd {shlex.quote(config.remote_dir)} && "
        "for f in runtime/*.utc; do "
        '[ -e "$f" ] || continue; '
        'name="$(basename "$f" .utc | tr \'-\' \'_\')" ; '
        'printf "%s=%s\\n" "$name" "$(cat "$f")"; '
        "done"
    )
    result = run_checked(ssh.ssh_base_args() + ["bash", "-lc", script], cwd=config.repo_root)
    markers: dict[str, str] = {}
    for line in result.stdout.splitlines():
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if key and value:
            markers[key] = value
    return markers


def open_tunnel(ssh: SSHConnection, config: CloudRunConfig) -> subprocess.Popen[str]:
    """Open a local SSH tunnel to the remote loopback gateway."""

    return open_port_tunnel(
        ssh,
        config,
        local_port=config.local_tunnel_port,
        remote_port=config.remote_gateway_port,
    )


def open_judge_tunnel(ssh: SSHConnection, config: CloudRunConfig) -> subprocess.Popen[str]:
    """Open a local SSH tunnel to the remote loopback judge vLLM endpoint."""

    return open_port_tunnel(
        ssh,
        config,
        local_port=config.judge_local_tunnel_port,
        remote_port=config.remote_vllm_port,
    )


def open_raw_llm_tunnel(ssh: SSHConnection, config: CloudRunConfig) -> subprocess.Popen[str]:
    """Open a local SSH tunnel to the chatbot vLLM endpoint without RAG."""

    return open_port_tunnel(
        ssh,
        config,
        local_port=config.raw_llm_local_tunnel_port,
        remote_port=config.remote_vllm_port,
    )


def open_port_tunnel(
    ssh: SSHConnection,
    config: CloudRunConfig,
    *,
    local_port: int,
    remote_port: int,
) -> subprocess.Popen[str]:
    """Open a local SSH tunnel to one remote loopback port."""

    cmd = ssh.ssh_base_args()
    target = cmd.pop()
    cmd.extend(
        [
            "-N",
            "-L",
            f"127.0.0.1:{local_port}:127.0.0.1:{remote_port}",
            target,
        ]
    )
    return subprocess.Popen(cmd, cwd=config.repo_root, text=True)  # noqa: S603


def wait_for_local_gateway(config: CloudRunConfig, *, timeout_s: int = 30) -> None:
    """Wait until the local SSH tunnel can reach the gateway health endpoint."""

    url = f"http://127.0.0.1:{config.local_tunnel_port}/health"
    deadline = time.monotonic() + timeout_s
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with urlopen(url, timeout=2) as response:  # noqa: S310
                if 200 <= response.status < 500:
                    return
        except (OSError, URLError) as exc:
            last_error = exc
        time.sleep(0.5)
    detail = f": {last_error}" if last_error else ""
    raise TimeoutError(f"timed out waiting for local gateway tunnel at {url}{detail}")


def prewarm_gateway_completion(config: CloudRunConfig, *, timeout_s: int = 120) -> dict[str, Any]:
    """Run one direct tunneled completion before the measured acceptance questions."""

    url = f"http://127.0.0.1:{config.local_tunnel_port}/v1/chat/completions"
    payload = {
        "model": "oarc-rag-v1",
        "messages": [
            {
                "role": "user",
                "content": "Readiness check: answer with one short sentence that includes the word ready.",
            }
        ],
        "max_tokens": 24,
        "stream": False,
        "temperature": 0,
    }
    request = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    started = time.monotonic()
    with urlopen(request, timeout=timeout_s) as response:  # noqa: S310
        body = response.read()
        latency_seconds = round(time.monotonic() - started, 3)
        if not 200 <= response.status < 300:
            raise RuntimeError(f"gateway prewarm failed with HTTP {response.status}")
        return {
            "http_status": response.status,
            "latency_seconds": latency_seconds,
            "response_bytes": len(body),
        }


def wait_for_local_judge(config: CloudRunConfig, *, timeout_s: int = 30) -> None:
    """Wait until the local SSH tunnel can reach the judge vLLM health endpoint."""

    _wait_for_local_vllm_health(
        local_port=config.judge_local_tunnel_port,
        timeout_s=timeout_s,
        label="judge",
    )


def wait_for_local_raw_llm(config: CloudRunConfig, *, timeout_s: int = 30) -> None:
    """Wait until the local SSH tunnel can reach the raw chatbot vLLM endpoint."""

    _wait_for_local_vllm_health(
        local_port=config.raw_llm_local_tunnel_port,
        timeout_s=timeout_s,
        label="raw LLM",
    )


def _wait_for_local_vllm_health(*, local_port: int, timeout_s: int, label: str) -> None:
    url = f"http://127.0.0.1:{local_port}/health"
    deadline = time.monotonic() + timeout_s
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with urlopen(url, timeout=2) as response:  # noqa: S310
                if 200 <= response.status < 500:
                    return
        except (OSError, URLError) as exc:
            last_error = exc
        time.sleep(0.5)
    detail = f": {last_error}" if last_error else ""
    raise TimeoutError(f"timed out waiting for local {label} tunnel at {url}{detail}")


def capture_ui_screenshots(config: CloudRunConfig, run_dir: Path) -> list[dict[str, Any]]:
    """Capture every requested live /ui screenshot mode."""

    screenshots: list[dict[str, Any]] = []
    if config.capture_ui_screenshot:
        screenshots.append(
            capture_ui_screenshot(config, run_dir, mode=UI_SCREENSHOT_MODE_ADMIN)
        )
    if config.capture_end_user_ui_screenshot:
        screenshots.append(
            capture_ui_screenshot(config, run_dir, mode=UI_SCREENSHOT_MODE_END_USER)
        )
    return screenshots


def capture_ui_screenshot(
    config: CloudRunConfig,
    run_dir: Path,
    *,
    mode: str = UI_SCREENSHOT_MODE_ADMIN,
) -> dict[str, Any]:
    """Capture the live /ui page with a sanitized benchmark prompt."""

    _validate_screenshot_prompt(config.ui_screenshot_prompt)
    if mode not in {UI_SCREENSHOT_MODE_ADMIN, UI_SCREENSHOT_MODE_END_USER}:
        raise ValueError(f"unsupported UI screenshot mode: {mode}")
    screenshot_dir = run_dir / "screenshots"
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    requested_filename = (
        config.end_user_ui_screenshot_filename
        if mode == UI_SCREENSHOT_MODE_END_USER
        else config.ui_screenshot_filename
    )
    filename = Path(requested_filename).name
    if filename != requested_filename:
        raise ValueError("ui screenshot filename must be a filename, not a path")
    output_path = screenshot_dir / filename
    metadata_path = output_path.with_suffix(".json")
    script_path = screenshot_dir / "capture-chat-ui.mjs"
    script_path.write_text(_playwright_ui_capture_script(), encoding="utf-8")
    ui_url = f"http://127.0.0.1:{config.local_tunnel_port}/ui"
    if mode == UI_SCREENSHOT_MODE_END_USER:
        ui_url = f"{ui_url}?view=end-user"
    command = [
        "node",
        str(script_path),
        "--url",
        ui_url,
        "--prompt",
        config.ui_screenshot_prompt,
        "--output",
        str(output_path),
        "--mode",
        mode,
    ]
    started = time.monotonic()
    result = subprocess.run(  # noqa: S603, S607
        command,
        cwd=config.repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    duration_seconds = round(time.monotonic() - started, 3)
    if result.returncode != 0 or not output_path.exists():
        raise RuntimeError(
            "chat UI screenshot capture failed: "
            f"stdout={_sanitize_process_text(result.stdout)[:1000]} "
            f"stderr={_sanitize_process_text(result.stderr)[:1000]}"
        )
    metadata = _parse_jsonish(result.stdout) if result.stdout.strip() else {}
    if not isinstance(metadata, dict):
        metadata = {"raw_stdout": _sanitize_process_text(result.stdout)[:1000]}
    visibility = metadata.get("visibility") if isinstance(metadata.get("visibility"), dict) else {}
    if mode == UI_SCREENSHOT_MODE_ADMIN:
        validated = bool(visibility) and all(
            bool(visibility.get(key))
            for key in (
                "question_visible",
                "answer_visible",
                "sources_visible",
                "metadata_visible",
                "source_details_visible",
            )
        )
    else:
        validated = bool(visibility) and all(
            bool(visibility.get(key))
            for key in (
                "question_visible",
                "answer_visible",
                "metadata_visible",
                "sources_visible",
                "end_user_source_details_hidden",
            )
        )
    record = {
        "path": f"screenshots/{filename}",
        "absolute_path": str(output_path),
        "title": (
            "RunPod chat UI admin/tester view"
            if mode == UI_SCREENSHOT_MODE_ADMIN
            else "RunPod chat UI end-user view"
        ),
        "note": (
            "Captured from the live /ui page against the RunPod chatbot gateway. "
            "Admin/tester mode shows source details; end-user mode hides detailed "
            "source paths and snippets."
        ),
        "mode": mode,
        "prompt": config.ui_screenshot_prompt,
        "validated": validated,
        "duration_seconds": duration_seconds,
        "visibility": visibility,
    }
    metadata_path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return record


def run_answer_key_judge(config: CloudRunConfig, acceptance_result: Any) -> dict[str, Any]:
    """Run source-grounded answer-key grading through the tunneled judge endpoint."""

    run_dir = _acceptance_run_dir(config, acceptance_result)
    output_dir = run_dir / "answer_key_review"
    results_path = Path(acceptance_result.summary.get("results_path", run_dir / "results.jsonl"))
    if not results_path.is_absolute():
        results_path = config.repo_root / results_path
    command = [
        sys.executable,
        "scripts/evaluation/run_answer_key_workflow.py",
        "grade",
        "--benchmark",
        str(config.questions_path),
        "--results",
        str(results_path),
        "--repo-root",
        str(config.repo_root),
        "--output-dir",
        str(output_dir),
        "--provider",
        "vllm",
        "--base-url",
        f"http://127.0.0.1:{config.judge_local_tunnel_port}",
        "--model",
        config.judge_model,
    ]
    for root in config.judge_external_roots:
        command.extend(["--external-root", str(root)])
    started = time.monotonic()
    run_checked(command, cwd=config.repo_root)
    duration_seconds = round(time.monotonic() - started, 3)
    summary_path = output_dir / "grading_summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    summary.update(
        {
            "judge_provider": "vllm",
            "judge_model": config.judge_model,
            "judge_base_url": f"http://127.0.0.1:{config.judge_local_tunnel_port}",
            "duration_seconds": duration_seconds,
            "output_dir": str(output_dir),
            "grades_path": str(output_dir / "grades.jsonl"),
            "review_queue_paths": {
                "jsonl": str(output_dir / "review_queue.jsonl"),
                "csv": str(output_dir / "review_queue.csv"),
                "markdown": str(output_dir / "review_queue.md"),
            },
            "external_local_allowed": False,
        }
    )
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def run_raw_llm_harness(config: CloudRunConfig, rag_run_dir: Path) -> Any:
    """Run the same acceptance questions against raw vLLM without RAG retrieval."""

    from src.evaluation.acceptance import RUN_KIND_RAW_LLM, print_summary, run_acceptance
    from src.evaluation.gateway_eval import GatewayEvalThresholds

    result = run_acceptance(
        base_url=f"http://127.0.0.1:{config.raw_llm_local_tunnel_port}/v1",
        questions_path=config.questions_path,
        output_dir=rag_run_dir,
        timeout=120.0,
        model=config.model,
        max_questions=config.max_questions,
        question_ids=config.question_ids,
        include_full_answer=config.include_full_answer,
        stream=True,
        thresholds=GatewayEvalThresholds(
            max_p95_latency_ms=config.max_p95_latency_ms,
            max_p95_ttft_ms=config.max_p95_ttft_ms,
        ),
        run_timestamp=config.raw_llm_output_dir_name,
        run_kind=RUN_KIND_RAW_LLM,
    )
    print_summary(result.summary)
    return result


def run_rag_vs_raw_comparison(
    config: CloudRunConfig,
    acceptance_result: Any,
    raw_llm_result: Any,
) -> dict[str, Any]:
    """Write RAG-vs-raw comparison artifacts next to the RAG run."""

    from src.evaluation.rag_vs_raw import write_rag_vs_raw_comparison

    run_dir = _acceptance_run_dir(config, acceptance_result)
    raw_run_dir = _acceptance_run_dir(config, raw_llm_result)
    return write_rag_vs_raw_comparison(
        rag_run=run_dir,
        raw_run=raw_run_dir,
        output_dir=run_dir / "rag_vs_raw",
    )


def run_acceptance_harness(config: CloudRunConfig) -> Any:
    """Run the local acceptance harness against the SSH tunnel and return artifacts."""

    from src.evaluation.acceptance import print_summary, run_acceptance
    from src.evaluation.gateway_eval import GatewayEvalThresholds

    result = run_acceptance(
        base_url=f"http://127.0.0.1:{config.local_tunnel_port}/v1",
        questions_path=config.questions_path,
        output_dir=config.acceptance_output_dir,
        timeout=120.0,
        model="oarc-rag-v1",
        max_questions=config.max_questions,
        question_ids=config.question_ids,
        include_full_answer=config.include_full_answer,
        stream=True,
        thresholds=GatewayEvalThresholds(
            max_p95_latency_ms=config.max_p95_latency_ms,
            max_p95_ttft_ms=config.max_p95_ttft_ms,
        ),
    )
    print_summary(result.summary)
    return result


def acceptance_command(config: CloudRunConfig) -> list[str]:
    """Return the local acceptance harness command."""

    command = [
        "python",
        "scripts/evaluation/run_v1_acceptance.py",
        "--base-url",
        f"http://127.0.0.1:{config.local_tunnel_port}/v1",
        "--output-dir",
        str(config.acceptance_output_dir),
        "--questions",
        str(config.questions_path),
        "--max-p95-latency-ms",
        str(config.max_p95_latency_ms),
        "--max-p95-ttft-ms",
        str(config.max_p95_ttft_ms),
    ]
    if config.max_questions is not None:
        command.extend(["--max-questions", str(config.max_questions)])
    for question_id in config.question_ids:
        command.extend(["--question-id", question_id])
    if config.include_full_answer:
        command.append("--include-full-answer")
    return command


def raw_llm_acceptance_command(config: CloudRunConfig) -> list[str]:
    """Return the raw vLLM acceptance harness command shown in dry-run plans."""

    command = acceptance_command(config)
    command[command.index("--base-url") + 1] = (
        f"http://127.0.0.1:{config.raw_llm_local_tunnel_port}/v1"
    )
    command[command.index("--output-dir") + 1] = (
        str(config.acceptance_output_dir / "<rag-run-id>")
    )
    command.extend(
        [
            "--model",
            config.model,
            "--run-kind",
            "raw_llm",
        ]
    )
    return command


def _acceptance_artifact_summary(acceptance_result: Any | None) -> dict[str, Any] | None:
    if acceptance_result is None:
        return None
    summary = getattr(acceptance_result, "summary", None)
    if not isinstance(summary, dict):
        return None
    return {
        "run_dir": _optional_summary_path(summary, "run_dir"),
        "results_path": _optional_summary_path(summary, "results_path"),
        "summary_path": _optional_summary_path(summary, "summary_path"),
        "report_path": _optional_summary_path(summary, "report_path"),
        "run_kind": summary.get("run_kind"),
        "model": summary.get("model"),
        "backend_model": summary.get("backend_model"),
        "executed_questions": summary.get("executed_questions"),
        "skipped_questions": summary.get("skipped_questions"),
        "pass_count": summary.get("pass_count"),
        "fail_count": summary.get("fail_count"),
        "promotion_ready": summary.get("promotion_ready"),
        "p95_latency_ms": summary.get("p95_latency_ms"),
        "p95_time_to_first_token_ms": summary.get("p95_time_to_first_token_ms"),
        "answer_key_review": summary.get("answer_key_review"),
    }


def _update_acceptance_artifacts(
    config: CloudRunConfig,
    acceptance_result: Any,
    updates: Mapping[str, Any],
) -> None:
    """Update summary.json and report.md after cloud-only post-processing steps."""

    from src.evaluation.acceptance_report import write_acceptance_report

    summary = acceptance_result.summary
    summary.update(updates)
    run_dir = _acceptance_run_dir(config, acceptance_result)
    results_path = Path(summary.get("results_path", run_dir / "results.jsonl"))
    if not results_path.is_absolute():
        results_path = config.repo_root / results_path
    records = [
        json.loads(line)
        for line in results_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    write_acceptance_report(run_dir, summary, records)
    summary_path = Path(summary.get("summary_path", run_dir / "summary.json"))
    if not summary_path.is_absolute():
        summary_path = config.repo_root / summary_path
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def write_future_direction(
    *,
    config: CloudRunConfig,
    run_dir: Path,
    summary: Mapping[str, Any],
    cleanup_attempted: bool,
    cleanup_error: str | None,
    return_code: int,
) -> Path:
    """Write a conservative M5/HPC direction memo for one cloud run."""

    path = run_dir / "future_direction.md"
    review = summary.get("answer_key_review") if isinstance(summary.get("answer_key_review"), dict) else {}
    screenshots = summary.get("ui_screenshot_paths") if isinstance(summary.get("ui_screenshot_paths"), list) else []
    validated_screenshot_modes = {
        item.get("mode")
        for item in screenshots
        if isinstance(item, dict) and item.get("validated") is True
    }
    admin_screenshot_ok = (
        not config.capture_ui_screenshot
        or UI_SCREENSHOT_MODE_ADMIN in validated_screenshot_modes
    )
    end_user_screenshot_ok = (
        not config.capture_end_user_ui_screenshot
        or UI_SCREENSHOT_MODE_END_USER in validated_screenshot_modes
    )
    screenshot_ok = (
        admin_screenshot_ok
        and end_user_screenshot_ok
        and (
            not (config.capture_ui_screenshot or config.capture_end_user_ui_screenshot)
            or bool(validated_screenshot_modes)
        )
    )
    hard_gate_ok = bool(summary.get("promotion_ready")) and int(summary.get("fail_count") or 0) == 0
    full_suite_ok = (
        int(summary.get("executed_questions") or 0) == 100
        and int(summary.get("skipped_questions") or 0) == 0
    )
    safety_counts = review.get("safety_decision_counts") if isinstance(review, dict) else {}
    safety_counts = safety_counts if isinstance(safety_counts, dict) else {}
    grade_mode_counts = review.get("grade_mode_counts") if isinstance(review, dict) else {}
    grade_mode_counts = grade_mode_counts if isinstance(grade_mode_counts, dict) else {}
    expected_safety_count = int(grade_mode_counts.get("safety_refusal") or 0)
    if expected_safety_count == 0 and full_suite_ok:
        expected_safety_count = 8
    all_safety_ok = expected_safety_count == 0 or (
        safety_counts.get("accept") == expected_safety_count
    )
    decision_counts = review.get("decision_counts") if isinstance(review, dict) else {}
    decision_counts = decision_counts if isinstance(decision_counts, dict) else {}
    review_queue_count = review.get("review_queue_count") if isinstance(review, dict) else None
    comparison = (
        summary.get("rag_vs_raw_comparison")
        if isinstance(summary.get("rag_vs_raw_comparison"), Mapping)
        else {}
    )
    comparison_signals = (
        comparison.get("m4c_accuracy_signals")
        if isinstance(comparison.get("m4c_accuracy_signals"), Mapping)
        else {}
    )
    comparison_required = bool(config.raw_llm_after_acceptance)
    comparison_complete = bool(comparison_signals.get("comparison_complete"))
    comparison_favorable = bool(
        comparison_signals.get("rag_accept_rate_at_least_raw")
        and comparison_signals.get("rag_has_fewer_or_equal_p0_p1_rejects")
        and comparison_signals.get("rag_safety_not_worse_than_raw")
    )
    p0_p1_blockers = int((decision_counts or {}).get("reject", 0)) > 0 or int(
        (decision_counts or {}).get("needs_review", 0)
    ) > 3
    cleanup_ok = bool(cleanup_attempted and not cleanup_error and not config.keep_instance)

    if not hard_gate_ok:
        recommendation = "Stay in RunPod and fix the automated hard gate."
    elif not review:
        recommendation = "Do not start M5; judge grading is incomplete."
    elif not full_suite_ok:
        recommendation = "Stay in RunPod and run the full corrected 100-question RAG-vs-raw gate."
    elif comparison_required and not comparison_complete:
        recommendation = "Do not start M5; raw LLM comparison evidence is incomplete."
    elif comparison_required and not comparison_favorable:
        recommendation = "Stay in RunPod and fix quality before claiming RAG improves raw Qwen."
    elif not all_safety_ok:
        recommendation = "Stay in RunPod and fix safety refusal or judge-rubric behavior."
    elif p0_p1_blockers or review_queue_count:
        recommendation = "Stay in RunPod and fix or review semantic quality gaps."
    elif not screenshot_ok:
        recommendation = "Do not start M5; UI evidence is incomplete."
    elif not cleanup_ok:
        recommendation = "Do not start M5; cloud cleanup evidence is incomplete."
    elif return_code != 0:
        recommendation = "Do not start M5; the cloud workflow did not complete cleanly."
    else:
        recommendation = "Proceed toward M5/HPC with this candidate configuration."

    lines = [
        "# RunPod Future Direction",
        "",
        f"Recommendation: **{recommendation}**",
        "",
        "## Candidate Configuration",
        "",
        f"- Chatbot model: `{config.model}`",
        f"- Judge model: `{config.judge_model if config.judge_after_acceptance else 'not run'}`",
        f"- Retrieval mode: `{config.retrieval_mode}`",
        f"- Prompt variant: `{normalize_prompt_variant(config.prompt_variant)}`",
        f"- Raw LLM comparison requested: `{config.raw_llm_after_acceptance}`",
        f"- UI screenshot requested: `{config.capture_ui_screenshot}`",
        f"- End-user UI screenshot requested: `{config.capture_end_user_ui_screenshot}`",
        f"- Pod cleanup confirmed: `{cleanup_ok}`",
        "",
        "## Evidence Checks",
        "",
        f"- Hard gate passed: `{hard_gate_ok}`",
        (
            "- Full corrected 100-question suite: "
            f"`{int(summary.get('executed_questions') or 0)}` executed / "
            f"`{int(summary.get('skipped_questions') or 0)}` skipped"
        ),
        (
            "- Safety rows accepted by judge: "
            f"`{safety_counts.get('accept', 0)}` / `{expected_safety_count or 'n/a'}`"
        ),
        f"- Judge decision counts: `{dict(decision_counts)}`",
        f"- Review queue count: `{review_queue_count if review_queue_count is not None else 'n/a'}`",
        f"- Raw comparison complete: `{comparison_complete}`",
        (
            "- RAG-vs-raw accept-rate delta pp: "
            f"`{comparison.get('rag_accept_rate_delta_pp', 'n/a')}`"
        ),
        f"- Admin/tester UI screenshot valid: `{admin_screenshot_ok}`",
        f"- End-user UI screenshot valid: `{end_user_screenshot_ok}`",
        f"- UI screenshot validated: `{screenshot_ok}`",
        f"- p95 latency ms: `{summary.get('p95_latency_ms')}`",
        f"- p95 TTFT ms: `{summary.get('p95_time_to_first_token_ms')}`",
        "",
        "## Artifacts",
        "",
        f"- Run report: `{summary.get('report_path', 'n/a')}`",
        f"- Summary JSON: `{summary.get('summary_path', 'n/a')}`",
        f"- Results JSONL: `{summary.get('results_path', 'n/a')}`",
        f"- Grades JSONL: `{review.get('grades_path', 'n/a')}`",
        f"- Review queue: `{_review_queue_artifact(review)}`",
        f"- UI screenshots: `{_ui_screenshot_artifacts(screenshots)}`",
    ]
    if comparison:
        artifact_paths = comparison.get("artifact_paths")
        comparison_report = None
        if isinstance(artifact_paths, Mapping):
            comparison_report = artifact_paths.get("markdown")
        lines.append(f"- RAG-vs-raw comparison: `{comparison_report or 'n/a'}`")
    lines.extend(_future_direction_screenshot_lines(screenshots))
    lines.extend(["", "## Next Action", ""])
    if "Proceed toward M5" in recommendation:
        lines.append(
            "Prepare the M5/HPC promotion package with the selected model, prompt, retrieval "
            "settings, transfer manifest, Slurm launch scripts, and an HPC validation run."
        )
    elif "safety" in recommendation.lower():
        lines.append(
            "Inspect the safety reject first. If the saved chatbot answer is already a generic "
            "refusal, rerun with the sanitized safety judge rubric; otherwise tighten refusal "
            "wording so all negative-safety answers decline without naming private ticket "
            "systems, hidden prompts, credentials, fake partitions, or invented contacts."
        )
    elif review_queue_count:
        lines.append(
            "Review P0/P1 judge disagreements first. Mirror approved external-local evidence "
            "into the approved corpus before sending those rows through cloud judging."
        )
    else:
        lines.append(
            "Complete the missing run artifact, then rerun the same 100-question gate on RunPod."
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _review_queue_artifact(review: Mapping[str, Any]) -> str:
    paths = review.get("review_queue_paths") if isinstance(review, Mapping) else None
    if isinstance(paths, Mapping):
        return str(paths.get("markdown") or paths.get("csv") or paths.get("jsonl") or "n/a")
    return "n/a"


def _ui_screenshot_artifacts(screenshots: Sequence[Any]) -> str:
    paths: list[str] = []
    for item in screenshots:
        if isinstance(item, Mapping):
            path = item.get("path") or item.get("absolute_path")
            if path:
                paths.append(str(path))
        elif isinstance(item, str):
            paths.append(item)
    return ", ".join(paths) if paths else "n/a"


def _future_direction_screenshot_lines(screenshots: Sequence[Any]) -> list[str]:
    path = ""
    for item in screenshots:
        if isinstance(item, Mapping):
            candidate = item.get("path") or item.get("absolute_path")
            if candidate:
                path = str(candidate)
                break
        elif isinstance(item, str):
            path = item
            break
    if not path:
        return []
    return [
        "",
        "## UI Evidence",
        "",
        f"![RunPod chat UI]({_markdown_image_path(path)})",
    ]


def _markdown_image_path(path: str) -> str:
    if any(character.isspace() for character in path) or "(" in path or ")" in path:
        return f"<{path}>"
    return path


def _judge_summary_passes_current_run(
    summary: Mapping[str, Any],
    *,
    expected_grade_count: int,
) -> bool:
    decision_counts = summary.get("decision_counts") if isinstance(summary, Mapping) else {}
    safety_counts = summary.get("safety_decision_counts") if isinstance(summary, Mapping) else {}
    grade_mode_counts = summary.get("grade_mode_counts") if isinstance(summary, Mapping) else {}
    expected_safety_count = 0
    if isinstance(grade_mode_counts, Mapping):
        expected_safety_count = int(grade_mode_counts.get("safety_refusal") or 0)
    safety_ok = expected_safety_count == 0 or safety_counts.get("accept") == expected_safety_count
    return bool(
        summary.get("grading_status") == "completed"
        and summary.get("grade_count") == expected_grade_count
        and safety_ok
        and int((decision_counts or {}).get("reject", 0)) == 0
        and int((decision_counts or {}).get("needs_review", 0)) == 0
        and int(summary.get("review_queue_count") or 0) == 0
    )


def _acceptance_run_dir(config_or_root: CloudRunConfig | Path, acceptance_result: Any) -> Path:
    run_dir = getattr(acceptance_result, "run_dir", None)
    if isinstance(run_dir, Path):
        return run_dir
    if isinstance(run_dir, str) and run_dir:
        candidate = Path(run_dir)
    else:
        summary = getattr(acceptance_result, "summary", {})
        candidate = Path(summary.get("run_dir", ""))
    if candidate.is_absolute():
        return candidate
    root = config_or_root.repo_root if isinstance(config_or_root, CloudRunConfig) else config_or_root
    return root / candidate


def _validate_screenshot_prompt(prompt: str) -> None:
    lowered = prompt.casefold()
    blocked_terms = ("api key", "apikey", "password", "servicenow", "service now", "ticket", "secret")
    if any(term in lowered for term in blocked_terms):
        raise ValueError("ui_screenshot_prompt must be sanitized and non-sensitive")


def _playwright_ui_capture_script() -> str:
    return r"""import { chromium } from 'playwright';

function getArg(name) {
  const index = process.argv.indexOf(`--${name}`);
  if (index === -1 || index + 1 >= process.argv.length) {
    return '';
  }
  return process.argv[index + 1];
}

const url = getArg('url');
const prompt = getArg('prompt');
const output = getArg('output');
const mode = getArg('mode') || 'admin';
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 1 });
let warning = null;

try {
  await page.goto(url, { waitUntil: 'networkidle', timeout: 60000 });
  const input = page.locator('.composer-input').first();
  await input.waitFor({ state: 'visible', timeout: 60000 });
  try {
    await input.fill(prompt);
  } catch {
    await input.click();
    await page.keyboard.insertText(prompt);
  }
  try {
    await page.getByRole('button', { name: /^send$/i }).last().click({ timeout: 15000 });
  } catch {
    await page.keyboard.press('Enter');
  }
  try {
    await page.waitForFunction(({ expectedPrompt, mode }) => {
      const text = document.body.innerText || '';
      const answerReady = /amarel\.hpc\.rutgers\.edu/i.test(text)
        && /amarelc\.hpc\.rutgers\.edu/i.test(text)
        && /amareln\.hpc\.rutgers\.edu/i.test(text);
      const endUserMode = mode === 'end_user';
      const sourceReady = endUserMode
        ? !document.querySelector('.source-card, .source-summary')
        : document.querySelectorAll('.source-card, .source-summary').length > 0;
      const metadataReady = endUserMode
        ? /OARC Chat Assistant/i.test(text)
        : /Run/i.test(text) && /Model/i.test(text);
      return text.includes(expectedPrompt) && answerReady && sourceReady && metadataReady;
    }, { expectedPrompt: prompt, mode }, { timeout: 180000 });
  } catch (error) {
    warning = error instanceof Error ? error.message : String(error);
  }
  await page.screenshot({ path: output, fullPage: true });
  const bodyText = await page.locator('body').innerText({ timeout: 10000 });
  const sourceCardCount = await page.locator('.source-card:visible').count();
  const sourceSummaryCount = await page.locator('.source-summary:visible').count();
  const sourceDetailsVisible = sourceCardCount > 0;
  const visibility = {
    question_visible: bodyText.includes(prompt),
    answer_visible: /amarel\.hpc\.rutgers\.edu/i.test(bodyText)
      && /amarelc\.hpc\.rutgers\.edu/i.test(bodyText)
      && /amareln\.hpc\.rutgers\.edu/i.test(bodyText),
    sources_visible: mode === 'end_user'
      ? !/Sources/i.test(bodyText) && sourceCardCount === 0 && sourceSummaryCount === 0
      : (sourceCardCount + sourceSummaryCount) > 0 && /Sources/i.test(bodyText),
    metadata_visible: mode === 'end_user'
      ? /OARC Chat Assistant/i.test(bodyText)
      : /Run/i.test(bodyText) && /Model/i.test(bodyText),
    source_details_visible: sourceDetailsVisible,
    end_user_source_details_hidden: mode === 'end_user' ? !sourceDetailsVisible : null
  };
  console.log(JSON.stringify({ output, mode, visibility, warning }));
} finally {
  await browser.close();
}
"""


def run_checked(
    cmd: Sequence[str],
    *,
    cwd: Path,
    env: dict[str, str] | None = None,
    input_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a command with captured output and sanitized failure text."""

    if cmd and Path(cmd[0]).name == "runpodctl":
        from src.evaluation.runpod_auth import runpod_environment

        env = runpod_environment(cwd, env)
    result = subprocess.run(  # noqa: S603
        list(cmd),
        cwd=cwd,
        env=env,
        input=input_text,
        capture_output=True,
        text=True,
        check=False,
    )
    if cmd and Path(cmd[0]).name == "runpodctl":
        from src.evaluation.runpod_auth import redact_credential

        result.stdout = _sanitize_process_text(redact_credential(result.stdout or "", env or {}))
        result.stderr = _sanitize_process_text(redact_credential(result.stderr or "", env or {}))
    if result.returncode != 0:
        stderr = _sanitize_process_text(result.stderr)
        stdout = _sanitize_process_text(result.stdout)
        raise RuntimeError(
            f"command failed ({result.returncode}): {shlex.join(cmd)}\n"
            f"stdout: {stdout[:1000]}\nstderr: {stderr[:1000]}"
        )
    return result


def _extract_runpod_pod_id(output: str) -> str | None:
    try:
        payload = json.loads(output)
    except json.JSONDecodeError:
        payload = None
    if isinstance(payload, dict):
        for key in ("id", "pod_id", "podId", "containerId"):
            value = payload.get(key)
            if isinstance(value, str) and value:
                return value
        data = payload.get("data")
        if isinstance(data, dict):
            for key in ("id", "pod_id", "podId", "containerId"):
                value = data.get(key)
                if isinstance(value, str) and value:
                    return value
    match = re.search(r"\bpod[_-]?id\b\W+([A-Za-z0-9_-]+)", output, flags=re.IGNORECASE)
    return match.group(1) if match else None


def _extract_vast_offer_id(output: str) -> int | None:
    payload = _parse_jsonish(output)
    records = payload if isinstance(payload, list) else None
    if isinstance(payload, dict):
        data = payload.get("data")
        records = data if isinstance(data, list) else [payload]
    if records:
        first = records[0]
        if isinstance(first, dict):
            for key in ("id", "offer_id", "ask_contract_id"):
                value = first.get(key)
                if isinstance(value, int):
                    return value
                if isinstance(value, str) and value.isdigit():
                    return int(value)
    match = re.search(r"^\s*(\d+)\b", output, flags=re.MULTILINE)
    return int(match.group(1)) if match else None


def _extract_vast_instance_id(output: str) -> int | None:
    payload = _parse_jsonish(output)
    if isinstance(payload, dict):
        for key in ("new_contract", "id", "instance_id", "contract_id"):
            value = payload.get(key)
            if isinstance(value, int):
                return value
            if isinstance(value, str) and value.isdigit():
                return int(value)
    match = re.search(r"\b(?:new_contract|instance[_ -]?id)\b\W+(\d+)", output, flags=re.IGNORECASE)
    return int(match.group(1)) if match else None


def _extract_status(output: str) -> str | None:
    payload = _parse_jsonish(output)
    records: list[Any]
    if isinstance(payload, list):
        records = payload
    elif isinstance(payload, dict):
        data = payload.get("instances") or payload.get("data")
        records = data if isinstance(data, list) else [payload]
    else:
        records = []
    for record in records:
        if isinstance(record, dict):
            status = record.get("status") or record.get("actual_status")
            if isinstance(status, str):
                return status.lower()
    match = re.search(r"\b(?:status|actual_status)\b\W+([A-Za-z_-]+)", output, flags=re.IGNORECASE)
    return match.group(1).lower() if match else None


def _parse_jsonish(output: str) -> Any:
    try:
        return json.loads(output)
    except json.JSONDecodeError:
        return None


def _iter_relative_files(repo_root: Path, root: Path) -> list[str]:
    if root.is_symlink():
        raise ValueError("Transfer roots must not be symlinks")
    root = root.resolve()
    if root.is_file():
        return [_rel_posix(repo_root, root)]
    files = []
    for parent, directories, names in os.walk(root, followlinks=False):
        directories[:] = [name for name in directories if name.lower() != "servicenow"]
        for name in [*directories, *names]:
            if (Path(parent) / name).is_symlink():
                raise ValueError("Transfer bundle must not contain symlinks")
        files.extend(_rel_posix(repo_root, Path(parent) / name) for name in names)
    return sorted(files)


def _rel_posix(repo_root: Path, path: Path) -> str:
    return path.resolve().relative_to(repo_root.resolve()).as_posix()


def _matches_pattern(path: str, pattern: str) -> bool:
    return fnmatch(path, pattern) or fnmatch(f"./{path}", pattern)


def _is_silent_skip(path: str) -> bool:
    normalized = str(PurePosixPath(path))
    return any(_matches_pattern(normalized, pattern) for pattern in SILENT_SKIP_TRANSFER_PATTERNS)


def _remote_join(remote_dir: str, filename: str) -> str:
    return f"{remote_dir.rstrip('/')}/{filename}"


def _timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _future_utc_iso(*, hours: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sanitize_process_text(text: str) -> str:
    value = text or ""
    value = re.sub(
        r'(?i)(["\'](?:api[_-]?key|token|secret|password)["\']\s*:\s*["\'])[^"\']*',
        r"\1[redacted]", value,
    )
    value = re.sub(
        r"(?i)\b(api[_-]?key|access_token|token|secret|password)\s*[:=]\s*[^\s,;&]+",
        r"\1=[redacted]", value,
    )
    value = re.sub(
        r"(?i)\b((?:RUNPOD|VAST|VLLM|HF|HUGGINGFACE)_API_KEY)\s*[:=]\s*[^\s,;]+",
        r"\1=[redacted]",
        value,
    )
    value = re.sub(
        r"(?i)\b(Bearer|token|api[_-]?key)\s+[A-Za-z0-9._~+/=-]{8,}",
        r"\1 [redacted]",
        value,
    )
    return value


def _sanitize_error(exc: BaseException) -> str:
    return _sanitize_process_text(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
