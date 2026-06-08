"""Validation constants — the literal numeric realization of DOMAIN_RULES.md.

Every value here was resolved 2026-05-11 in `open-questions.md`. Changing any
of these is a behavioral revision; surface it.

Two flavors of constants live here:

  * **Spectral cutoff thresholds** — `<17 kHz` for FLAC, `<16 kHz` for MP3 320.
    A file whose Stage 1 spectral quick-scan reports a cutoff below the codec's
    threshold gets `suspicious=true` and fans out to Stage 2.

  * **Library budget** — `2 TB` target with soft-warn at 80% and hard-stop at
    95%. Drives the (future) free-space monitor and the pruning aggressiveness
    of the alternates-cleanup policy in `MASTER_SPEC.md > Storage policy`.

Per-worker tunables (download concurrency, Stage-2 parallelism) live in the
worker's `app/config.py`, not here.
"""
from __future__ import annotations

from typing import Final


# --- Spectral cutoff thresholds (DOMAIN_RULES.md > Spectral validation) -------
#
# Codec-specific frequency below which a file is flagged `suspicious` and
# routed to Stage 2 for full-spectrogram inspection. Values are the spek /
# audiochecker defaults — widely used in audio-QA tooling. Conservative enough
# that some legitimately bandlimited tracks may get flagged, but Stage 2 then
# distinguishes them from genuine fake-FLAC transcodes.
FLAC_SUSPICIOUS_CUTOFF_HZ: Final[int] = 17_000
MP3_320_SUSPICIOUS_CUTOFF_HZ: Final[int] = 16_000


# --- Library storage budget (MASTER_SPEC.md > Storage policy) -----------------
#
# Total disk budget for the keep-one-canonical-plus-30-day-archives library.
# At 500 tracks/day starting throughput with ~50 MB average FLAC and the
# pruning policy in MASTER_SPEC, 2 TB gives roughly 12-18 months of headroom
# for a personal collection. Soft-warn surfaces a dashboard alert; hard-stop
# halts new downloads until the user prunes.
LIBRARY_BUDGET_GB: Final[int] = 2_000
LIBRARY_BUDGET_SOFT_WARN_RATIO: Final[float] = 0.80
LIBRARY_BUDGET_HARD_STOP_RATIO: Final[float] = 0.95


# --- Duration tolerance (WORKER_CONTRACTS.md > validation-worker Stage 1) -----
#
# Stage 1 compares the file's actual duration against Spotify's `duration_ms`.
# Asymmetric tolerance, resolved 2026-06-07 after empirical evidence that
# Extended Mixes (the V1 priority target — 5-7 minute DJ versions) were
# being rejected at 100% rate by the symmetric ±5% rule. Spotify reports
# the radio/album duration even when the track has a longer mix variant.
#
#   file SHORTER than expected  → ±5% — short clearly wrong track
#   file LONGER  than expected  → up to N× expected
#                                  (Extended Mix scenario, intentional)
#
# Concrete: Spotify reports 2:30, file is 6:00 → previously rejected, now
# accepted because the EDM Extended Mix convention guarantees this pattern.
# A file shorter than Spotify's duration is virtually always a wrong/clipped
# upload, so the tight ±5% still applies in that direction.
DURATION_TOLERANCE_RATIO: Final[float] = 0.05
DURATION_LONGER_MAX_RATIO: Final[float] = 3.0


# --- Quick-scan window (WORKER_CONTRACTS.md > validation-worker Stage 1) ------
#
# Stage 1's spectral check runs an FFT on the first N seconds of the file
# rather than the entire signal — cheap and sufficient for catching obvious
# transcodes. Stage 2 examines the full file.
QUICK_SCAN_SECONDS: Final[float] = 5.0


# --- Spectral cutoff floor (spek / audiochecker convention) -------------------
#
# Threshold below the peak power at which we stop calling a frequency
# "meaningfully present". Standard audio-QA value: 60 dB below peak. Lowering
# this catches more (smaller) high-frequency content; raising it ignores noise
# floor / dither.
SPECTRAL_THRESHOLD_DB: Final[float] = -60.0


# --- Fake-FLAC heuristic tuning ----------------------------------------------
#
# A declared-FLAC file is flagged fake when BOTH conditions hold:
#   (1) spectral cutoff < FAKE_FLAC_MAX_CUTOFF_HZ (clearly bandlimited)
#   (2) a brickwall-style drop of ≥ FAKE_FLAC_BRICKWALL_DB across a small
#       frequency window straddling the cutoff (characteristic of lossy
#       codecs' transform-domain bandlimiting, NOT of a genuinely lowpass'd
#       master).
# Tuning rationale: 19 kHz is higher than the Stage-1 suspicious threshold so
# Stage 2 can still vindicate borderline cases that Stage 1 flagged. 30 dB is
# the audiochecker default for "sharp transition".
FAKE_FLAC_MAX_CUTOFF_HZ: Final[int] = 19_000
FAKE_FLAC_BRICKWALL_DB: Final[float] = 30.0


# --- Clipping detector tunables ----------------------------------------------
#
# `CLIPPING_MAGNITUDE` is the absolute peak above which a sample is considered
# clipped (1.0 = digital full scale; 0.999 captures both true clipping and
# limiter-induced near-full-scale plateaus). `CLIPPING_SAMPLE_RATIO_THRESHOLD`
# is the fraction of clipped samples that flips `clipped=True`. 0.1% is
# permissive enough not to flag normal masters but tight enough to catch
# brick-wall-limited transcodes.
CLIPPING_MAGNITUDE: Final[float] = 0.999
CLIPPING_SAMPLE_RATIO_THRESHOLD: Final[float] = 0.001


# --- MP3 bitrate floor (Scoring + Validation alignment) ----------------------
#
# Scoring (Chain 7) pre-rejects 128/160/192/224/256 kbps non-FLAC candidates.
# Validation cross-checks that anything making it to Stage 1 actually meets
# the floor — if a candidate was tagged 320 in slskd metadata but the file's
# real bitrate is 192, we flag it (slskd uploader misreport / fake).
# Floor raised 2026-06-07 from 256 → 320 (DJ-grade requirement; 256 has
# audible artefacts on a full PA).
MIN_ACCEPTED_MP3_BITRATE_KBPS: Final[int] = 320


# --- Bitrate tolerance --------------------------------------------------------
#
# Bitrates as reported by mutagen are exact for CBR but ABR/VBR streams report
# an average that fluctuates by a few kbps either way. Tolerate ±32 kbps when
# comparing the file's reported bitrate against tier boundaries.
BITRATE_TOLERANCE_KBPS: Final[int] = 32


__all__ = [
    "BITRATE_TOLERANCE_KBPS",
    "CLIPPING_MAGNITUDE",
    "CLIPPING_SAMPLE_RATIO_THRESHOLD",
    "DURATION_LONGER_MAX_RATIO",
    "DURATION_TOLERANCE_RATIO",
    "FAKE_FLAC_BRICKWALL_DB",
    "FAKE_FLAC_MAX_CUTOFF_HZ",
    "FLAC_SUSPICIOUS_CUTOFF_HZ",
    "LIBRARY_BUDGET_GB",
    "LIBRARY_BUDGET_HARD_STOP_RATIO",
    "LIBRARY_BUDGET_SOFT_WARN_RATIO",
    "MIN_ACCEPTED_MP3_BITRATE_KBPS",
    "MP3_320_SUSPICIOUS_CUTOFF_HZ",
    "QUICK_SCAN_SECONDS",
    "SPECTRAL_THRESHOLD_DB",
]
