"""Test fixtures for search-worker.

Two layers:

1. Pure unit tests (query plan, cache, dedup, event-id derivation, slskd HTTP
   client) — need only fakeredis + a manual clock and (for the HTTP client
   tests) an httpx MockTransport.
2. End-to-end worker tests — need real Postgres so the BaseWorker tick can
   round-trip through the `tracks` and `candidates` tables. Reuses the shared
   `dj_tool_test` database (same as the api-service and normalization-worker
   suites), so we only pay the alembic-bootstrap cost once per session.

If Postgres isn't reachable, integration tests are skipped (CI without a DB
running still sees the unit tests pass).
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import AsyncIterator, Iterable, Optional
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

from app.slskd_client import SlskdClient, SlskdFile
from shared.queue.events import MixType, TrackNormalized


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


class FakeMillisClock:
    """Manually-advanced monotonic-style clock for `search_time_ms` assertions."""

    def __init__(self, start_ms: int = 0) -> None:
        self._ms = start_ms

    def __call__(self) -> int:
        return self._ms

    def advance_ms(self, delta_ms: int) -> int:
        self._ms += delta_ms
        return self._ms


@pytest.fixture
def ms_clock() -> FakeMillisClock:
    return FakeMillisClock()


# ---------------------------------------------------------------- event factory

def make_track_normalized(
    *,
    track_id: Optional[UUID] = None,
    normalized_query: str = "deadmau5 strobe extended mix",
    mix_type: MixType = MixType.EXTENDED,
    aliases: Optional[list[str]] = None,
    event_id: Optional[UUID] = None,
) -> TrackNormalized:
    return TrackNormalized(
        event_id=event_id or uuid4(),
        emitted_at=datetime(2026, 5, 11, 12, 0, 0, tzinfo=timezone.utc),
        emitter="normalization-worker",
        lane="hot",
        track_id=track_id or uuid4(),
        normalized_query=normalized_query,
        mix_type=mix_type,
        aliases=aliases
        if aliases is not None
        else [
            "deadmau5 strobe extended mix",
            "deadmau5 strobe",
            "strobe deadmau5",
            "strobe",
        ],
    )


# ---------------------------------------------------------------- slskd stub

class StubSlskdClient:
    """In-memory `SlskdClient` for worker tests. Maps query strings to canned
    file lists; unknown queries return an empty list. Records call history so
    tests can assert which queries were hit (including dedup-via-cache).

    `logged_in` defaults to True so existing tests behave as before; set it
    to False to exercise the SlskdNotConnected guard path."""

    def __init__(
        self,
        responses: Optional[dict[str, list[SlskdFile]]] = None,
        *,
        logged_in: bool = True,
    ) -> None:
        self._responses: dict[str, list[SlskdFile]] = dict(responses or {})
        self.calls: list[str] = []
        self.logged_in = logged_in

    def set(self, query: str, files: list[SlskdFile]) -> None:
        self._responses[query] = files

    async def is_server_logged_in(self) -> bool:
        return self.logged_in

    async def search(self, query: str, *, timeout_s: float = 30.0) -> list[SlskdFile]:
        self.calls.append(query)
        return list(self._responses.get(query, []))


class HangingSlskdClient:
    """A slskd stub that hangs forever on `search()`. Used to exercise the
    30s timeout path without actually sleeping 30s — tests inject a tiny
    `per_query_timeout_s` (e.g. 0.05s) into the worker."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def is_server_logged_in(self) -> bool:
        return True

    async def search(self, query: str, *, timeout_s: float = 30.0) -> list[SlskdFile]:
        import asyncio

        self.calls.append(query)
        # Sleep longer than any test timeout, but wake on cancel.
        await asyncio.sleep(3600)
        return []


def make_slskd_file(
    *,
    uploader: str = "good_uploader",
    filename: str = "Deadmau5 - Strobe (Extended Mix).flac",
    size: int = 50_000_000,
    bitrate: Optional[int] = None,
    sample_rate: Optional[int] = 44100,
    bit_depth: Optional[int] = 16,
    length: Optional[int] = 634,
) -> SlskdFile:
    return SlskdFile(
        uploader=uploader,
        filename=filename,
        size=size,
        bitrate=bitrate,
        sample_rate=sample_rate,
        bit_depth=bit_depth,
        length=length,
    )


# ---------------------------------------------------------------- postgres setup
# Mirrors services/normalization-worker/tests/conftest.py — same test DB, same alembic head.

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
    """Per-test connection wrapped in an outer transaction. Sessions opened
    against this connection use SAVEPOINT under the hood (via the sessionmaker
    fixture below), so each test's writes are rolled back at teardown.
    """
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
    """Sessionmaker bound to the per-test connection. Inject this into the
    SearchWorker so each handle() call gets its own SAVEPOINT-scoped session
    that the outer rollback wipes."""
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
    """Standalone session for tests that need to seed `tracks` rows directly."""
    session = db_sessionmaker()
    try:
        yield session
    finally:
        await session.close()
