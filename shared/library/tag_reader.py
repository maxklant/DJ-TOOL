"""Read BPM + Camelot key from an audio file's tags.

This is the read-only counterpart of `services/metadata-worker/app/tag_writer.py`
that lives in shared/ so non-worker services (e.g. the API's backfill
endpoint) can recover already-written tags without depending on the
metadata-worker module tree.

The format-specific keys mirror tag_writer:
  * FLAC / Vorbis comments: `BPM`, `INITIALKEY`
  * MP3 / ID3v2:            `TBPM`, `TKEY`
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

logger = logging.getLogger("shared.library.tag_reader")


@dataclass(frozen=True)
class ExistingTags:
    bpm: Optional[float]
    camelot_key: Optional[str]


def read_existing_tags(path: Path) -> ExistingTags:
    """Open the file with mutagen and pull whichever BPM/key fields exist.

    Returns ExistingTags(None, None) on read error or missing tags rather
    than raising — backfill is best-effort.
    """
    try:
        from mutagen import File as MutagenFile  # type: ignore[import-not-found]
    except ImportError:
        logger.warning("mutagen_not_installed")
        return ExistingTags(bpm=None, camelot_key=None)

    try:
        info = MutagenFile(path)
    except Exception as exc:
        logger.warning(
            "tag_read_failed", extra={"path": str(path), "err": str(exc)}
        )
        return ExistingTags(bpm=None, camelot_key=None)

    if info is None:
        return ExistingTags(bpm=None, camelot_key=None)

    bpm = _parse_bpm(_extract_first(info, ("BPM", "TBPM", "bpm")))
    camelot = _extract_first(info, ("INITIALKEY", "TKEY", "initialkey"))
    if camelot is not None:
        camelot = str(camelot).strip() or None
    return ExistingTags(bpm=bpm, camelot_key=camelot)


def _extract_first(info, keys: tuple[str, ...]) -> Optional[str]:
    for k in keys:
        try:
            v = info.get(k)
        except Exception:
            continue
        if v is None:
            continue
        if isinstance(v, list) and v:
            v = v[0]
        # mutagen ID3 frame: has .text attribute
        if hasattr(v, "text"):
            t = v.text
            v = t[0] if isinstance(t, list) and t else t
        s = str(v).strip()
        if s:
            return s
    return None


def _parse_bpm(raw: Optional[str]) -> Optional[float]:
    if raw is None:
        return None
    try:
        return round(float(raw), 1)
    except (TypeError, ValueError):
        return None


__all__ = ["ExistingTags", "read_existing_tags"]
