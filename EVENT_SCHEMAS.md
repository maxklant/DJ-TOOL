---
status: frozen
frozen_at: 2026-05-09
revision: 1
budget_tokens: 6000
---

# EVENT_SCHEMAS

All events are JSON payloads delivered via Redis streams (`queue:<event_type>`). Every event carries an `event_id` (UUID) for idempotency and (where lane-relevant) a `lane: "hot" | "cold"` field.

## Common envelope

Every event includes:

```json
{
  "event_id": "uuid",
  "emitted_at": "2026-05-09T12:34:56Z",
  "emitter": "spotify-worker",
  "lane": "hot"
}
```

The schemas below show only the event-specific fields; the envelope is implicit.

## playlist.imported

```json
{
  "playlist_id": "uuid",
  "spotify_id": "string",
  "name": "string",
  "track_count": 0,
  "imported_at": "timestamp"
}
```

Emitted by: `spotify-worker`. Consumed by: nobody directly — used to derive `track.discovered` events. Lane: `hot`.

## track.discovered

```json
{
  "track_id": "uuid",
  "playlist_id": "uuid",
  "artist": "string",
  "title": "string",
  "duration_ms": 0,
  "spotify_uri": "string",
  "isrc": "string|null"
}
```

Emitted by: `spotify-worker`. Consumed by: `normalization-worker`. Lane: `hot`.

## track.normalized

```json
{
  "track_id": "uuid",
  "normalized_query": "string",
  "mix_type": "Extended|Original|Club|Edit|DJ Tool|Radio|unknown",
  "aliases": ["string"]
}
```

Emitted by: `normalization-worker`. Consumed by: `search-worker`. Lane: `hot`.

## search.completed

```json
{
  "track_id": "uuid",
  "candidate_count": 0,
  "search_time_ms": 0
}
```

Emitted by: `search-worker`. Consumed by: `scoring-worker`. Candidates themselves are persisted to Postgres (`candidates` table) — this event is just the trigger. Lane: `hot`.

## candidate.scored

```json
{
  "track_id": "uuid",
  "candidate_id": "uuid",
  "score": 0,
  "confidence": 0.0,
  "decision": "auto|review|reject",
  "gap_to_runner_up": 0
}
```

Emitted by: `scoring-worker`. Consumed by: `download-worker` (only when `decision=auto`) or surfaced to the dashboard (when `decision=review`). Lane: `hot`.

## download.completed

```json
{
  "track_id": "uuid",
  "candidate_id": "uuid",
  "path": "string",
  "filesize": 0,
  "hash_sha256": "string"
}
```

Emitted by: `download-worker`. Consumed by: `validation-worker` (Stage 1). Lane: `hot`.

## validation.completed

```json
{
  "track_id": "uuid",
  "stage": 1,
  "valid": true,
  "fake_flac": false,
  "spectral_cutoff_hz": 0,
  "bitrate": 0,
  "suspicious": false,
  "reason": "string|null"
}
```

Emitted by: `validation-worker`. Two distinct emissions per track:

- **Stage 1** (lane: `hot`): always emitted. If `suspicious=true`, fans out a `validation.requested` event for Stage 2.
- **Stage 2** (lane: `cold`): only emitted for Stage 1 suspicious files. Sets final `valid` outcome.

Consumed by: `metadata-worker` (only when Stage 1 valid+not-suspicious, or Stage 2 valid), `fingerprint-worker` (in parallel with metadata).

## metadata.enriched

```json
{
  "track_id": "uuid",
  "bpm": 0,
  "camelot_key": "string",
  "waveform_path": "string",
  "waveform_generated": true
}
```

Emitted by: `metadata-worker`. Consumed by: `export-worker`. Lane: `cold`.

## fingerprint.completed

```json
{
  "track_id": "uuid",
  "chromaprint_hash": "string",
  "duplicate_of_track_id": "uuid|null",
  "kept": true
}
```

Emitted by: `fingerprint-worker`. Consumed by: nobody synchronously — drives dedup state in Postgres. If `duplicate_of_track_id` is set, the loser is archived per Storage policy. Lane: `cold`.

## library.exported

```json
{
  "track_id": "uuid",
  "export_path": "string",
  "exported_at": "timestamp"
}
```

Emitted by: `export-worker`. Terminal event for the happy path. Lane: `cold`.

## retry.scheduled

```json
{
  "track_id": "uuid",
  "stage": "search|download|validation",
  "attempt": 1,
  "next_attempt_at": "timestamp",
  "reason": "string"
}
```

Emitted by: any worker that hits a recoverable failure. Drives the `retry:*` Redis keys. Lane: matches the failing stage's lane.

## review.requested

```json
{
  "track_id": "uuid",
  "candidate_ids": ["uuid"],
  "reason": "confidence_gap|stage_2_inconclusive|failed_review",
  "queued_at": "timestamp"
}
```

Emitted by: `scoring-worker` or `validation-worker` (Stage 2) or any worker after 3 failed retries. Surfaces in the dashboard's review tab. Lane: matches the source stage's lane.
