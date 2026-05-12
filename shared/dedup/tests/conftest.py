"""Shared fixtures for the dedup library tests.

`StubFingerprintMatcher` returns a canned float per (a, b) pair. Test cases
register pairs explicitly so it's clear from the test body which similarity
each assertion depends on. Default for unregistered pairs is 0.0 ("no
similarity") so accidentally matching the wrong canned value fails loudly.

`make_candidate(...)` is a builder for `CandidateMeta` that supplies sensible
defaults and lets each test override just the fields it cares about.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from shared.dedup.models import CandidateMeta


@dataclass
class StubFingerprintMatcher:
    by_pair: dict[tuple[str, str], float] = field(default_factory=dict)

    def register(self, fp_a: str, fp_b: str, score: float) -> None:
        # Register both directions so call order doesn't matter.
        self.by_pair[(fp_a, fp_b)] = score
        self.by_pair[(fp_b, fp_a)] = score

    def similarity(self, fp_a: str, fp_b: str) -> float:
        return self.by_pair.get((fp_a, fp_b), 0.0)


@pytest.fixture
def stub_matcher() -> StubFingerprintMatcher:
    return StubFingerprintMatcher()


def make_candidate(
    *,
    track_id: str = "11111111-1111-1111-1111-111111111111",
    chromaprint_hash: str = "FP_A",
    duration_ms: int = 360_000,
    artist: str = "Artist",
    title: str = "Title",
    mix_type: str = "Extended",
    codec: str = "flac",
    bitrate_kbps: int | None = None,
    filename: str = "Artist - Title (Extended Mix).flac",
    uploader: str = "uploader-1",
    uploader_trust: float = 10.0,
) -> CandidateMeta:
    return CandidateMeta(
        track_id=track_id,
        chromaprint_hash=chromaprint_hash,
        duration_ms=duration_ms,
        artist=artist,
        title=title,
        mix_type=mix_type,
        codec=codec,
        bitrate_kbps=bitrate_kbps,
        filename=filename,
        uploader=uploader,
        uploader_trust=uploader_trust,
    )
