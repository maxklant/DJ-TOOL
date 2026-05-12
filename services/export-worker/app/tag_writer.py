"""Embed final tags into the exported file via mutagen.

metadata-worker already embedded BPM + key. The export-worker additionally
overwrites the canonical metadata fields (artist, title, album) using the
authoritative values from the `tracks` row — slskd filenames are often
loose, so we want the rekordbox/serato view to match what Spotify gave us.

For V1, album is left blank if not derivable (Spotify import doesn't carry
album reliably; future enrichment may fill it). The reader is responsible
for letting DJs override per-track via the dashboard.
"""
from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger("export-worker.tag_writer")


def embed_export_tags(
    path: Path,
    *,
    artist: str,
    title: str,
    album: str = "",
) -> None:
    """Overwrite the artist / title / album tags on `path`.

    Preserves any existing BPM / key tags (BPM and key live in `INITIALKEY`
    for FLAC, `TKEY`/`TBPM` for MP3 — we don't touch them here).
    """
    ext = path.suffix.lower().lstrip(".")
    if ext == "flac":
        _embed_flac(path, artist=artist, title=title, album=album)
    elif ext == "mp3":
        _embed_mp3(path, artist=artist, title=title, album=album)
    elif ext == "wav":
        logger.info("export_tag_skip_wav", extra={"path": str(path)})
    else:
        _embed_generic(path, artist=artist, title=title, album=album)


def _embed_flac(path: Path, *, artist: str, title: str, album: str) -> None:
    from mutagen.flac import FLAC  # type: ignore[import-not-found]

    audio = FLAC(path)
    audio["ARTIST"] = artist
    audio["TITLE"] = title
    if album:
        audio["ALBUM"] = album
    audio.save()


def _embed_mp3(path: Path, *, artist: str, title: str, album: str) -> None:
    from mutagen.id3 import TALB, TIT2, TPE1  # type: ignore[import-not-found]
    from mutagen.mp3 import MP3  # type: ignore[import-not-found]

    audio = MP3(path)
    if audio.tags is None:
        audio.add_tags()
    audio.tags.add(TPE1(encoding=3, text=artist))
    audio.tags.add(TIT2(encoding=3, text=title))
    if album:
        audio.tags.add(TALB(encoding=3, text=album))
    audio.save()


def _embed_generic(path: Path, *, artist: str, title: str, album: str) -> None:
    """Vorbis-comment path (Ogg/Opus). Skip on truly unknown formats."""
    from mutagen import File as MutagenFile  # type: ignore[import-not-found]

    audio = MutagenFile(path)
    if audio is None:
        logger.warning("export_tag_unsupported", extra={"path": str(path)})
        return
    audio["ARTIST"] = artist
    audio["TITLE"] = title
    if album:
        audio["ALBUM"] = album
    audio.save()


__all__ = [
    "embed_export_tags",
]
