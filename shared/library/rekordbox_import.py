"""Rekordbox XML import (Chain 17).

Reads the file Rekordbox writes with "File → Export Collection in xml
format" and turns every playlist into an ordered list of NAS library
tracks. Rekordbox's own files may live elsewhere (the laptop's music
folder), so a track is matched by its location first (when it already
points at the NAS share) and by artist/title otherwise.

Pure: bytes and rows in, dataclasses out.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Iterable, Optional
from urllib.parse import unquote
from uuid import UUID

from shared.library.wanted import build_index, find_match

# Playlists the DJ tool exported itself (Chain 15); importing them back
# would only duplicate the tool's own sets.
OWN_EXPORT_FOLDER = "DJ-tool sets"
PATH_SEP = " / "


@dataclass(frozen=True)
class RbTrack:
    key: str            # TrackID in the collection
    artist: str
    title: str
    location: str       # decoded file path, forward slashes ("C:/Users/.../x.mp3")
    duration_s: Optional[int] = None


@dataclass
class RbPlaylist:
    path: str           # folder names and playlist name, joined with " / "
    tracks: list[RbTrack] = field(default_factory=list)


class RekordboxXmlError(ValueError):
    pass


def location_to_path(location: str) -> str:
    loc = location or ""
    for prefix in ("file://localhost/", "file:///", "file://"):
        if loc.lower().startswith(prefix):
            loc = loc[len(prefix):]
            break
    path = unquote(loc).replace("\\", "/")
    # "/Users/max/x.mp3" (macOS) keeps its leading slash; "C:/..." has none.
    if location.lower().startswith("file://localhost/") and not (len(path) > 1 and path[1] == ":"):
        path = "/" + path
    return path


def rel_under_root(path: str, root: str) -> Optional[str]:
    """`M:/bibliotheek/House/a.mp3` under root `M:/bibliotheek` → `House/a.mp3`
    (case-insensitive, either slash). None if the path is elsewhere."""
    p = (path or "").replace("\\", "/")
    r = (root or "").replace("\\", "/").rstrip("/") + "/"
    if len(r) > 1 and p.lower().startswith(r.lower()):
        return p[len(r):]
    return None


def parse_rekordbox_xml(data: bytes) -> list[RbPlaylist]:
    head = data[:4096].upper()
    if b"<!DOCTYPE" in head or b"<!ENTITY" in data.upper():
        raise RekordboxXmlError("file contains a DOCTYPE/ENTITY; a Rekordbox export never does")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise RekordboxXmlError(f"not valid XML: {exc}") from exc
    if root.tag != "DJ_PLAYLISTS":
        raise RekordboxXmlError("not a Rekordbox XML export (missing DJ_PLAYLISTS)")

    by_id: dict[str, RbTrack] = {}
    by_location: dict[str, RbTrack] = {}
    coll = root.find("COLLECTION")
    for el in (coll.findall("TRACK") if coll is not None else []):
        key = el.get("TrackID") or ""
        raw_loc = el.get("Location") or ""
        total = el.get("TotalTime")
        t = RbTrack(
            key=key,
            artist=(el.get("Artist") or "").strip(),
            title=(el.get("Name") or "").strip(),
            location=location_to_path(raw_loc),
            duration_s=int(total) if total and total.isdigit() else None,
        )
        if key:
            by_id[key] = t
        if raw_loc:
            by_location[raw_loc] = t

    playlists: list[RbPlaylist] = []

    def walk(node: ET.Element, trail: list[str]) -> None:
        for child in node.findall("NODE"):
            name = (child.get("Name") or "").strip() or "(no name)"
            if child.get("Type") == "0":
                if not trail and name == OWN_EXPORT_FOLDER:
                    continue
                walk(child, [*trail, name])
                continue
            by_location_keys = child.get("KeyType") == "1"
            tracks = []
            for ref in child.findall("TRACK"):
                k = ref.get("Key") or ""
                t = by_location.get(k) if by_location_keys else by_id.get(k)
                if t is not None:
                    tracks.append(t)
            playlists.append(RbPlaylist(path=PATH_SEP.join([*trail, name]), tracks=tracks))

    pl = root.find("PLAYLISTS")
    top = pl.find("NODE") if pl is not None else None
    if top is not None:
        walk(top, [])
    return playlists


class LibraryMatcher:
    """Matches Rekordbox tracks to NAS library rows
    (id, rel_path, artist, title). Location first, then artist/title."""

    def __init__(self, rows: Iterable[tuple[UUID, str, str, str]], root: str):
        rows = list(rows)
        self.root = root
        self.by_path = {rel.lower(): tid for tid, rel, _a, _t in rows}
        self.index = build_index((tid, a, t) for tid, _rel, a, t in rows)

    def match(self, t: RbTrack) -> Optional[UUID]:
        rel = rel_under_root(t.location, self.root)
        if rel is not None:
            hit = self.by_path.get(rel.lower())
            if hit is not None:
                return hit
        return find_match(t.artist, t.title, self.index)


__all__ = [
    "LibraryMatcher", "OWN_EXPORT_FOLDER", "PATH_SEP", "RbPlaylist", "RbTrack", "RekordboxXmlError",
    "location_to_path", "parse_rekordbox_xml", "rel_under_root",
]
