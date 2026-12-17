---
status: frozen
frozen_at: 2026-12-17
revision: 8
budget_tokens: 6000
---

<!-- rev 8 (2026-12-17): Chain 17 added dj_sets.source/source_key and wanted origin 'rekordbox' (migration 0009). -->

<!-- rev 7 (2026-12-17): Chain 16 added wanted_tracks (migration 0008). -->

<!-- rev 6 (2026-12-17): Chain 14 added dj_sets + dj_set_tracks (migration 0007). -->

<!-- rev 5 (2026-12-17): Chain 13 added key_source / key_analyzed_at / key_error to library_tracks (migration 0006). -->

<!-- rev 4 (2026-12-17): Chain 12 added library_tracks (read-only index of the NAS library, filled by library-scanner). See migration 0005. -->

<!-- rev 3 (2026-06-07): added tracks.bpm REAL + tracks.camelot_key TEXT for
     ingest-time Spotify audio-features enrichment and metadata-worker
     librosa overwrite. See migration 0004. -->


# DATABASE_SCHEMA — PostgreSQL (V1)

Pasted in Chain 2 (database layer) and any worker chain that touches DB.

All tables use `id UUID PRIMARY KEY DEFAULT gen_random_uuid()`. All timestamp columns use `TIMESTAMPTZ`. All `*_at` columns default to `NOW()` on insert unless otherwise noted.

## tracks.status enum

```sql
CREATE TYPE track_status AS ENUM (
  'discovered',
  'normalized',
  'searching',
  'scored',
  'downloading',
  'downloaded',
  'validating',
  'pending_enrichment',
  'enriching',
  'fingerprinted',
  'exported',
  'rejected',
  'failed_review'
);
```

`pending_enrichment` is the hot-lane completion state; the cold lane moves the track through `enriching` → `fingerprinted` → `exported`. `failed_review` is set after retry exhaustion.

## playlists

```sql
CREATE TABLE playlists (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  spotify_id TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  checksum TEXT NOT NULL,
  imported_at TIMESTAMPTZ DEFAULT NOW(),
  updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_playlists_checksum ON playlists(checksum);
```

`checksum` is a hash of the track-id list. Used for delta detection: if the checksum is unchanged on re-import, no events are emitted.

## tracks

```sql
CREATE TABLE tracks (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  playlist_id UUID NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
  artist TEXT NOT NULL,
  title TEXT NOT NULL,
  normalized_name TEXT,
  duration_ms INTEGER NOT NULL,
  spotify_uri TEXT NOT NULL,
  isrc TEXT,
  status track_status NOT NULL DEFAULT 'discovered',
  -- rev 3: BPM + Camelot key for DJ workflow. Populated at ingest via
  -- Spotify Audio Features (free, instant) and overwritten by the
  -- metadata-worker after librosa analysis (more accurate, especially
  -- for EDM tracks where Spotify sometimes halves/doubles the tempo).
  bpm REAL,
  camelot_key TEXT,
  created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_tracks_playlist ON tracks(playlist_id);
CREATE INDEX idx_tracks_status ON tracks(status);
CREATE INDEX idx_tracks_normalized ON tracks(normalized_name);
```

## candidates

```sql
CREATE TABLE candidates (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  track_id UUID NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
  uploader TEXT NOT NULL,
  filename TEXT NOT NULL,
  size BIGINT,
  bitrate INTEGER,
  codec TEXT,
  score INTEGER NOT NULL,
  confidence REAL NOT NULL,
  source TEXT NOT NULL DEFAULT 'slskd',
  download_url TEXT,
  created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_candidates_track ON candidates(track_id);
CREATE INDEX idx_candidates_score ON candidates(track_id, score DESC);
```

`size` is the file's byte size as reported by slskd on the search response. The download-worker must pass it back to slskd when initiating a transfer — slskd aborts the transfer if the size does not match the remote file. Nullable: older candidate rows predate this column (rev 2).

## downloads

