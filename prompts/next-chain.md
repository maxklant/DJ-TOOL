# Next-Chain Session Opener — Chain 9 (Metadata Intelligence)

Paste or reference this file at the start of the Chain 9 session. It bundles:
1. The standard session-bootstrap reminder.
2. Notes on which Chain-8 artifacts Chain 9 reuses (no open-question blockers this chain).
3. The handoff context from Chain 8 that does not appear cleanly in `current-state.md` (interfaces the new workers will consume).

> **This file is a rolling artifact.** It is rewritten at the end of each chain to brief the next chain. After Chain 9 completes, replace its contents with the Chain 10 opener.

---

## 1. Session bootstrap

1. Read `CLAUDE_RULES.md` first.
2. Run `/start-build-chain 9` — that prints the canonical required-context list (CLAUDE.md, MASTER_SPEC.md, DOMAIN_RULES.md Duplicate detection, ARCHITECTURE.md Pipeline lanes — cold, EVENT_SCHEMAS.md sections validation.completed + metadata.enriched + fingerprint.completed + library.exported, WORKER_CONTRACTS.md sections metadata-worker + fingerprint-worker + export-worker, DATABASE_SCHEMA.md tables fingerprints + downloads, current-state.md) and the full chain-9 prompt body.
3. **No open-question blockers** for Chain 9 — proceed directly to implementation. All tunable thresholds (dedup keep-priority, duration-proximity ±2s, etc.) trace to DOMAIN_RULES.md.
4. Stay inside the chain-9 `## Out of scope` boundary.
5. End the session with the compression ritual from `CONTEXT_COMPRESSION.md`.

---

## 2. Chain-8 → Chain-9 handoff context

Things to know that aren't trivially derivable from reading the frozen specs.

### 2a. All three workers consume `validation.completed`, filter differently

`metadata-worker` and `fingerprint-worker` both run in the cold lane on `validation.completed`. Filter conditions:

- **Process when:** (`stage==1 AND valid AND NOT suspicious`) OR (`stage==2 AND valid`)
- **Ack-skip otherwise** — including non-valid Stage 1, suspicious Stage 1 (Stage 2 will re-emit the final verdict), and any invalid emissions.

This mirrors Chain 8's `Stage2Worker` filter pattern. The two cold-lane terminal points (Stage 1 hot-lane finish, Stage 2 cold-lane finish) both produce `valid` emissions that converge on this filter.

`export-worker` consumes `metadata.enriched` (not `validation.completed`), but only acts on tracks where `fingerprint.completed.kept=true`. Two viable designs: (a) export-worker reads BOTH streams and joins by track_id; (b) fingerprint-worker emits a fan-out event when `kept=true`. Chain 8 didn't pre-decide — chain-9 author picks. Recommendation: (a) — fewer event types, joins via the existing `downloads.archived_at IS NULL` invariant.

### 2b. Archive helpers are already written

Chain 8 wrote two helpers in `services/download-worker/app/archive.py`:
- `schedule_archive(download, *, retention_days=30, now)` — mutates `archived_at` + `delete_after` in place, idempotent on re-archival.
- `move_to_archive(*, src_path, archive_dir, name)` — FS move with idempotent no-op when src already inside archive_dir.

`fingerprint-worker`'s dedup-loser routing imports both. Cross-service import (`from services.download_worker.app.archive import ...`) is a smell but acceptable for V1 — Chain 9 can promote them to `shared/library/archive.py` if the friction is real.

### 2c. Chromaprint hash isn't on `validations`

Chain 8's `Stage2Worker` calls `Fingerprinter.fingerprint(path)` and gets the hash back, but doesn't persist it (`validations` table has no `chromaprint_hash` column — that lives in `fingerprints` per DATABASE_SCHEMA.md). The hash is logged in the Stage 2 result's in-memory `Stage2Result.chromaprint_hash` but evaporates when the worker exits. **Chain 9's `fingerprint-worker` must regenerate the hash via fpcalc** — don't try to read it off the validations row. The `FpcalcFingerprinter` class is ready to reuse from `services/validation-worker/app/audio_io.py`; either factor it into `shared/` or duplicate.

### 2d. Audio I/O Protocol pattern

Chain 8 introduced two Protocols in `shared/validation/models.py`:
- `AudioReader` — `read_metadata(path)` + `load_samples(path, max_seconds=None)`
- `Fingerprinter` — `fingerprint(path)`

Production impls live in `services/validation-worker/app/audio_io.py` (`MutagenSoundfileReader`, `FpcalcFingerprinter`). Chain 9's metadata-worker can either:
1. Import and reuse `MutagenSoundfileReader` directly (cross-service import).
2. Promote both Protocols + adapters to a new `shared/audio_io/` module.

Recommendation: option 2 — three workers (validation, metadata, fingerprint) all need real audio I/O and a shared module is cleaner than three duplicates. Cost: one new module + path move.

