"""Production AudioReader + Fingerprinter implementations.

Bridges the pure `shared.validation` library to real audio files via
mutagen (metadata) and soundfile (samples). Chromaprint generation shells
out to the `fpcalc` binary.

The reader is split from the shared library on purpose — `shared.validation`
operates on numpy arrays and a Protocol so its tests stay free of mutagen
and libsndfile bindings. This module is where the IO actually happens.
"""
from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Optional

import numpy as np

from shared.validation.models import AudioMetadata

logger = logging.getLogger("validation-worker.audio_io")


# Default fpcalc invocation. `-raw` returns the raw uncompressed fingerprint
# integer array; `-json` would give structured JSON but we only need the
# hash string. Truncating to 20s keeps the Chromaprint call fast for long
# tracks (default behavior of fpcalc).
_FPCALC_TIMEOUT_S = 30.0


class MutagenSoundfileReader:
    """Production AudioReader.

    `read_metadata` uses mutagen (codec-agnostic, no decode pass needed).
    `load_samples` uses soundfile (libsndfile) for FLAC/WAV and falls back
    to a stub for codecs libsndfile can't read (MP3, AAC) — those need
    ffmpeg-based decoding, deferred to a follow-up. For Chain 8 the
    validation worker only sees FLAC/WAV in practice because slskd
    downloads usually arrive in those codecs.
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
    """Production Fingerprinter that shells out to `fpcalc`.

    Returns the canonical Chromaprint hash string. Raises `RuntimeError` if
    fpcalc isn't installed or fails — the validation worker turns that into
    a `fingerprint_failed` reason on the Stage 2 result and continues.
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