```sql
CREATE TABLE downloads (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  track_id UUID NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
  candidate_id UUID NOT NULL REFERENCES candidates(id),
  file_path TEXT NOT NULL,
  hash_sha256 TEXT,
  filesize BIGINT,
  status TEXT NOT NULL DEFAULT 'completed',
  downloaded_at TIMESTAMPTZ DEFAULT NOW(),
  archived_at TIMESTAMPTZ,
  delete_after TIMESTAMPTZ
);
CREATE INDEX idx_downloads_track ON downloads(track_id);
CREATE INDEX idx_downloads_delete_after ON downloads(delete_after) WHERE delete_after IS NOT NULL;
```

`archived_at` and `delete_after` implement the alternates-cleanup policy from Storage policy in `MASTER_SPEC.md`. A nightly job (Chain 8 or later) deletes rows where `delete_after < NOW()`.

## validations

```sql
CREATE TABLE validations (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  track_id UUID NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
  stage SMALLINT NOT NULL CHECK (stage IN (1, 2)),
  bitrate INTEGER,
  spectral_cutoff_hz INTEGER,
  fake_flac BOOLEAN NOT NULL DEFAULT FALSE,
  clipped BOOLEAN NOT NULL DEFAULT FALSE,
  validation_score INTEGER NOT NULL,
  suspicious BOOLEAN NOT NULL DEFAULT FALSE,
  reason TEXT,
  validated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_validations_track_stage ON validations(track_id, stage);
```

## fingerprints

```sql
CREATE TABLE fingerprints (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  track_id UUID NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
  chromaprint_hash TEXT NOT NULL,
  duration_ms INTEGER NOT NULL,
  duplicate_of_track_id UUID REFERENCES tracks(id),
  created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_fingerprints_chromaprint ON fingerprints(chromaprint_hash);
CREATE INDEX idx_fingerprints_duplicate ON fingerprints(duplicate_of_track_id) WHERE duplicate_of_track_id IS NOT NULL;
```

## uploader_reputation

```sql
CREATE TABLE uploader_reputation (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  uploader_name TEXT NOT NULL UNIQUE,
  trust_score REAL NOT NULL DEFAULT 0.0,
  fake_flac_count INTEGER NOT NULL DEFAULT 0,
  successful_downloads INTEGER NOT NULL DEFAULT 0,
  updated_at TIMESTAMPTZ DEFAULT NOW()
);
```

## review_queue

```sql
CREATE TABLE review_queue (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  track_id UUID NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
  candidate_id UUID REFERENCES candidates(id),
  reason TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  queued_at TIMESTAMPTZ DEFAULT NOW(),
  reviewed_at TIMESTAMPTZ,
  decision TEXT
);
CREATE INDEX idx_review_status ON review_queue(status);
CREATE INDEX idx_review_track ON review_queue(track_id);
```

## retry_log (audit / replay)

```sql
CREATE TABLE retry_log (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  track_id UUID NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
  stage TEXT NOT NULL,
  attempt SMALLINT NOT NULL,
  failed_at TIMESTAMPTZ DEFAULT NOW(),
  reason TEXT NOT NULL,
  next_attempt_at TIMESTAMPTZ
);
CREATE INDEX idx_retry_log_track ON retry_log(track_id);
```

## library_tracks (Chain 12, NAS library)

One row per audio file in the read-only NAS library (`NAS_LIBRARY_PATH`). Filled
from the file's own tags by `library-scanner`; never written back to the file.
Rows are not deleted when a file disappears: `missing_since` is set instead, so
an unmounted NAS cannot wipe the table.

