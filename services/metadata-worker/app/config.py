"""metadata-worker tunables.

BPM/key detection runs on the cold lane — gear-controlled but not as
contended as Stage-2 validation (BPM detection is faster than full
spectrogram + clipping + fpcalc combined). The inner per-gear concurrency
table mirrors the validation-worker's Stage-2 caps; the BaseWorker lane cap
applies on top.

Waveform peaks file is written next to the audio file under a `.waveforms/`
subdirectory of MUSIC_LIBRARY_PATH. The default samples-per-pixel choice
(256) produces ~1200 buckets for a 4-minute @ 44.1 kHz track — plenty of
resolution for the Wavesurfer.js dashboard scrubber, ~10 KB per JSON file.
"""
from __future__ import annotations

from typing import Final


# Per-gear cap on the parallel BPM/key detection jobs the worker initiates.
# CPU-bound; numa- and cache-friendly to run a small number at a time.
METADATA_PARALLEL_ANALYSES_PER_GEAR: Final[dict[str, int]] = {
    "quiet":  0,
    "normal": 1,
    "turbo":  2,
}

DEFAULT_GEAR: Final[str] = "normal"


def metadata_cap_for_gear(gear: str) -> int:
    """Resolve the per-gear concurrent-analyses cap.

    Unknown gears fall back to DEFAULT_GEAR's cap. `quiet=0` means the
    BaseWorker has already paused this lane — the cap is only checked when
    the worker actually picks up an event.
    """
    return METADATA_PARALLEL_ANALYSES_PER_GEAR.get(
        gear, METADATA_PARALLEL_ANALYSES_PER_GEAR[DEFAULT_GEAR]
    )


# Wavesurfer.js peaks-file resolution. 256 samples-per-pixel maps a 4-minute
# track to ~1200 buckets — fine-grained enough for the scrubber, small enough
# to inline-load in the dashboard.
WAVEFORM_SAMPLES_PER_PIXEL: Final[int] = 256


# Subdirectory under MUSIC_LIBRARY_PATH where peaks JSON files live. Created
# on first write per directory; one file per track keyed by track_id.
WAVEFORM_SUBDIR: Final[str] = ".waveforms"


# librosa sample rate for BPM/key detection. 22 050 Hz is plenty for both
# (BPM detection works on the onset envelope which is well-resolved below
# 22 kHz; key detection uses chroma which folds octaves anyway).
ANALYSIS_SAMPLE_RATE: Final[int] = 22_050


__all__ = [
    "ANALYSIS_SAMPLE_RATE",
    "DEFAULT_GEAR",
    "METADATA_PARALLEL_ANALYSES_PER_GEAR",
    "WAVEFORM_SAMPLES_PER_PIXEL",
    "WAVEFORM_SUBDIR",
    "metadata_cap_for_gear",
]
