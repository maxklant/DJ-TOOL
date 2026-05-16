---
type: decision
project: dj-tool
created: 2026-05-14
updated: 2026-05-14
confidence: high
---

# slskd runs as a docker-compose service with NO_AUTH, not on the host

## Context

The pipeline needs slskd (the Soulseek bridge) reachable by the search-worker and download-worker. slskd was not running anywhere. Options were: install slskd on the Windows host and reach it via `host.docker.internal`, or run it as a compose service.

## Decision

Add `slskd/slskd:latest` as a compose service with `SLSKD_NO_AUTH=true`, port bound to `127.0.0.1:5030` only. Workers reach it via `SLSKD_HOST=http://slskd:5030` (compose DNS). Soulseek creds come from `.env`.

## Why

- One `docker compose up` brings the whole stack — no separate host install to keep in sync.
- `NO_AUTH` is acceptable because slskd is only on the internal compose network; the web UI port is bound to `127.0.0.1` so nothing off-machine can reach it. The api-key our workers send is simply ignored.
- slskd's own `SLSKD_API_KEY` env expects a `role=...;cidr=...;<key>` format, which collides with the raw key our workers read from the same `.env` — `NO_AUTH` sidesteps the whole conflict.

## Why

- slskd does NOT auto-create its `incomplete/` directory — `C:/dj-tool/downloads/incomplete` must pre-exist on the host or slskd crash-loops with "non-existent directory".

## Reference

- `docker-compose.yml` — `slskd` service definition
- conversation 2026-05-14, decided via AskUserQuestion ("Voeg slskd toe aan docker-compose")

## Promote candidate?

YES — "run a third-party daemon as a compose service with auth disabled on the internal network + 127.0.0.1-bound UI port" is a reusable infra pattern. Duplicate written to `.brain/_promote/`.
