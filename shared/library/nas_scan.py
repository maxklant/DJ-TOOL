"""Read-only scan of the NAS music library (Chain 12).

The homelab's sorter files every track as `<genre>/<artist> - <title>.<ext>`
under the NAS `bibliotheek` folder. This module walks that tree, reads the
tags of new or changed files, and computes what the database must change.
It never writes to the library: Rekordbox and the sorter own those files.

Everything here is pure or filesystem-read-only so it can be unit-tested
with a temp directory. The DB side lives in `db/repositories/library.py`;
the loop that ties both together lives in `services/library-scanner/`.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator, Optional

from shared.library.camelot import to_camelot

logger = logging.getLogger("shared.library.nas_scan")

AUDIO_EXTENSIONS = frozenset({".mp3", ".flac", ".wav", ".aif", ".aiff", ".m4a"})
UNKNOWN_GENRE_FOLDER = "Onbekend genre"


@dataclass(frozen=True)
class FileStat:
    rel_path: str          # POSIX-style path relative to the library root
    size_bytes: int
    mtime_ns: int


@dataclass(frozen=True)
class LibraryEntry:
    rel_path: str
    size_bytes: int
    mtime_ns: int
    artist: str
    title: str
    genre: Optional[str]          # genre tag inside the file
    folder_genre: Optional[str]   # top-level folder = the sorter's genre
    bpm: Optional[float]
    camelot_key: Optional[str]
    duration_ms: Optional[int]
    codec: str
    bitrate_kbps: Optional[int]
    sample_rate: Optional[int]


@dataclass(frozen=True)
class SyncPlan:
    to_read: list[FileStat]       # new or changed files: read tags, upsert
    to_mark_missing: list[str]    # rel_paths in the DB that are gone from disk
    unchanged: int


def walk_library(root: Path) -> Iterator[FileStat]:
    """Yield every audio file under `root`. Skips hidden and `_`-prefixed
    folders (sorter bookkeeping) and never follows symlinks."""
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                entries = list(it)
        except OSError as exc:
            logger.warning("scan_dir_failed", extra={"dir": str(current), "err": str(exc)})
            continue
        for e in entries:
            name = e.name
            if name.startswith("."):
                continue
            try:
                if e.is_symlink():
                    continue
                if e.is_dir(follow_symlinks=False):
                    if not name.startswith("_"):
                        stack.append(Path(e.path))
                    continue
                if not e.is_file(follow_symlinks=False):
                    continue
                if os.path.splitext(name)[1].lower() not in AUDIO_EXTENSIONS:
                    continue
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            rel = Path(e.path).relative_to(root).as_posix()
            yield FileStat(rel_path=rel, size_bytes=st.st_size, mtime_ns=st.st_mtime_ns)


def plan_sync(
    existing: dict[str, tuple[int, int, bool]],
    current: Iterable[FileStat],
) -> SyncPlan:
    """Compare the DB index `{rel_path: (size, mtime_ns, is_missing)}` with
    what is on disk. Deterministic: output lists are sorted by rel_path."""
    to_read: list[FileStat] = []
    seen: set[str] = set()
    unchanged = 0
    for f in current:
        seen.add(f.rel_path)
        old = existing.get(f.rel_path)
        if old is None or old[0] != f.size_bytes or old[1] != f.mtime_ns or old[2]:
            to_read.append(f)
        else:
            unchanged += 1
    missing = [p for p, (_s, _m, gone) in existing.items() if p not in seen and not gone]
    return SyncPlan(
        to_read=sorted(to_read, key=lambda f: f.rel_path),
        to_mark_missing=sorted(missing),
        unchanged=unchanged,
    )


def read_entry(root: Path, stat: FileStat) -> LibraryEntry:
    """Read tags + stream info for one file. Never raises: a file mutagen
    can't parse still gets a row (title = file name) so it shows up."""
    path = root / stat.rel_path
    ext = path.suffix.lower()
    codec = {".aif": "aiff"}.get(ext, ext.lstrip("."))
    parts = stat.rel_path.split("/")
    folder_genre = parts[0] if len(parts) > 1 else None

    artist = title = ""
    genre = key_raw = bpm_raw = None
    duration_ms = bitrate = sample_rate = None
    try:
        from mutagen import File as MutagenFile  # type: ignore[import-not-found]

        audio = MutagenFile(path)
    except Exception as exc:  # unreadable or unsupported: keep the row anyway
        logger.warning("tag_read_failed", extra={"path": stat.rel_path, "err": str(exc)})
        audio = None

    if audio is not None:
        info = getattr(audio, "info", None)
        length = getattr(info, "length", None)
        duration_ms = int(round(length * 1000)) if length else None
        br = getattr(info, "bitrate", None)
        bitrate = int(br // 1000) if br else None
        sr = getattr(info, "sample_rate", None)
        sample_rate = int(sr) if sr else None
        tags = audio.tags
        if tags is not None:
            artist = _all_values(tags, ("TPE1", "artist", "ARTIST", "\xa9ART"))
            title = _first_value(tags, ("TIT2", "title", "TITLE", "\xa9nam")) or ""
            genre = _first_value(tags, ("TCON", "genre", "GENRE", "\xa9gen"))
            bpm_raw = _first_value(tags, ("TBPM", "bpm", "BPM", "tmpo"))
            key_raw = _first_value(
                tags,
                ("TKEY", "initialkey", "INITIALKEY", "key", "KEY",
                 "----:com.apple.iTunes:initialkey"),
            )

    if not title:
        title = path.stem
    return LibraryEntry(
        rel_path=stat.rel_path,
        size_bytes=stat.size_bytes,
        mtime_ns=stat.mtime_ns,
        artist=artist,
        title=title,
        genre=genre,
        folder_genre=folder_genre,
        bpm=_parse_bpm(bpm_raw),
        camelot_key=to_camelot(key_raw),
        duration_ms=duration_ms,
        codec=codec,
        bitrate_kbps=bitrate,
        sample_rate=sample_rate,
    )


def _values(tags, key: str) -> list[str]:
    try:
        if key not in tags:
            return []
        v = tags[key]
    except Exception:
        return []
    v = getattr(v, "text", v)
    items = v if isinstance(v, (list, tuple)) else [v]
    out = []
    for item in items:
        if isinstance(item, bytes):  # MP4 freeform atoms
            item = item.decode("utf-8", "replace")
        s = str(item).strip()
        if s:
            out.append(s)
    return out


def _first_value(tags, keys: tuple[str, ...]) -> Optional[str]:
    for k in keys:
        vals = _values(tags, k)
        if vals:
            return vals[0]
    return None


def _all_values(tags, keys: tuple[str, ...]) -> str:
    """Several artists in one tag are joined with ', ' (same as the sorter)."""
    for k in keys:
        vals = _values(tags, k)
        if vals:
            return ", ".join(vals)
    return ""


def _parse_bpm(raw: Optional[str]) -> Optional[float]:
    if raw is None:
        return None
    try:
        b = float(str(raw).replace(",", "."))
    except (TypeError, ValueError):
        return None
    return round(b, 1) if 40 <= b <= 250 else None


__all__ = [
    "AUDIO_EXTENSIONS",
    "FileStat",
    "LibraryEntry",
    "SyncPlan",
    "UNKNOWN_GENRE_FOLDER",
    "plan_sync",
    "read_entry",
    "walk_library",
]