```sql
CREATE TABLE library_tracks (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  rel_path TEXT NOT NULL UNIQUE,          -- POSIX path relative to NAS_LIBRARY_PATH
  size_bytes BIGINT NOT NULL,
  mtime_ns BIGINT NOT NULL,               -- change detection together with size
  artist TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL DEFAULT '',         -- file name when the tag is empty
  genre TEXT,                             -- genre tag
  folder_genre TEXT,                      -- top-level folder (the sorter's genre)
  bpm REAL,
  camelot_key TEXT,                       -- normalised to Camelot (8A, 11B, ...)
  key_source TEXT,                        -- 'tag' (file) | 'analysis' (library-analyzer), Chain 13
  key_analyzed_at TIMESTAMPTZ,            -- set once per track, also on failure
  key_error TEXT,
  duration_ms INT,
  codec TEXT NOT NULL,                    -- flac | mp3 | wav | aiff | m4a
  bitrate_kbps INT,
  sample_rate INT,
  first_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  missing_since TIMESTAMPTZ
);
CREATE INDEX idx_library_tracks_bpm ON library_tracks(bpm);
CREATE INDEX idx_library_tracks_key ON library_tracks(camelot_key);
CREATE INDEX idx_library_tracks_folder_genre ON library_tracks(folder_genre);
CREATE INDEX idx_library_tracks_key_todo ON library_tracks(first_seen_at)
  WHERE camelot_key IS NULL AND key_analyzed_at IS NULL AND missing_since IS NULL;
```

A key tag in the file always wins. Without one, a key measured by the
library-analyzer survives re-tagging of the file (the scanner upsert keeps it).

## dj_sets / dj_set_tracks (Chain 14, set builder)

A set is an ordered list of NAS library tracks. The track list is rewritten
as a whole on every change, so `position` is always 0..n-1.

```sql
CREATE TABLE dj_sets (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  name TEXT NOT NULL,
  notes TEXT,
  source TEXT NOT NULL DEFAULT 'manual',   -- 'manual' | 'rekordbox' (Chain 17)
  source_key TEXT,                         -- Rekordbox playlist path, e.g. 'Gigs / Zaterdag'
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT ck_dj_sets_source CHECK (source IN ('manual', 'rekordbox'))
);
-- one set per imported playlist; a new import replaces its track list
CREATE UNIQUE INDEX uq_dj_sets_rekordbox_key ON dj_sets(source_key) WHERE source = 'rekordbox';
CREATE TABLE dj_set_tracks (
  set_id UUID REFERENCES dj_sets(id) ON DELETE CASCADE,
  position INT,
  library_track_id UUID NOT NULL REFERENCES library_tracks(id) ON DELETE CASCADE,
  PRIMARY KEY (set_id, position)
);
CREATE INDEX idx_dj_set_tracks_track ON dj_set_tracks(library_track_id);
```

## wanted_tracks (Chain 16, manual download queue)

Tracks Max gets himself. `match_key` (primary artist | base title | version,
folded; see `shared/library/wanted.py`) keeps the list free of duplicates.
An entry becomes `found` when a matching NAS library track appears.

```sql
CREATE TABLE wanted_tracks (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  artist TEXT NOT NULL,
  title TEXT NOT NULL,
  match_key TEXT NOT NULL UNIQUE,
  notes TEXT,
  url TEXT,                                  -- link Max pasted (http/https only)
  origin TEXT NOT NULL DEFAULT 'manual',     -- 'manual' | 'pipeline' | 'rekordbox' (Chain 17)
  track_id UUID REFERENCES tracks(id) ON DELETE SET NULL,
  status TEXT NOT NULL DEFAULT 'wanted',     -- 'wanted' | 'found' | 'dropped'
  library_track_id UUID REFERENCES library_tracks(id) ON DELETE SET NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  found_at TIMESTAMPTZ,
  CONSTRAINT ck_wanted_status CHECK (status IN ('wanted', 'found', 'dropped')),
  CONSTRAINT ck_wanted_origin CHECK (origin IN ('manual', 'pipeline', 'rekordbox'))
);
CREATE INDEX idx_wanted_status ON wanted_tracks(status);
```

## Migrations

Alembic. Each table change is a separate migration file. Migrations are run automatically on `api-service` startup (Chain 2). Never edit a committed migration; always add a new one.
