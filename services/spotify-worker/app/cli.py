"""Command-line entrypoint. The api-service does not yet expose a sync route
(slated for a later chain); this CLI is the operational way to run an import.

Subcommands:
    auth-url           Print the Spotify authorization URL (one-time bootstrap).
    auth-exchange CODE Trade the redirect-URL `?code=...` value for tokens.
    import PLAYLIST    Sync a playlist (URI, share-URL, or bare 22-char id).
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from datetime import datetime, timezone

import httpx
import redis.asyncio as redis_asyncio

from shared.spotify_ingest.auth import (
    DEFAULT_SCOPES,
    SpotifyAuthError,
    TokenManager,
    TokenStore,
    build_authorize_url,
    exchange_code_for_tokens,
)
from shared.spotify_ingest.ingestion import (
    PlaylistIngestionService,
    parse_playlist_id,
)
from shared.spotify_ingest.spotify_client import (
    PlaylistNotFoundError,
    PlaylistTooLarge,
    SpotifyClient,
)
from db.session import session_scope
from shared.config import get_settings
from shared.queue.publisher import EventPublisher

logger = logging.getLogger("spotify-worker.cli")


def _configure_logging(level: str) -> None:
    """Plain stderr logging for CLI use. The Dockerized api-service has its
    own JSON-logging setup; the CLI just prints human-readable lines."""
    logging.basicConfig(
        level=level.upper(),
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="spotify-worker")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("auth-url", help="Print the Spotify authorize URL")

    p_exchange = sub.add_parser(
        "auth-exchange", help="Exchange an authorization code for tokens"
    )
    p_exchange.add_argument("--code", required=True)

    p_import = sub.add_parser("import", help="Sync one playlist")
    p_import.add_argument("playlist", help="Playlist URI, URL, or 22-char id")

    return parser


def _cmd_auth_url() -> int:
    settings = get_settings()
    if not settings.spotify_client_id or not settings.spotify_redirect_uri:
        print(
            "SPOTIFY_CLIENT_ID and SPOTIFY_REDIRECT_URI must be set in .env",
            file=sys.stderr,
        )
        return 2
    url = build_authorize_url(
        client_id=settings.spotify_client_id,
        redirect_uri=settings.spotify_redirect_uri,
        scopes=DEFAULT_SCOPES,
    )
    print(url)
    print(
        "\nOpen the URL in a browser, authorize, then copy the `code` query-string "
        "param from the redirect URL (the page will 404 — that's fine; the api-service "
        "callback endpoint is wired in a later chain).",
        file=sys.stderr,
    )
    print(
        "Run: python -m app.cli auth-exchange --code <code>",
        file=sys.stderr,
    )
    return 0


async def _cmd_auth_exchange(code: str) -> int:
    settings = get_settings()
    if not (
        settings.spotify_client_id
        and settings.spotify_client_secret
        and settings.spotify_redirect_uri
    ):
        print(
            "SPOTIFY_CLIENT_ID, SPOTIFY_CLIENT_SECRET, and SPOTIFY_REDIRECT_URI must be set",
            file=sys.stderr,
        )
        return 2
    store = TokenStore(settings.spotify_token_path)
    async with httpx.AsyncClient(timeout=30.0) as http:
        try:
            tokens = await exchange_code_for_tokens(
                client=http,
                client_id=settings.spotify_client_id,
                client_secret=settings.spotify_client_secret,
                code=code,
                redirect_uri=settings.spotify_redirect_uri,
                now=datetime.now(timezone.utc),
            )
        except SpotifyAuthError as exc:
            print(f"auth-exchange failed: {exc}", file=sys.stderr)
            return 1
    store.save(tokens)
    print(f"tokens written to {store.path}")
    print(f"access expires at {tokens.expires_at.isoformat()}")
    return 0


async def _cmd_import(playlist: str) -> int:
    settings = get_settings()
    try:
        playlist_id = parse_playlist_id(playlist)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    redis_client = redis_asyncio.from_url(settings.redis_url, decode_responses=True)
    publisher = EventPublisher(redis_client)
    store = TokenStore(settings.spotify_token_path)

    async with httpx.AsyncClient(timeout=30.0) as http:
        token_manager = TokenManager(
            store=store,
            client=http,
            client_id=settings.spotify_client_id,
            client_secret=settings.spotify_client_secret,
        )
        spotify = SpotifyClient(http=http, token_manager=token_manager)
        service = PlaylistIngestionService(
            spotify=spotify, publisher=publisher
        )
        try:
            async with session_scope() as session:
                result = await service.import_playlist(playlist_id, session=session)
        except PlaylistNotFoundError as exc:
            print(f"playlist not found: {exc}", file=sys.stderr)
            return 1
        except PlaylistTooLarge as exc:
            print(f"playlist too large: {exc}", file=sys.stderr)
            return 1
        except SpotifyAuthError as exc:
            print(f"auth error: {exc}", file=sys.stderr)
            return 1
        finally:
            await redis_client.aclose()

    print(
        f"playlist_id={result.playlist_id} "
        f"spotify_id={result.spotify_id} "
        f"track_count={result.track_count} "
        f"new_track_count={result.new_track_count} "
        f"snapshot_changed={result.snapshot_changed} "
        f"emitted_events={result.emitted_events}"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    _configure_logging(get_settings().log_level)

    if args.cmd == "auth-url":
        return _cmd_auth_url()
    if args.cmd == "auth-exchange":
        return asyncio.run(_cmd_auth_exchange(args.code))
    if args.cmd == "import":
        return asyncio.run(_cmd_import(args.playlist))
    parser.error(f"unknown subcommand: {args.cmd}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
