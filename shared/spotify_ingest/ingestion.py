"""Playlist ingestion orchestrator.

Pulls a playlist from Spotify, computes its checksum, and emits
`playlist.imported` + per-new-track `track.discovered` events. Re-importing
an unchanged playlist (matching checksum) emits zero events.

Per-track delta semantics: on a changed snapshot, only `spotify_uri`s not
already present in this playlist's `tracks` rows produce new track records
and `track.discovered` events. Tracks that disappeared from the Spotify
playlist are not removed (no `removed_at` column in V1 schema).
"""
from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.spotify_ingest.audio_features import enrich_tracks_with_audio_features
from shared.spotify_ingest.checksum import checksum_from_snapshot, checksum_from_uris
from shared.spotify_ingest.extractor import ExtractedTrack, extract_tracks
from shared.spotify_ingest.spotify_client import (
    PlaylistTooLarge,
    SpotifyAPIError,
    SpotifyClient,
)
from db.enums import TrackStatus
from db.models import Playlist, Track
from db.repositories.playlists import PlaylistRepository
from db.repositories.tracks import TrackRepository
from shared.queue.events import PlaylistImported, TrackDiscovered
from shared.queue.publisher import EventPublisher

logger = logging.getLogger("spotify-worker.ingestion")

EMITTER = "spotify-worker"

# Resolved 2026-05-10 in open-questions.md.
MAX_PLAYLIST_TRACKS = 2_500

# Spotify accepts both "spotify:playlist:<id>" URIs and bare 22-char base62
# IDs. The HTTP API expects the bare id; this regex extracts it from any
# user-supplied form (URI, share URL, or already-bare id).
_SPOTIFY_ID_RE = re.compile(r"(?:spotify:playlist:|playlist/)?([A-Za-z0-9]{22})")


def parse_playlist_id(user_input: str) -> str:
    """Accept any of: bare id, `spotify:playlist:<id>`, or open.spotify.com/playlist/<id>."""
    match = _SPOTIFY_ID_RE.search(user_input.strip())
    if not match:
        raise ValueError(f"could not parse spotify playlist id from {user_input!r}")
    return match.group(1)


@dataclass
class IngestionResult:
    """What happened during a single ingestion run."""

    playlist_id: uuid.UUID
    spotify_id: str
    name: str
    track_count: int  # tracks currently in the playlist (post-extraction)
    new_track_count: int  # tracks freshly inserted this run
    snapshot_changed: bool  # False == zero events emitted

    @property
    def emitted_events(self) -> int:
        if not self.snapshot_changed:
            return 0
        # one playlist.imported + one track.discovered per new track
        return 1 + self.new_track_count


