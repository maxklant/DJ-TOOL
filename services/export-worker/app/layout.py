"""Filesystem layout for the Rekordbox export tree.

V1 layout: `<EXPORT_PATH>/<safe-artist>/<safe-artist> - <safe-title>.<ext>`.
Single-artist-per-folder is the convention rekordbox expects and matches
how most DJs browse their library. Future V2 may add genre folders or a
configurable template.

`safe_name(text)` strips characters that are illegal on Windows / NTFS so
the export tree is portable across hosts (Windows host + WSL backend).
"""
from __future__ import annotations

import re
from pathlib import Path


# Windows reserved characters + control characters. Replace with `_` to keep
# a 1:1 mapping back to the original (lossy but deterministic).
_ILLEGAL_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

# Trim trailing dots/spaces — also illegal on Windows.
_TRAILING_BAD = re.compile(r'[. ]+$')


def safe_name(text: str) -> str:
    """Sanitize `text` for use as a filesystem name on Windows + Linux.

    - Replaces illegal characters with `_`.
    - Collapses runs of whitespace.
    - Strips trailing dots/spaces.
    - Caps the result at 200 characters (NTFS path-length safety).
    """
    cleaned = _ILLEGAL_CHARS.sub("_", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = _TRAILING_BAD.sub("", cleaned)
    return cleaned[:200] if cleaned else "_"


def build_export_path(
    *,
    export_root: Path,
    artist: str,
    title: str,
    source_ext: str,
) -> Path:
    """Return the destination path for a track under EXPORT_PATH.

    `source_ext` is the audio file's extension (with leading dot if present,
    or bare). Output: `<root>/<safe-artist>/<safe-artist> - <safe-title>.<ext>`.
    """
    safe_artist = safe_name(artist)
    safe_title = safe_name(title)
    ext = source_ext.lower().lstrip(".") or "bin"
    folder = export_root / safe_artist
    return folder / f"{safe_artist} - {safe_title}.{ext}"


__all__ = [
    "build_export_path",
    "safe_name",
]
