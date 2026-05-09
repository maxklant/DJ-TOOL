# DJ Tool — Planning Workspace Design

**Date:** 2026-05-09
**Status:** Approved (brainstorming complete; awaiting user spec review)
**Source:** `docs/source/dj-tool-docs.docx` (existing project specification)
**Scope:** This document specifies the **planning workspace only** — the documentation, prompts, and workflow scaffolding that future Claude Code sessions will consume. It does **not** specify any application code (Docker, FastAPI, workers, frontend). Application implementation begins with Build Chain 1 in a later phase.

---

## 1. Objective

Set up a token-optimized AI-assisted development workspace for the EDM DJ Music Intelligence Pipeline described in the source docx. The workspace must:

- Hold the project's frozen architectural contracts (specs, schemas, contracts, rules) as a set of small, individually-loadable markdown files.
- Provide pre-written build-chain prompts, one per implementation module, that future Claude Code sessions paste alongside the relevant frozen files.
- Enforce architecture freezes via filename convention + YAML frontmatter + commit-time discipline.
- Provide a slash command (`/start-build-chain N`) that prints the exact files to attach for each chain.
- Provide a compression cycle so each completed build chain produces a small delta that bootstraps the next session without re-pasting the full project.

**Explicitly out of scope of this design:** anything implemented in code. No Docker Compose, no Python services, no React frontend, no database migrations.

---

## 2. Repo layout

Day-one tree (the only directories and files that exist after this workspace is built):

```
DJ TOOL/
├── CLAUDE.md                      mutable; auto-loaded entry point
├── CLAUDE_RULES.md                FROZEN; rules contract
├── MASTER_SPEC.md                 FROZEN; ultra-compressed project truth
├── DOMAIN_RULES.md                FROZEN; EDM scoring/validation/dedup rules
├── ARCHITECTURE.md                FROZEN; service topology, queue lanes, gear lever
├── EVENT_SCHEMAS.md               FROZEN; event payload contracts
├── DATABASE_SCHEMA.md             FROZEN; PostgreSQL schema
├── WORKER_CONTRACTS.md            FROZEN; per-worker input/output/responsibility
├── CONTEXT_COMPRESSION.md         FROZEN; compression prompt + end-of-session ritual
├── build-roadmap.md               mutable; ordered build chain list with status
├── current-state.md               mutable; latest delta + milestone history
├── open-questions.md              mutable; parked tuning items
├── .gitignore
├── .claude/
│   └── skills/
│       └── start-build-chain/
│           └── SKILL.md           the /start-build-chain slash command
├── docs/
│   ├── source/
│   │   └── dj-tool-docs.docx      original docx, archived
│   └── history/                   compressed deltas, append-only
└── prompts/
    └── build/
        ├── 01-infrastructure.md
        ├── 02-database-layer.md
        ├── 03-queue-layer.md
        ├── 04-spotify-ingestion.md
        ├── 05-normalization-engine.md
        ├── 06-search-system.md
        ├── 07-scoring-engine.md
        ├── 08-validation-pipeline.md
        ├── 09-metadata-intelligence.md
        ├── 10-frontend-foundation.md
        └── 11-tinder-review-ui.md
```

Total day-one files: 26 (12 root + .gitignore + 1 skill + 11 build prompts + 1 archived docx). No application code. No empty service directories.

The path `docs/superpowers/specs/` also exists and holds this design document and any future brainstorming-phase specs. It is a brainstorming artifact directory — separate from the workspace contents inventoried above and not counted in the 26.

**Naming convention:**
- `UPPER_SNAKE_CASE.md` for **frozen** contracts.
- `lower-kebab-case.md` for **mutable** documents.
- `prompts/build/NN-name.md` for build-chain prompts (already namespaced by directory).

`CLAUDE.md` uses uppercase by external convention (Claude Code auto-loads it by that exact filename) but is **mutable** despite the casing — it's the only exception, called out explicitly in CLAUDE_RULES.md.

