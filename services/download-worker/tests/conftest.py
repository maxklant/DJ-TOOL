"""Test fixtures for download-worker.

Mirrors services/scoring-worker/tests/conftest.py — two layers:

1. Pure unit tests — fakeredis + manual clock + a stub `SlskdTransferClient`.
2. End-to-end worker tests — real Postgres so the BaseWorker tick can
   round-trip through `tracks`, `candidates`, and `downloads`. Reuses the
   shared `dj_tool_test` database across worker suites.

If Postgres isn't reachable, integration tests are skipped.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import AsyncIterator, Optional
from urllib.parse import urlparse, urlunparse
from uuid import UUID, uuid4

import fakeredis.aioredis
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

from shared.queue.events import CandidateScored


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
    """Manually-advanced UTC clock for deterministic emitted_at assertions."""

    def __init__(self, start: Optional[datetime] = None) -> None:
        self._t = start or datetime(2026, 5, 11, 12, 0, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self._t

    def advance(self, **kwargs) -> datetime:
        self._t = self._t + timedelta(**kwargs)
        return self._t


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


# ---------------------------------------------------------------- event factory

def make_candidate_scored(
    *,
    track_id: Optional[UUID] = None,
    candidate_id: Optional[UUID] = None,
    decision: str = "auto",
    score: float = 150.0,
    confidence: float = 1.0,
    gap_to_runner_up: float = 50.0,
    event_id: Optional[UUID] = None,
) -> CandidateScored:
    return CandidateScored(
        event_id=event_id or uuid4(),
        emitted_at=datetime(2026, 5, 11, 12, 0, 0, tzinfo=timezone.utc),
        emitter="scoring-worker",
        lane="hot",
        track_id=track_id or uuid4(),
        candidate_id=candidate_id or uuid4(),
        score=score,
        confidence=confidence,
        decision=decision,  # type: ignore[arg-type]
        gap_to_runner_up=gap_to_runner_up,
    )


# ---------------------------------------------------------------- stub slskd

@dataclass
class StubSlskdTransferClient:
    """Test-only slskd transfer adapter.

    Drops a fixture file at `dest_dir / filename_basename` and returns the
    path. Records every call for assertion. By default the file content is
    a deterministic short byte string so hash assertions are stable.

    `logged_in` defaults to True so existing tests behave as before; set it
    to False to exercise the SlskdNotConnected guard path.
    `cleanup_count` is what cleanup_terminal_transfers returns (default 0).
    """

    base_dir: Path
    payload: bytes = b"FAKE-FLAC-CONTENT-FOR-TESTS-0123456789"
    fail_with: Optional[Exception] = None
    calls: list[dict] = field(default_factory=list)
    logged_in: bool = True
    cleanup_count: int = 0

    async def is_server_logged_in(self) -> bool:
        return self.logged_in

    async def cleanup_terminal_transfers(self) -> int:
        return self.cleanup_count

    async def download(
        self,
        *,
        uploader: str,
        filename: str,
        size: int,
        timeout_s: float = 600.0,
    ) -> Path:
        self.calls.append(
            {
                "uploader": uploader,
                "filename": filename,
                "size": size,
                "timeout_s": timeout_s,
            }
        )
        if self.fail_with is not None:
            raise self.fail_with
        target_dir = self.base_dir / uploader
        target_dir.mkdir(parents=True, exist_ok=True)
        target_path = target_dir / Path(filename).name
        target_path.write_bytes(self.payload)
        return target_path


@pytest.fixture
def music_lib_dir(tmp_path: Path) -> Path:
    p = tmp_path / "music"
    p.mkdir()
    return p


@pytest.fixture
def stub_slskd(music_lib_dir: Path) -> StubSlskdTransferClient:
    return StubSlskdTransferClient(base_dir=music_lib_dir)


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
