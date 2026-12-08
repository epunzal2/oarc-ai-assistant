"""Fail-closed arithmetic for a single ephemeral RunPod validation session."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

ALLOWED_GPUS = {"NVIDIA GeForce RTX 4090", "NVIDIA A40"}
# RunPod published container-disk price, checked 2026-10-13. Use a short month
# conservatively; no volume/network volume is permitted by this session profile.
STORAGE_USD_PER_GB_HOUR = 0.10 / (28 * 24)


@dataclass(frozen=True)
class SessionBudget:
    """Immutable live quote and provider/local cleanup deadlines."""

    gpu: str
    compute_per_hour: float
    storage_per_hour: float
    balance: float
    cap: float
    estimated_maximum: float
    quoted_at: str
    cleanup_at: str
    terminate_at: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def plan_session(quotes: list[dict], *, balance: float | None, cap: float,
                 disk_gb: int, gpu: str | None = None,
                 now: datetime | None = None) -> SessionBudget:
    """Choose the cheapest available approved Secure Cloud GPU and reserve cleanup cost.

    Availability and price must be present in the fresh CLI response. Unknown,
    non-finite and unaffordable values never permit a launch.
    """
    if balance is None or not math.isfinite(balance) or balance < cap:
        raise ValueError("Known RunPod credit must cover the entire session cap")
    if not math.isfinite(cap) or not 0.40 < cap <= 2.0 or not 1 <= disk_gb <= 100:
        raise ValueError("Budget session requires a cap <= $2 and 1-100 GB ephemeral disk")
    options = []
    for quote in quotes:
        name, price = quote.get("gpuId"), quote.get("securePricePerHr")
        if name not in ALLOWED_GPUS or (gpu and name != gpu):
            continue
        if quote.get("available") is not True or quote.get("secureCloud") is not True:
            continue
        if isinstance(price, (int, float)) and math.isfinite(price) and price > 0:
            options.append((float(price), name))
    if not options:
        raise ValueError("No available approved GPU with a known live Secure Cloud quote")
    price, name = min(options)
    storage = disk_gb * STORAGE_USD_PER_GB_HOUR
    hourly = price + storage
    if balance < hourly:
        raise ValueError("Insufficient credit for RunPod's one-hour launch requirement")
    seconds = min(90 * 60, math.floor((cap - 0.40) / hourly * 3600))
    if seconds < 45 * 60:
        raise ValueError("Quote cannot cover startup, evaluation and manual testing window")
    now = now or datetime.now(timezone.utc)
    return SessionBudget(
        gpu=name, compute_per_hour=price, storage_per_hour=storage, balance=balance, cap=cap,
        estimated_maximum=round(seconds / 3600 * hourly, 6), quoted_at=now.isoformat(),
        cleanup_at=(now + timedelta(seconds=seconds - 60)).isoformat(),
        terminate_at=(now + timedelta(seconds=seconds)).isoformat(),
    )
