"""Production `AudioReader` + `Fingerprinter` implementations.

Bridges the pure `shared.validation` library to real audio files via mutagen
(metadata) and soundfile (samples). Chromaprint generation shells out to the
`fpcalc` binary.

The reader is split from the shared/validation/ library on purpose —
`shared.validation` operates on numpy arrays and a Protocol so its tests stay
free of mutagen and libsndfile bindings. This module is where the IO actually
happens.

Both classes satisfy the corresponding Protocols in `shared.validation.models`
structurally; no explicit inheritance is needed.
"""
from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Optional

import numpy as np

from shared.validation.models import AudioMetadata

logger = logging.getLogger("shared.audio_io")


# `fpcalc -rate 11025` matches Chromaprint's recommended downsample for
# similarity comparisons; 30s timeout is generous for files up to 10 min.
_FPCALC_TIMEOUT_S = 30.0


class MutagenSoundfileReader:
    """Production `AudioReader`.

    `read_metadata` uses mutagen (codec-agnostic, no decode pass needed).
    `load_samples` uses soundfile (libsndfile) for FLAC/WAV. Other codecs
    (MP3/AAC) need an ffmpeg-based decoder — deferred from Chain 8. In V1
    slskd downloads are almost always FLAC; an MP3 candidate that reaches
    Stage 1 would fail audio I/O and route through the BaseWorker retry path.
    """

    def read_metadata(self, path: Path) -> AudioMetadata:
        # Lazy import so tests that never use the production reader don't
        # pay the mutagen startup cost (and don't fail if it's not installed).
        from mutagen import File as MutagenFile  # type: ignore[import-not-found]

        info = MutagenFile(path)
        if info is None or info.info is None:
            raise ValueError(f"mutagen could not parse {path}")
        codec = _infer_codec_from_mutagen(info, path)
        bitrate_kbps: Optional[int] = None
        raw_bitrate = getattr(info.info, "bitrate", None)
        if raw_bitrate:
            # mutagen reports bitrate in bps for most formats and in kbps for
            # some. Normalize: anything > 10_000 is bps; otherwise treat as
            # already-kbps.
            bitrate_kbps = int(raw_bitrate / 1000) if raw_bitrate > 10_000 else int(raw_bitrate)

        duration_s = float(getattr(info.info, "length", 0.0) or 0.0)
        sample_rate = int(getattr(info.info, "sample_rate", 0) or 0)
        channels = int(getattr(info.info, "channels", 0) or 0)

        return AudioMetadata(
            codec=codec,
            bitrate_kbps=bitrate_kbps,
            duration_ms=int(round(duration_s * 1000)),
            sample_rate=sample_rate,
            channels=channels,
        )

    def load_samples(
        self, path: Path, *, max_seconds: Optional[float] = None
    ) -> tuple[np.ndarray, int]:
        import soundfile as sf  # type: ignore[import-not-found]

        with sf.SoundFile(str(path)) as f:
            sample_rate = f.samplerate
            if max_seconds is None:
                samples = f.read(dtype="float32", always_2d=False)
            else:
                frames = int(round(max_seconds * sample_rate))
                samples = f.read(frames=frames, dtype="float32", always_2d=False)
        return samples, sample_rate


class FpcalcFingerprinter:
    """Production `Fingerprinter` — shells out to `fpcalc`.

    Returns the canonical Chromaprint hash string (the base64-encoded
    compressed integer array from fpcalc's `FINGERPRINT=` line). Raises
    `RuntimeError` if fpcalc isn't installed or fails — callers decide how
    to surface the failure.
    """

    def __init__(self, fpcalc_binary: str = "fpcalc") -> None:
        self._binary = fpcalc_binary

    def fingerprint(self, path: Path) -> str:
        try:
            proc = subprocess.run(
                [self._binary, "-rate", "11025", str(path)],
                capture_output=True,
                text=True,
                timeout=_FPCALC_TIMEOUT_S,
                check=False,
            )
        except FileNotFoundError as exc:
            raise RuntimeError(f"fpcalc binary not found: {self._binary}") from exc
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"fpcalc timed out on {path}") from exc

        if proc.returncode != 0:
            raise RuntimeError(
                f"fpcalc exit={proc.returncode}: {proc.stderr.strip()}"
            )
        for line in proc.stdout.splitlines():
            if line.startswith("FINGERPRINT="):
                return line[len("FINGERPRINT="):].strip()
        raise RuntimeError(f"fpcalc output missing FINGERPRINT line: {proc.stdout!r}")


# ------------------------------------------------------------------ helpers

# Maps mutagen file-class names → our canonical lowercase codec strings.
# mutagen returns specific classes per format (FLAC, MP3, WAVE, etc.); we
# normalize them. The fallback uses the file extension when mutagen's class
# is the generic File loader.
_MUTAGEN_CODEC_BY_CLASS = {
    "FLAC": "flac",
    "MP3":  "mp3",
    "WAVE": "wav",
    "WAV":  "wav",
    "MP4":  "aac",
    "M4A":  "aac",
    "OggVorbis": "ogg",
    "OggOpus":   "ogg",
}


def _infer_codec_from_mutagen(info, path: Path) -> str:
    class_name = info.__class__.__name__
    if class_name in _MUTAGEN_CODEC_BY_CLASS:
        return _MUTAGEN_CODEC_BY_CLASS[class_name]
    # Fallback: extension. mutagen's generic loader doesn't expose codec.
    ext = path.suffix.lower().lstrip(".")
    if ext in {"flac", "mp3", "wav"}:
        return ext
    if ext in {"m4a", "aac"}:
        return "aac"
    if ext in {"ogg", "opus"}:
        return "ogg"
    return ext or "unknown"


__all__ = [
    "FpcalcFingerprinter",
    "MutagenSoundfileReader",
]
