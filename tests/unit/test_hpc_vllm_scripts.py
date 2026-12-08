"""Contract tests for hosted vLLM HPC launcher scripts."""

import re
from pathlib import Path


HPC_SCRIPT_DIR = Path("scripts/deployment/hpc")
GPU_SCRIPT_DIRS = (
    Path("scripts/deployment"),
    Path("scripts/deployment/hpc"),
    Path("scripts/evaluation"),
)


def test_vllm_serve_sbatch_writes_endpoint_metadata() -> None:
    content = (HPC_SCRIPT_DIR / "vllm_serve.sbatch").read_text(encoding="utf-8")

    assert "vllm-endpoint.json" in content
    assert '"health_url"' in content
    assert "vllm serve" in content
    assert "/health" in content
    assert "http_status" in content
    assert 'curl -s -o /dev/null -w "%{http_code}" "${HEALTH_URL}" 2>/dev/null || echo "000"' not in content


def test_submit_vllm_serve_supports_endpoint_dir() -> None:
    content = (HPC_SCRIPT_DIR / "submit_vllm_serve.sh").read_text(encoding="utf-8")

    assert "--endpoint-dir <path>" in content
    assert 'export VLLM_ENDPOINT_DIR="${ENDPOINT_DIR}"' in content
    assert "Generated VLLM_API_KEY" in content
    assert "openssl rand" not in content


def test_phase3_verification_does_not_require_openssl_for_api_key() -> None:
    content = (HPC_SCRIPT_DIR / "run_phase3_openwebui_verification.sbatch").read_text(
        encoding="utf-8"
    )

    assert "generate_api_key" in content
    assert "secrets.token_hex" in content
    assert "openssl rand" not in content


def test_phase3_verification_rejects_curl_000_health_codes() -> None:
    content = (HPC_SCRIPT_DIR / "run_phase3_openwebui_verification.sbatch").read_text(
        encoding="utf-8"
    )

    assert "http_status" in content
    assert '[[ "${http_code}" =~ ^[23][0-9]{2}$ ]]' in content
    assert 'curl -s -o /dev/null -w "%{http_code}" "${url}" 2>/dev/null || echo "000"' not in content


def test_check_vllm_status_rejects_curl_000_health_codes() -> None:
    content = (HPC_SCRIPT_DIR / "check_vllm_status.sh").read_text(encoding="utf-8")

    assert "http_status" in content
    assert '[[ "${HTTP_CODE}" =~ ^[23][0-9]{2}$ ]]' in content
    assert 'curl -s -o /dev/null -w "%{http_code}" "${HEALTH_URL}" 2>/dev/null || echo "000"' not in content


def test_remote_chat_launcher_does_not_require_llama_cpp_model() -> None:
    content = (HPC_SCRIPT_DIR / "run_chat_hpc_remote.sbatch").read_text(encoding="utf-8")

    assert "LLAMA_CPP_MODEL_PATH" not in content
    assert 'LLM_PROVIDER="${LLM_PROVIDER:-vllm}"' in content
    assert "python -m scripts.deployment.hpc.chat_hpc" in content


def test_hpc_vllm_scripts_use_repo_local_venv() -> None:
    for script_name in (
        "run_chat_hpc.sbatch",
        "run_chat_hpc_remote.sbatch",
        "vllm_serve.sbatch",
    ):
        content = (HPC_SCRIPT_DIR / script_name).read_text(encoding="utf-8")
        assert "scripts/common/activate_project_env.sh" in content
        assert "conda activate" not in content


def test_gpu_slurm_scripts_default_to_gpu_partition() -> None:
    """GPU Slurm entrypoints should target the current `gpu` partition, not `gpu-redhat`."""

    offenders = []
    for script_dir in GPU_SCRIPT_DIRS:
        for path in script_dir.glob("*.sbatch"):
            content = path.read_text(encoding="utf-8")
            if re.search(
                r"#SBATCH\s+(?:--partition=|-p\s+)gpu-redhat(?:\s|$)",
                content,
            ):
                offenders.append(str(path))
    for wrapper_name in ("submit_vllm_serve.sh", "submit_amarel_e2e.sh"):
        submit_wrapper = HPC_SCRIPT_DIR / wrapper_name
        wrapper_content = submit_wrapper.read_text(encoding="utf-8")
        if "SLURM_PARTITION:-gpu-redhat}" in wrapper_content:
            offenders.append(str(submit_wrapper))

    assert offenders == []
