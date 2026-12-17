---
status: frozen
frozen_at: 2026-12-17
revision: 6
budget_tokens: 6000
---

<!-- rev 6 (2026-12-17): Chain 16: library-scanner marks wanted_tracks found after scans that changed files. -->

<!-- rev 5 (2026-12-17): Chain 13 added library-analyzer. -->

<!-- rev 4 (2026-12-17): Chain 12 added library-scanner (periodic, not a BaseWorker subclass). -->

# WORKER_CONTRACTS

Pasted in any chain that builds or modifies a worker.

## Universal contract (every worker)

- Reads `system:gear` (Redis) before claiming a task. Backs off 30s if its lane's cap is exceeded.
- Validates incoming events against schemas in `EVENT_SCHEMAS.md`. Invalid → ack and log; do not block the stream.
- Idempotent: replaying the same `event_id` produces no observable side effects beyond what the first run produced.
- Wraps Postgres writes in transactions per event.
- Emits structured JSON logs (one line per event handled).
- Honors retry policy from `DOMAIN_RULES.md`: 3 attempts, `[1h, 6h, 24h]` backoff, then emit `review.requested` with `reason: failed_review` and set track status accordingly.
- Records each retry attempt in `retry_log`.

## spotify-worker (lane: hot)

| | |
|---|---|
| Input | On-demand REST trigger from api-service (`POST /playlists/sync` — wired in a later chain). No queue input. |
| Output | `playlist.imported` (one per ingestion run when changes are detected); `track.discovered` (one per newly discovered track) |
| DB writes | `playlists`, `tracks` |

Responsibilities:

- Spotify OAuth token refresh.
- Full playlist fetch + per-track field extraction (artist, title, duration_ms, spotify_uri, ISRC).
- Delta detection via `playlists.checksum` (Spotify `snapshot_id` is the canonical value). If unchanged, emit zero events.
- Duplicate-playlist detection (by `spotify_id`).
- Per-track delta on changed snapshots: only newly-present `spotify_uri`s within a playlist produce `track.discovered`; pre-existing rows are not re-emitted.

The universal queue-worker contract (consumer group, retry-via-PEL, DLQ, gear-bracketed tick loop) does NOT apply: spotify-worker is request-response, not stream-driven. It still uses the shared infrastructure (`EventPublisher`, structured logging, settings module) and emits events via the same Redis streams. Inline retries with exponential backoff handle transient Spotify API failures within a single ingestion request; the `[1h, 6h, 24h]` policy is reserved for per-track stages downstream.

## normalization-worker (lane: hot)

| | |
|---|---|
| Input | `track.discovered` |
| Output | `track.normalized` |
| DB writes | `tracks.normalized_name` |

Responsibilities:

- Apply normalization rules from `DOMAIN_RULES.md` (deterministic).
- Detect mix type (Extended / Original / Club / Edit / DJ Tool / Radio / unknown).
- Generate aliases for query expansion.
- Output is deterministic — same input always produces the same `normalized_query`.

## search-worker (lane: hot)

| | |
|---|---|
| Input | `track.normalized` |
| Output | `search.completed` |
| DB writes | `candidates` |

Responsibilities:

- slskd queries in the order defined in `DOMAIN_RULES.md` (Search Expansion).
- Result caching in Redis (`cache:search:<query_hash>`, TTL 24h).
- Duplicate-collapse: candidates with identical filename + uploader collapse to one row.
- Timeout per query: 30s. After timeout, move to next query.

## scoring-worker (lane: hot)

| | |
|---|---|
| Input | `search.completed` |
| Output | `candidate.scored` |
| DB writes | `candidates.score`, `candidates.confidence` |

Responsibilities:

- Compute score per candidate using mix-priority + quality + uploader-trust + penalties (`DOMAIN_RULES.md`).
- Emit `decision: auto | review | reject` based on confidence-gap thresholds.
- For `review` decisions: emit `review.requested`.
- For `auto` decisions: emit `candidate.scored` with the winner's id.

## download-worker (lane: hot)

| | |
|---|---|
| Input | `candidate.scored` (only when `decision=auto`) |
| Output | `download.completed` |
| DB writes | `downloads` |

Responsibilities:

- Download via slskd protocol.
- Bandwidth limiting (configurable per gear).
- Hash-on-receive (`hash_sha256`).
- Archive routing: when a duplicate keeper-decision picks an existing track, set `archived_at` and `delete_after = NOW() + 30 days` on the loser.

## validation-worker — Stage 1 (lane: hot)

| | |
|---|---|
| Input | `download.completed` |
| Output | `validation.completed` (stage=1) |
| DB writes | `validations` (stage=1) |

Responsibilities:

