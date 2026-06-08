"""export-worker tunables."""
from __future__ import annotations

from typing import Final


# How long to wait for a fingerprints row to appear before giving up.
# metadata-worker and fingerprint-worker run in parallel on the same input
# event — metadata usually finishes first because librosa is slower than
# fpcalc. The poll window catches the rare race where metadata.enriched
# fires before fingerprint.completed has persisted.
#
# 60 s is generous: at 'normal' gear with one CPU-bound analysis at a time,
# fpcalc + dedup query rarely takes more than 5 s. Beyond 60 s, the more
# likely cause is a stuck fingerprint-worker or DB issue, and routing to
# the BaseWorker retry path (1 h backoff) is the right escalation.
FINGERPRINT_POLL_TIMEOUT_S: Final[float] = 60.0
FINGERPRINT_POLL_INTERVAL_S: Final[float] = 1.0


# `True`: copy file to EXPORT_PATH (origin stays in MUSIC_LIBRARY_PATH).
# `False`: move file (origin is gone after export).
# V1 defaults to copy so the music library remains the canonical store and
# re-exports are cheap. Disk-space-tight setups can flip to move via
# the EXPORT_MOVE env var (not currently exposed).
EXPORT_BY_COPY: Final[bool] = True


# How often the periodic refresher rewrites MISSING.txt for every playlist.
# The event-driven refresh inside `handle()` already keeps a playlist's
# manifest current the moment any of its tracks moves through export. This
# fallback exists for the edge case where ZERO tracks in a playlist ever
# reach `metadata.enriched` (e.g. every candidate gets rejected by scoring
# or every download fails). 60 s keeps the file fresh without hammering the
# DB; raise it to 300 s on tight CPU budgets.
MANIFEST_REFRESH_INTERVAL_S: Final[float] = 60.0


__all__ = [
    "EXPORT_BY_COPY",
    "FINGERPRINT_POLL_INTERVAL_S",
    "FINGERPRINT_POLL_TIMEOUT_S",
    "MANIFEST_REFRESH_INTERVAL_S",
]
