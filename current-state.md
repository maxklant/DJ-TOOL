# Current State

This file always contains exactly:
1. The most recent compressed delta from the latest completed build chain.
2. A `## Milestone history` list with one line per prior milestone.

Update via the ritual in `CONTEXT_COMPRESSION.md`.

---

## Chain 4 — Spotify Ingestion — 2026-05-10

Completed:
- `services/spotify-worker/` — REST-triggered ingestion service. Not a `BaseWorker` subclass (see arch-revision below); uses the shared infrastructure (`EventPublisher`, settings, structured logging) and emits to the same Redis streams.
- `app/extractor.py` — pure `extract_track(raw)` + `extract_tracks(items)`. Multi-artist join with `", "`; preserves original casing/punctuation (normalization is Chain 5). Skips local files, podcasts, and removed `{"track": null}` entries. Blank ISRC → `None`.
- `app/checksum.py` — `checksum_from_snapshot()` (passthrough of Spotify `snapshot_id`) and `checksum_from_uris()` (deterministic SHA-256 of the ordered uri list). Used in that order: snapshot when available, hash as fallback.
- `app/auth.py` — `TokenSet` dataclass with `is_expired(now, leeway=60s)`. `TokenStore` does atomic file persistence (`tempfile` + `os.replace`, fsync). `build_authorize_url` for the Authorization Code flow; `exchange_code_for_tokens` and `refresh_access_token` use httpx + Basic auth header. `TokenManager` caches the active TokenSet, refreshes when expired-within-leeway, and exposes `force_refresh()` for the 401-recovery path; `asyncio.Lock` collapses concurrent refreshes to a single network round-trip.
- `app/spotify_client.py` — thin `SpotifyClient(http, token_manager)`. `_request()` injects Bearer, retries once on 401 (after `force_refresh`), and runs an inline `[1s, 4s, 16s]` backoff for transient 5xx + network errors. `get_playlist`, `get_playlist_tracks(offset, limit=100)`, and `fetch_all_playlist_tracks(playlist_id, max_tracks)` (aborts with `PlaylistTooLarge` before pagination if `total > max_tracks`).
- `app/ingestion.py` — `PlaylistIngestionService.import_playlist(spotify_id, session=...)`. Flow: parse playlist id (URI/share-URL/bare-22) → `get_playlist` → snapshot-checksum cheap-check (zero events if existing playlist's checksum matches → returns immediately, no pagination) → `fetch_all_playlist_tracks` → `extract_tracks` → recompute checksum → second-chance unchanged-check (uri-hash fallback path) → upsert `playlists` row → per-track delta: insert only `spotify_uri`s not already in this playlist's `tracks`, emit one `playlist.imported` + one `track.discovered` per newly-inserted row. Returns `IngestionResult` with `snapshot_changed`, `track_count`, `new_track_count`, `emitted_events`. `MAX_PLAYLIST_TRACKS = 2_500` per the open-questions.md resolution.
- `app/cli.py` — `python -m app.cli {auth-url | auth-exchange --code C | import PLAYLIST}`. `auth-url` prints the authorization URL; `auth-exchange` writes tokens to `SPOTIFY_TOKEN_PATH`; `import` opens a `session_scope` and calls the service. Plain stderr logging (Dockerized api-service has its own JSON setup).
- `services/spotify-worker/Dockerfile` — copies `shared`, `services/api/db` (so `db.*` resolves the same in tests and in-container), and `services/spotify-worker/app`. CMD is `python -m app.cli --help`; not a daemon.
- `services/spotify-worker/conftest.py` — sys.path shim adding `services/spotify-worker/`, `services/api/`, and the repo root.
- `services/spotify-worker/pytest.ini` — `asyncio_mode=auto`, `testpaths=tests`.
- `services/spotify-worker/requirements.txt` — `httpx`, `redis`, `sqlalchemy[asyncio]`, `asyncpg`, `psycopg2-binary`, `pydantic-settings`, `fakeredis[lua]`, etc.
- `services/spotify-worker/tests/` — 52 tests all green via `python -m pytest services/spotify-worker/tests` (run from repo root). Coverage: extractor edge cases (multi-artist, collab, remix-in-title, missing/blank ISRC, local/podcast/removed skip, duration coercion); checksum determinism + reorder/append sensitivity; token store roundtrip + atomic writes + corrupt-file recovery; expiry leeway math; OAuth code exchange happy path + 400 failure; refresh keeps the old refresh_token when Spotify omits it; TokenManager cache-hit avoids network; force_refresh on 401; SpotifyClient bearer header injection, 401-refresh-and-retry, 404 → `PlaylistNotFoundError`, transient 5xx retry, persistent 5xx → `SpotifyAPIError`, three-page pagination walks offset, size cap aborts before pagination; ingestion: parse playlist id from URI/URL/bare; first-import N tracks → N `track.discovered` + 1 `playlist.imported`; re-import unchanged → zero events; snapshot change with appended tracks emits only the delta; multi-artist payload joins correctly in both DB and event; skipped items don't persist; size cap raises; published payloads round-trip through `parse_event`; `playlists.checksum` stores the snapshot id verbatim.

API changes:
- `services/api/db/migrations.py` — `_build_config` now resolves `script_location` to `SERVICE_ROOT / "migrations"` (absolute) so the alembic helper works regardless of cwd. Without this, `pytest` invocations from outside `services/api/` (including `services/spotify-worker/tests/`) fail to bootstrap the test DB. No behavioral change for the api-service path.
- `shared/config/settings.py` — added `spotify_token_path: str = Field(default="./data/spotify_tokens.json", alias="SPOTIFY_TOKEN_PATH")`. `.env.example` now templates `SPOTIFY_TOKEN_PATH`.
- No FastAPI route changes. `POST /playlists/sync` (the api-service trigger end of the REST flow) is not yet wired — see Known issues.

Schema changes: none (Postgres untouched). `playlists.checksum` is now populated with Spotify's `snapshot_id` directly when available (falls back to a SHA-256 of the ordered uri list otherwise) — pure runtime behavior, no DDL.

Frozen-file changes (authorized arch-revision):
- `WORKER_CONTRACTS.md` revision 1 → 2, frozen_at → 2026-05-10. The `spotify-worker` row's Input column changed from `playlist.imported (also accepts on-demand REST trigger…)` to "On-demand REST trigger from api-service (POST /playlists/sync — wired in a later chain). No queue input." The Output column now lists both `playlist.imported` and `track.discovered`. Added a paragraph clarifying that the universal queue-worker contract (consumer group, PEL retries, gear-bracketed tick loop) does not apply to spotify-worker — it is request-response. The `[1h, 6h, 24h]` retry policy is reserved for per-track stages downstream; spotify-worker does inline `[1s, 4s, 16s]` retries on transient Spotify failures within a single ingestion request.

Resolved questions:
- `open-questions.md` — "Maximum realistic playlist size in tracks" → 2,500. Affects: `services/spotify-worker/app/ingestion.py` (`MAX_PLAYLIST_TRACKS=2_500`). Spotify pages 100/request, ≤25 paginated calls, ~2.5MB peak memory; no streaming required.

Known issues:
- The api-service `POST /playlists/sync` route that wraps `PlaylistIngestionService.import_playlist` is **not wired** in this chain. The CLI is the only trigger. Wire it during Chain 10 (frontend foundation) or in a small follow-up — the service is a drop-in: open a `session_scope`, build a `SpotifyClient` from the request-scoped httpx client + `TokenManager`, call `import_playlist`. No further refactor needed.
- The OAuth callback endpoint at `SPOTIFY_REDIRECT_URI` (defaults to `http://localhost:8000/auth/spotify/callback`) is not implemented. The user opens the auth URL, copies the `?code=` param from the redirect (which 404s), and runs `auth-exchange --code <code>` manually. A 30-line FastAPI route on the api-service can replace this when convenient.
- `services/spotify-worker/` is not added to `docker-compose.yml`. The Dockerfile builds, but invocation is currently via `docker compose run --rm` against an ad-hoc image build. Add a `profiles: ["spotify"]` service entry plus a `data/` bind-mount for `SPOTIFY_TOKEN_PATH` when wiring the api-service trigger.
- Removed-track semantics: when a Spotify playlist drops a track, the corresponding `tracks` row is left in place (no `removed_at` column in V1 schema). The next chain that needs reconciliation can either add a column (arch-revision to DATABASE_SCHEMA.md) or treat removal as out-of-scope per the V1 storage policy.
- Inline retry policy is bounded `[1s, 4s, 16s]` (~21s worst-case latency added). If Spotify rate-limits us, the user-visible behavior is a slow sync; the broader `[1h, 6h, 24h]` retry policy doesn't apply because this is not a queue-driven worker. If sustained 429s become an issue, surface them as a dedicated `RateLimited` exception and let the api-service decide whether to schedule a retry.
- `SpotifyClient` does not yet honor 429 `Retry-After` headers explicitly — a 429 falls through to the generic `>=400` branch and raises `SpotifyAPIError`. Fine for now (Spotify rarely 429s an authenticated, paginated playlist read), but worth a follow-up if observed.
- `playlists.updated_at` is not bumped on a snapshot change. The column has a server-default of `NOW()` on insert; we update `name` and `checksum` on existing rows but rely on Postgres's lack of an `ON UPDATE` trigger — `updated_at` therefore reflects insert-time only. If Chain 10 surfaces a "last synced" badge, set `updated_at = NOW()` in `PlaylistRepository.update_checksum` (one-line change in services/api/db/repositories/playlists.py) or add a server-side trigger via an arch-revision.

Next tasks: Chain 5 (Normalization Engine) per `prompts/build/05-normalization.md`. Consumes `track.discovered` (the events this chain emits) and emits `track.normalized`. First real `BaseWorker` subclass, so Chain 3's contract finally gets exercised end-to-end. No open-questions.md blocker named for Chain 5.

## Milestone history

- Chain 4 (2026-05-10): Spotify ingestion service (REST-triggered, not a BaseWorker subclass). OAuth helpers + atomic token store, paginated Spotify client with 401-refresh/transient retries, ingestion orchestrator with snapshot-based delta + per-track upsert, CLI. 52 tests green. Arch-revision to WORKER_CONTRACTS.md (rev 1 → 2) clarifying the trigger model. Archived: docs/history/2026-05-10-chain-3.md
- Chain 3 (2026-05-10): Redis-streams queue layer (publisher, consumer, retry, DLQ, gear lever) + `BaseWorker` universal contract; 46 tests green via fakeredis. Archived: docs/history/2026-05-10-chain-2.md
- Chain 2 (2026-05-10): SQLAlchemy 2.x models + Alembic 0001 baseline + repository layer + auto-migration on api boot. Archived: docs/history/2026-05-10-chain-1.md
- Chain 1 (2026-05-10): Docker Compose foundation (redis + postgres + FastAPI api), shared config, JSON logging, /health, pytest. Archived: docs/history/2026-05-09-workspace.md
- Workspace established (2026-05-09): all planning docs and prompts created. Archived: docs/history/2026-05-09-workspace.md