class PlaylistIngestionService:
    """Orchestrates a single playlist sync. Stateless across calls."""

    def __init__(
        self,
        *,
        spotify: SpotifyClient,
        publisher: EventPublisher,
        max_tracks: int = MAX_PLAYLIST_TRACKS,
        now=lambda: datetime.now(timezone.utc),
    ) -> None:
        self.spotify = spotify
        self.publisher = publisher
        self.max_tracks = max_tracks
        self._now = now

    async def import_playlist(
        self,
        spotify_playlist_id: str,
        *,
        session: AsyncSession,
    ) -> IngestionResult:
        """Fetch, delta-check, persist, and emit events for one playlist.

        The caller owns the session lifecycle (commit/rollback). On any
        exception this method does not commit; the caller's session_scope()
        will roll back.
        """
        playlist_id = parse_playlist_id(spotify_playlist_id)
        playlist_meta = await self.spotify.get_playlist(playlist_id)
        snapshot_id = playlist_meta.get("snapshot_id")
        playlist_name = playlist_meta.get("name") or playlist_id

        playlist_repo = PlaylistRepository(session)
        existing = await playlist_repo.get_by_spotify_id(playlist_id)

        # Cheap check: if snapshot_id alone is enough to confirm no change, skip
        # the paginated tracks fetch entirely. This is the dominant case for
        # re-imports and the path the success-criterion zero-events test exercises.
        snapshot_checksum = checksum_from_snapshot(snapshot_id)
        if existing is not None and snapshot_checksum is not None and existing.checksum == snapshot_checksum:
            logger.info(
                "playlist_unchanged",
                extra={
                    "spotify_id": playlist_id,
                    "checksum": snapshot_checksum,
                    "track_count": playlist_meta.get("tracks", {}).get("total", 0),
                },
            )
            return IngestionResult(
                playlist_id=existing.id,
                spotify_id=playlist_id,
                name=existing.name,
                track_count=playlist_meta.get("tracks", {}).get("total", 0),
                new_track_count=0,
                snapshot_changed=False,
            )

        # Paginate. Cap-enforced inside the client.
        try:
            raw_items = await self.spotify.fetch_all_playlist_tracks(
                playlist_id, max_tracks=self.max_tracks
            )
        except PlaylistTooLarge:
            logger.error(
                "playlist_too_large",
                extra={"spotify_id": playlist_id, "max_tracks": self.max_tracks},
            )
            raise

        extracted = extract_tracks(raw_items)

        # Compute checksum. Prefer Spotify's snapshot_id; fall back to a hash
        # of the ordered uri list when the meta object lacks it (mock tests).
        checksum = snapshot_checksum or checksum_from_uris(t["spotify_uri"] for t in extracted)

        # Second-chance unchanged-check: if we had to fall back to the uri-hash,
        # the caller might still match an existing run.
        if existing is not None and existing.checksum == checksum:
            logger.info(
                "playlist_unchanged_post_fetch",
                extra={"spotify_id": playlist_id, "checksum": checksum},
            )
            return IngestionResult(
                playlist_id=existing.id,
                spotify_id=playlist_id,
                name=existing.name,
                track_count=len(extracted),
                new_track_count=0,
                snapshot_changed=False,
            )

        # Upsert the playlist row. Update checksum + name on existing rows.
        if existing is None:
            playlist_row = await playlist_repo.create(
                spotify_id=playlist_id,
                name=playlist_name,
                checksum=checksum,
            )
        else:
            playlist_row = existing
            playlist_row.name = playlist_name
            await playlist_repo.update_checksum(playlist_row.id, checksum)

        # Per-track delta: insert only tracks whose spotify_uri isn't already
        # in this playlist. Existing rows keep their per-track state.
        existing_uris = await _existing_spotify_uris(session, playlist_row.id)

        new_tracks: list[tuple[Track, ExtractedTrack]] = []
        track_repo = TrackRepository(session)
        for ext in extracted:
            if ext["spotify_uri"] in existing_uris:
                continue
            track_row = await track_repo.create(
                playlist_id=playlist_row.id,
                artist=ext["artist"],
                title=ext["title"],
                duration_ms=ext["duration_ms"],
                spotify_uri=ext["spotify_uri"],
                isrc=ext["isrc"],
                status=TrackStatus.DISCOVERED,
            )
            new_tracks.append((track_row, ext))

        # Best-effort BPM/Camelot enrichment from Spotify Audio Features.
        # Runs once per ingest, batched 100 IDs/call. Skipped silently if the
        # API errors — librosa will overwrite later anyway.
        if new_tracks:
            await enrich_tracks_with_audio_features(
                spotify=self.spotify,
                tracks=[t for t, _ in new_tracks],
            )

        # Emit events. Order: playlist.imported first so consumers can correlate
        # per-track events to the parent playlist if needed.
        now = self._now()
        await self.publisher.publish(
            PlaylistImported(
                event_id=uuid.uuid4(),
                emitted_at=now,
                emitter=EMITTER,
                lane="hot",
                playlist_id=playlist_row.id,
                spotify_id=playlist_id,
                name=playlist_name,
                track_count=len(extracted),
                imported_at=now,
            )
        )
        for track_row, _ext in new_tracks:
            await self.publisher.publish(
                TrackDiscovered(
                    event_id=uuid.uuid4(),
                    emitted_at=self._now(),
                    emitter=EMITTER,
                    lane="hot",
                    track_id=track_row.id,
                    playlist_id=playlist_row.id,
                    artist=track_row.artist,
                    title=track_row.title,
                    duration_ms=track_row.duration_ms,
                    spotify_uri=track_row.spotify_uri,
                    isrc=track_row.isrc,
                )
            )

        logger.info(
            "playlist_imported",
            extra={
                "spotify_id": playlist_id,
                "playlist_id": str(playlist_row.id),
                "track_count": len(extracted),
                "new_track_count": len(new_tracks),
                "checksum": checksum,
            },
        )

        return IngestionResult(
            playlist_id=playlist_row.id,
            spotify_id=playlist_id,
            name=playlist_name,
            track_count=len(extracted),
            new_track_count=len(new_tracks),
            snapshot_changed=True,
        )


async def _existing_spotify_uris(
    session: AsyncSession, playlist_id: uuid.UUID
) -> set[str]:
    result = await session.execute(
        select(Track.spotify_uri).where(Track.playlist_id == playlist_id)
    )
    return {row[0] for row in result.all()}
