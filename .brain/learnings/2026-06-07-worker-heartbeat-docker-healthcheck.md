---
type: learning
project: dj-tool
created: 2026-06-07
confidence: high
---

# Long-running Python workers need an active liveness signal — process-alive ≠ doing work

## What happened

After a `docker compose up -d --build search-worker`, the container came
up healthy at the Docker level (process running, no error exit), but
produced **zero log output** and processed **zero events for 30+ minutes**.
Manual `docker restart` fixed it instantly — the new container then
logged + processed normally.

Root cause was never reproduced. Hypotheses: a Python import-time hang,
an asyncio loop initialization race, or a slskd-client session that
hung on startup. The PEL had read events that were never acked.

The pipeline silently degraded: tracks sat in `normalized` state,
candidates count stalled, the user (the operator) had no way to know
without checking logs.

## Lesson

A long-running worker process being "alive" (PID exists, container Up)
is **not the same** as the worker doing useful work. Auto-recovery
requires an active liveness signal that the worker has to actively
refresh — passive checks (process check, port listen) cannot detect a
silently-stuck event loop.

The minimum viable pattern:

1. Worker writes a TTL'd "heartbeat" key on every tick (active proof
   that the event loop is rotating).
2. External healthcheck (Docker, k8s liveness probe, monit, whatever)
   queries that key.
3. Missing key (because TTL expired) = unhealthy = restart.
4. TTL > worst-case tick time so a busy worker on a long batch doesn't
   flap. Here: 90s TTL, 30s healthcheck interval, 2 retry attempts.

## Why it matters

- Without this: silent failures persist until a human notices, which
  could be hours/days. For a personal-use pipeline this is annoying;
  for any shared/team tool it's a credibility killer.
- The pattern is **passive on the framework side** (just `redis.set`
  with TTL) but **active on the application side** (refresh on every
  tick). That's the right trade-off: cheap probe, semantically rich
  signal.
- Per-tick heartbeat survives idle ticks (no messages, just empty
  XREADGROUP). Don't gate heartbeat on "did I do real work" — that
  would mark idle-but-healthy workers as dead.

## Reference

- `shared/worker/base.py` — `_heartbeat()` method, called from `start()`
  and at top of every `_tick()`. `HEARTBEAT_KEY_FMT`, `HEARTBEAT_TTL_S`.
- `shared/worker/healthcheck.py` — standalone Python module invoked by
  Docker healthcheck (`python -m shared.worker.healthcheck <worker>`).
- `docker-compose.yml` — `healthcheck` block on every worker service,
  `restart: unless-stopped` on `x-worker-base` anchor.

## Promote candidate?

Yes — the pattern `active liveness signal via TTL'd key + external
probe + auto-restart` is one of the most reusable ops patterns there
is. Applies to any long-running consumer (Kafka, RabbitMQ, SQS, Redis
streams). Worth promoting to `Second Brain/20-patterns/ops/`.
