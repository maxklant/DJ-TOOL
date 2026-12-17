"""Chain 13: library-analyzer with a fake repository, fake detector and fakeredis."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import fakeredis.aioredis
import pytest

from app.analyzer import STATUS_KEY, LibraryKeyAnalyzer
from shared.queue.gear import ACTIVE_KEY_FMT, GEAR_KEY, GearLever


class FakeRepo:
    tracks: list = []
    saved: dict = {}

    def __init__(self, session):
        pass

    async def next_without_key(self, limit):
        return [t for t in FakeRepo.tracks if t.id not in FakeRepo.saved][:limit]

    async def save_key_analysis(self, track_id, camelot, now, error=None):
        FakeRepo.saved[track_id] = (camelot, error)

    async def key_counts(self):
        return {"present": len(FakeRepo.tracks), "key_todo": len(FakeRepo.tracks) - len(FakeRepo.saved)}


class _Tx:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeSession(_Tx):
    def begin(self):
        return _Tx()


class FakeDetector:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def detect(self, path):
        self.calls.append(path.name)
        return self.result


@pytest.fixture(autouse=True)
def _reset():
    FakeRepo.tracks = []
    FakeRepo.saved = {}


@pytest.fixture
def redis():
    return fakeredis.aioredis.FakeRedis(decode_responses=True)


def _analyzer(root: Path, redis, detector):
    return LibraryKeyAnalyzer(
        root=root, sessionmaker=FakeSession, redis=redis, detector=detector,
        repo_factory=FakeRepo, gear=GearLever(redis),
        clock=lambda: datetime(2026, 12, 17, tzinfo=timezone.utc), idle_s=0,
    )


def _tracks(root: Path, *names: str):
    root.mkdir(parents=True, exist_ok=True)
    out = []
    for i, n in enumerate(names):
        (root / n).write_bytes(b"x")
        out.append(SimpleNamespace(id=i, rel_path=n))
    return out


async def test_normal_gear_analyses_one_track_and_stores_camelot(tmp_path, redis):
    FakeRepo.tracks = _tracks(tmp_path, "a.flac", "b.flac")
    det = FakeDetector(("A", "minor"))
    a = _analyzer(tmp_path, redis, det)
    assert await a.run_once() == 1
    assert FakeRepo.saved == {0: ("8A", None)}
    assert await redis.get(ACTIVE_KEY_FMT.format(lane="cold")) in (None, "0")
    assert (await redis.hgetall(STATUS_KEY))["present"] == "2"


async def test_quiet_gear_pauses(tmp_path, redis):
    FakeRepo.tracks = _tracks(tmp_path, "a.flac")
    await redis.set(GEAR_KEY, "quiet")
    det = FakeDetector(("C", "major"))
    assert await _analyzer(tmp_path, redis, det).run_once() == 0
    assert det.calls == [] and FakeRepo.saved == {}


async def test_turbo_is_capped_at_two(tmp_path, redis):
    FakeRepo.tracks = _tracks(tmp_path, "a.flac", "b.flac", "c.flac")
    await redis.set(GEAR_KEY, "turbo")
    assert await _analyzer(tmp_path, redis, FakeDetector(("C", "major"))).run_once() == 2


async def test_busy_cold_lane_waits(tmp_path, redis):
    FakeRepo.tracks = _tracks(tmp_path, "a.flac")
    await redis.set(ACTIVE_KEY_FMT.format(lane="cold"), "1")  # metadata-worker holds the slot
    assert await _analyzer(tmp_path, redis, FakeDetector(("C", "major"))).run_once() == 0
    assert FakeRepo.saved == {}


async def test_failures_are_recorded_once(tmp_path, redis):
    FakeRepo.tracks = _tracks(tmp_path, "a.flac") + [SimpleNamespace(id=9, rel_path="weg.flac")]
    a = _analyzer(tmp_path, redis, FakeDetector(None))
    await redis.set(GEAR_KEY, "turbo")
    assert await a.run_once() == 2
    assert FakeRepo.saved == {0: (None, "analyse mislukt"), 9: (None, "bestand niet gevonden")}
    assert await a.run_once() == 0
