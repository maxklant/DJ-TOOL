"""DB test fixtures.

Requires a running Postgres reachable on the host. The dev `docker compose up
-d postgres` container exposes 5432 on localhost and is what these tests assume
by default. Override with POSTGRES_TEST_URL or POSTGRES_TEST_ADMIN_URL.

Per-session: drop+create a clean `dj_tool_test` database and run alembic
upgrade head against it. Per-test: open an AsyncSession in a transaction that
is rolled back at teardown so tests don't leak state into one another.
"""
from __future__ import annotations

import os
from typing import AsyncIterator
from urllib.parse import urlparse, urlunparse

import psycopg2
import pytest
import pytest_asyncio
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool


TEST_DB_NAME = os.environ.get("POSTGRES_TEST_DB", "dj_tool_test")

# Default to the dev postgres container's host-exposed port. Owner credentials
# come from .env.example defaults; override via POSTGRES_TEST_ADMIN_URL.
DEFAULT_ADMIN_URL = os.environ.get(
    "POSTGRES_TEST_ADMIN_URL",
    "postgresql://dj:dj_dev_password@localhost:5432/postgres",
)


def _swap_dbname(url: str, new_db: str) -> str:
    parsed = urlparse(url)
    return urlunparse(parsed._replace(path=f"/{new_db}"))


def _async_url(sync_url: str) -> str:
    if sync_url.startswith("postgresql+asyncpg://"):
        return sync_url
    if sync_url.startswith("postgresql+psycopg2://"):
        return "postgresql+asyncpg://" + sync_url[len("postgresql+psycopg2://"):]
    if sync_url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + sync_url[len("postgresql://"):]
    return sync_url


def _strip_driver(url: str) -> str:
    """psycopg2 driver string for libpq DSN parsing."""
    if url.startswith("postgresql+psycopg2://"):
        return "postgresql://" + url[len("postgresql+psycopg2://"):]
    if url.startswith("postgresql+asyncpg://"):
        return "postgresql://" + url[len("postgresql+asyncpg://"):]
    return url


@pytest.fixture(scope="session")
def test_db_url_sync() -> str:
    return _swap_dbname(_strip_driver(DEFAULT_ADMIN_URL), TEST_DB_NAME)


@pytest.fixture(scope="session")
def test_db_url_async(test_db_url_sync: str) -> str:
    return _async_url(test_db_url_sync)


@pytest.fixture(scope="session", autouse=True)
def _create_and_migrate_test_db(test_db_url_sync: str):
    """Drop+create the test database, then alembic-upgrade it to head."""
    admin_dsn = _strip_driver(DEFAULT_ADMIN_URL)
    conn = psycopg2.connect(admin_dsn)
    conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
    try:
        with conn.cursor() as cur:
            # Terminate any leftover connections to allow DROP DATABASE.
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

    # Lazy import: keeps this fixture importable even if alembic is missing
    # in some weird env (it isn't, but the discipline is cheap).
    from db.migrations import upgrade_to_head_sync

    upgrade_to_head_sync(database_url=test_db_url_sync)
    yield
    # Leave the database in place for inspection after test runs.


@pytest_asyncio.fixture
async def session(test_db_url_async: str) -> AsyncIterator[AsyncSession]:
    """Function-scoped engine + session in one fixture. We can't reuse an
    engine across tests because pytest-asyncio creates a fresh event loop per
    test and asyncpg connections are pinned to the loop they were opened on.
    NullPool keeps engine creation cheap, so per-test re-creation is fine.

    Each test gets its own connection-level transaction rolled back at the end
    via join_transaction_mode='create_savepoint', so the AsyncSession's own
    commit/rollback only affects a savepoint and the outer rollback always
    wipes the test's writes.
    """
    engine = create_async_engine(test_db_url_async, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            trans = await conn.begin()
            factory = async_sessionmaker(
                bind=conn,
                expire_on_commit=False,
                class_=AsyncSession,
                join_transaction_mode="create_savepoint",
            )
            async_session = factory()
            try:
                yield async_session
            finally:
                await async_session.close()
                if trans.is_active:
                    await trans.rollback()
    finally:
        await engine.dispose()
