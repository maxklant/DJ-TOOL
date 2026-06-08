"""Spotify audio-features → DJ-format conversion.

Spotify's audio-features endpoint returns `tempo` (BPM, float), `key` (pitch
class 0–11), and `mode` (0=minor, 1=major). DJs work in Camelot notation
(`8A` = A minor, `8B` = C major, etc.) where adjacent numbers + same letter
are harmonic-compatible. This module converts Spotify's encoding to Camelot.

Why this exists separate from `metadata-worker/app/key.py`: the metadata
worker runs librosa on exported audio (slow, cold-lane) and has its own
copy of the Camelot table. Spotify ingestion runs in the API container on
the hot path with no librosa dependency. Duplicating ~25 lines of static
mapping is cheaper than forcing the API to depend on metadata-worker.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Optional, Sequence

logger = logging.getLogger("shared.spotify_ingest.audio_features")

if TYPE_CHECKING:
    from db.models import Track
    from shared.spotify_ingest.spotify_client import SpotifyClient


# Spotify pitch-class ordering matches PCP: 0=C, 1=C#/Db, 2=D, …, 11=B.
_PITCH_INDEX_TO_CAMELOT_MAJOR: list[str] = [
    "8B",   # 0 = C
    "3B",   # 1 = C#/Db
    "10B",  # 2 = D
    "5B",   # 3 = D#/Eb
    "12B",  # 4 = E
    "7B",   # 5 = F
    "2B",   # 6 = F#/Gb
    "9B",   # 7 = G
    "4B",   # 8 = G#/Ab
    "11B",  # 9 = A
    "6B",   # 10 = A#/Bb
    "1B",   # 11 = B
]

_PITCH_INDEX_TO_CAMELOT_MINOR: list[str] = [
    "5A",   # 0 = C minor
    "12A",  # 1 = C# minor
    "7A",   # 2 = D minor
    "2A",   # 3 = D# minor (Eb minor)
    "9A",   # 4 = E minor
    "4A",   # 5 = F minor
    "11A",  # 6 = F# minor
    "6A",   # 7 = G minor
    "1A",   # 8 = G# minor
    "8A",   # 9 = A minor
    "3A",   # 10 = A# minor (Bb minor)
    "10A",  # 11 = B minor
]


def spotify_to_camelot(key: int, mode: int) -> Optional[str]:
    """Convert Spotify's (key, mode) encoding to Camelot.

    `key`: integer 0–11 (PCP order), or -1 when Spotify couldn't detect.
    `mode`: 0 = minor, 1 = major.

    Returns the Camelot string (e.g. "8A") or None when the inputs are
    out-of-range (Spotify returns key=-1 for ambient/atonal tracks).
    """
    if key is None or key < 0 or key > 11:
        return None
    if mode == 1:
        return _PITCH_INDEX_TO_CAMELOT_MAJOR[key]
    if mode == 0:
        return _PITCH_INDEX_TO_CAMELOT_MINOR[key]
    return None


def normalize_bpm(tempo: Optional[float]) -> Optional[float]:
    """Clamp Spotify's tempo to a believable range.

    Spotify occasionally returns tempo=0 (detection failure) or wild values
    (>250) for noisy tracks. We accept anything in [40, 250] BPM verbatim —
    that's the full range of human-danceable music. Out-of-range values
    return None so the column stays NULL until librosa overwrites.

    We deliberately do NOT auto-double low BPMs here: Spotify's half-time
    detection on EDM (e.g. reporting 64 BPM for a 128 BPM tech-house track)
    is real but inconsistent, and a blind doubling would also corrupt
    legitimately 60-bpm tracks (downtempo, ambient). The metadata-worker's
    librosa pass is the place to fix that — it has access to the audio file
    and can cross-check.
    """
    if tempo is None:
        return None
    if not (40.0 <= float(tempo) <= 250.0):
        return None
    return round(float(tempo), 1)


def extract_track_id_from_uri(spotify_uri: str) -> Optional[str]:
    """Pull the bare 22-char track id out of a `spotify:track:<id>` URI.

    Returns None if the URI is malformed (so the batch fetch can skip it
    without crashing the whole ingest).
    """
    if not spotify_uri:
        return None
    prefix = "spotify:track:"
    if spotify_uri.startswith(prefix):
        return spotify_uri[len(prefix):]
    # Some test fixtures use bare ids; accept them too.
    if len(spotify_uri) == 22 and spotify_uri.isalnum():
        return spotify_uri
    return None


async def enrich_tracks_with_audio_features(
    *,
    spotify: "SpotifyClient",
    tracks: Sequence["Track"],
) -> dict[str, int]:
    """Populate `bpm` + `camelot_key` on each track row from Spotify's
    Audio Features endpoint.

    Mutates the ORM rows in place; the caller commits the session. Used by
    both the ingest hot path (new tracks only) and the backfill endpoint
    (all existing tracks for a playlist).

    Returns a summary dict: `{requested, received, populated}`. Best-effort:
    any Spotify error logs + returns a zero-populated summary rather than
    raising — BPM/key is enrichment, not critical-path data.
    """
    from shared.spotify_ingest.spotify_client import SpotifyAPIError

    id_to_track: dict[str, "Track"] = {}
    for track_row in tracks:
        sid = extract_track_id_from_uri(track_row.spotify_uri)
        if sid:
            id_to_track[sid] = track_row
    if not id_to_track:
        return {"requested": 0, "received": 0, "populated": 0}

    try:
        features = await spotify.get_audio_features_batch(list(id_to_track.keys()))
    except SpotifyAPIError as exc:
        logger.warning(
            "audio_features_skipped",
            extra={"reason": "spotify_api_error", "err": str(exc)},
        )
        return {"requested": len(id_to_track), "received": 0, "populated": 0}

    populated = 0
    for sid, feat in features.items():
        track_row = id_to_track.get(sid)
        if track_row is None:
            continue
        bpm = normalize_bpm(feat.get("tempo"))
        key = spotify_to_camelot(feat.get("key"), feat.get("mode"))
        if bpm is not None:
            track_row.bpm = bpm
        if key is not None:
            track_row.camelot_key = key
        if bpm is not None or key is not None:
            populated += 1
    logger.info(
        "audio_features_populated",
        extra={
            "requested": len(id_to_track),
            "received": len(features),
            "populated": populated,
        },
    )
    return {
        "requested": len(id_to_track),
        "received": len(features),
        "populated": populated,
    }


__all__ = [
    "enrich_tracks_with_audio_features",
    "extract_track_id_from_uri",
    "normalize_bpm",
    "spotify_to_camelot",
]