**libsndfile-only limitation:** `MutagenSoundfileReader.load_samples` works for FLAC/WAV but NOT MP3/AAC. metadata-worker's BPM detection runs through librosa which has its own MP3 path via audioread/ffmpeg; design accordingly. Stage 2 in production may also need an ffmpeg fallback — deferred from Chain 8.

### 2e. Status flow Chain 9 owns

```
PENDING_ENRICHMENT  (cold-lane entry; Chain 8 puts it here)
  → ENRICHING       (metadata-worker starts BPM/key/waveform)
  → FINGERPRINTED   (fingerprint-worker completes Chromaprint + dedup)
  → EXPORTED        (export-worker writes to MUSIC_LIBRARY_PATH → EXPORT_PATH)
```

metadata-worker and fingerprint-worker run in **parallel** (both consume `validation.completed`) — neither blocks the other. They should both check-and-advance with the "only advance from expected state" pattern (`PENDING_ENRICHMENT → ENRICHING` for metadata; `ENRICHING → FINGERPRINTED` for fingerprint; the order is "metadata advances first, fingerprint advances after"). If they race, the loser's transition no-ops and the order is fine.

### 2f. Deterministic event_id namespaces

Chain 5 uses `NORMALIZATION_NAMESPACE`.
Chain 6 uses `SEARCH_NAMESPACE = c4e1a8d2-9f3b-4d5c-8a7e-2b6f5c4d3a1f`.
Chain 7 uses `SCORING_NAMESPACE = d8f3c9e1-7a2b-4c6d-9e5f-3a8b1c7d2e4f`.
Chain 8 uses `DOWNLOAD_NAMESPACE = e9b4d2a1-7c3f-4e8d-92b6-5f1a8c7d3b6e` and `VALIDATION_NAMESPACE = f3a7c8b2-1d4e-4a9f-83c5-6b2e9d8a7f1c`.

Chain 9 should mint three more (one per worker), each a fresh UUID literal. Standard derivation: `uuid5(NAMESPACE, f"<event_type>:<input_event_id>")`.

### 2g. Existing service layout to mirror

`services/validation-worker/` is the freshest reference (two BaseWorker subclasses in one codebase). For Chain 9, three separate services is cleaner (different lanes, different filter logic, different DSP deps). Each follows:

```
services/<worker-name>/
  __init__.py
  conftest.py          # sys.path shim
  pytest.ini
  Dockerfile           # apt deps if needed (ffmpeg, libchromaprint-tools)
  requirements.txt
  app/
    __init__.py
    __main__.py        # SIGINT/SIGTERM handler entrypoint
    worker.py          # BaseWorker subclass
    # plus helper modules
  tests/
    __init__.py
    conftest.py        # fakeredis + clock + db_sessionmaker fixtures
    test_worker.py
```

For tests that read DB state AFTER the worker's session commits, use `.execution_options(populate_existing=True)` on the select to overwrite the session's identity-map cache. Direct examples in every existing worker's test_worker.py.

For replay short-circuits that read existing DB rows, **snapshot the row's fields into a frozen dataclass INSIDE the session** before exiting — accessing ORM-bound attributes outside the session raises `DetachedInstanceError`. Chain 8 hit this and the pattern is documented in `services/validation-worker/app/worker.py:Stage1Worker.handle()`.

### 2h. No docker-compose entry exists for any worker yet

The deferral from Chains 4–8 carries forward: `services/normalization-worker`, `services/search-worker`, `services/scoring-worker`, `services/download-worker`, AND BOTH `services/validation-worker` stages (one per `VALIDATION_STAGE`) are NOT yet in `docker-compose.yml`. Chain 9 may add the new three plus wire all eight in at once, OR continue the deferral. User's call; either is consistent with the existing pattern.

### 2i. Test infrastructure

- `dj_tool_test` Postgres database is shared across all worker suites; alembic migrations run once per session.
- `fakeredis.aioredis.FakeRedis(decode_responses=True)` is the standard Redis fixture; no real Redis needed for tests.
- Audio fixtures: `services/validation-worker/tests/fixtures/generator.py` synthesizes FLAC + WAV at session start via numpy + soundfile (no committed binaries, no ffmpeg needed for the fixtures themselves). Chain 9 metadata-worker tests may need to import from there (or duplicate the generator) — for BPM/key tests you'll want known-BPM signals, which `make_wideband_signal` doesn't produce. Recommend a new `make_tone_at_bpm` helper that creates a click track at a known BPM (8th-note pulses with controlled spacing).

---

## 3. Hard reminders (from CLAUDE_RULES.md)

- Do not modify any file with `status: frozen` in its YAML frontmatter without an explicit `arch-revision:` commit.
- Stay inside the chain's `## Out of scope (DO NOT TOUCH)` block. Chain 9's out-of-scope is: frontend (Chains 10–11), ML / advanced cue AI (V2+), Rekordbox XML (V2).
- Output diffs for existing files; full content only for new files.
- End the session with the compression prompt and update `current-state.md` per the ritual.
