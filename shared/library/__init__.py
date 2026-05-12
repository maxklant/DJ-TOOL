"""Shared library-management helpers.

Currently exposes archive routing for the alternates-cleanup policy. Promoted
in Chain 9 from `services/download-worker/app/archive.py` so the
fingerprint-worker (and any future dedup decision-maker) can reuse the same
implementation without cross-service imports.
"""
from shared.library.archive import (
    DEFAULT_RETENTION_DAYS,
    move_to_archive,
    schedule_archive,
)

__all__ = [
    "DEFAULT_RETENTION_DAYS",
    "move_to_archive",
    "schedule_archive",
]
