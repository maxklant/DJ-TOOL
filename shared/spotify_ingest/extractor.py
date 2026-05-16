"""Pure functions that extract `track.discovered`-shaped fields from raw
Spotify API objects. Deterministic — same input always produces the same
output (success criterion: re-import emits zero events).

Normalization is explicitly out of scope for Chain 4: the extractor preserves
raw artist/title casing and punctuation. Normalization runs in Chain 5.
"""
from __future__ import annotations

from typing import Optional, TypedDict


class ExtractedTrack(TypedDict):
    """The raw fields the spotify-worker writes into the `tracks` table and
    surfaces on `track.discovered` events. Field-for-field aligned with both
    the SQLAlchemy `Track` model and the `TrackDiscovered` event.
    """

    artist: str
    title: str
    duration_ms: int
    spotify_uri: str
    isrc: Optional[str]


def extract_track(raw: dict) -> Optional[ExtractedTrack]:
    """Pull the track fields we care about from a Spotify playlist-item entry.

    `raw` is one element of `playlist['tracks']['items']`. The shape we accept:

        {"track": {<track-object>}, "is_local": false, ...}

    Returns None for entries that should be skipped (local files, podcasts,
    deleted/unavailable items). Multi-artist tracks join all artist names with
    `", "` per the success criterion.
    """
    if raw is None:
        return None

    track = raw.get("track")
    if track is None:
        # Removed / unavailable items appear as {"track": null}.
        return None

    if raw.get("is_local") is True or track.get("is_local") is True:
        # Local-file imports have no usable Spotify URI / ISRC.
        return None

    if track.get("type") not in (None, "track"):
        # Episodes / podcasts surface in playlists too — skip non-music.
        return None

    artists = track.get("artists") or []
    artist_names = [a.get("name") for a in artists if a and a.get("name")]
    if not artist_names:
        return None

    title = track.get("name")
    duration_ms = track.get("duration_ms")
    uri = track.get("uri")
    if not title or duration_ms is None or not uri:
        return None

    isrc = None
    external_ids = track.get("external_ids") or {}
    raw_isrc = external_ids.get("isrc")
    if isinstance(raw_isrc, str) and raw_isrc.strip():
        isrc = raw_isrc.strip()

    return ExtractedTrack(
        artist=", ".join(artist_names),
        title=title,
        duration_ms=int(duration_ms),
        spotify_uri=uri,
        isrc=isrc,
    )


def extract_tracks(items: list[dict]) -> list[ExtractedTrack]:
    """Apply `extract_track` to every item, filtering out skipped entries."""
    out: list[ExtractedTrack] = []
    for raw in items:
        extracted = extract_track(raw)
        if extracted is not None:
            out.append(extracted)
    return out
