"""Load an operator-specified credential directly into the RunPod child environment."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import dotenv_values


def runpod_environment(repo_root: Path, env: dict[str, str] | None = None) -> dict[str, str]:
    """Use inherited credentials, then a dotenv file, then the CLI's own configuration.

    Parse data without shell expansion or dotenv interpolation. The caller must not log this
    mapping. OARC_RUNPOD_ENV_FILE selects an explicit file without placing the secret in argv.
    """
    result = dict(os.environ if env is None else env)
    if result.get("RUNPOD_API_KEY"):
        return result
    repo_root = repo_root.absolute()
    path = Path(result.get("OARC_RUNPOD_ENV_FILE") or repo_root / ".env")
    if not path.is_absolute():
        path = repo_root / path
    if any(part.lower() == "servicenow" for part in path.parts) or ".." in path.parts:
        raise ValueError("Credential path is prohibited")
    if any(parent.is_symlink() for parent in (path, *path.parents)):
        raise ValueError("Credential paths must not be symlinks")
    if path.is_file():
        key = dotenv_values(path, interpolate=False).get("RUNPOD_API_KEY")
        if key:
            result["RUNPOD_API_KEY"] = key
    elif result.get("OARC_RUNPOD_ENV_FILE"):
        raise ValueError("Configured RunPod credential file is missing")
    return result


def redact_credential(text: str, env: dict[str, str]) -> str:
    """Remove even unlabeled echoes of the exact credential before retaining tool output."""
    key = env.get("RUNPOD_API_KEY")
    return text.replace(key, "[redacted]") if key else text