---

## 3. Freeze model

Every frozen file carries YAML frontmatter:

```yaml
---
status: frozen
frozen_at: 2026-05-09
revision: 1
budget_tokens: 4800
---
```

**CLAUDE_RULES.md enforces:**

> Files with `status: frozen` may not be modified except by an explicit revision-bump commit. A session asked to edit a frozen file must refuse and ask the user to confirm an architecture revision. Confirmation requires bumping `revision` and updating `frozen_at` in the same commit, with a commit message prefix of `arch-revision:`.

This separates legitimate revisions ("we genuinely need to change the architecture") from drift ("Claude edited the spec because it seemed convenient").

---

## 4. Token budgets

Every file has a budget. Overflow → split into a `<name>_extended.md` companion that's loaded only when a section explicitly references it.

| File | Budget (tokens) |
|---|---|
| MASTER_SPEC.md | 4800 |
| DOMAIN_RULES.md | 6000 |
| ARCHITECTURE.md | 10000 |
| EVENT_SCHEMAS.md | 6000 |
| DATABASE_SCHEMA.md | 6000 |
| WORKER_CONTRACTS.md | 6000 |
| CLAUDE_RULES.md | 2400 |
| CONTEXT_COMPRESSION.md | 1600 |
| CLAUDE.md | 2400 |
| build-roadmap.md | 3200 |
| current-state.md | 2000 |
| open-questions.md | (no budget; loaded only when resolving) |
| `prompts/build/NN-*.md` (each) | 2000 |

**Counting rule:** approximate, 1 token ≈ 3.5 chars for prose, ≈ 2.5 chars for code/JSON. The frontmatter `budget_tokens` field is the contract.

**Worst-case session payload** (heaviest realistic chain — e.g., scoring chain loading SPEC + DOMAIN + ARCH + EVENTS + WORKERS + chain prompt): ~40k tokens. ~5x headroom in a 200k context window.

These budgets are 4x the docx's stated ideal (1200/1500/2500 for SPEC/DOMAIN/ARCH). The 4x choice is deliberate: the docx's 1x ideal optimizes for hypothetical worst-case context cost, but for a personal project on Opus-class models the marginal context cost of 4x is small, and tight budgets cause real harm by forcing bullet-list specs that future-Claude has to query for rationale.

---

## 5. Workflow

### 5.1 Starting a build-chain session

