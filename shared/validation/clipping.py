"""Digital clipping detection — Stage 2 only.

A clipped signal has samples driven to or beyond digital full scale (|x| = 1.0
in the [-1, 1] convention). True clipping looks like flat-topped peaks at
±1.0; brick-wall limiting produces clusters of samples at near-full-scale.
Both are quality red flags for a DJ library — they indicate the master was
poorly prepared or the file was re-encoded at +6 dB.

Heuristic: count samples whose absolute value is ≥ `magnitude_threshold`
(default 0.999, capturing both true clipping and limiter plateaus). If the
ratio of such samples exceeds `ratio_threshold` (default 0.1%), report
clipping.

Pure function — no filesystem, no globals.
"""
from __future__ import annotations

import numpy as np

from shared.validation.constants import (
    CLIPPING_MAGNITUDE,
    CLIPPING_SAMPLE_RATIO_THRESHOLD,
)


def detect_clipping(
    samples: np.ndarray,
    *,
    magnitude_threshold: float = CLIPPING_MAGNITUDE,
    ratio_threshold: float = CLIPPING_SAMPLE_RATIO_THRESHOLD,
) -> tuple[bool, float]:
    """Return (is_clipped, clipped_ratio).

    `clipped_ratio` is the fraction of samples at or above `magnitude_threshold`
    in absolute value. The caller may want to log/persist the ratio for tuning
    even when the boolean comes back False.

    `samples` is expected to be mono, float in [-1, 1]. Stereo callers must
    downmix first.
    """
    if samples.size == 0:
        return (False, 0.0)

    # Cast to float64 only once; the absolute comparison is then cheap.
    abs_samples = np.abs(samples)
    clipped_count = int((abs_samples >= magnitude_threshold).sum())
    ratio = clipped_count / float(samples.size)
    return (ratio >= ratio_threshold, ratio)


__all__ = ["detect_clipping"]
