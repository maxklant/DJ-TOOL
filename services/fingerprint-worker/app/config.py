"""fingerprint-worker tunables."""
from __future__ import annotations

from typing import Final


# Per-gear cap on parallel fingerprint computations. fpcalc is faster than
# librosa BPM/key (decodes via Chromaprint's own internal decoder), so the
# table mirrors metadata-worker but with a slightly higher turbo bound.
FINGERPRINT_PARALLEL_ANALYSES_PER_GEAR: Final[dict[str, int]] = {
    "quiet":  0,
    "normal": 1,
    "turbo":  3,
}

DEFAULT_GEAR: Final[str] = "normal"


def fingerprint_cap_for_gear(gear: str) -> int:
    return FINGERPRINT_PARALLEL_ANALYSES_PER_GEAR.get(
        gear, FINGERPRINT_PARALLEL_ANALYSES_PER_GEAR[DEFAULT_GEAR]
    )


__all__ = [
    "DEFAULT_GEAR",
    "FINGERPRINT_PARALLEL_ANALYSES_PER_GEAR",
    "fingerprint_cap_for_gear",
]
