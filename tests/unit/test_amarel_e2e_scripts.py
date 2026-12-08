"""Contract and offline CLI tests for repeatable Amarel full-corpus E2E scripts."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HPC_DIR = ROOT / "scripts" / "deployment" / "hpc"
SYNC_SCRIPT = HPC_DIR / "sync_to_amarel.sh"
SUBMIT_SCRIPT = HPC_DIR / "submit_amarel_e2e.sh"
SBATCH_SCRIPT = HPC_DIR / "run_amarel_full_corpus.sbatch"


@pytest.mark.parametrize("script", [SYNC_SCRIPT, SUBMIT_SCRIPT, SBATCH_SCRIPT])
def test_amarel_e2e_scripts_pass_bash_syntax_check(script: Path) -> None:
    result = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr


def test_sync_script_print_only_excludes_servicenow_and_secrets() -> None:
    result = subprocess.run(
        [
            str(SYNC_SCRIPT),
            "--host",
            "user@amarel",
            "--print-only",
        ],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
    )
    assert result.returncode == 0, result.stderr
    assert "rsync" in result.stdout
    assert "--exclude servicenow/" in result.stdout
    assert "--exclude .env" in result.stdout
    assert "vector_index/full_corpus_20261013_v1/" in result.stdout
    assert "docs/servicenow" not in result.stdout


def test_sync_script_code_only_skips_index_transfer() -> None:
    result = subprocess.run(
        [
            str(SYNC_SCRIPT),
            "--host",
            "user@amarel",
            "--code-only",
            "--print-only",
        ],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
    )
    assert result.returncode == 0, result.stderr
    assert "Include index: false" in result.stdout
    assert result.stdout.count("  rsync ") == 1


def test_sync_script_rejects_prohibited_index_dir() -> None:
    result = subprocess.run(
        [
            str(SYNC_SCRIPT),
            "--host",
            "user@amarel",
            "--index-dir",
            "docs/servicenow/anything",
            "--print-only",
        ],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
    )
    assert result.returncode != 0
    assert "invalid --index-dir" in result.stderr


def test_submit_script_preflight_passes_with_mock_hf_model_dir(tmp_path: Path) -> None:
    model_dir = tmp_path / "Mock-HF-Model"
    model_dir.mkdir()
    (model_dir / "config.json").write_text('{"model_type": "qwen2"}\n', encoding="utf-8")

    result = subprocess.run(
        [
            str(SUBMIT_SCRIPT),
            "--model",
            str(model_dir),
            "--preflight-only",
            "--skip-embedding-cache-check",
        ],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
    )
    assert result.returncode == 0, result.stderr
    assert "Profile:         full-corpus" in result.stdout
    assert "Preflight passed" in result.stdout


def test_submit_script_preflight_rejects_missing_config_json(tmp_path: Path) -> None:
    bad_model_dir = tmp_path / "Not-An-HF-Model"
    bad_model_dir.mkdir()

    result = subprocess.run(
        [
            str(SUBMIT_SCRIPT),
            "--model",
            str(bad_model_dir),
            "--preflight-only",
            "--skip-embedding-cache-check",
        ],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
    )
    assert result.returncode != 0
    assert "config.json" in result.stderr


def test_submit_script_preflight_rejects_guide_only_index(tmp_path: Path) -> None:
    model_dir = tmp_path / "Mock-HF-Model"
    model_dir.mkdir()
    (model_dir / "config.json").write_text('{"model_type": "qwen2"}\n', encoding="utf-8")
    google_index = ROOT / "vector_index" / "google_sites_20261013_v3"
    if not google_index.is_dir():
        pytest.skip("google_sites_20261013_v3 index not present locally")

    result = subprocess.run(
        [
            str(SUBMIT_SCRIPT),
            "--model",
            str(model_dir),
            "--index-dir",
            str(google_index),
            "--preflight-only",
            "--skip-embedding-cache-check",
        ],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
    )
    assert result.returncode != 0


def test_run_amarel_full_corpus_sbatch_contracts() -> None:
    content = SBATCH_SCRIPT.read_text(encoding="utf-8")

    assert "#SBATCH --partition=gpu" in content
    assert 'VLLM_HOST="${VLLM_HOST:-127.0.0.1}"' in content
    assert 'VLLM_MAX_MODEL_LEN="${VLLM_MAX_MODEL_LEN:-8192}"' in content
    assert 'RAG_CORPUS_PROFILE="${RAG_CORPUS_PROFILE:-full-corpus}"' in content
    assert 'RAG_RETRIEVAL_MODE="${RAG_RETRIEVAL_MODE:-hybrid}"' in content
    assert 'RAG_MAX_CONTEXT_TOKENS="${RAG_MAX_CONTEXT_TOKENS:-4000}"' in content
    assert 'RAG_MAX_CONTEXT_CHARS="${RAG_MAX_CONTEXT_CHARS:-16000}"' in content
    assert 'SERVICE_NOW_DATA_PATH="${SERVICE_NOW_DATA_PATH:-/dev/null}"' in content
    assert 'HF_HUB_OFFLINE="${HF_HUB_OFFLINE:-1}"' in content
    assert 'TRANSFORMERS_OFFLINE="${TRANSFORMERS_OFFLINE:-1}"' in content
    assert "scripts/common/activate_project_env.sh" in content
    assert "secrets.token_hex" in content
    assert "openssl rand" not in content
    assert '[[ "${http_code}" =~ ^[23][0-9]{2}$ ]]' in content
    assert 'get_status("/ui")' in content
    assert 'backend.get("corpus_profile")' in content
    assert "run_v1_acceptance.py" in content
    assert 'AMAREL_RUN_ACCEPTANCE="${AMAREL_RUN_ACCEPTANCE:-false}"' in content


def test_submit_script_supports_in_job_acceptance_flags(tmp_path: Path) -> None:
    model_dir = tmp_path / "Mock-HF-Model"
    model_dir.mkdir()
    (model_dir / "config.json").write_text('{"model_type": "qwen2"}\n', encoding="utf-8")

    result = subprocess.run(
        [
            str(SUBMIT_SCRIPT),
            "--model",
            str(model_dir),
            "--run-acceptance",
            "--acceptance-max-questions",
            "5",
            "--preflight-only",
            "--skip-embedding-cache-check",
        ],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
    )
    assert result.returncode == 0, result.stderr
    assert "Preflight passed" in result.stdout
