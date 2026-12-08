#!/usr/bin/env python3
"""Preview or run the operator-controlled Amarel collector from a repository checkout."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.rag.amarel_snapshot import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main())
