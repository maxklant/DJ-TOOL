"""Download-worker tunables.

Per-gear concurrent-transfer caps live here. The gear-lever in `system:gear`
(Redis) decides how many DOWNLOADS the worker initiates in parallel — a
narrower number than the lane-wide hot-worker cap from DOMAIN_RULES.md
because slskd file transfers compete for shared bandwidth, not just CPU.

Resolved 2026-05-11 in `open-questions.md`. Calibrated for a typical 100/40
Mbps home connection on the single-user / i7-1165G7 / 16 GB RAM target:

  - `quiet`: one transfer at a time (background mode)
  - `normal`: three transfers (matches desktop multitasking)
  - `turbo`: six transfers (saturates a 100 Mbps link without crowding other
    apps that may share the connection)

slskd itself enforces its own per-user upload caps; this number is the
*client-side* count of concurrent transfers the download-worker initiates.
"""
from __future__ import annotations

from typing import Final

from shared.queue.events import Lane  # re-export not needed; type alias only

# Gear lever values are strings; mapping is by Redis value not by Python enum
# to avoid importing the GearLever class (the worker shouldn't have a circular
# dep on shared.queue.gear for a literal table).
MAX_CONCURRENT_DOWNLOADS_PER_GEAR: Final[dict[str, int]] = {
    "quiet":  1,
    "normal": 3,
    # Bumped 2026-06-07 from 8 → 12. With the rev-2 search expansion and
    # #2 candidate fallback, the per-worker semaphore was the bottleneck on
    # well-seeded tracks. 50% more parallel slskd transfers per worker;
    # slskd's own internal limits absorb the load without 429s.
    "turbo":  12,
}

# Fallback when the gear value is unrecognized. Mirrors GearLever's own
# behavior (default to "normal" if unset).
DEFAULT_GEAR: Final[str] = "normal"


def cap_for_gear(gear: str) -> int:
    """Resolve the concurrent-downloads cap for a gear value.

    Unknown gears (typo, race during gear-change) fall back to DEFAULT_GEAR's
    cap rather than raising — matches the GearLever's defensive default.
    """
    return MAX_CONCURRENT_DOWNLOADS_PER_GEAR.get(
        gear, MAX_CONCURRENT_DOWNLOADS_PER_GEAR[DEFAULT_GEAR]
    )


__all__ = [
    "DEFAULT_GEAR",
    "MAX_CONCURRENT_DOWNLOADS_PER_GEAR",
    "cap_for_gear",
]
