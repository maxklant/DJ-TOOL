---
type: decision
project: dj-tool
created: 2026-05-14
updated: 2026-05-14
confidence: high
---

# Spotify ingestion code lives in shared/spotify_ingest/, not in the worker

## Context

`POST /ingest/spotify` was added to the api-service so playlists can be imported from the dashboard UI. The ingestion logic already existed inside `services/spotify-worker/app/` and was imported as `from app.x` — but `app` is also the api-service's own package name, so the api could not import it directly.

## Decision

Move the 5 ingestion modules (`auth`, `checksum`, `extractor`, `spotify_client`, `ingestion`) out of `services/spotify-worker/app/` into `shared/spotify_ingest/`, so both the spotify-worker CLI and the api import one copy.

## Why

- Avoids a top-level package-name collision (`app` vs `app`) without renaming either service's package.
- No code duplication — the alternative (copying the modules into `services/api/app/spotify_ingest/`) would have forked the logic.
- `shared/` is already on every service's image (`COPY shared /app/shared`), so no Dockerfile changes were needed for the api to pick it up.

## Reference

- `shared/spotify_ingest/` (new package)
- `services/api/app/routes/ingest.py`
- `services/spotify-worker/app/cli.py` (imports updated)
- conversation 2026-05-14, decided via AskUserQuestion ("Move to shared/spotify_ingest/")

## Promote candidate?

YES — "extract shared code into `shared/` rather than duplicate, to dodge a package-name collision" is a reusable monorepo pattern. Duplicate written to `.brain/_promote/`.
