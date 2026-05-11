"""Validation-worker tunables.

The per-gear Stage 2 parallel-analysis cap lives here. Stage 1 stays bounded
by BaseWorker's batch + the gear-lever lane cap (no inner semaphore needed
because Stage 1's quick-scan completes in seconds and the BaseWorker batch
already throttles parallelism). Stage 2's full-spectrogram + Chromaprint pass
is multi-second per file and CPU-bound, so we cap the inner parallelism
distinct from the lane cap.

Resolved 2026-05-11 in `open-questions.md`. Calibrated for 4-core / 8-thread
i7-1165G7:

  - `quiet`: 0 (the cold lane is paused entirely in quiet mode anyway)
  - `normal`: 1 (single-flight Stage 2; coexists with concurrent downloads)
  - `turbo`: 2 (max 2 concurrent CPU-bound analyses without thrashing)
"""
from __future__ import annotations

from typing import Final


STAGE2_PARALLEL_ANALYSES_PER_GEAR: Final[dict[str, int]] = {
    "quiet":  0,
    "normal": 1,
    "turbo":  2,
}

DEFAULT_GEAR: Final[str] = "normal"


def stage2_cap_for_gear(gear: str) -> int:
    """Resolve the Stage-2 concurrent-analyses cap. Unknown gears fall back
    to DEFAULT_GEAR's cap rather than raising."""
    return STAGE2_PARALLEL_ANALYSES_PER_GEAR.get(
        gear, STAGE2_PARALLEL_ANALYSES_PER_GEAR[DEFAULT_GEAR]
    )


__all__ = [
    "DEFAULT_GEAR",
    "STAGE2_PARALLEL_ANALYSES_PER_GEAR",
    "stage2_cap_for_gear",
]
