"""Playlist checksum derivation.

`playlists.checksum` is used for delta detection: same checksum on re-import
means zero events. Spotify's own `snapshot_id` is the canonical value (it
changes on any modification, including reorder). When `snapshot_id` is
absent (offline tests, mocked clients), fall back to a deterministic hash of
the ordered track-uri list.
"""
from __future__ import annotations

import hashlib
from typing import Iterable, Optional


def checksum_from_snapshot(snapshot_id: Optional[str]) -> Optional[str]:
    """Use Spotify's `snapshot_id` directly when available."""
    if isinstance(snapshot_id, str) and snapshot_id.strip():
        return snapshot_id.strip()
    return None


def checksum_from_uris(uris: Iterable[str]) -> str:
    """Deterministic SHA-256 of the ordered track-uri list.

    Order matters — reordering a playlist changes the checksum, matching
    Spotify's snapshot semantics (a reorder creates a new snapshot_id).
    """
    h = hashlib.sha256()
    for uri in uris:
        h.update(uri.encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()
