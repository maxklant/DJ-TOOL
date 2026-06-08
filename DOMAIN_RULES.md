---
status: frozen
frozen_at: 2026-06-07
revision: 3
budget_tokens: 6000
---

# DOMAIN_RULES — EDM Scoring, Validation, Dedup, Retry, Concurrency

Pasted in any build chain that touches scoring, validation, deduplication, or worker concurrency (chains 5–9).

## Mix priority

Priority order (highest first):

1. Extended Mix
2. Original Mix
3. Club Mix
4. Intro/Outro Edit
5. DJ Tool
6. Radio Edit

Penalty rules (subtracted from candidate score):

- Radio Edit: −50
- Live Version: −40
- Wrong Remix (artist on candidate ≠ remix artist on Spotify): −30

## Quality priority

Preferred:

- FLAC (lossless WEB releases)
- MP3 320 kbps as fallback

Rejected outright:

- 128 kbps, 192 kbps
- YouTube rips
- Files with spectral cutoff below the FLAC/320 thresholds (see Spectral Validation below)
- Fake FLAC (any signal of transcode-from-lossy-source)

## Spectral validation

| Codec | Cutoff threshold | Action |
|---|---|---|
| FLAC | < 17 kHz | Mark suspicious; route to Stage 2 |
| MP3 320 kbps | < 16 kHz | Mark suspicious; route to Stage 2 |

(Exact threshold values are parked in `open-questions.md` for confirmation before Chain 8.)

### Validation stages

**Stage 1 (cheap, every download):**

- Bitrate check
- Codec validation
- Duration sanity (compared to Spotify's `duration_ms`)
- Metadata sanity (artist, title parseable)
- Spectral quick-scan (FFT on a few seconds, check cutoff)

**Stage 2 (expensive, only on Stage 1 suspicious outputs):**

- Full spectrogram analysis
- Clipping detection
- Transcode detection (fake-FLAC heuristics)
- Chromaprint fingerprint generation

## Duplicate detection

Signals (combined into a confidence score):

- Chromaprint similarity (primary)
- Metadata similarity (artist + title + mix-type)
- Duration proximity (±2 seconds)
- Filename normalization match

When duplicates are detected, the **keep** decision uses this priority:

1. Extended Mix variant
2. FLAC over MP3
3. Trusted uploader
4. Higher bitrate
5. Cleaner metadata

The non-kept candidate is archived (see Storage policy in `MASTER_SPEC.md`).

## Uploader trust

Uploader trust is a numeric score that affects search ranking, auto-download confidence, and review thresholds.

**Increase trust on:**

- Valid FLAC history (no fake-FLAC flags on prior downloads)
- Consistent metadata across uploads
- Scene-naming consistency
- Accurate durations

**Decrease trust on:**

- Fake FLAC detected
- Mislabeled bitrate
- Broken metadata
- Repeated low-quality uploads

Implementation lives in `uploader_reputation` table; updated by the validation worker after each download.

## Search expansion

Generate slskd queries for each track in this order; stop when a confident candidate is found:

1. `<Artist> <Track>`            — baseline (no format filter; recovers obscure tracks)
2. `<Artist> <Track> FLAC`       — lossless preference
3. `<Artist> <Track> Extended`   — DJ-format preference
4. `<Track>`                     — title-only fallback (catches mislabeled uploads)
5. `<Track> Extended`            — title-only DJ-format fallback

Revision rationale (2026-06-07, rev 2): the previous suffix set
(`Extended Mix FLAC`, `Club Mix`, `Original Mix`, `FLAC`, `320`) was too
restrictive — empirical probing against slskd showed 0 candidates for ~78%
of EDM single-name uploads (Grenno, AYYBO, GENESI, etc.) because Soulseek
filenames rarely contain the exact phrase "Extended Mix FLAC". Bare
`<Artist> <Track>` returns 30-200× more files; ranking precision is then
the scoring-worker's job, not the search-worker's. The title-only fallback
catches uploads that drop the artist name entirely.

Rev 3 (2026-06-07): multi-alias expansion. The normalization-worker now
emits two additional aliases (slots 5 and 6):

  - `<lead-artist-or-remixer> <core-title>` — for tracks with featuring
    credits or remixers, the canonical alias bundled too many tokens for
    Soulseek's full-text match to fire at all. Examples that previously
    returned 0 hits: "Dom Dolla, Nelly Furtado eat your man" (canonical)
    → now also `dom dolla eat your man` (88 hits). For remix tracks:
    "firebeatz grooveyard mary go wild firebeatz remix" → also
    `firebeatz mary go wild` (remixer + core title).
  - `<core-title> <remixer>` (remix only) — Soulseek filenames also
    commonly follow "Mary Go Wild (Firebeatz Remix).flac" pattern, so
    the title-first form is fired bare too.

The search-worker fires the primary alias (without-mix) with bare + FLAC
+ Extended suffixes, then every alias bare-only. Max 8 queries per track,
typically 5-7 after dedup.

### Normalization (deterministic)

Before generating queries:

- Strip punctuation (commas, parens, brackets, quotes).
- Reorder multi-artist strings to alphabetical (so `A & B` and `B & A` collapse).
- Remove `feat`, `ft`, `featuring`, `with` and the artist that follows.
- Normalize remix tags: `(<Artist> Remix)` → `<Artist> Remix`.
- Normalize deluxe / remaster suffixes: drop `Deluxe`, `Remastered`, `Anniversary Edition`.
- Lowercase, trim whitespace.

Same input string → same normalized output, every time. Tested via golden cases in Chain 5.

## Retry policy

Per track-step (search, download, validate, etc.):

- 3 attempts.
- Exponential backoff: `[1h, 6h, 24h]`.
- After exhaustion: track status set to `failed_review`, surfaced in dashboard "Failed" tab.

The worker must record each attempt's failure reason for the manual reviewer.

## Concurrency caps (gear-lever)

Every worker reads Redis key `system:gear` before claiming a task. Caps per gear:

| Gear | Hot workers | Cold workers |
|---|---|---|
| `quiet` | 1 | 0 |
| `normal` | 2 | 1 |
| `turbo` | 4 | 4 |

A worker that finds the cap exceeded for its lane backs off and retries after 30 seconds.

Hot lane = `spotify-worker`, `normalization-worker`, `search-worker`, `scoring-worker`, `download-worker`, validation-worker (Stage 1 only).
Cold lane = `validation-worker` (Stage 2), `metadata-worker`, `fingerprint-worker`, `export-worker`.

## Confidence-gap thresholds

Scoring worker emits `decision: auto | review | reject` based on the gap between the top candidate's score and the runner-up:

- Gap ≥ G_auto → `auto`
- Gap < G_auto and top score ≥ S_min → `review`
- Top score < S_reject → `reject`

Exact values for `G_auto`, `S_min`, `S_reject` are parked in `open-questions.md`. Resolve before Chain 7.