1. User opens Claude Code in the repo. `CLAUDE.md` auto-loads.
2. `CLAUDE.md` instructs the session to read `CLAUDE_RULES.md` first.
3. User runs `/start-build-chain N` (slash command implemented in `.claude/skills/start-build-chain/SKILL.md`).
4. Slash command output: a printed list of files to attach for chain N (drawn from chain N's frontmatter and `## Required context` section), the chain's prompt, and a reminder of out-of-scope areas.
5. Session works on chain N only. It refuses to modify frozen files (other than reading them) and refuses to drift into out-of-scope areas listed in the chain prompt.

### 5.2 Ending a build-chain session

1. Run the compression prompt (canonical version in `CONTEXT_COMPRESSION.md`, also embedded in each chain's prompt file).
2. Compression output is a delta in this fixed shape:

   ```
   ## Chain N — <name> — <YYYY-MM-DD>
   Completed: …
   API changes: …
   Schema changes: …
   Known issues: …
   Next tasks: …
   ```

3. Move existing `current-state.md` body → `docs/history/<DATE>-chain-N.md`, where `<DATE>` matches the date in the `## Chain N — <name> — <YYYY-MM-DD>` header of that body (i.e. when that chain completed, not today). Append-only; never overwrite an existing history file. If a same-day same-chain re-run occurs, suffix `-2`, `-3`, etc.
4. Replace `current-state.md` body with the new delta. Add a one-liner under `## Milestone history` at the bottom (`- Chain 1 (2026-05-12): infra up. Archived: docs/history/2026-05-12-chain-1.md`).
5. Commit: `chain N complete: <one-line summary>`.

### 5.3 Architecture revision (frozen file changes)

1. The session that proposes a change must announce it explicitly: "this requires a revision to ARCHITECTURE.md."
2. The user confirms verbally before any edit.
3. The edit bumps `revision: N` and updates `frozen_at` in the file's frontmatter.
4. Commit message starts with `arch-revision:`.

---

## 6. Build-chain prompt structure

Every `prompts/build/NN-*.md` follows the same skeleton (≤2000 tokens). Reference shape, using Chain 4 as a worked example:

```markdown
---
chain: 4
name: spotify-ingestion
status: ready
budget_tokens: 2000
---

# Build Chain 4 — Spotify Ingestion

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- MASTER_SPEC.md
- ARCHITECTURE.md
- EVENT_SCHEMAS.md  (sections: playlist.imported, track.discovered)
- WORKER_CONTRACTS.md  (section: spotify-worker)
- DATABASE_SCHEMA.md  (tables: playlists, tracks)
- current-state.md

## Goal
Build the Spotify playlist ingestion service. Authenticates against the
Spotify Web API, imports a playlist on demand, detects deltas against prior
imports, emits playlist.imported and track.discovered events to Redis.

## In scope
- Spotify OAuth + token refresh
- Playlist fetch (full + incremental)
- Track extraction (artist, title, duration_ms, ISRC, spotify_uri)
- Delta detection against playlists.checksum
- Event publishing
- Logging + structured errors
- Unit tests for normalization-relevant edge cases

## Out of scope (DO NOT TOUCH)
- normalization-worker (Chain 5)
- search-worker / slskd (Chain 6)
- frontend (Chain 10)
- audio analysis (Chain 8/9)
- Beatport, Deezer, Bandcamp adapters (V2+)

## Success criteria
- Tests pass
- Importing a known playlist emits exactly N track.discovered events
- Re-importing the same playlist emits zero events (delta works)
- Token refresh works after a forced expiry

## Output format
- Files: full contents for new files; diffs for changes to existing files
- Commands: setup steps listed separately at the top of the response
- No unrelated files, no speculative refactoring

## End-of-session compression prompt
Summarize this session's implementation in <500 tokens, in the format
defined in CONTEXT_COMPRESSION.md. Output only the delta.
```

The remaining 10 chains share this skeleton with chain-specific values. The slash command reads each chain's frontmatter + `## Required context` block to print the file list.

---

## 7. Architecture decisions baked into the spec content

The decisions resolved during brainstorming map to specific files. They are not invented later — they are part of the spec content from day one.

### 7.1 Failure handling

3 attempts, exponential backoff `[1h, 6h, 24h]`, then `status=failed_review`.

- `DOMAIN_RULES.md` — retry policy section.
- `DATABASE_SCHEMA.md` — `tracks.status` enum includes `failed_review`.
- `WORKER_CONTRACTS.md` — download-worker and search-worker respect the retry counter and emit `failed_review` after exhaustion.

### 7.2 Hot/cold pipeline

Two queue lanes:

- **Hot lane (target ≤15 min):** Spotify import → normalize → search → score → download → stage-1 validation. Track appears in dashboard with `pending_enrichment` flag.
- **Cold lane (overnight or idle):** stage-2 validation (suspicious files only), BPM/key, waveform generation, fingerprinting, duplicate resolution.

Tinder review queue uses hot-lane artifacts; review can proceed before cold-lane completes.

- `ARCHITECTURE.md` — documents both lanes and queue topology.
- `EVENT_SCHEMAS.md` — events carry `lane: "hot" | "cold"` field.
- `DATABASE_SCHEMA.md` — `tracks.status` enum includes `pending_enrichment`.
- `WORKER_CONTRACTS.md` — each worker declares its consumed lane.

### 7.3 Concurrency gear lever

A single Redis key `system:gear` with values `quiet | normal | turbo`. Every worker reads it before claiming a task.

Per-gear concurrency caps (codified in DOMAIN_RULES.md):

| Gear | Hot workers | Cold workers |
|---|---|---|
| quiet | 1 | 0 |
| normal | 2 | 1 |
| turbo | 4 | 4 |

- `ARCHITECTURE.md` — documents the `system:gear` key.
- `DOMAIN_RULES.md` — concurrency-cap table.
- `WORKER_CONTRACTS.md` — every worker's contract includes "must respect `system:gear` before claiming a task."

V2 may upgrade to auto-detect-idle. V1 is manual via the dashboard.

### 7.4 Tinder review + threshold confidence gap

Auto-approve only when the top candidate's score exceeds the runner-up by a configured gap; otherwise the candidate set goes to human review.

- `DOMAIN_RULES.md` — confidence-gap policy. Concrete gap value parked in `open-questions.md`.
- `WORKER_CONTRACTS.md` (scoring-worker) — emits `decision: auto | review | reject` based on gap.

### 7.5 Storage policy

Keep best version. Alternates archived, compressed, auto-deleted after 30 days.

- `DOMAIN_RULES.md` — keep-best + archive policy.
- `DATABASE_SCHEMA.md` — `downloads` table has `archived_at` and `delete_after` fields.

### 7.6 V1 exclusions

`MASTER_SPEC.md` carries an explicit "Excluded from V1" section listing: ML ranking, distributed execution, advanced cue AI, recommendation systems, GPU acceleration, Beatport enrichment.

`CLAUDE_RULES.md` includes a rule: "If asked to implement an excluded V1 feature, refuse and point to the MASTER_SPEC exclusions list."

### 7.7 Token-optimization rules

`CLAUDE_RULES.md` carries the docx's NEVER/ALWAYS lists, refined for actual session behavior:

**NEVER**
- Paste the full project repeatedly.
- Continue extremely long chats.
- Build the entire system at once.
- Combine frontend + backend + DSP in one prompt.
- Regenerate unchanged files.
- Modify a frozen file without an explicit revision-bump.

**ALWAYS**
- Isolate modules.
- Request diffs for changes to existing files.
- Treat architecture as frozen unless explicitly revised.
- Summarize aggressively at session end.
- Reset chats between build chains.
- Follow each build-chain's out-of-scope block.

---

## 8. Content extraction policy

The docx already contains substantial spec content (lines 1115–1707 of the extracted text). Approach: extract verbatim where possible, then clean up.

| File | Source | Treatment |
|---|---|---|
| MASTER_SPEC.md | docx "Ultra-Compressed MASTER SPEC" | Reformat to fit budget; tighten wording; add explicit "V1 Exclusions" subsection. |
| DOMAIN_RULES.md | docx "DOMAIN RULES DOCUMENT" | Add locked retry policy and gear concurrency caps. |
| ARCHITECTURE.md | docx "Final Recommended V1 Service Topology" + "Final Architecture Direction" + new content | New: hot/cold lanes, gear lever, queue topology, Redis key namespacing. |
| EVENT_SCHEMAS.md | docx "EVENT SCHEMAS" | Add `lane` field to relevant events. |
| DATABASE_SCHEMA.md | docx "DATABASE SCHEMA (V1)" | Add `failed_review`, `pending_enrichment` to `tracks.status`; `archived_at`/`delete_after` to downloads. |
| WORKER_CONTRACTS.md | docx "WORKER CONTRACTS" | Add lane assignment + gear-respect clause to each contract. |
| CONTEXT_COMPRESSION.md | docx "CONTEXT COMPRESSION PROMPT" | Add the end-of-session ritual steps. |
| CLAUDE_RULES.md | docx "Claude Code Session Rules" + "CRITICAL RULES" | Add freeze-marker rule and V1-exclusion-refusal rule. |
| build-roadmap.md | docx "Step 3 — Build Order" | Reformat as ordered list with status flags (`pending` / `in-progress` / `done`). |
| CLAUDE.md | new | Entry point: file map, slash command list, "read CLAUDE_RULES.md first." |
| current-state.md | new | One line at start: `nothing built yet — workspace established 2026-05-09`. |
| open-questions.md | new | Parked tuning items (see §9). |
| `prompts/build/01–11` | docx "FIRST CLAUDE CODE BUILD CHAINS" | Each gets the full skeleton from §6. |

**Faithfulness rule:** no content invented beyond the docx. Where the docx is silent and a decision is required for V1 architecture, the locked grilling answers from §7 fill the gap. Anything else parks in `open-questions.md`.

---

## 9. Open questions (parked tuning items)

These are parked in `open-questions.md` and must be resolved before the relevant build chain begins. They affect tuning, not architecture.

| Item | Affects | Resolve before |
|---|---|---|
| Tracks/day expected throughput | queue depth, batch sizes | Chain 3 (queue layer) |
| Concurrent downloads cap | slskd connection pool, bandwidth | Chain 6 (search) |
| Concurrent audio analyses cap | gear-lever turbo defaults | Chain 8 (validation) |
| Total library size in TB | pruning, archive compression aggressiveness | Chain 8 onwards |
| Maximum realistic playlist size | ingestion chunking strategy | Chain 4 (Spotify ingestion) |
| Confidence gap threshold for auto-approve | review queue volume | Chain 7 (scoring) |
| Spectral cutoff exact thresholds | stage-1 validation accuracy | Chain 8 (validation) |
| Mobile responsive breakpoint targets | dashboard layout | Chain 10 (frontend) |

---

## 10. Repo & git setup

- `git init` at the project root (`DJ TOOL/`).
- Move `DJ tool docs.docx` → `docs/source/dj-tool-docs.docx`.
- `.gitignore` excludes Word lock files (`~$*.docx`), OS metadata (`Thumbs.db`, `.DS_Store`), Python and Node artifacts (preemptively, even though no code yet).
- The path contains spaces and parentheses — accepted; only matters once Docker enters the picture, which is Chain 1's problem.
- The design document itself (this file) is committed first.

---

## 11. Acceptance criteria

The planning workspace is complete when:

1. All 26 day-one files exist at the paths in §2.
2. All 8 frozen files have correct YAML frontmatter (`status: frozen`, `frozen_at: 2026-05-09`, `revision: 1`, correct `budget_tokens`).
3. Every frozen file is at or under its declared budget; any overflow is in a `<name>_extended.md` companion.
4. `CLAUDE.md` is auto-loadable and instructs sessions to read `CLAUDE_RULES.md`.
5. The slash command at `.claude/skills/start-build-chain/SKILL.md` accepts an integer argument N, prints chain N's required-context file list, prints chain N's prompt, and refuses values outside 1–11.
6. Each `prompts/build/NN-*.md` has the structured skeleton from §6, with chain-specific in-scope/out-of-scope/success-criteria/required-context filled in.
7. The architectural decisions in §7 are present in their mapped files and not contradicted anywhere.
8. The docx content from `docs/source/dj-tool-docs.docx` is reflected in MASTER_SPEC, DOMAIN_RULES, EVENT_SCHEMAS, DATABASE_SCHEMA, WORKER_CONTRACTS per the extraction policy in §8.
9. `open-questions.md` contains all 8 parked items from §9.
10. The repo is a git repo; the design document and the workspace files are committed.

---

## 12. Explicitly out of scope

To prevent scope creep into implementation:

- No Docker Compose, FastAPI scaffolding, Redis configuration, or Postgres schema migrations.
- No Python services, no React frontend, no dependency installation.
- No CI/CD configuration (e.g., GitHub Actions).
- No automated testing infrastructure beyond what individual build chains will define.
- No environment variables file (`.env`) — Chain 1's responsibility.
- No `pyproject.toml`, no `package.json`.

If any of these appear during workspace construction, that's drift. Stop and revise.
