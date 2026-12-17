"""Wanted tracks (Chain 16): matching and search links.

Max keeps a list of tracks he wants but the pipeline could not get. He
finds and downloads them himself (stores, free-download pages); the files
go to the NAS `inkomend` folder, the homelab sorter files them into the
library, the library-scanner indexes them, and this module decides which
wanted entry a new library track fulfils.

Nothing here downloads, follows or clicks anything: `search_links` only
builds search URLs for Max to open in his own browser.

Pure functions, no I/O.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable, Optional
from urllib.parse import quote_plus
from uuid import UUID

_BRACKETS = re.compile(r"[\(\[]([^\)\]]*)[\)\]]")
_FEAT = re.compile(r"\s*\b(feat\.?|ft\.?|featuring)\s.*$", re.IGNORECASE)
_ARTIST_SPLIT = re.compile(r"\s*(?:,|;|&|\bx\b|\band\b|\bvs\.?|\bwith\b|\bfeat\.?|\bft\.?|\bfeaturing\b)\s*",
                           re.IGNORECASE)
_VERSION_WORDS = ("mix", "edit", "remix", "version", "dub", "vip", "bootleg", "rework", "remaster",
                  "flip", "extended", "instrumental", "acapella", "live", "radio")
_NO_VERSION = {"", "original", "original mix"}


def fold(text: Optional[str]) -> str:
    """Lower case, accents off, `&` → `and`, punctuation → space."""
    s = unicodedata.normalize("NFKD", text or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split())


def _is_version(text: str) -> bool:
    f = fold(text)
    return any(w in f.split() or f.endswith(w) for w in _VERSION_WORDS)


def split_title(title: str) -> tuple[str, str]:
    """`Song (feat. X) [Extended Mix]` and `Song - Extended Mix` both give
    (`song`, `extended mix`). "Original Mix" counts as no version."""
    raw = title or ""
    versions = []
    for g in _BRACKETS.findall(raw):
        if not _FEAT.match(" " + g) and not fold(g).startswith(("feat ", "ft ", "featuring ")):
            versions.append(g)
    base = _BRACKETS.sub(" ", raw)
    if " - " in base:
        head, tail = base.rsplit(" - ", 1)
        if _is_version(tail):
            base, versions = head, [tail, *versions]
    base = _FEAT.sub("", base)
    version = fold(" ".join(versions))
    if version in _NO_VERSION:
        version = ""
    return fold(base), version


def split_artist_from_title(artist: str, title: str) -> tuple[str, str]:
    """Files without an artist tag often carry "Artist - Title" in the
    title. Split that, unless the part after the dash is just a version
    ("Song - Extended Mix")."""
    if fold(artist) or " - " not in (title or ""):
        return artist, title
    head, tail = title.split(" - ", 1)
    if not fold(head) or _is_version(_BRACKETS.sub(" ", tail)):
        return artist, title
    return head.strip(), tail.strip()


def primary_artist(artist: str) -> str:
    parts = [p for p in _ARTIST_SPLIT.split(artist or "") if p and p.strip()]
    return fold(parts[0]) if parts else ""


def match_key(artist: str, title: str) -> str:
    base, version = split_title(title)
    return f"{primary_artist(artist)}|{base}|{version}"


@dataclass(frozen=True)
class _Entry:
    artists: str  # all artists, folded, padded with spaces
    version: str
    track_id: UUID


LibraryIndex = dict[str, list[_Entry]]


def build_index(rows: Iterable[tuple[UUID, str, str]]) -> LibraryIndex:
    """rows: (library_track_id, artist, title), in a stable order."""
    index: LibraryIndex = {}
    for track_id, artist, title in rows:
        artist, title = split_artist_from_title(artist, title)
        base, version = split_title(title)
        if base:
            index.setdefault(base, []).append(_Entry(f" {fold(artist)} ", version, track_id))
    return index


def find_match(artist: str, title: str, index: LibraryIndex) -> Optional[UUID]:
    """First library track with the same base title, the wanted primary
    artist among its artists, and — if the wanted title names a version
    (e.g. Extended Mix) — the same version."""
    artist, title = split_artist_from_title(artist, title)
    base, version = split_title(title)
    who = primary_artist(artist)
    if not base or not who:
        return None
    for e in index.get(base, ()):
        if f" {who} " in e.artists and (not version or e.version == version):
            return e.track_id
    return None


def _drop_feat(title: str) -> str:
    t = _BRACKETS.sub(lambda m: "" if fold(m.group(1)).startswith(("feat ", "ft ", "featuring ")) else m.group(0),
                      title or "")
    return _FEAT.sub("", t)


def search_query(artist: str, title: str) -> str:
    """Primary artist + title without featured artists, as typed in a store's search box."""
    first = _ARTIST_SPLIT.split(artist or "")[0].strip()
    return " ".join(f"{first} {_drop_feat(title)}".split())


_SITES = (
    ("Beatport", "https://www.beatport.com/search?q={q}"),
    ("Traxsource", "https://www.traxsource.com/search?term={q}"),
    ("Bandcamp", "https://bandcamp.com/search?q={q}"),
    ("SoundCloud", "https://soundcloud.com/search?q={q}"),
    ("Hypeddit", "https://www.google.com/search?q=site%3Ahypeddit.com+{q}"),
)


def search_links(artist: str, title: str) -> list[dict[str, str]]:
    q = quote_plus(search_query(artist, title))
    return [{"label": label, "url": url.format(q=q)} for label, url in _SITES]


__all__ = [
    "LibraryIndex", "build_index", "find_match", "fold", "match_key", "primary_artist",
    "search_links", "search_query", "split_artist_from_title", "split_title",
]