- Bitrate check (matches expected for codec).
- Codec validation (file is what it claims to be).
- Duration sanity: asymmetric (rev 3, 2026-06-07). Shorter than expected
  must be within −5%; longer than expected is allowed up to
  `DURATION_LONGER_MAX_RATIO`× (default 3×). Rationale: EDM Extended Mixes
  are the V1 target and Spotify reports the radio/album duration even when
  the catalogued track has a longer mix; the original symmetric ±5% rule
  rejected 100% of correctly-found Extended downloads.
- Metadata sanity (artist, title parse).
- Spectral quick-scan (FFT on a 5-second slice; check cutoff against thresholds in `DOMAIN_RULES.md`).
- If `suspicious=true`: emits `validation.completed` with `lane=hot, suspicious=true`, which a fan-out routes to the cold-lane Stage 2 queue.

## validation-worker — Stage 2 (lane: cold)

| | |
|---|---|
| Input | Stage 1 emissions where `suspicious=true` |
| Output | `validation.completed` (stage=2) |
| DB writes | `validations` (stage=2) |

Responsibilities:

- Full spectrogram analysis.
- Clipping detection.
- Transcode detection (fake-FLAC heuristics).
- Final `valid` outcome. If still inconclusive: emit `review.requested` with `reason: stage_2_inconclusive`.

## metadata-worker (lane: cold)

| | |
|---|---|
| Input | `validation.completed` (final, valid=true) |
| Output | `metadata.enriched` |
| DB writes | extends the file's tags via ffmpeg/mutagen; updates `tracks` cache fields |

Responsibilities:

- BPM detection (librosa).
- Camelot key conversion.
- Waveform image generation (peaks file for Wavesurfer.js).
- Embed BPM, key into the audio file's metadata.

## fingerprint-worker (lane: cold)

| | |
|---|---|
| Input | `validation.completed` (final, valid=true) |
| Output | `fingerprint.completed` |
| DB writes | `fingerprints`, possibly updates `downloads` (archive losers) |

Responsibilities:

- Chromaprint generation.
- Duplicate detection per `DOMAIN_RULES.md` (signals + keep-priority).
- If duplicate: archive the loser per Storage policy.
- Runs in parallel with metadata-worker; both consume the same event.

## export-worker (lane: cold)

| | |
|---|---|
| Input | `metadata.enriched` (when `fingerprint.completed.kept=true`) |
| Output | `library.exported` |
| DB writes | `tracks.status = 'exported'` |

Responsibilities:

- Build Rekordbox-compatible folder hierarchy.
- Embed final metadata (artist, title, album, BPM, key) into file tags.
- Move/copy file into the export path.
- (Future: write Rekordbox XML.)

## library-scanner (periodic, Chain 12)

| | |
|---|---|
| Input | timer (`LIBRARY_SCAN_INTERVAL_S`, default 900 s) or Redis key `library:scan:requested` (set by `POST /library/scan`) |
| Output | none (no events); status in Redis hash `library:scan:status` |
| DB writes | upserts `library_tracks` keyed on `rel_path`; sets `missing_since` for files that disappeared; after a scan that changed or flagged files, sets `wanted_tracks.status = 'found'` (+ `library_track_id`, `found_at`) for wanted entries that now have a matching track (Chain 16) |

Responsibilities:

- Walk `NAS_LIBRARY_PATH` (mounted read-only); skip hidden and `_`-prefixed folders.
- Read tags only for new or changed files (size or mtime differs); normalise key tags to Camelot.
- Never modify, move or delete files in the library.
- If the folder is missing, or empty while rows exist, flag nothing (unmounted NAS) and retry after 60 s.
- Refresh `worker:heartbeat:library-scanner` (TTL 90 s) while idle and between batches, like BaseWorker.
- Not gear-controlled: it reads tags only, no audio analysis, so its load is small.
- Chain 16: the wanted-list match (`WantedRepository.match_library`, rules in `shared/library/wanted.py`) runs in its own transaction after the scan; if it fails, the scan still counts as done and the error is logged. The status hash gains `wanted_found`.

## library-analyzer (cold lane, Chain 13)

| | |
|---|---|
| Input | `library_tracks` rows with `camelot_key IS NULL AND key_analyzed_at IS NULL AND missing_since IS NULL`, oldest first |
| Output | none (no events); progress in Redis hash `library:keys:status` |
| DB writes | `camelot_key` + `key_source='analysis'` + `key_analyzed_at`, or `key_analyzed_at` + `key_error` on failure |

Responsibilities:

- Take a `cold` slot from the GearLever for every track (quiet = paused, normal = one at a time); never more than 2 in parallel, also in turbo.
- Analyse a 120 s excerpt starting 25 % into the track with the shared Krumhansl-Schmuckler detector (`shared/audio_io/key.py`).
- Each track is analysed once; failures are recorded, not retried.
- Never write to the audio file.
- Refresh `worker:heartbeat:library-analyzer` while idle and after each batch.
