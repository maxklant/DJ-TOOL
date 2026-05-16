---
type: learning
project: dj-tool
created: 2026-05-14
updated: 2026-05-14
confidence: high
---

# BaseWorker must read before acquiring a gear slot, or idle workers starve busy ones

## What happened

After wiring all 9 workers into compose, the pipeline deadlocked: 800 tracks sat at `track.discovered`, `track.normalized` stayed at 0, every worker logged only `gear_cap_exceeded`. Root cause: `BaseWorker._tick` acquired a gear-lever slot *before* the blocking `XREADGROUP` read. A worker that won a slot then blocked up to 5 s (`DEFAULT_BLOCK_MS`) on an *empty* stream while still holding the slot; workers that lost the race slept 30 s (`GEAR_BACKOFF_SECONDS`) and re-raced. With 5 hot workers contending for 2 `normal`-gear slots, the 2 idle slot-holders cycled every 5 s and kept re-winning, while the worker that actually had 800 messages was perpetually starved.

## Lesson

A concurrency cap must gate *doing work*, not *waiting for work* — read the queue first (no slot held), then acquire a slot only when there is real work to process.

## Why it matters

The gear lever's intent is to cap concurrent *processing*. Acquiring before the blocking read inverts that: idle workers consume the cap. Symptom (`gear_cap_exceeded` spam + zero throughput) looks like a config/deadlock issue, not a logic bug, so it is easy to misdiagnose as "set the gear higher". The fix is structural: in `_tick`, read pending PEL entries first, then the new-message blocking read, *then* `gear.try_acquire`. Read pending before new — `XREADGROUP '>'` adds new messages to the PEL, so reading pending afterwards would double-count them. `RetryScheduler.is_due()` returns True for never-scheduled events, so messages left in the PEL after a failed acquire are picked up cleanly next tick — no orphans.

## Reference

- `shared/worker/base.py` — `_tick`, `_process_pending`, `_process_pending_due`
- Source (verbatim, from `current-state.md` V1-Integration delta):
  > **`shared/worker/base.py` `_tick` starvation fix.** Workers acquired a gear slot *before* the blocking stream read, so an idle worker holding a slot on an empty 5s read starved the workers that actually had messages — the whole pipeline deadlocked at `track.normalized = 0`. `_tick` now reads pending + new messages FIRST (no slot held), and only acquires a slot when there is real work.
- 278 worker tests green after the fix.

## Promote candidate?

YES — "gate the work, not the wait" applies to any worker/semaphore pattern. Duplicate written to `.brain/_promote/`.
