"""Chain 12: library-scanner loop against a temp folder, a fake repository
and fakeredis."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path

import fakeredis.aioredis
import numpy as np
import pytest
import soundfile as sf

from app.scanner import SCAN_REQUEST_KEY, STATUS_KEY, LibraryScanner
from shared.worker.base import HEARTBEAT_KEY_FMT


class FakeRepo:
    rows: dict[str, dict] = {}

    def __init__(self, session):
        pass

    async def index(self):
        return {p: (r["size_bytes"], r["mtime_ns"], r["missing"]) for p, r in FakeRepo.rows.items()}

    async def upsert_entries(self, entries, now):
        for e in entries:
            FakeRepo.rows[e.rel_path] = {"size_bytes": e.size_bytes, "mtime_ns": e.mtime_ns,
                                         "missing": False, "title": e.title}
        return len(entries)

    async def mark_missing(self, paths, now):
        n = 0
        for p in paths:
            if not FakeRepo.rows[p]["missing"]:
                FakeRepo.rows[p]["missing"] = True
                n += 1
        return n


class _Tx:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeSession(_Tx):
    def begin(self):
        return _Tx()


def fake_sessionmaker():
    return FakeSession()


def _tone(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(path, np.zeros(22050, dtype=np.float32), 22050)


@pytest.fixture(autouse=True)
def _reset():
    FakeRepo.rows = {}


@pytest.fixture
def redis():
    return fakeredis.aioredis.FakeRedis(decode_responses=True)


def _scanner(root: Path, redis) -> LibraryScanner:
    return LibraryScanner(
        root=root, sessionmaker=fake_sessionmaker, redis=redis, interval_s=60,
        repo_factory=FakeRepo, clock=lambda: datetime(2026, 12, 17, tzinfo=timezone.utc),
    )


async def test_first_scan_then_change_then_delete(tmp_path: Path, redis):
    root = tmp_path / "bib"
    _tone(root / "Techno" / "a.flac")
    _tone(root / "House" / "b.flac")
    s = _scanner(root, redis)

    r1 = await s.scan_once()
    assert (r1["state"], r1["files"], r1["changed"], r1["missing"]) == ("klaar", 2, 2, 0)
    assert await redis.get(HEARTBEAT_KEY_FMT.format(worker="library-scanner")) is not None
    assert (await redis.hgetall(STATUS_KEY))["state"] == "klaar"

    r2 = await s.scan_once()
    assert (r2["changed"], r2["unchanged"]) == (0, 2)

    (root / "House" / "b.flac").unlink()
    r3 = await s.scan_once()
    assert r3["missing"] == 1 and FakeRepo.rows["House/b.flac"]["missing"] is True


async def test_missing_root_does_not_touch_rows(tmp_path: Path, redis):
    FakeRepo.rows = {"x.flac": {"size_bytes": 1, "mtime_ns": 1, "missing": False, "title": "x"}}
    r = await _scanner(tmp_path / "bestaat-niet", redis).scan_once()
    assert r["state"] == "fout"
    assert FakeRepo.rows["x.flac"]["missing"] is False


async def test_empty_root_with_known_rows_is_treated_as_unmounted(tmp_path: Path, redis):
    root = tmp_path / "leeg"
    root.mkdir()
    FakeRepo.rows = {"x.flac": {"size_bytes": 1, "mtime_ns": 1, "missing": False, "title": "x"}}
    r = await _scanner(root, redis).scan_once()
    assert r["state"] == "fout"
    assert FakeRepo.rows["x.flac"]["missing"] is False


async def test_scan_request_key_wakes_the_loop(tmp_path: Path, redis):
    root = tmp_path / "bib"
    _tone(root / "a.flac")
    s = _scanner(root, redis)
    await redis.set(SCAN_REQUEST_KEY, "1")
    await asyncio.wait_for(s._wait_for_next(), timeout=2)
    assert await redis.get(SCAN_REQUEST_KEY) is None


async def test_after_scan_hook_runs_only_when_something_changed(tmp_path: Path, redis):
    root = tmp_path / "bib"
    _tone(root / "House" / "a.flac")
    calls = []

    async def hook(session, now):
        calls.append(now)
        return 3

    s = _scanner(root, redis)
    s.after_scan = hook
    r1 = await s.scan_once()
    assert r1["wanted_found"] == 3 and len(calls) == 1
    r2 = await s.scan_once()  # nothing changed
    assert r2["wanted_found"] == 0 and len(calls) == 1


async def test_failing_after_scan_hook_does_not_fail_the_scan(tmp_path: Path, redis):
    root = tmp_path / "bib"
    _tone(root / "House" / "a.flac")

    async def broken(session, now):
        raise RuntimeError("db gone")

    s = _scanner(root, redis)
    s.after_scan = broken
    r = await s.scan_once()
    assert r["state"] == "klaar" and r["wanted_found"] == 0
