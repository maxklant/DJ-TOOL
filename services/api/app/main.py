import logging
import os
from contextlib import asynccontextmanager
from typing import AsyncIterator

import redis.asyncio as redis_asyncio
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.deps import get_db_engine, get_redis
from app.logging_setup import configure_logging
from app.routes import (
    cover_art_router,
    diagnostics_router,
    ingest_router,
    library_router,
    rekordbox_import_router,
    sets_router,
    playlists_router,
    review_router,
    spectrogram_router,
    system_router,
    tracks_router,
    wanted_router,
)
from app.ws import WebSocketHub, register_ws_routes
from db.migrations import upgrade_to_head
from db.session import dispose_engine, get_engine
from shared.config import get_settings

configure_logging(os.environ.get("LOG_LEVEL", "INFO"))

logger = logging.getLogger("app.main")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level)

    # Run alembic upgrade head before opening the runtime engine. A fresh
    # postgres volume bootstraps to the full schema on first boot.
    logger.info("running alembic upgrade head")
    await upgrade_to_head()
    logger.info("alembic upgrade complete")

    app.state.redis = redis_asyncio.from_url(
        settings.redis_url, decode_responses=True
    )
    app.state.db_engine = get_engine()
    app.state.ws_hub = WebSocketHub(app.state.redis)
    await app.state.ws_hub.start()
    logger.info("api startup complete")
    try:
        yield
    finally:
        try:
            await app.state.ws_hub.stop()
        except Exception:
            logger.exception("ws hub stop failed")
        try:
            await app.state.redis.aclose()
        except Exception:
            logger.exception("redis close failed")
        try:
            await dispose_engine()
        except Exception:
            logger.exception("db engine dispose failed")
        logger.info("api shutdown complete")


app = FastAPI(title="dj-tool api", lifespan=lifespan)

# CORS for the Vite dev server (and any future frontend host). V1 is
# single-user / single-machine — the api-service is not exposed publicly.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(system_router)
app.include_router(diagnostics_router)
app.include_router(tracks_router)
app.include_router(cover_art_router)
app.include_router(playlists_router)
app.include_router(spectrogram_router)
app.include_router(review_router)
app.include_router(ingest_router)
app.include_router(library_router)
app.include_router(sets_router)
app.include_router(rekordbox_import_router)
app.include_router(wanted_router)
register_ws_routes(app)


async def _check_redis(client) -> str:
    try:
        pong = await client.ping()
        return "ok" if pong else "fail"
    except Exception as exc:
        logger.warning("redis ping failed: %s", exc)
        return "fail"


async def _check_postgres(engine) -> str:
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return "ok"
    except Exception as exc:
        logger.warning("postgres ping failed: %s", exc)
        return "fail"


@app.get("/health")
async def health(
    redis_client=Depends(get_redis),
    db_engine=Depends(get_db_engine),
) -> JSONResponse:
    redis_status = await _check_redis(redis_client)
    pg_status = await _check_postgres(db_engine)
    overall = "ok" if redis_status == "ok" and pg_status == "ok" else "degraded"
    code = 200 if overall == "ok" else 503
    return JSONResponse(
        status_code=code,
        content={"status": overall, "redis": redis_status, "postgres": pg_status},
    )
