"""Test fixtures for metadata-worker.

Three layers (same shape as validation-worker):

1. Audio-fixture corpus — synthesized at session start via shared.audio_io.
   Includes the click-track FLACs that BPM detection locks onto.
2. Worker unit tests — fakeredis + manual clock + stub BpmDetector /
   KeyDetector / AudioReader. No librosa, no mutagen — these tests verify
   the worker's DB+event plumbing.
3. Integration tests — real librosa against the synthesized fixtures. Marked
   so they auto-skip when librosa isn't installed.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import AsyncIterator, Optional, Tuple
from urllib.parse import urlparse, urlunparse
from uuid import UUID, uuid4

import fakeredis.aioredis
import numpy as np
import psycopg2
import pytest
import pytest_asyncio
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from shared.audio_io import FixtureSet, generate_fixtures
from shared.queue.events import ValidationCompleted
from shared.validation.models import AudioMetadata


# ---------------------------------------------------------------- audio fixtures

@pytest.fixture(scope="session")
def audio_fixtures(tmp_path_factory) -> FixtureSet:
    dest = tmp_path_factory.mktemp("metadata_fixtures")
    return generate_fixtures(dest)


# ---------------------------------------------------------------- redis fixture

@pytest_asyncio.fixture
async def redis() -> AsyncIterator[fakeredis.aioredis.FakeRedis]:
    client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    try:
        yield client
    finally:
        try:
            await client.flushall()
        finally:
            await client.aclose()


# ---------------------------------------------------------------- clock fixture

class FakeClock:
    def __init__(self, start: Optional[datetime] = None) -> None:
        self._t = start or datetime(2026, 5, 12, 12, 0, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self._t

    def advance(self, **kwargs) -> datetime:
        self._t = self._t + timedelta(**kwargs)
        return self._t


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


# ---------------------------------------------------------------- stub readers

@dataclass
class StubBpmDetector:
    """Returns a canned BPM per path. KeyError on unregistered paths so
    tests are explicit about coverage."""

    by_path: dict[Path, float] = field(default_factory=dict)

    def register(self, path: Path, *, bpm: float) -> None:
        self.by_path[path] = bpm

    def detect(self, path: Path) -> float:
        return self.by_path[path]


@dataclass
class StubKeyDetector:
    by_path: dict[Path, Tuple[str, str]] = field(default_factory=dict)

    def register(self, path: Path, *, pitch: str, mode: str) -> None:
        self.by_path[path] = (pitch, mode)

    def detect(self, path: Path) -> Optional[Tuple[str, str]]:
        return self.by_path.get(path)


@dataclass
class StubAudioReader:
    """Minimal AudioReader for the metadata-worker. Only `load_samples`
    is called — metadata-worker doesn't need read_metadata."""

    by_path: dict[Path, tuple[np.ndarray, int]] = field(default_factory=dict)

    def register(self, path: Path, *, samples: np.ndarray, sample_rate: int) -> None:
        self.by_path[path] = (samples, sample_rate)

    def read_metadata(self, path: Path) -> AudioMetadata:
        raise NotImplementedError("metadata-worker doesn't call read_metadata")

    def load_samples(
        self, path: Path, *, max_seconds: Optional[float] = None
    ) -> tuple[np.ndarray, int]:
        samples, sr = self.by_path[path]
        if max_seconds is None:
            return samples, sr
        n = int(round(max_seconds * sr))
        return samples[:n], sr


@pytest.fixture
def stub_bpm_detector() -> StubBpmDetector:
    return StubBpmDetector()


@pytest.fixture
def stub_key_detector() -> StubKeyDetector:
    return StubKeyDetector()


@pytest.fixture
def stub_audio_reader() -> StubAudioReader:
    return StubAudioReader()


# ---------------------------------------------------------------- event factories

