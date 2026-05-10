"""Spotify OAuth helpers + file-backed token store.

Authorization Code flow (Spotify Web API):
    1. Build authorize URL → user opens it in a browser, authorizes.
    2. Spotify redirects to SPOTIFY_REDIRECT_URI with a `?code=...` param.
    3. Exchange code → access_token + refresh_token + expires_in.
    4. Persist refresh_token forever; rotate access_token on refresh.

Token store layout (JSON file at `SPOTIFY_TOKEN_PATH`):

    {
      "access_token": "...",
      "refresh_token": "...",
      "expires_at": "2026-05-10T13:34:56+00:00",
      "scope": "playlist-read-private"
    }

Atomic-write: rename-after-fsync semantics so a crash mid-write never leaves
a half-written tokens file.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import urlencode

import httpx

logger = logging.getLogger("spotify-worker.auth")

SPOTIFY_AUTH_URL = "https://accounts.spotify.com/authorize"
SPOTIFY_TOKEN_URL = "https://accounts.spotify.com/api/token"

# Default scopes for personal-use playlist ingestion. `playlist-read-private`
# covers private playlists the user owns; `playlist-read-collaborative` covers
# shared playlists they're invited to.
DEFAULT_SCOPES = ("playlist-read-private", "playlist-read-collaborative")

# Refresh the access token if it expires within this window.
REFRESH_LEEWAY_SECONDS = 60


class SpotifyAuthError(Exception):
    """Raised when authentication fails non-recoverably (bad creds, revoked
    refresh token). Caller should surface this to the user."""


@dataclass
class TokenSet:
    access_token: str
    refresh_token: str
    expires_at: datetime
    scope: str = ""

    def is_expired(self, now: datetime, leeway_seconds: int = REFRESH_LEEWAY_SECONDS) -> bool:
        return now + timedelta(seconds=leeway_seconds) >= self.expires_at

    def to_dict(self) -> dict:
        return {
            "access_token": self.access_token,
            "refresh_token": self.refresh_token,
            "expires_at": self.expires_at.astimezone(timezone.utc).isoformat(),
            "scope": self.scope,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "TokenSet":
        expires_at = data["expires_at"]
        if isinstance(expires_at, str):
            expires_at = datetime.fromisoformat(expires_at)
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        return cls(
            access_token=data["access_token"],
            refresh_token=data["refresh_token"],
            expires_at=expires_at,
            scope=data.get("scope", ""),
        )


class TokenStore:
    """Atomic file-backed token persistence."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = Path(path)

    def load(self) -> Optional[TokenSet]:
        if not self.path.exists():
            return None
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            logger.warning(
                "spotify_token_store_corrupt",
                extra={"path": str(self.path)},
            )
            return None
        return TokenSet.from_dict(data)

    def save(self, tokens: TokenSet) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(self.path.parent),
            delete=False,
            prefix=".spotify_tokens-",
            suffix=".tmp",
        ) as fh:
            json.dump(tokens.to_dict(), fh, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
            tmp_path = fh.name
        os.replace(tmp_path, self.path)


def build_authorize_url(
    *,
    client_id: str,
    redirect_uri: str,
    scopes: tuple[str, ...] = DEFAULT_SCOPES,
    state: Optional[str] = None,
) -> str:
    """Build the URL the user opens in a browser to authorize the app."""
    params = {
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "scope": " ".join(scopes),
    }
    if state:
        params["state"] = state
    return f"{SPOTIFY_AUTH_URL}?{urlencode(params)}"


def _basic_auth_header(client_id: str, client_secret: str) -> str:
    raw = f"{client_id}:{client_secret}".encode("utf-8")
    return "Basic " + base64.b64encode(raw).decode("ascii")


def _tokens_from_response(
    body: dict,
    *,
    now: datetime,
    fallback_refresh_token: Optional[str] = None,
) -> TokenSet:
    if "access_token" not in body:
        raise SpotifyAuthError(f"spotify token response missing access_token: {body}")
    expires_in = int(body.get("expires_in", 3600))
    refresh_token = body.get("refresh_token") or fallback_refresh_token
    if not refresh_token:
        raise SpotifyAuthError(
            "spotify token response missing refresh_token and no prior token to reuse"
        )
    return TokenSet(
        access_token=body["access_token"],
        refresh_token=refresh_token,
        expires_at=now + timedelta(seconds=expires_in),
        scope=body.get("scope", ""),
    )


async def exchange_code_for_tokens(
    *,
    client: httpx.AsyncClient,
    client_id: str,
    client_secret: str,
    code: str,
    redirect_uri: str,
    now: Optional[datetime] = None,
) -> TokenSet:
    """Step 3 of the auth flow. Trade the one-time `code` for tokens."""
    now = now or datetime.now(timezone.utc)
    response = await client.post(
        SPOTIFY_TOKEN_URL,
        headers={"Authorization": _basic_auth_header(client_id, client_secret)},
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
        },
    )
    if response.status_code != 200:
        raise SpotifyAuthError(
            f"spotify code exchange failed: {response.status_code} {response.text}"
        )
    return _tokens_from_response(response.json(), now=now)


