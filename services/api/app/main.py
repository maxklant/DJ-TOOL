import logging
import os
from contextlib import asynccontextmanager
from typing import AsyncIterator

import asyncpg
import redis.asyncio as redis_asyncio
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from app.logging_setup import configure_logging
from shared.config import get_settings

configure_logging(os.environ.get("LOG_LEVEL", "INFO"))

logger = logging.getLogger("app.main")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level)

    app.state.redis = redis_asyncio.from_url(settings.redis_url, decode_responses=True)
    app.state.pg_pool = await asyncpg.create_pool(
        settings.postgres_url, min_size=1, max_size=4
    )
    logger.info("api startup complete")
    try:
        yield
    finally:
        try:
            await app.state.redis.aclose()
        except Exception:
            logger.exception("redis close failed")
        try:
            await app.state.pg_pool.close()
        except Exception:
            logger.exception("postgres pool close failed")
        logger.info("api shutdown complete")


app = FastAPI(title="dj-tool api", lifespan=lifespan)


def get_redis(request: Request):
    return request.app.state.redis


def get_pg_pool(request: Request):
    return request.app.state.pg_pool


async def _check_redis(client) -> str:
    try:
        pong = await client.ping()
        return "ok" if pong else "fail"
    except Exception as exc:
        logger.warning("redis ping failed: %s", exc)
        return "fail"


async def _check_postgres(pool) -> str:
    try:
        async with pool.acquire() as conn:
            await conn.fetchval("SELECT 1")
        return "ok"
    except Exception as exc:
        logger.warning("postgres ping failed: %s", exc)
        return "fail"


@app.get("/health")
async def health(
    redis_client=Depends(get_redis),
    pg_pool=Depends(get_pg_pool),
) -> JSONResponse:
    redis_status = await _check_redis(redis_client)
    pg_status = await _check_postgres(pg_pool)
    overall = "ok" if redis_status == "ok" and pg_status == "ok" else "degraded"
    code = 200 if overall == "ok" else 503
    return JSONResponse(
        status_code=code,
        content={"status": overall, "redis": redis_status, "postgres": pg_status},
    )