def make_validation_completed(
    *,
    track_id: Optional[UUID] = None,
    stage: int = 1,
    valid: bool = True,
    suspicious: bool = False,
    event_id: Optional[UUID] = None,
) -> ValidationCompleted:
    """Build a `validation.completed` payload that PASSES the metadata
    filter by default: stage=1, valid=True, suspicious=False."""
    return ValidationCompleted(
        event_id=event_id or uuid4(),
        emitted_at=datetime(2026, 5, 12, 12, 0, 0, tzinfo=timezone.utc),
        emitter="validation-worker-stage1",
        lane="hot" if stage == 1 else "cold",
        track_id=track_id or uuid4(),
        stage=stage,
        valid=valid,
        fake_flac=False,
        spectral_cutoff_hz=20_000,
        bitrate=0,
        suspicious=suspicious,
        reason=None,
    )


# ---------------------------------------------------------------- postgres setup

TEST_DB_NAME = os.environ.get("POSTGRES_TEST_DB", "dj_tool_test")
DEFAULT_ADMIN_URL = os.environ.get(
    "POSTGRES_TEST_ADMIN_URL",
    "postgresql://dj:dj_dev_password@localhost:5432/postgres",
)


def _swap_dbname(url: str, new_db: str) -> str:
    parsed = urlparse(url)
    return urlunparse(parsed._replace(path=f"/{new_db}"))


def _strip_driver(url: str) -> str:
    if url.startswith("postgresql+psycopg2://"):
        return "postgresql://" + url[len("postgresql+psycopg2://"):]
    if url.startswith("postgresql+asyncpg://"):
        return "postgresql://" + url[len("postgresql+asyncpg://"):]
    return url


def _async_url(sync_url: str) -> str:
    if sync_url.startswith("postgresql+asyncpg://"):
        return sync_url
    if sync_url.startswith("postgresql+psycopg2://"):
        return "postgresql+asyncpg://" + sync_url[len("postgresql+psycopg2://"):]
    if sync_url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + sync_url[len("postgresql://"):]
    return sync_url


def _postgres_available() -> bool:
    try:
        conn = psycopg2.connect(_strip_driver(DEFAULT_ADMIN_URL), connect_timeout=2)
    except Exception:
        return False
    conn.close()
    return True


@pytest.fixture(scope="session")
def test_db_url_sync() -> str:
    return _swap_dbname(_strip_driver(DEFAULT_ADMIN_URL), TEST_DB_NAME)


@pytest.fixture(scope="session")
def test_db_url_async(test_db_url_sync: str) -> str:
    return _async_url(test_db_url_sync)


@pytest.fixture(scope="session")
def _postgres_available_flag() -> bool:
    return _postgres_available()


@pytest.fixture(scope="session", autouse=True)
def _create_and_migrate_test_db(test_db_url_sync: str, _postgres_available_flag: bool):
    if not _postgres_available_flag:
        yield
        return
    admin_dsn = _strip_driver(DEFAULT_ADMIN_URL)
    conn = psycopg2.connect(admin_dsn)
    conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT pg_terminate_backend(pid) "
                "FROM pg_stat_activity "
                "WHERE datname = %s AND pid <> pg_backend_pid()",
                (TEST_DB_NAME,),
            )
            cur.execute(f'DROP DATABASE IF EXISTS "{TEST_DB_NAME}"')
            cur.execute(f'CREATE DATABASE "{TEST_DB_NAME}"')
    finally:
        conn.close()
    from db.migrations import upgrade_to_head_sync
    upgrade_to_head_sync(database_url=test_db_url_sync)
    yield


@pytest_asyncio.fixture
async def db_connection(
    test_db_url_async: str, _postgres_available_flag: bool
) -> AsyncIterator[AsyncConnection]:
    if not _postgres_available_flag:
        pytest.skip("postgres not reachable; integration tests skipped")
    engine = create_async_engine(test_db_url_async, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            trans = await conn.begin()
            try:
                yield conn
            finally:
                if trans.is_active:
                    await trans.rollback()
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def db_sessionmaker(
    db_connection: AsyncConnection,
) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(
        bind=db_connection,
        expire_on_commit=False,
        class_=AsyncSession,
        join_transaction_mode="create_savepoint",
    )


@pytest_asyncio.fixture
async def db_session(
    db_sessionmaker: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    session = db_sessionmaker()
    try:
        yield session
    finally:
        await session.close()