async def refresh_access_token(
    *,
    client: httpx.AsyncClient,
    client_id: str,
    client_secret: str,
    refresh_token: str,
    now: Optional[datetime] = None,
) -> TokenSet:
    """Refresh an expired access token. Spotify may or may not return a new
    refresh_token; if absent, we keep the existing one."""
    now = now or datetime.now(timezone.utc)
    response = await client.post(
        SPOTIFY_TOKEN_URL,
        headers={"Authorization": _basic_auth_header(client_id, client_secret)},
        data={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        },
    )
    if response.status_code != 200:
        raise SpotifyAuthError(
            f"spotify token refresh failed: {response.status_code} {response.text}"
        )
    return _tokens_from_response(
        response.json(), now=now, fallback_refresh_token=refresh_token
    )


class TokenManager:
    """Caches the current TokenSet and refreshes it on demand.

    Concurrency: a single asyncio.Lock guards the refresh path so a burst of
    concurrent `get_access_token()` calls produces exactly one network round-trip.
    """

    def __init__(
        self,
        *,
        store: TokenStore,
        client: httpx.AsyncClient,
        client_id: str,
        client_secret: str,
        now=lambda: datetime.now(timezone.utc),
    ) -> None:
        self.store = store
        self.client = client
        self.client_id = client_id
        self.client_secret = client_secret
        self._now = now
        self._tokens: Optional[TokenSet] = None
        self._lock = asyncio.Lock()

    def _load_if_needed(self) -> Optional[TokenSet]:
        if self._tokens is None:
            self._tokens = self.store.load()
        return self._tokens

    async def get_access_token(self) -> str:
        async with self._lock:
            tokens = self._load_if_needed()
            if tokens is None:
                raise SpotifyAuthError(
                    f"no spotify tokens at {self.store.path}; run "
                    f"`python -m app.cli auth-url` then `auth-exchange` first"
                )
            if tokens.is_expired(self._now()):
                logger.info(
                    "spotify_access_token_refreshing",
                    extra={"expires_at": tokens.expires_at.isoformat()},
                )
                tokens = await refresh_access_token(
                    client=self.client,
                    client_id=self.client_id,
                    client_secret=self.client_secret,
                    refresh_token=tokens.refresh_token,
                    now=self._now(),
                )
                self.store.save(tokens)
                self._tokens = tokens
                logger.info(
                    "spotify_access_token_refreshed",
                    extra={"expires_at": tokens.expires_at.isoformat()},
                )
            return tokens.access_token

    async def force_refresh(self) -> str:
        """Force a refresh on the next call. Used after a 401 from the API."""
        async with self._lock:
            tokens = self._load_if_needed()
            if tokens is None:
                raise SpotifyAuthError(
                    f"no spotify tokens at {self.store.path}; cannot refresh"
                )
            tokens = await refresh_access_token(
                client=self.client,
                client_id=self.client_id,
                client_secret=self.client_secret,
                refresh_token=tokens.refresh_token,
                now=self._now(),
            )
            self.store.save(tokens)
            self._tokens = tokens
            return tokens.access_token
