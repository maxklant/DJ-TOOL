"""Embed BPM + key tags into the audio file via mutagen.

FLAC stores Vorbis comments (`BPM`, `INITIALKEY`). MP3 uses ID3v2 frames
(`TBPM`, `TKEY`). Other codecs fall through to the FLAC/Vorbis path if
mutagen recognizes them (Ogg Vorbis, Opus) — otherwise we log and skip.

`read_existing_tags(path)` returns whatever BPM/key are already on the file,
used by the worker's replay short-circuit so we don't re-run librosa on a
file that already has the tags embedded.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

logger = logging.getLogger("metadata-worker.tag_writer")


@dataclass(frozen=True)
class ExistingTags:
    """What we already see on disk. None for missing fields."""

    bpm: Optional[float]
    camelot_key: Optional[str]


def embed_metadata(
    path: Path,
    *,
    bpm: float,
    camelot_key: str,
) -> None:
    """Write BPM + Camelot key tags into `path`.

    Dispatches on file extension. Raises ValueError for unsupported codecs
    rather than silently failing.
    """
    ext = path.suffix.lower().lstrip(".")
    if ext == "flac":
        _embed_flac(path, bpm=bpm, camelot_key=camelot_key)
    elif ext == "mp3":
        _embed_mp3(path, bpm=bpm, camelot_key=camelot_key)
    elif ext in {"ogg", "opus", "wav"}:
        # ogg/opus carry Vorbis comments; mutagen's FLAC API doesn't work
        # but the generic File loader does. WAV: mutagen supports BWF/INFO
        # chunks but no canonical "BPM" tag — for V1 we skip silently.
        _embed_generic(path, bpm=bpm, camelot_key=camelot_key)
    else:
        raise ValueError(f"unsupported codec for metadata embedding: {ext}")


def read_existing_tags(path: Path) -> ExistingTags:
    """Read BPM + key from the file, if present. None on either side means
    we never embedded that field. Used by the worker's replay check."""
    from mutagen import File as MutagenFile  # type: ignore[import-not-found]

    try:
        info = MutagenFile(path)
    except Exception as exc:
        logger.warning(
            "tag_read_failed",
            extra={"path": str(path), "error": str(exc)},
        )
        return ExistingTags(bpm=None, camelot_key=None)

    if info is None:
        return ExistingTags(bpm=None, camelot_key=None)

    bpm = _parse_bpm(_extract_first(info, ("BPM", "TBPM", "bpm")))
    camelot = _extract_first(info, ("INITIALKEY", "TKEY", "initialkey"))
    return ExistingTags(bpm=bpm, camelot_key=camelot)


# ---------------------------------------------------------------- per-codec

def _embed_flac(path: Path, *, bpm: float, camelot_key: str) -> None:
    from mutagen.flac import FLAC  # type: ignore[import-not-found]

    audio = FLAC(path)
    audio["BPM"] = f"{bpm:.1f}"
    audio["INITIALKEY"] = camelot_key
    audio.save()


def _embed_mp3(path: Path, *, bpm: float, camelot_key: str) -> None:
    from mutagen.id3 import TBPM, TKEY  # type: ignore[import-not-found]
    from mutagen.mp3 import MP3  # type: ignore[import-not-found]

    audio = MP3(path)
    if audio.tags is None:
        audio.add_tags()
    audio.tags.add(TBPM(encoding=3, text=f"{bpm:.1f}"))
    audio.tags.add(TKEY(encoding=3, text=camelot_key))
    audio.save()


def _embed_generic(path: Path, *, bpm: float, camelot_key: str) -> None:
    """Generic Vorbis-comment path for OGG/Opus. WAV: skip silently."""
    if path.suffix.lower() == ".wav":
        logger.info(
            "tag_skip_wav",
            extra={"path": str(path)},
        )
        return
    from mutagen import File as MutagenFile  # type: ignore[import-not-found]

    audio = MutagenFile(path)
    if audio is None:
        raise ValueError(f"mutagen could not load {path}")
    audio["BPM"] = f"{bpm:.1f}"
    audio["INITIALKEY"] = camelot_key
    audio.save()


# ---------------------------------------------------------------- helpers

def _extract_first(info, keys: tuple[str, ...]) -> Optional[str]:
    """Return the first present tag among `keys`. Tags can be lists of str
    (Vorbis) or ID3 frame objects with `.text`. Normalize to a single str."""
    for key in keys:
        try:
            val = info[key]
        except (KeyError, TypeError):
            continue
        if val is None:
            continue
        # Vorbis-style: list[str]
        if isinstance(val, list):
            if not val:
                continue
            return str(val[0])
        # ID3 frame: TBPM, TKEY both expose .text (list[str])
        text = getattr(val, "text", None)
        if isinstance(text, list) and text:
            return str(text[0])
        return str(val)
    return None


def _parse_bpm(raw: Optional[str]) -> Optional[float]:
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


__all__ = [
    "ExistingTags",
    "embed_metadata",
    "read_existing_tags",
]
