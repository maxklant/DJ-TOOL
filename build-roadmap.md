# Build Roadmap

Ordered list of build chains. Each chain has a status flag. Update on chain completion per `CONTEXT_COMPRESSION.md`'s ritual step 4.

**Status values:** `pending` | `in-progress` | `done` | `blocked`

| # | Chain | Status | Notes |
|---|---|---|---|
| 1 | Infrastructure | done | Docker Compose, Redis, Postgres, FastAPI scaffold, config, logging, health checks |
| 2 | Database Layer | done | SQLAlchemy models, Alembic, repository layer, indexes |
| 3 | Queue Layer | done | Redis stream abstraction, consumer groups, retries, dead-letter |
| 4 | Spotify Ingestion | done | OAuth, playlist fetch, delta detection, event emission |
| 5 | Normalization Engine | done | Deterministic normalizer, mix detection, query generation |
| 6 | Search System | done | slskd adapter, query fanout, result caching, duplicate collapse |
| 7 | Scoring Engine | done | Score calculator, confidence-gap routing, uploader weighting |
| 8 | Validation Pipeline | done | Stage 1 + Stage 2 audio validation, fake-FLAC, fingerprint trigger |
| 9 | Metadata Intelligence | done | BPM, Camelot, waveform, fingerprint, dedup, export |
| 10 | Frontend Foundation | done | React shell, layout, websocket updates, theme |
| 11 | Tinder Review UI | done | Swipe cards, autoplay queue, keyboard, spectrogram |
| 12 | NAS Library | done | Read-only index of the homelab NAS library, Collection page, library-scanner |
| 13 | Library Key Analysis | done | library-analyzer (cold lane), key estimation promoted to shared/audio_io/key.py |
| 14 | Set Builder | done | dj_sets, rule-based next-track suggestions (Camelot/BPM/genre), Sets page; MASTER_SPEC rev 2 (V2 scope) |
| 15 | Rekordbox XML Export | done | Sets as Rekordbox XML (`/sets/{id}/rekordbox.xml`, all sets), locations on M:/bibliotheek, Tonality from Camelot |
| 16 | Manual Download Queue | done | `wanted_tracks`, store search links, import of failed pipeline tracks, ticked off by the library-scanner; Downloads → M:\inkomend script |
| 17 | Rekordbox Playlist Import | done | Rekordbox XML export → sets of NAS tracks (location, then artist/title); missing tracks listed or put on Wanted; MASTER_SPEC rev 3 |

## Sequencing rationale

Chains run in numeric order. The order is chosen to minimize rewrites:

- **1–3** lay infrastructure that everything else needs (Docker, DB, queue).
- **4** brings in the first real domain logic (Spotify) but only as a producer.
- **5** hardens normalization before search starts depending on it (Chain 6).
- **6–9** build the pipeline core in dependency order: search → score → download (in Chain 6's late tasks or Chain 8 prep) → validate → enrich.
- **10–11** layer the UI on top of a pipeline that already produces visible state.

A chain can be marked `blocked` if an `open-questions.md` item must be resolved before it begins. When unblocked, return to `pending` then start.

## Cross-chain rules

- A chain marks `in-progress` when the first session for it begins.
- A chain marks `done` when its compression delta is committed and `current-state.md` is updated.
- No two chains may be `in-progress` at the same time. If you discover a needed prerequisite mid-chain, stop and either complete that chain partially (mark `in-progress` with a blocker note) or roll back uncommitted work and start the prerequisite chain.

## Open-questions dependencies

Some chains have parked tuning items in `open-questions.md` that must be resolved before the chain begins:

- Chain 3: tracks/day throughput.
- Chain 4: max realistic playlist size.
- Chain 6: concurrent downloads cap.
- Chain 7: confidence-gap thresholds.
- Chain 8: spectral cutoff exact values, concurrent audio analyses cap, library size budget.
- Chain 10: mobile breakpoint targets.

Resolution is a 1-question conversation — do it in a fresh chat, then update `open-questions.md` and the relevant frozen file (with `arch-revision:` if it touches a frozen contract).
