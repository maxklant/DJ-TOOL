# DJ Tool — Planning Workspace Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build out the 26-file token-optimized AI-assisted development workspace specified in `docs/superpowers/specs/2026-05-09-dj-tool-planning-workspace-design.md`. No application code is produced — this plan only creates documentation files, prompts, and the slash command.

**Architecture:** Pure markdown workspace. Frozen files carry YAML frontmatter (`status: frozen`, `revision: 1`, `budget_tokens: N`). Mutable files have plain content. A `/start-build-chain` slash command lives at `.claude/skills/start-build-chain/SKILL.md`. The 11 build-chain prompts live in `prompts/build/`.

**Tech Stack:** Markdown, YAML frontmatter, bash, git. No language runtimes, no Docker, no Python, no Node.

**Repo root:** `C:\Bureaublad\ALL PROJECTS(programming)\DJ TOOL\`. Already a git repo (initialized in brainstorming phase). Contains only the design doc commit and the original docx + Word lock file at root.

**Verification approach:** For each file, the "test" is a bash one-liner that exits non-zero if the file doesn't meet its acceptance criteria (exists, frontmatter present where required, character count under budget × 3.5, required content sections present). Run the check before creating to confirm it fails, then after to confirm it passes.

**Token-budget conversion (chars-per-token):** Prose ≈ 3.5, code/JSON ≈ 2.5. Use 3.5 as the conservative rule for budget enforcement (`budget_tokens × 3.5` = max chars).

**Commit style:** every task ends with one commit. Use `rtk git` per the user's CLAUDE.md. Commit messages should start with `workspace:` for workspace-build commits.

---

## Task 1: Bootstrap — `.gitignore` + move docx + history dir

**Files:**
- Create: `.gitignore`
- Move: `DJ tool docs.docx` → `docs/source/dj-tool-docs.docx`
- Create: `docs/history/.gitkeep` (so the empty dir is committed)

- [ ] **Step 1: Verify starting state**

Run: `cd "C:/Bureaublad/ALL PROJECTS(programming)/DJ TOOL" && rtk git status`
Expected: clean working tree (only the design-doc commit). Untracked: `DJ tool docs.docx`, `~$ tool docs.docx`, `dj_doc_extracted.txt` (if leftover).

- [ ] **Step 2: Verify .gitignore does not yet exist**

Run: `test ! -f ".gitignore" && echo OK`
Expected: `OK`.

- [ ] **Step 3: Create `.gitignore`**

Write to `.gitignore`:

```
# Word lock files
~$*.docx
~$*.doc

# OS metadata
Thumbs.db
.DS_Store
desktop.ini

# Editor / IDE
.vscode/
.idea/
*.swp
*.swo
*~

# Python (preemptive — Chain 1+ may add code)
__pycache__/
*.py[cod]
*$py.class
*.egg-info/
.venv/
venv/
.pytest_cache/

# Node (preemptive — Chain 10 may add code)
node_modules/
dist/
build/
.next/

# Project-specific scratch
dj_doc_extracted.txt
/tmp/
```

- [ ] **Step 4: Verify Word lock file is now ignored**

Run: `rtk git check-ignore -v "~\$ tool docs.docx" && echo OK`
Expected: prints the matching `.gitignore` rule, exits 0, prints `OK`.

- [ ] **Step 5: Create `docs/source/` and move the docx**

Run: `mkdir -p docs/source && mv "DJ tool docs.docx" "docs/source/dj-tool-docs.docx"`
Verify: `test -f "docs/source/dj-tool-docs.docx" && test ! -f "DJ tool docs.docx" && echo OK`
Expected: `OK`.

- [ ] **Step 6: Create `docs/history/` with `.gitkeep`**

Run: `mkdir -p docs/history && touch docs/history/.gitkeep`
Verify: `test -f "docs/history/.gitkeep" && echo OK`
Expected: `OK`.

- [ ] **Step 7: Stage and commit**

Run:
```bash
rtk git add .gitignore docs/source/dj-tool-docs.docx docs/history/.gitkeep
rtk git commit -m "$(cat <<'EOF'
workspace: bootstrap — gitignore, archive docx, history dir

Move the source docx to docs/source/ for archival. Create docs/history/
for compressed deltas. Set up gitignore for Word lock files, OS
metadata, and preemptive Python/Node patterns.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

Verify: `rtk git log --oneline | head -3`
Expected: 2 commits — bootstrap on top, design-doc below.

---

## Task 2: `CLAUDE.md` (mutable, auto-loaded entry point)

**Files:**
- Create: `CLAUDE.md`

**Budget:** 2400 tokens (~8400 chars).

- [ ] **Step 1: Verify file does not exist**

Run: `test ! -f "CLAUDE.md" && echo OK`
Expected: `OK`.

- [ ] **Step 2: Write `CLAUDE.md`**

Content:

```markdown
# DJ Tool — Repo Entry Point

This file auto-loads in every Claude Code session at this repo. Read it first; then read `CLAUDE_RULES.md` before any work.

## What this repo is

A token-optimized AI-assisted development workspace for the **EDM DJ Music Intelligence Pipeline** — a personal-use system that ingests Spotify playlists, finds and downloads the best version of each track via slskd, validates audio quality, enriches with BPM/key, and exports a Rekordbox-ready library. Tinder-style review UI for ambiguous candidates.

**The pipeline itself is not built yet.** This repo currently contains only the planning workspace (frozen specs, build-chain prompts, workflow files). Application code is produced in 11 sequential build chains, one per module.

## File map

**Frozen contracts (read in every relevant session, do not modify without explicit revision):**
- `MASTER_SPEC.md` — ultra-compressed project truth.
- `DOMAIN_RULES.md` — EDM scoring, validation, dedup, retry policy, gear caps.
- `ARCHITECTURE.md` — service topology, hot/cold lanes, queue model, Redis keys.
- `EVENT_SCHEMAS.md` — event payload contracts.
- `DATABASE_SCHEMA.md` — PostgreSQL schema.
- `WORKER_CONTRACTS.md` — per-worker input/output/responsibility.
- `CONTEXT_COMPRESSION.md` — end-of-session compression prompt and ritual.
- `CLAUDE_RULES.md` — the rules contract every session must follow.

**Mutable workflow files:**
- `build-roadmap.md` — ordered list of build chains with status flags.
- `current-state.md` — the most recent compressed delta plus a milestone history list.
- `open-questions.md` — parked tuning items that block specific build chains.

**Build-chain prompts:** `prompts/build/01-infrastructure.md` … `11-tinder-review-ui.md`. Each is a self-contained per-chain prompt with required-context, in-scope, out-of-scope, success criteria, and an end-of-session compression prompt.

**Brainstorming artifacts:** `docs/superpowers/specs/` and `docs/superpowers/plans/`. Source docx: `docs/source/dj-tool-docs.docx`. History: `docs/history/`.

## Slash commands

- `/start-build-chain N` — print the file list to attach for build chain N (1–11) plus the chain prompt. Implementation: `.claude/skills/start-build-chain/SKILL.md`.

## Session bootstrap

Every new session in this repo:

1. **Read `CLAUDE_RULES.md` first.** It defines the rules every session must follow. Skipping it is a hard error.
2. **Identify the chain.** If the user is starting a build chain, run `/start-build-chain N` and attach the listed files.
3. **Stay in scope.** Each build-chain prompt declares an `## Out of scope (DO NOT TOUCH)` section. Refuse cross-cutting requests; suggest the correct chain instead.
4. **End with compression.** When a chain is complete, run the compression prompt from the chain file (or `CONTEXT_COMPRESSION.md`) and update `current-state.md` per the ritual.

## Architecture revision

Frozen files (`status: frozen` in YAML frontmatter) cannot be edited casually. To change one, the user must explicitly authorize a revision; the change bumps `revision: N` and updates `frozen_at`; the commit message is prefixed `arch-revision:`.

If you (the assistant) believe a frozen file needs to change, **say so explicitly**: "this requires a revision to ARCHITECTURE.md" — wait for confirmation before editing.
```

- [ ] **Step 3: Verify budget**

Run: `wc -c CLAUDE.md`
Expected: under 8400 chars (2400 tokens × 3.5).

- [ ] **Step 4: Stage and commit**

Run:
```bash
rtk git add CLAUDE.md
rtk git commit -m "$(cat <<'EOF'
workspace: CLAUDE.md entry point

Auto-loaded in every Claude Code session at this repo. Points sessions
to CLAUDE_RULES.md, lists frozen vs mutable files, defines the session
bootstrap and the architecture-revision protocol.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 3: `CLAUDE_RULES.md` (FROZEN)

**Files:**
- Create: `CLAUDE_RULES.md`

**Budget:** 2400 tokens (~8400 chars).

- [ ] **Step 1: Verify file does not exist**

Run: `test ! -f "CLAUDE_RULES.md" && echo OK`
Expected: `OK`.

- [ ] **Step 2: Write `CLAUDE_RULES.md`**

Content:

```markdown
---
status: frozen
frozen_at: 2026-05-09
revision: 1
budget_tokens: 2400
---

# CLAUDE_RULES — Session Rules Contract

Every Claude session in this repo must follow these rules. They are frozen — they cannot be modified without an explicit `arch-revision:` commit.

## Freeze rule

Files with `status: frozen` in their YAML frontmatter cannot be modified except via an architecture-revision commit. If a session is asked to edit a frozen file:

1. Refuse and say: "this requires a revision to <FILE>.md."
2. Wait for the user's explicit confirmation.
3. If confirmed, bump `revision: N` and update `frozen_at: YYYY-MM-DD` in the file's frontmatter.
4. Commit with message prefix `arch-revision:`.

The mutable exceptions are: `CLAUDE.md`, `build-roadmap.md`, `current-state.md`, `open-questions.md`, and any `prompts/build/NN-*.md` (those are mutable templates with their own `status: ready/in-progress/done` field, not `frozen`).

## V1 exclusion rule

If asked to implement an excluded V1 feature, refuse and point to `MASTER_SPEC.md`'s V1 Exclusions list. Excluded features include: ML ranking, distributed execution, advanced cue AI, recommendation systems, GPU acceleration, Beatport enrichment, vector databases, automatic crate generation, transition intelligence.

## NEVER

- **Never paste the full project repeatedly.** Each session attaches only the files listed in the relevant build-chain prompt's `## Required context` section.
- **Never continue extremely long chats.** When a build chain completes, run the compression prompt and start a fresh session for the next chain.
- **Never build the entire system at once.** Sessions work on exactly one build chain.
- **Never combine subsystems in one prompt** (e.g., frontend + backend + DSP). Each build chain is isolated.
- **Never regenerate unchanged files.** Output diffs for existing files; full content only for new files.
- **Never modify a frozen file** without an explicit `arch-revision:` commit.
- **Never invent features that aren't in the spec.** If something seems missing, surface it — don't fill the gap silently.
- **Never skip the compression step** at the end of a build chain.

## ALWAYS

- **Always read `CLAUDE_RULES.md` first.** Every session.
- **Always isolate modules.** Respect each chain's `## Out of scope (DO NOT TOUCH)` block.
- **Always request diffs** when modifying existing files.
- **Always treat architecture as frozen** unless explicitly revised.
- **Always summarize aggressively** at session end via the compression prompt.
- **Always reset chats between build chains.** Carry forward only `current-state.md` (latest delta) plus the next chain's required context.
- **Always respect the gear lever.** Application code (when implemented) reads `system:gear` from Redis before claiming a task. Documentation that describes worker behavior must say so.
- **Always use deterministic outputs** for normalization, scoring, and validation. Same input → same output.

## Output format conventions

- New files: full file contents in a single code block per file.
- Existing files: diffs only (unified format or `Edit` tool calls).
- Commands: list separately at the top of the response, with explanation if non-obvious.
- Verification steps: explicit before/after states.

## When the rules conflict with the user

If a user request appears to conflict with these rules, **surface the conflict**:

> "Your request to <X> would violate <rule>. Want me to (a) refuse, (b) treat this as an architecture-revision request, or (c) clarify the intent?"

Do not silently bend the rules.
```

- [ ] **Step 3: Verify frontmatter and budget**

Run:
```bash
head -6 CLAUDE_RULES.md
wc -c CLAUDE_RULES.md
```
Expected: frontmatter visible with `status: frozen`, `revision: 1`, `budget_tokens: 2400`. File size under 8400 chars.

- [ ] **Step 4: Stage and commit**

Run:
```bash
rtk git add CLAUDE_RULES.md
rtk git commit -m "$(cat <<'EOF'
workspace: CLAUDE_RULES.md frozen rules contract

The session rules every Claude run in this repo must follow. Frozen
contract with NEVER/ALWAYS lists, freeze rule, V1 exclusion rule,
and conflict-handling protocol.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 4: `MASTER_SPEC.md` (FROZEN)

**Files:**
- Create: `MASTER_SPEC.md`

**Budget:** 4800 tokens (~16800 chars).

**Source:** `docs/source/dj-tool-docs.docx` "Ultra-Compressed MASTER SPEC" section (also visible in extracted text lines 1115–1187 if regenerated).

- [ ] **Step 1: Write `MASTER_SPEC.md`**

Content:

```markdown
---
status: frozen
frozen_at: 2026-05-09
revision: 1
budget_tokens: 4800
---

# MASTER_SPEC — DJ Tool

## Project identity

Personal DJ music-intelligence and acquisition pipeline for EDM workflows. Single-user, single-machine V1 with future-compatible service boundaries.

**Not** a SaaS, multi-tenant platform, or commercial service.

## Primary goals

- Automate playlist ingestion from Spotify.
- Acquire the highest-quality version of each track via slskd.
- Prioritize DJ-friendly mixes (Extended > Original > Club > Edits > Radio).
- Minimize manual review — auto-decide when confidence is high.
- Generate a Rekordbox-ready library with embedded metadata.

**Target automation rate:** 70–90% of tracks ingested without human intervention.

## Deployment

- **Host:** Windows.
- **Backend environment:** WSL2 (Linux).
- **Orchestration:** Docker Compose.
- **Hardware target:** i7-1165G7 / 16GB RAM. Optional secondary GTX 1050 Ti machine for V2+.

## Architecture principles

- Event-driven.
- Stateless workers (state lives in Postgres + Redis).
- Replayable jobs (events are durable; reprocessing is safe).
- Idempotent processing.
- Deterministic normalization (same input → same output).
- Confidence-scored decisions with threshold-based auto/review/reject routing.
- Staged validation (cheap checks first, deep analysis only when suspicious).
- Cache-first processing.
- Modular worker topology — each worker owns one event type to consume and one to emit.

## Pipeline lanes

Two queue lanes:

- **Hot lane** (target ≤15 min from playlist import to dashboard visibility): Spotify import → normalize → search → score → download → stage-1 validation. Tracks appear in dashboard with `status: pending_enrichment`.
- **Cold lane** (overnight or idle, gear-lever controlled): stage-2 validation (suspicious files only), BPM/key detection, waveform generation, Chromaprint fingerprinting, duplicate resolution.

The Tinder review UI uses hot-lane artifacts. Reviews can complete before cold-lane finishes.

## Concurrency control

A single Redis key `system:gear` with values `quiet | normal | turbo`. Every worker reads it before claiming a task. Caps:

| Gear | Hot workers | Cold workers |
|---|---|---|
| `quiet` | 1 | 0 |
| `normal` | 2 | 1 |
| `turbo` | 4 | 4 |

V1 sets gear manually via the dashboard. V2 may add auto-idle detection.

## Failure handling

3 attempts per track-step, exponential backoff `[1h, 6h, 24h]`. After exhaustion, the track is set to `status: failed_review` and surfaces in a "Failed" tab of the dashboard for manual decision.

## Core stack

- **Backend:** FastAPI, Python 3.12+, asyncio.
- **Queue / cache:** Redis. (Not RabbitMQ — workload doesn't justify it for V1.)
- **Database:** PostgreSQL.
- **Frontend:** React, TypeScript, Tailwind, Framer Motion, Zustand, TanStack Query, Wavesurfer.js.
- **DSP / audio:** ffmpeg, librosa, Chromaprint, SoX. Essentia optional (staged integration).

## Audio mix priorities

1. Extended Mix
2. Original Mix
3. Club Mix
4. Intro/Outro Edit
5. DJ Tool
6. Radio Edit (fallback only — heavy penalty)

Live versions and wrong remixes are penalized further (see `DOMAIN_RULES.md`).

## Quality priorities

- **Preferred:** FLAC (lossless WEB releases), MP3 320 kbps as fallback.
- **Rejected:** 128 kbps, 192 kbps, YouTube rips, files with low spectral cutoff, fake-FLAC transcodes.

## Validation policy

Staged. Stage 1 is cheap (bitrate, codec, duration, metadata, spectral quick-scan); Stage 2 is expensive and only runs on Stage 1's "suspicious" outputs (full spectrogram, transcode detection, clipping, fingerprint).

Spectral cutoff thresholds (see `DOMAIN_RULES.md` for exact values, parked for review in `open-questions.md`):
- FLAC: cutoff < 17 kHz → suspicious.
- 320 kbps: cutoff < 16 kHz → suspicious.

## Review policy

Threshold confidence-gap. Auto-approve when the top candidate's score exceeds the runner-up by a configured gap; otherwise route to human review. UI is Tinder-style with mandatory keyboard shortcuts:

- Right / →: approve
- Left / ←: reject
- Up / ↑: archive as alternate

## Storage policy

Keep one canonical version per track. Alternates are archived, compressed, and auto-deleted after 30 days. The `downloads` table records `archived_at` and `delete_after` per file.

## V1 inclusions

Spotify ingestion, playlist sync, slskd integration, normalization engine, scoring engine, auto-download routing, review queue, audio validation (staged), BPM/key detection, duplicate detection (Chromaprint), Rekordbox export, dashboard, Tinder review workflow, archive management, uploader trust scoring.

## V1 exclusions

- ML ranking
- Distributed execution
- Beatport enrichment (planned for V2)
- Recommendation systems
- Vector databases
- Automatic crate generation
- Transition intelligence
- Advanced cue-point AI
- GPU acceleration

These are explicitly out of scope until V1 is stable. `CLAUDE_RULES.md` requires sessions to refuse implementation requests for these.

## Most likely failure modes

The biggest risk is not download failure. It is:

- Metadata ambiguity (wrong remix tagged as right one).
- False-positive quality detection (clean FLAC flagged as fake).
- Duplicate drift (same track ingested under different normalized names).
- Queue / search explosion (one playlist generating millions of slskd queries).
- State inconsistency across worker restarts.

The architecture must therefore prioritize: deterministic normalization, caching, confidence scoring, idempotent workers, replayable events, immutable processing history.
```

- [ ] **Step 2: Verify frontmatter and budget**

Run:
```bash
head -6 MASTER_SPEC.md
wc -c MASTER_SPEC.md
```
Expected: frontmatter present; size under 16800 chars.

- [ ] **Step 3: Stage and commit**

Run:
```bash
rtk git add MASTER_SPEC.md
rtk git commit -m "$(cat <<'EOF'
workspace: MASTER_SPEC.md frozen project truth

Ultra-compressed project spec. Pipeline lanes, gear-lever concurrency,
failure policy, V1 inclusions/exclusions, top failure modes. Pasted in
nearly every build-chain session.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 5: `DOMAIN_RULES.md` (FROZEN)

**Files:**
- Create: `DOMAIN_RULES.md`

**Budget:** 6000 tokens (~21000 chars).

- [ ] **Step 1: Write `DOMAIN_RULES.md`**

Content:

````markdown
---
status: frozen
frozen_at: 2026-05-09
revision: 1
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

1. `<Artist> <Track> Extended Mix FLAC`
2. `<Artist> <Track> Club Mix`
3. `<Artist> <Track> Original Mix`
4. `<Artist> <Track> FLAC`
5. `<Artist> <Track> 320`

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
````

- [ ] **Step 2: Verify frontmatter and budget**

Run:
```bash
head -6 DOMAIN_RULES.md
wc -c DOMAIN_RULES.md
```
Expected: frontmatter present; size under 21000 chars.

- [ ] **Step 3: Stage and commit**

Run:
```bash
rtk git add DOMAIN_RULES.md
rtk git commit -m "$(cat <<'EOF'
workspace: DOMAIN_RULES.md frozen scoring + validation rules

Mix priority, quality rules, spectral validation, duplicate signals,
uploader trust, search expansion + normalization, retry policy, gear
caps, confidence-gap thresholds.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 6: `ARCHITECTURE.md` (FROZEN)

**Files:**
- Create: `ARCHITECTURE.md`

**Budget:** 10000 tokens (~35000 chars).

- [ ] **Step 1: Write `ARCHITECTURE.md`**

Content:

````markdown
---
status: frozen
frozen_at: 2026-05-09
revision: 1
budget_tokens: 10000
---

# ARCHITECTURE — Service Topology, Lanes, Queues, State

Pasted in any cross-cutting build chain (1, 3, 7, 10) and any chain that introduces or modifies a worker contract.

## Topology overview

```
┌──────────────────────────────────────────────────────────────────┐
│                     Frontend (React/TS)                           │
│          dashboard · queue panels · Tinder review                 │
└────────────────────────┬─────────────────────────────────────────┘
                         │ websocket / REST
┌────────────────────────▼─────────────────────────────────────────┐
│                   api-service (FastAPI)                           │
│        REST endpoints · websocket gateway · auth · health         │
└─────┬──────────────────────────────────────────────────────┬─────┘
      │ pub/sub                                              │ SQL
      ▼                                                      ▼
┌─────────────┐                                       ┌─────────────┐
│   Redis     │   ◄── system:gear (quiet|normal|turbo)│ PostgreSQL  │
│ queue+cache │                                       │  durable    │
└──────┬──────┘                                       └─────────────┘
       │ events
       ▼
┌─────────────────────────────────────────────────────────────────┐
│                       Workers (Python/asyncio)                   │
│                                                                  │
│  HOT LANE (target ≤15 min)                                       │
│   spotify-worker → normalization-worker → search-worker          │
│   → scoring-worker → download-worker → validation-worker (S1)    │
│                                                                  │
│  COLD LANE (overnight / idle, gear-controlled)                   │
│   validation-worker (S2) · metadata-worker · fingerprint-worker  │
│   · export-worker                                                │
└─────────────────────────────────────────────────────────────────┘
```

All workers consume from and emit to Redis. State changes are persisted to Postgres. Workers are stateless — restart-safe.

## Services

| Service | Role | Lane |
|---|---|---|
| `api-service` | FastAPI orchestration, websocket gateway, REST | n/a |
| `redis-service` | Queue + cache + `system:gear` key | n/a |
| `postgres-service` | Persistent state | n/a |
| `spotify-worker` | Playlist ingestion, delta detection | hot |
| `normalization-worker` | Metadata cleanup, mix detection, query prep | hot |
| `search-worker` | slskd queries, search expansion, caching | hot |
| `scoring-worker` | Candidate ranking, confidence scoring | hot |
| `download-worker` | Download orchestration, retries | hot |
| `validation-worker` (S1) | Stage 1 validation | hot |
| `validation-worker` (S2) | Stage 2 validation (suspicious only) | cold |
| `metadata-worker` | BPM, Camelot, waveform | cold |
| `fingerprint-worker` | Chromaprint, dedup decisions | cold |
| `export-worker` | Rekordbox export, metadata embedding | cold |
| `frontend-service` | React dev/prod build | n/a |

`validation-worker` is split by stage but shares code. The two stages are deployed as separate processes consuming different events (see `WORKER_CONTRACTS.md`).

## Pipeline lanes

### Hot lane — target ≤15 min, playlist-import to dashboard-visible

Event flow:

```
playlist.imported → track.discovered → track.normalized → search.completed
  → candidate.scored → download.completed → validation.completed (lane=hot)
```

When `validation.completed.lane=hot` lands, the track's status moves to `pending_enrichment` and it appears in the dashboard. Tinder review is unblocked at this point.

### Cold lane — overnight / idle, gear-controlled

Triggered by `validation.completed.lane=hot` (which fans out to a cold-lane scheduler). Cold lane events:

```
validation.completed (hot)
  → validation.completed (cold, only if Stage 1 flagged suspicious)
  → metadata.enriched
  → fingerprint.completed
  → library.exported
```

Cold-lane workers respect `system:gear` strictly — `quiet` mode pauses them entirely.

## Redis keys

| Key | Type | Owner | Purpose |
|---|---|---|---|
| `system:gear` | string (`quiet|normal|turbo`) | api-service writes; all workers read | concurrency control |
| `queue:<event_type>` | stream | publishers/consumers | event delivery |
| `cache:search:<query_hash>` | hash | search-worker | search result cache (TTL 24h) |
| `cache:fingerprint:<file_hash>` | hash | fingerprint-worker | fingerprint cache |
| `lock:track:<track_id>` | string | any worker | pessimistic lock during multi-step ops |
| `retry:<event>:<id>` | hash | any worker | retry counter + next-attempt timestamp |

All key prefixes are reserved. New keys must be added to this table in an `arch-revision:` commit.

## Event delivery

Events are Redis streams (`XADD` / `XREAD`). Each worker has a consumer group named after itself. Failed message handling uses `XPENDING` + `XCLAIM` for dead-letter routing.

Event payloads are JSON, validated against schemas in `EVENT_SCHEMAS.md`. Every event carries `lane: "hot" | "cold"` (where applicable) and an `event_id` (UUID) for idempotency.

## Persistence boundary

Postgres holds the durable state. Redis holds ephemeral state (queues, caches, locks). On Redis loss, queues are rebuildable from Postgres state — this is the recovery path.

Worker writes to Postgres are wrapped in transactions per event. A worker that crashes mid-event leaves no partial state visible.

## Configuration

A shared config module (Chain 1) reads from env vars. Notable keys:

- `POSTGRES_URL`, `REDIS_URL`
- `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, `SPOTIFY_REDIRECT_URI`
- `SLSKD_HOST`, `SLSKD_API_KEY`
- `MUSIC_LIBRARY_PATH` (host-side, bind-mounted into containers)
- `ARCHIVE_PATH`, `EXPORT_PATH`
- `LOG_LEVEL`

`.env.example` is committed; `.env` is gitignored.

## Observability

- Structured JSON logs (one event per worker action).
- Health check endpoint per service (`/health`).
- Optional Prometheus metrics (Chain 10 may add exposition).
- No distributed tracing in V1.

## Failure recovery

- **Worker crash:** event remains in stream; consumer group reassigns on restart.
- **Redis loss:** queues are reconstructed from Postgres state by the api-service on boot.
- **Postgres loss:** restored from backup; backups are local (Chain 1 sets up a daily `pg_dump`).
- **Disk full:** archive auto-deletion (Storage policy, MASTER_SPEC) reclaims space.

## Deployment

Docker Compose. One `docker-compose.yml` at repo root. Each service has its own folder under `services/<name>/` with a Dockerfile and source. Music library path is bind-mounted into all workers that need it.

The host is Windows; backend runs in WSL2; Docker Desktop bridges. The path `C:\Bureaublad\ALL PROJECTS(programming)\DJ TOOL` is mounted into containers as `/workspace`.

## Future-compatibility (V2+)

The architecture preserves these expansion paths without designing for them in V1:

- Distributed workers (multiple machines): swap Redis for a clustered Redis or Sentinel; workers already addressable by service name.
- NAS storage: `MUSIC_LIBRARY_PATH` becomes a network mount.
- Remote dashboard: api-service is already FastAPI/REST/websocket; add a public reverse proxy.
- Beatport enrichment: a new `beatport-worker` consumes `metadata.enriched`, emits a new `metadata.beatport-enriched` event; no existing worker changes.

V1 must not implement any of these, but must not block them either.
````

- [ ] **Step 2: Verify frontmatter and budget**

Run:
```bash
head -6 ARCHITECTURE.md
wc -c ARCHITECTURE.md
```
Expected: frontmatter present; size under 35000 chars.

- [ ] **Step 3: Stage and commit**

Run:
```bash
rtk git add ARCHITECTURE.md
rtk git commit -m "$(cat <<'EOF'
workspace: ARCHITECTURE.md frozen service topology

Service list, hot/cold lanes, Redis key namespace, event delivery model,
persistence boundary, observability, failure recovery, deployment,
V2 expansion paths.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 7: `EVENT_SCHEMAS.md` (FROZEN)

**Files:**
- Create: `EVENT_SCHEMAS.md`

**Budget:** 6000 tokens (~21000 chars).

- [ ] **Step 1: Write `EVENT_SCHEMAS.md`**

Content:

````markdown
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
````

- [ ] **Step 2: Verify frontmatter and budget**

Run:
```bash
head -6 EVENT_SCHEMAS.md
wc -c EVENT_SCHEMAS.md
```
Expected: frontmatter present; size under 21000 chars.

- [ ] **Step 3: Stage and commit**

Run:
```bash
rtk git add EVENT_SCHEMAS.md
rtk git commit -m "$(cat <<'EOF'
workspace: EVENT_SCHEMAS.md frozen event payload contracts

Common envelope (event_id, emitted_at, emitter, lane), then 11 events:
playlist.imported, track.discovered, track.normalized, search.completed,
candidate.scored, download.completed, validation.completed (S1+S2),
metadata.enriched, fingerprint.completed, library.exported,
retry.scheduled, review.requested.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 8: `DATABASE_SCHEMA.md` (FROZEN)

**Files:**
- Create: `DATABASE_SCHEMA.md`

**Budget:** 6000 tokens (~21000 chars).

- [ ] **Step 1: Write `DATABASE_SCHEMA.md`**

Content:

````markdown
---
status: frozen
frozen_at: 2026-05-09
revision: 1
budget_tokens: 6000
---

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

## Migrations

Alembic. Each table change is a separate migration file. Migrations are run automatically on `api-service` startup (Chain 2). Never edit a committed migration; always add a new one.
````

- [ ] **Step 2: Verify frontmatter and budget**

Run:
```bash
head -6 DATABASE_SCHEMA.md
wc -c DATABASE_SCHEMA.md
```
Expected: frontmatter present; size under 21000 chars.

- [ ] **Step 3: Stage and commit**

Run:
```bash
rtk git add DATABASE_SCHEMA.md
rtk git commit -m "$(cat <<'EOF'
workspace: DATABASE_SCHEMA.md frozen Postgres schema

track_status enum (incl. pending_enrichment, failed_review), 9 tables
(playlists, tracks, candidates, downloads with archived_at/delete_after,
validations, fingerprints, uploader_reputation, review_queue,
retry_log), Alembic migration policy.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 9: `WORKER_CONTRACTS.md` (FROZEN)

**Files:**
- Create: `WORKER_CONTRACTS.md`

**Budget:** 6000 tokens (~21000 chars).

- [ ] **Step 1: Write `WORKER_CONTRACTS.md`**

Content:

````markdown
---
status: frozen
frozen_at: 2026-05-09
revision: 1
budget_tokens: 6000
---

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
| Input | `playlist.imported` (also accepts on-demand REST trigger from api-service) |
| Output | `track.discovered` (one per track in playlist) |
| DB writes | `playlists`, `tracks` |

Responsibilities:

- Spotify OAuth token refresh.
- Full playlist fetch + per-track field extraction (artist, title, duration_ms, spotify_uri, ISRC).
- Delta detection via `playlists.checksum`. If unchanged, emit zero events.
- Duplicate-playlist detection (by `spotify_id`).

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
- Duration sanity (within ±5% of Spotify's `duration_ms`).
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
````

- [ ] **Step 2: Verify frontmatter and budget**

Run:
```bash
head -6 WORKER_CONTRACTS.md
wc -c WORKER_CONTRACTS.md
```
Expected: frontmatter present; size under 21000 chars.

- [ ] **Step 3: Stage and commit**

Run:
```bash
rtk git add WORKER_CONTRACTS.md
rtk git commit -m "$(cat <<'EOF'
workspace: WORKER_CONTRACTS.md frozen worker IO contracts

Universal contract (gear-respect, idempotency, retry, logging) plus
per-worker contracts (input event, output event, DB writes,
responsibilities) for spotify, normalization, search, scoring,
download, validation S1/S2, metadata, fingerprint, export.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 10: `CONTEXT_COMPRESSION.md` (FROZEN)

**Files:**
- Create: `CONTEXT_COMPRESSION.md`

**Budget:** 1600 tokens (~5600 chars).

- [ ] **Step 1: Write `CONTEXT_COMPRESSION.md`**

Content:

````markdown
---
status: frozen
frozen_at: 2026-05-09
revision: 1
budget_tokens: 1600
---

# CONTEXT_COMPRESSION — End-of-Session Ritual

This file defines the compression prompt and the steps that run after every completed build chain.

## Compression prompt

Run this at the end of any build-chain session:

> Summarize this session's implementation in **under 500 tokens**, in the format below. Output only the delta. Do not restate architecture, unchanged systems, or repeat context that's already in the frozen specs.
>
> ```
> ## Chain N — <name> — <YYYY-MM-DD>
> Completed: <bullet list of modules / files / behaviors finished>
> API changes: <new or changed endpoints / events / signatures, or "none">
> Schema changes: <new or changed DB tables / columns, or "none">
> Known issues: <bullets, or "none">
> Next tasks: <what the next session should pick up>
> ```

## End-of-session ritual

After running the compression prompt and getting the delta back:

1. **Move existing `current-state.md` body** → `docs/history/<DATE>-chain-N.md`, where `<DATE>` matches the date in the existing body's `## Chain N — <name> — <YYYY-MM-DD>` header (the date the previous chain completed, not today). Append-only; never overwrite an existing history file. If a same-day same-chain re-run is needed, suffix `-2`, `-3`, etc.
2. **Replace `current-state.md` body** with the new delta from the compression prompt.
3. **Add a one-liner** to the `## Milestone history` section at the bottom of `current-state.md`:
   ```
   - Chain N (YYYY-MM-DD): <one-line summary>. Archived: docs/history/<DATE>-chain-N.md
   ```
4. **Update `build-roadmap.md`** — flip the chain's status from `in-progress` to `done`. Move the next chain to `in-progress`.
5. **Commit** with message: `chain N complete: <one-line summary>`.

## What NOT to include in the delta

- Architecture descriptions (those live in `ARCHITECTURE.md` and are unchanged).
- Re-explanations of frozen contracts.
- Long code snippets — name the modules/files instead.
- "How I did it" narratives.

The delta is what someone needs to know **to continue from where you stopped** — nothing else.

## Failure case

If the chain didn't fully complete:

- Set Known issues to the blocker(s).
- Set Next tasks to "resume Chain N at <step>".
- Commit message: `chain N partial: <blocker>`.
- Leave the chain's status in `build-roadmap.md` as `in-progress`.
````

- [ ] **Step 2: Verify frontmatter and budget**

Run:
```bash
head -6 CONTEXT_COMPRESSION.md
wc -c CONTEXT_COMPRESSION.md
```
Expected: frontmatter present; size under 5600 chars.

- [ ] **Step 3: Stage and commit**

Run:
```bash
rtk git add CONTEXT_COMPRESSION.md
rtk git commit -m "$(cat <<'EOF'
workspace: CONTEXT_COMPRESSION.md frozen end-of-session ritual

The compression prompt format and the 5-step ritual (move existing
body to history, replace with new delta, add milestone one-liner,
update roadmap, commit). Failure-case handling for partial chains.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 11: `build-roadmap.md` (mutable)

**Files:**
- Create: `build-roadmap.md`

**Budget:** 3200 tokens (~11200 chars).

- [ ] **Step 1: Write `build-roadmap.md`**

Content:

```markdown
# Build Roadmap

Ordered list of build chains. Each chain has a status flag. Update on chain completion per `CONTEXT_COMPRESSION.md`'s ritual step 4.

**Status values:** `pending` | `in-progress` | `done` | `blocked`

| # | Chain | Status | Notes |
|---|---|---|---|
| 1 | Infrastructure | pending | Docker Compose, Redis, Postgres, FastAPI scaffold, config, logging, health checks |
| 2 | Database Layer | pending | SQLAlchemy models, Alembic, repository layer, indexes |
| 3 | Queue Layer | pending | Redis stream abstraction, consumer groups, retries, dead-letter |
| 4 | Spotify Ingestion | pending | OAuth, playlist fetch, delta detection, event emission |
| 5 | Normalization Engine | pending | Deterministic normalizer, mix detection, query generation |
| 6 | Search System | pending | slskd adapter, query fanout, result caching, duplicate collapse |
| 7 | Scoring Engine | pending | Score calculator, confidence-gap routing, uploader weighting |
| 8 | Validation Pipeline | pending | Stage 1 + Stage 2 audio validation, fake-FLAC, fingerprint trigger |
| 9 | Metadata Intelligence | pending | BPM, Camelot, waveform, metadata embedding |
| 10 | Frontend Foundation | pending | React shell, layout, websocket updates, theme |
| 11 | Tinder Review UI | pending | Swipe cards, autoplay queue, keyboard, spectrogram |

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
```

- [ ] **Step 2: Verify budget**

Run: `wc -c build-roadmap.md`
Expected: under 11200 chars.

- [ ] **Step 3: Stage and commit**

Run:
```bash
rtk git add build-roadmap.md
rtk git commit -m "$(cat <<'EOF'
workspace: build-roadmap.md mutable chain tracker

11-chain ordered list with status flags, sequencing rationale,
cross-chain rules, open-question dependencies per chain.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 12: `current-state.md` (mutable)

**Files:**
- Create: `current-state.md`

**Budget:** 2000 tokens (~7000 chars).

- [ ] **Step 1: Write `current-state.md`**

Content:

```markdown
# Current State

This file always contains exactly:
1. The most recent compressed delta from the latest completed build chain.
2. A `## Milestone history` list with one line per prior milestone.

Update via the ritual in `CONTEXT_COMPRESSION.md`.

---

## Workspace established — 2026-05-09

Completed: planning workspace built — all 26 day-one files in place, frozen contracts under budget, slash command operational.
API changes: none (no application code yet).
Schema changes: none.
Known issues: none.
Next tasks: resolve open-questions for Chain 1 (none currently blocking), then start Chain 1 (Infrastructure) per `prompts/build/01-infrastructure.md`.

## Milestone history

- Workspace established (2026-05-09): all planning docs and prompts created. Archived: n/a (initial state).
```

- [ ] **Step 2: Verify budget**

Run: `wc -c current-state.md`
Expected: under 7000 chars.

- [ ] **Step 3: Stage and commit**

Run:
```bash
rtk git add current-state.md
rtk git commit -m "$(cat <<'EOF'
workspace: current-state.md mutable initial state

Initial delta + milestone history with one entry: workspace
established 2026-05-09.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 13: `open-questions.md` (mutable)

**Files:**
- Create: `open-questions.md`

- [ ] **Step 1: Write `open-questions.md`**

Content:

```markdown
# Open Questions (tuning, not architecture)

These do not block the workspace. Each must be resolved before its named build chain begins. Resolution updates this file (mark resolved with the chosen value + date) and may require an `arch-revision:` commit if it touches a frozen file.

## Concurrent scale

- **Tracks/day expected throughput:** TBD. Affects: queue depth, batch sizes. Resolve before Chain 3 (queue layer).
- **Concurrent downloads cap:** TBD. Affects: slskd connection pool, bandwidth limit per gear. Resolve before Chain 6 (search) or earliest Chain 8 (download work).
- **Concurrent audio analyses cap:** TBD. Affects: gear-lever turbo defaults, validation throughput. Resolve before Chain 8 (validation).

## Storage budget

- **Total expected library size in TB:** TBD. Affects: pruning policy aggressiveness, archive compression, free-space monitoring. Resolve before Chain 8.

## Playlist scale

- **Maximum realistic playlist size in tracks:** TBD (docx mentions "thousands"). Affects: ingestion chunking strategy, batch event emission. Resolve before Chain 4 (Spotify ingestion).

## Tuning thresholds

- **Confidence-gap threshold for auto-approve (G_auto):** TBD. Affects: review queue volume. Resolve before Chain 7 (scoring).
- **Minimum top score (S_min) and rejection threshold (S_reject):** TBD. Affects: review vs reject routing. Resolve before Chain 7.
- **Spectral cutoff exact values:** docx says <17 kHz suspicious for FLAC, <16 kHz for MP3 320 — confirm or revise based on a test corpus before Chain 8.

## Mobile

- **Responsive breakpoint targets (px):** TBD. Affects: dashboard layout. Resolve before Chain 10 (frontend foundation).

## Resolution log

(Append entries here as questions are resolved. Format: `- 2026-MM-DD: <question> → <chosen value>. Affected files: <list>.`)
```

- [ ] **Step 2: Stage and commit**

Run:
```bash
rtk git add open-questions.md
rtk git commit -m "$(cat <<'EOF'
workspace: open-questions.md parked tuning items

8 parked tuning questions across concurrent scale, storage, playlist
size, scoring thresholds, spectral cutoffs, and mobile breakpoints.
Each tagged with the chain that must resolve it. Resolution log
appended on each closure.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 14: `/start-build-chain` slash command

**Files:**
- Create: `.claude/skills/start-build-chain/SKILL.md`

- [ ] **Step 1: Verify directory does not exist**

Run: `test ! -d ".claude/skills/start-build-chain" && echo OK`
Expected: `OK`.

- [ ] **Step 2: Create directory**

Run: `mkdir -p .claude/skills/start-build-chain`

- [ ] **Step 3: Write `SKILL.md`**

Content:

````markdown
---
name: start-build-chain
description: Print the file list to attach for build chain N (1-11) of the DJ Tool repo, plus the chain prompt itself. Argument is an integer 1 through 11. Use when starting a new build-chain session.
---

# /start-build-chain

When invoked with an argument N (an integer 1–11):

1. **Validate N.** If N is not an integer in 1..11, respond exactly: `Invalid chain number: <input>. Valid range: 1..11.` and stop.
2. **Locate the prompt file.** It is `prompts/build/NN-*.md` where NN is N zero-padded to 2 digits (e.g., 4 → `04`). Use the Glob tool with pattern `prompts/build/{NN}-*.md` to find the exact filename.
3. **Read the prompt file.** Read its full contents.
4. **Print the response** in this exact structure:

   ```
   # Build Chain N — <name from prompt's H1>

   ## Files to attach to this session

   <bulleted list copied verbatim from the prompt's `## Required context` section>

   ## Reminders

   - Read CLAUDE_RULES.md before doing anything.
   - This chain is isolated. Do not touch the areas listed under "Out of scope".
   - End the session with the compression prompt and update current-state.md per CONTEXT_COMPRESSION.md.

   ## Full chain prompt

   <verbatim contents of the prompt file>
   ```

5. **Do not start work.** This skill only prepares the session — the user (or the next prompt) drives the actual build.

## Argument parsing

Accept these forms:

- Plain integer: `1`, `2`, … `11`.
- Leading-zero integer: `01`, `02`, … `11`.
- With "chain" prefix: `chain 4`, `chain4`.

All map to the same N. Anything else is invalid.

## Why this exists

The repo's planning workspace is built around the rule: each session attaches only the files relevant to its build chain. This slash command mechanizes that lookup so the user does not have to manually parse the chain prompt's required-context list.

## Example

User runs: `/start-build-chain 4`

Skill output:

```
# Build Chain 4 — Spotify Ingestion

## Files to attach to this session

- CLAUDE.md
- CLAUDE_RULES.md
- MASTER_SPEC.md
- ARCHITECTURE.md
- EVENT_SCHEMAS.md  (sections: playlist.imported, track.discovered)
- WORKER_CONTRACTS.md  (section: spotify-worker)
- DATABASE_SCHEMA.md  (tables: playlists, tracks)
- current-state.md

## Reminders
…

## Full chain prompt
…(contents of prompts/build/04-spotify-ingestion.md)…
```
````

- [ ] **Step 4: Verify**

Run: `test -f ".claude/skills/start-build-chain/SKILL.md" && head -3 ".claude/skills/start-build-chain/SKILL.md"`
Expected: file exists; first lines show the YAML frontmatter (`---`, `name: start-build-chain`, …).

- [ ] **Step 5: Stage and commit**

Run:
```bash
rtk git add .claude/skills/start-build-chain/SKILL.md
rtk git commit -m "$(cat <<'EOF'
workspace: /start-build-chain slash command

Validates N in 1..11, locates prompts/build/NN-*.md, prints the file
list to attach plus reminders plus full chain prompt. Mechanizes the
'attach only relevant files' rule.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 15: Build-chain prompts 01–04

**Files:**
- Create: `prompts/build/01-infrastructure.md`
- Create: `prompts/build/02-database-layer.md`
- Create: `prompts/build/03-queue-layer.md`
- Create: `prompts/build/04-spotify-ingestion.md`

Each follows the skeleton from the design spec §6. Budget per file: 2000 tokens (~7000 chars).

- [ ] **Step 1: Verify directory exists**

Run: `mkdir -p prompts/build && test -d prompts/build && echo OK`
Expected: `OK`.

- [ ] **Step 2: Write `prompts/build/01-infrastructure.md`**

Content:

```markdown
---
chain: 1
name: infrastructure
status: ready
budget_tokens: 2000
---

# Build Chain 1 — Infrastructure

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- MASTER_SPEC.md
- ARCHITECTURE.md  (sections: Topology overview, Services, Configuration, Deployment)
- current-state.md
- open-questions.md

## Goal
Stand up the Docker Compose foundation: Redis, Postgres, FastAPI scaffold, shared config module, structured-JSON logging, health-check endpoints, env loading. The output is a runnable `docker-compose up` that brings all three services to a healthy state. No domain logic yet.

## In scope
- `docker-compose.yml` at repo root with services `redis`, `postgres`, `api`.
- `services/api/` with a minimal FastAPI app, `/health` endpoint, structured logging.
- `shared/config/` Python module that loads env vars (validates with pydantic-settings).
- `.env.example` (committed) with every key from `ARCHITECTURE.md` § Configuration.
- Volumes: persistent Postgres data, persistent Redis data.
- A `scripts/dev.sh` that wraps `docker-compose up` for the day-to-day flow.
- Tests: `pytest` against the api service that hits `/health`.

## Out of scope (DO NOT TOUCH)
- All workers (Chains 4–9).
- Database schema and migrations (Chain 2).
- Redis stream abstraction and queue logic (Chain 3).
- Frontend (Chains 10–11).
- Spotify, slskd, ffmpeg, librosa — none of those touch this chain.

## Success criteria
- `docker-compose up` brings all three services to healthy.
- `curl http://localhost:8000/health` returns `200` with a JSON body containing `{"status": "ok", "redis": "ok", "postgres": "ok"}`.
- `pytest services/api/tests` passes.
- `.env.example` has every env var that `ARCHITECTURE.md` § Configuration mentions.
- Restarting `docker-compose` preserves Postgres and Redis state (volume mounts work).

## Output format
- Files: full contents for new files; diffs for any pre-existing file.
- Commands: list at top of response (e.g., `docker-compose up --build`).
- No speculative code, no premature abstractions.

## End-of-session compression prompt
Run the prompt from `CONTEXT_COMPRESSION.md`. Output the delta. Then update `current-state.md` and `build-roadmap.md` per the ritual. Commit.
```

- [ ] **Step 3: Verify budget**

Run: `wc -c prompts/build/01-infrastructure.md`
Expected: under 7000 chars.

- [ ] **Step 4: Write `prompts/build/02-database-layer.md`**

Content:

```markdown
---
chain: 2
name: database-layer
status: ready
budget_tokens: 2000
---

# Build Chain 2 — Database Layer

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- MASTER_SPEC.md
- ARCHITECTURE.md  (section: Persistence boundary)
- DATABASE_SCHEMA.md
- current-state.md

## Goal
Implement the Postgres schema in code. SQLAlchemy 2.x models for every table in `DATABASE_SCHEMA.md`, the `track_status` enum, all indexes. Alembic for migrations. Repository layer with CRUD for each table. Auto-migration on api-service boot.

## In scope
- `services/api/db/models.py` — SQLAlchemy declarative models.
- `services/api/db/enums.py` — track_status enum.
- `services/api/db/repositories/` — one file per table, CRUD + the queries the workers will need (e.g., `tracks.find_by_status`, `candidates.top_score_for_track`).
- `services/api/migrations/` — Alembic init + first migration that creates everything.
- `services/api/db/session.py` — async session factory.
- Tests: pytest with a real Postgres (docker-compose-up'd by the test fixture), at minimum one round-trip per table.
- api-service startup runs `alembic upgrade head` automatically.

## Out of scope (DO NOT TOUCH)
- Redis / queues (Chain 3).
- Any worker (Chains 4–9).
- API routes that aren't `/health`.
- Frontend.

## Success criteria
- `pytest services/api/db/tests` passes (full round-trip for every table).
- `docker-compose up`, then `docker exec api alembic current` shows head.
- A fresh Postgres volume bootstraps to the full schema on first boot of api-service.
- Every column from `DATABASE_SCHEMA.md` exists with the right type and default.
- Every index from `DATABASE_SCHEMA.md` exists.

## Output format
- Files: full contents for new files; diffs for changes.
- Commands listed separately at top.

## End-of-session compression prompt
Per CONTEXT_COMPRESSION.md.
```

- [ ] **Step 5: Verify budget**

Run: `wc -c prompts/build/02-database-layer.md`
Expected: under 7000 chars.

- [ ] **Step 6: Write `prompts/build/03-queue-layer.md`**

Content:

```markdown
---
chain: 3
name: queue-layer
status: ready
budget_tokens: 2000
---

# Build Chain 3 — Queue Layer

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- MASTER_SPEC.md
- ARCHITECTURE.md  (sections: Redis keys, Event delivery)
- EVENT_SCHEMAS.md
- DOMAIN_RULES.md  (sections: Retry policy, Concurrency caps)
- current-state.md
- open-questions.md  (resolve "tracks/day expected throughput" before starting)

## Goal
Build the Redis stream abstraction every worker will use: publish, subscribe, ack, retry with backoff, dead-letter, gear-lever check. A worker subclass framework that handles the universal contract from `WORKER_CONTRACTS.md`. All event schemas validated.

## In scope
- `shared/queue/` — publisher and consumer abstractions over Redis streams.
- `shared/queue/events.py` — Pydantic models for every event schema (one class per event), validating against `EVENT_SCHEMAS.md`.
- `shared/queue/retry.py` — backoff scheduler `[1h, 6h, 24h]` per `DOMAIN_RULES.md`.
- `shared/queue/dead_letter.py` — XPENDING/XCLAIM-based DLQ routing.
- `shared/queue/gear.py` — read `system:gear`, return concurrency cap for the caller's lane.
- `shared/worker/base.py` — `BaseWorker` class implementing the universal contract.
- Tests: in-memory Redis (fakeredis or testcontainers); publish/consume/ack/retry/DLQ all green.

## Out of scope (DO NOT TOUCH)
- Specific worker implementations (Chains 4–9).
- Database (only consume the repository layer from Chain 2).
- Frontend.

## Success criteria
- `pytest shared/queue/tests` passes.
- A `BaseWorker` subclass with one mock event handler can be instantiated, processes events, retries on raised exceptions per the policy, dead-letters after 3 attempts.
- Setting `system:gear=quiet` causes a hot-lane worker to wait when a second concurrent task is attempted.
- Every event schema from `EVENT_SCHEMAS.md` has a Pydantic model and is round-trippable.

## Output format
- Files: full contents for new files; diffs.

## End-of-session compression prompt
Per CONTEXT_COMPRESSION.md.
```

- [ ] **Step 7: Verify budget**

Run: `wc -c prompts/build/03-queue-layer.md`
Expected: under 7000 chars.

- [ ] **Step 8: Write `prompts/build/04-spotify-ingestion.md`**

Content:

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
- open-questions.md  (resolve "max realistic playlist size" before starting)

## Goal
Build the Spotify playlist ingestion service. Authenticates against the Spotify Web API, imports a playlist on demand, detects deltas against prior imports, emits `playlist.imported` and `track.discovered` events to Redis.

## In scope
- `services/spotify-worker/` with the `BaseWorker` framework from Chain 3.
- Spotify OAuth (Authorization Code flow with token refresh).
- Playlist fetch (full + incremental via `snapshot_id`).
- Track extraction (artist, title, duration_ms, ISRC, spotify_uri).
- Delta detection against `playlists.checksum`.
- Event publishing.
- Logging, structured errors.
- Unit tests for normalization-relevant edge cases (multi-artist, collaborations, remix in title, missing ISRC).

## Out of scope (DO NOT TOUCH)
- normalization-worker (Chain 5).
- search-worker / slskd (Chain 6).
- frontend (Chains 10–11).
- audio analysis (Chains 8–9).
- Beatport, Deezer, Bandcamp adapters (V2+, see `MASTER_SPEC.md` exclusions).

## Success criteria
- `pytest services/spotify-worker/tests` passes.
- Importing a known test playlist emits exactly N `track.discovered` events for N tracks (verified via Redis monitor).
- Re-importing the same playlist (unchanged) emits zero events (delta works).
- Token refresh works after a forced expiry.
- Multi-artist tracks include all artists in the `artist` field of `track.discovered` (joined with `, `).

## Output format
- Files: full contents for new; diffs for changes.
- Setup steps (Spotify app registration, env vars to set) listed separately at top.
- No speculative refactoring.

## End-of-session compression prompt
Per CONTEXT_COMPRESSION.md.
```

- [ ] **Step 9: Verify budget**

Run: `wc -c prompts/build/04-spotify-ingestion.md`
Expected: under 7000 chars.

- [ ] **Step 10: Stage and commit**

Run:
```bash
rtk git add prompts/build/01-infrastructure.md prompts/build/02-database-layer.md prompts/build/03-queue-layer.md prompts/build/04-spotify-ingestion.md
rtk git commit -m "$(cat <<'EOF'
workspace: build-chain prompts 01-04

Infrastructure (Docker Compose, Redis, Postgres, FastAPI scaffold,
config, logging), Database Layer (SQLAlchemy + Alembic + repositories),
Queue Layer (Redis stream abstraction, BaseWorker, retry, DLQ, gear),
Spotify Ingestion (OAuth, playlist fetch, delta detection, events).

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 16: Build-chain prompts 05–08

**Files:**
- Create: `prompts/build/05-normalization-engine.md`
- Create: `prompts/build/06-search-system.md`
- Create: `prompts/build/07-scoring-engine.md`
- Create: `prompts/build/08-validation-pipeline.md`

- [ ] **Step 1: Write `prompts/build/05-normalization-engine.md`**

Content:

```markdown
---
chain: 5
name: normalization-engine
status: ready
budget_tokens: 2000
---

# Build Chain 5 — Normalization Engine

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- MASTER_SPEC.md
- DOMAIN_RULES.md  (sections: Search expansion / Normalization)
- EVENT_SCHEMAS.md  (sections: track.discovered, track.normalized)
- WORKER_CONTRACTS.md  (section: normalization-worker)
- DATABASE_SCHEMA.md  (table: tracks — normalized_name column)
- current-state.md

## Goal
Build the deterministic normalization worker. Consumes `track.discovered`, applies the rules from `DOMAIN_RULES.md` (strip punctuation, reorder multi-artist, drop feat/ft, normalize remix tags, normalize deluxe/remaster, lowercase, trim), detects mix type, generates aliases, emits `track.normalized`.

## In scope
- `services/normalization-worker/` (BaseWorker subclass).
- `shared/normalization/` library — pure functions, deterministic.
- Mix-type detector (regex + keyword patterns over normalized title).
- Alias generator (3–5 variants per track for query expansion).
- Golden-file tests: a fixture file of `(input, expected_normalized)` pairs covering every rule edge case.
- Same input → same output, every time.

## Out of scope (DO NOT TOUCH)
- search-worker (Chain 6).
- Spotify (Chain 4 — already done).
- Anything beyond emitting `track.normalized`.

## Success criteria
- `pytest shared/normalization/tests` passes the full golden file (target: ≥40 cases).
- `pytest services/normalization-worker/tests` passes (consume → emit round-trip).
- Determinism test: run normalization on the golden corpus 3 times in random order, every output identical.
- Mix-type detector covers all 6 categories from `MASTER_SPEC.md` plus `unknown`.

## Output format
- Files: full contents for new; diffs for changes.

## End-of-session compression prompt
Per CONTEXT_COMPRESSION.md.
```

- [ ] **Step 2: Write `prompts/build/06-search-system.md`**

Content:

```markdown
---
chain: 6
name: search-system
status: ready
budget_tokens: 2000
---

# Build Chain 6 — Search System

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- MASTER_SPEC.md
- DOMAIN_RULES.md  (sections: Search expansion, Quality priority)
- ARCHITECTURE.md  (sections: Redis keys — cache:search, Topology)
- EVENT_SCHEMAS.md  (sections: track.normalized, search.completed)
- WORKER_CONTRACTS.md  (section: search-worker)
- DATABASE_SCHEMA.md  (table: candidates)
- current-state.md
- open-questions.md  (resolve "concurrent downloads cap" if it affects search behavior)

## Goal
Build the search worker. Consumes `track.normalized`, runs slskd queries in the order defined by `DOMAIN_RULES.md`, caches results, collapses duplicates, persists candidates, emits `search.completed`.

## In scope
- `services/search-worker/` (BaseWorker subclass).
- slskd adapter (HTTP API client).
- Query fanout: 5 queries per track, run sequentially, stop early if confident.
- Result cache in Redis (`cache:search:<query_hash>`, TTL 24h).
- Duplicate collapse: same uploader + same filename → one candidate row.
- Per-query 30s timeout.
- Tests with a mocked slskd client (no live network).

## Out of scope (DO NOT TOUCH)
- Scoring (Chain 7).
- Downloads (the actual file transfer happens in download-worker, Chain 8 prep).
- Frontend.

## Success criteria
- `pytest services/search-worker/tests` passes.
- A test track produces ≥1 candidate per query that returns results (mocked).
- Cache hit on identical query within TTL.
- Duplicate-collapse correctly merges candidates with same uploader+filename.
- Timeout enforced (no test takes >30s for a hung mock).

## Output format
- Files: full contents for new; diffs for changes.

## End-of-session compression prompt
Per CONTEXT_COMPRESSION.md.
```

- [ ] **Step 3: Write `prompts/build/07-scoring-engine.md`**

Content:

```markdown
---
chain: 7
name: scoring-engine
status: ready
budget_tokens: 2000
---

# Build Chain 7 — Scoring Engine

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- MASTER_SPEC.md
- DOMAIN_RULES.md  (full file — most of it relevant)
- EVENT_SCHEMAS.md  (sections: search.completed, candidate.scored, review.requested)
- WORKER_CONTRACTS.md  (section: scoring-worker)
- DATABASE_SCHEMA.md  (tables: candidates, uploader_reputation)
- current-state.md
- open-questions.md  (resolve G_auto, S_min, S_reject before starting)

## Goal
Build the scoring worker. Consumes `search.completed`, ranks candidates per `DOMAIN_RULES.md` (mix priority, quality, uploader trust, penalties), computes confidence-gap, emits `candidate.scored` with decision auto/review/reject.

## In scope
- `services/scoring-worker/` (BaseWorker subclass).
- `shared/scoring/` pure scoring library (deterministic).
- Score components: mix priority (table), quality (table), uploader trust lookup, penalties.
- Confidence-gap calculator using G_auto/S_min/S_reject from `open-questions.md`.
- Routing: auto → emit `candidate.scored` with winner; review → emit `review.requested`; reject → emit `candidate.scored` with `decision=reject`.
- Tests: golden cases for every scoring rule; gap edge cases.

## Out of scope (DO NOT TOUCH)
- Download (Chain 8 prep / 8).
- Validation (Chain 8).
- Frontend.

## Success criteria
- `pytest shared/scoring/tests` passes (≥20 golden cases).
- `pytest services/scoring-worker/tests` passes round-trip.
- Determinism: rerun on the same input set, identical output every time.
- Routing decisions match the rules (auto when gap ≥ G_auto, etc.).

## Output format
- Files: full contents for new; diffs for changes.

## End-of-session compression prompt
Per CONTEXT_COMPRESSION.md.
```

- [ ] **Step 4: Write `prompts/build/08-validation-pipeline.md`**

Content:

```markdown
---
chain: 8
name: validation-pipeline
status: ready
budget_tokens: 2000
---

# Build Chain 8 — Validation Pipeline

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- MASTER_SPEC.md
- DOMAIN_RULES.md  (sections: Quality priority, Spectral validation)
- ARCHITECTURE.md  (sections: Pipeline lanes — both lanes touch this)
- EVENT_SCHEMAS.md  (sections: download.completed, validation.completed)
- WORKER_CONTRACTS.md  (sections: validation-worker S1 + S2, download-worker)
- DATABASE_SCHEMA.md  (tables: downloads, validations)
- current-state.md
- open-questions.md  (resolve concurrent audio analyses cap, library size budget, exact spectral cutoffs)

## Goal
Build the staged validation pipeline plus the download-worker that feeds it. Stage 1 cheap checks run on every download; Stage 2 deep analysis runs only on suspicious files. Emits `validation.completed` (stage=1 hot lane, stage=2 cold lane).

## In scope
- `services/download-worker/` (BaseWorker subclass) — slskd file transfer, hash-on-receive, archive routing for losers.
- `services/validation-worker/` — single codebase, two deployed processes (one per stage).
- Stage 1: bitrate, codec, duration sanity, metadata sanity, spectral quick-scan (FFT on 5s slice).
- Stage 2: full spectrogram, clipping detection, transcode detection (fake-FLAC heuristics), Chromaprint generation.
- Test corpus: a small set of known-good and known-bad audio files in `services/validation-worker/tests/fixtures/`.
- All audio dependencies (ffmpeg, librosa, Chromaprint) added to docker-compose worker images.

## Out of scope (DO NOT TOUCH)
- Metadata enrichment (BPM, key — Chain 9).
- Frontend.
- Beatport (V2+).

## Success criteria
- `pytest services/download-worker/tests` passes (mocked slskd).
- `pytest services/validation-worker/tests` passes against the fixture corpus.
- Stage 1 fast-path: a clean FLAC under 100 MB validates in under 3 seconds.
- Stage 2: all known-bad fixtures correctly flagged.
- Suspicious Stage 1 results fan out to Stage 2 queue.
- archived_at/delete_after correctly set for losers in dedup decisions (interplay with fingerprint-worker — but for this chain, just the routing).

## Output format
- Files: full contents for new; diffs for changes.

## End-of-session compression prompt
Per CONTEXT_COMPRESSION.md.
```

- [ ] **Step 5: Verify budgets**

Run: `for f in prompts/build/0[5-8]-*.md; do echo "$f: $(wc -c < "$f") chars"; done`
Expected: each under 7000 chars.

- [ ] **Step 6: Stage and commit**

Run:
```bash
rtk git add prompts/build/05-normalization-engine.md prompts/build/06-search-system.md prompts/build/07-scoring-engine.md prompts/build/08-validation-pipeline.md
rtk git commit -m "$(cat <<'EOF'
workspace: build-chain prompts 05-08

Normalization Engine (deterministic, golden-file tested), Search
System (slskd adapter, query fanout, cache, dedup), Scoring Engine
(rules, confidence-gap, routing), Validation Pipeline (staged, S1
hot + S2 cold, fake-FLAC detection).

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 17: Build-chain prompts 09–11

**Files:**
- Create: `prompts/build/09-metadata-intelligence.md`
- Create: `prompts/build/10-frontend-foundation.md`
- Create: `prompts/build/11-tinder-review-ui.md`

- [ ] **Step 1: Write `prompts/build/09-metadata-intelligence.md`**

Content:

```markdown
---
chain: 9
name: metadata-intelligence
status: ready
budget_tokens: 2000
---

# Build Chain 9 — Metadata Intelligence

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- MASTER_SPEC.md
- DOMAIN_RULES.md  (section: Duplicate detection)
- ARCHITECTURE.md  (sections: Pipeline lanes — cold)
- EVENT_SCHEMAS.md  (sections: validation.completed, metadata.enriched, fingerprint.completed, library.exported)
- WORKER_CONTRACTS.md  (sections: metadata-worker, fingerprint-worker, export-worker)
- DATABASE_SCHEMA.md  (tables: fingerprints, downloads)
- current-state.md

## Goal
Build the cold-lane enrichment trio: metadata-worker (BPM, Camelot, waveform), fingerprint-worker (Chromaprint, dedup decisions), export-worker (Rekordbox-ready library output).

## In scope
- `services/metadata-worker/` — librosa BPM + key, Wavesurfer.js peaks-file generator.
- `services/fingerprint-worker/` — Chromaprint generation, dedup logic per `DOMAIN_RULES.md`, archive losers.
- `services/export-worker/` — folder hierarchy, embed final tags (artist, title, BPM, key) into the audio file via mutagen, copy/move to export path.
- Rekordbox XML generation deferred to V2 (out of scope).
- Tests with the fixture audio corpus from Chain 8.

## Out of scope (DO NOT TOUCH)
- Frontend (Chains 10–11).
- ML / advanced cue AI (V2+).
- Rekordbox XML (V2).

## Success criteria
- `pytest services/metadata-worker/tests` passes (BPM accurate within ±2 on test corpus, Camelot key matches known values).
- `pytest services/fingerprint-worker/tests` passes (duplicate detection correct on a curated dup set).
- `pytest services/export-worker/tests` passes (a track ends up at the correct export path with correct embedded tags).
- End-to-end smoke test (run a single track through chains 4–9, verify it lands in the export path with all metadata).

## Output format
- Files: full contents for new; diffs for changes.

## End-of-session compression prompt
Per CONTEXT_COMPRESSION.md.
```

- [ ] **Step 2: Write `prompts/build/10-frontend-foundation.md`**

Content:

```markdown
---
chain: 10
name: frontend-foundation
status: ready
budget_tokens: 2000
---

# Build Chain 10 — Frontend Foundation

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- MASTER_SPEC.md  (section: Core stack — Frontend)
- ARCHITECTURE.md  (sections: Topology overview, Configuration)
- EVENT_SCHEMAS.md  (review which events drive UI updates)
- DATABASE_SCHEMA.md  (review which queries drive UI panels)
- current-state.md
- open-questions.md  (resolve mobile breakpoint targets before starting)

## Goal
Build the dashboard shell: React + TypeScript + Tailwind + Framer Motion + Zustand + TanStack Query. Layout, theme, queue panels, websocket-driven live updates from api-service. Prepare for the Tinder review UI in Chain 11.

## In scope
- `services/frontend/` — Vite-based React + TypeScript scaffold.
- Tailwind + Framer Motion installed and wired.
- Zustand stores for app state, TanStack Query for server state.
- Layout: sidebar, top bar, main content area.
- Theme system (light/dark), keyboard shortcuts framework.
- Queue panels: Pending / In-progress / Review / Failed / Done — driven by `tracks.status` queries.
- Websocket subscription to api-service for live event updates (api-service exposes a websocket that fans out relevant Redis events).
- Responsive foundations (desktop-first, breakpoints from `open-questions.md` resolution).
- Basic tests with Vitest + Testing Library for the queue panels.

## Out of scope (DO NOT TOUCH)
- Tinder review UI (Chain 11).
- Native mobile (V2+).
- Auth (single-user; not needed in V1).
- Workers.

## Success criteria
- `npm run dev` brings up the dashboard.
- All 5 queue panels render with mocked data.
- Real data path: a `track.discovered` emitted manually shows up in Pending within 1s.
- Keyboard framework handles `?` to open a help overlay.
- `vitest run` passes.

## Output format
- Files: full contents for new; diffs for changes.

## End-of-session compression prompt
Per CONTEXT_COMPRESSION.md.
```

- [ ] **Step 3: Write `prompts/build/11-tinder-review-ui.md`**

Content:

```markdown
---
chain: 11
name: tinder-review-ui
status: ready
budget_tokens: 2000
---

# Build Chain 11 — Tinder Review UI

## Required context (paste into session)
- CLAUDE.md
- CLAUDE_RULES.md
- MASTER_SPEC.md  (sections: Review policy)
- DOMAIN_RULES.md  (sections: Confidence-gap thresholds)
- ARCHITECTURE.md
- EVENT_SCHEMAS.md  (sections: review.requested, candidate.scored)
- WORKER_CONTRACTS.md  (section: scoring-worker)
- DATABASE_SCHEMA.md  (tables: review_queue, candidates)
- current-state.md

## Goal
Build the Tinder-style review workflow on top of the Chain 10 foundation. Swipe cards with waveform, autoplay queue, mandatory keyboard shortcuts (right=approve, left=reject, up=archive), spectrogram panel, near-zero-click flow.

## In scope
- `services/frontend/src/review/` — review page + components.
- Swipe cards (Framer Motion gestures) with cover art, artist+title, mix type, score, candidate file info.
- Wavesurfer.js waveform with playback (autoplay next).
- Spectrogram preview panel (toggleable).
- Keyboard shortcuts: `→` approve, `←` reject, `↑` archive alternate, `space` play/pause, `n` next, `p` previous.
- Backend endpoints: `POST /review/<id>/approve | reject | archive`, which update `review_queue.status` and emit corresponding events.
- Tests: review actions update DB and emit events.

## Out of scope (DO NOT TOUCH)
- Mobile-native gestures (V2+).
- Rich moderation workflow (V2+).
- Worker logic (already done).

## Success criteria
- `vitest run` passes.
- A track in `review_queue.status='pending'` renders in the Tinder UI.
- Pressing `→` calls the approve endpoint, updates DB, emits the right event, advances the deck.
- Autoplay: when a card mounts, audio starts within 200ms.
- Keyboard-only flow works without touching the mouse for 50 consecutive cards.

## Output format
- Files: full contents for new; diffs for changes.

## End-of-session compression prompt
Per CONTEXT_COMPRESSION.md.
```

- [ ] **Step 4: Verify budgets**

Run: `for f in prompts/build/{09,10,11}-*.md; do echo "$f: $(wc -c < "$f") chars"; done`
Expected: each under 7000 chars.

- [ ] **Step 5: Stage and commit**

Run:
```bash
rtk git add prompts/build/09-metadata-intelligence.md prompts/build/10-frontend-foundation.md prompts/build/11-tinder-review-ui.md
rtk git commit -m "$(cat <<'EOF'
workspace: build-chain prompts 09-11

Metadata Intelligence (BPM, Camelot, Chromaprint, Rekordbox export),
Frontend Foundation (React + TS + Tailwind + Framer + Zustand +
TanStack Query, queue panels, websocket), Tinder Review UI (swipe
cards, autoplay, keyboard-first flow).

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

---

## Task 18: Final acceptance check

This task verifies every acceptance criterion from §11 of the design document.

- [ ] **Step 1: Verify all 26 day-one files exist**

Run:
```bash
cd "C:/Bureaublad/ALL PROJECTS(programming)/DJ TOOL"
expected=(
  "CLAUDE.md" "CLAUDE_RULES.md" "MASTER_SPEC.md" "DOMAIN_RULES.md"
  "ARCHITECTURE.md" "EVENT_SCHEMAS.md" "DATABASE_SCHEMA.md"
  "WORKER_CONTRACTS.md" "CONTEXT_COMPRESSION.md"
  "build-roadmap.md" "current-state.md" "open-questions.md"
  ".gitignore"
  ".claude/skills/start-build-chain/SKILL.md"
  "docs/source/dj-tool-docs.docx"
  "prompts/build/01-infrastructure.md"
  "prompts/build/02-database-layer.md"
  "prompts/build/03-queue-layer.md"
  "prompts/build/04-spotify-ingestion.md"
  "prompts/build/05-normalization-engine.md"
  "prompts/build/06-search-system.md"
  "prompts/build/07-scoring-engine.md"
  "prompts/build/08-validation-pipeline.md"
  "prompts/build/09-metadata-intelligence.md"
  "prompts/build/10-frontend-foundation.md"
  "prompts/build/11-tinder-review-ui.md"
)
missing=0
for f in "${expected[@]}"; do
  if [ ! -f "$f" ]; then
    echo "MISSING: $f"
    missing=$((missing+1))
  fi
done
echo "Missing count: $missing"
test $missing -eq 0 && echo "ALL PRESENT"
```
Expected: `ALL PRESENT`.

- [ ] **Step 2: Verify all 8 frozen files have correct frontmatter**

Run:
```bash
for f in CLAUDE_RULES.md MASTER_SPEC.md DOMAIN_RULES.md ARCHITECTURE.md EVENT_SCHEMAS.md DATABASE_SCHEMA.md WORKER_CONTRACTS.md CONTEXT_COMPRESSION.md; do
  fr=$(head -6 "$f")
  if echo "$fr" | grep -q "^status: frozen$" && echo "$fr" | grep -q "^revision: 1$" && echo "$fr" | grep -q "^budget_tokens:"; then
    echo "OK: $f"
  else
    echo "BAD FRONTMATTER: $f"
  fi
done
```
Expected: 8 lines starting `OK:`.

- [ ] **Step 3: Verify each frozen file is under budget**

Run:
```bash
declare -A budgets=(
  [CLAUDE_RULES.md]=8400
  [MASTER_SPEC.md]=16800
  [DOMAIN_RULES.md]=21000
  [ARCHITECTURE.md]=35000
  [EVENT_SCHEMAS.md]=21000
  [DATABASE_SCHEMA.md]=21000
  [WORKER_CONTRACTS.md]=21000
  [CONTEXT_COMPRESSION.md]=5600
)
for f in "${!budgets[@]}"; do
  size=$(wc -c < "$f")
  max=${budgets[$f]}
  if [ "$size" -le "$max" ]; then
    echo "OK ($size/$max): $f"
  else
    echo "OVER BUDGET ($size/$max): $f"
  fi
done
```
Expected: every line starts `OK`. If any is over, split into a `<name>_extended.md` companion (the spec allows this).

- [ ] **Step 4: Verify CLAUDE.md instructs sessions to read CLAUDE_RULES.md**

Run: `grep -q "Read .CLAUDE_RULES.md. first" CLAUDE.md && echo OK || grep -q "read.*CLAUDE_RULES.md" CLAUDE.md && echo OK`
Expected: `OK`.

- [ ] **Step 5: Verify slash command structure**

Run:
```bash
head -4 .claude/skills/start-build-chain/SKILL.md
grep -q "1\.\.11" .claude/skills/start-build-chain/SKILL.md && echo "Has range constraint"
grep -q "Required context" .claude/skills/start-build-chain/SKILL.md && echo "References Required context section"
```
Expected: frontmatter visible; both diagnostics print.

- [ ] **Step 6: Verify each build-chain prompt has the structured sections**

Run:
```bash
for f in prompts/build/*.md; do
  ok=1
  for section in "## Required context" "## Goal" "## In scope" "## Out of scope" "## Success criteria" "## Output format" "## End-of-session compression prompt"; do
    grep -qF "$section" "$f" || { echo "MISSING $section in $f"; ok=0; }
  done
  [ $ok -eq 1 ] && echo "OK: $f"
done
```
Expected: 11 lines starting `OK:`.

- [ ] **Step 7: Verify open-questions.md has all 8 parked items**

Run:
```bash
expected=("Tracks/day" "Concurrent downloads cap" "Concurrent audio analyses" "library size in TB" "playlist size" "G_auto" "spectral cutoff" "breakpoint")
miss=0
for e in "${expected[@]}"; do
  grep -qiF "$e" open-questions.md || { echo "MISSING: $e"; miss=$((miss+1)); }
done
echo "Missing: $miss"
test $miss -eq 0 && echo "ALL 8 PRESENT"
```
Expected: `ALL 8 PRESENT`.

- [ ] **Step 8: Verify git history is clean and complete**

Run: `rtk git log --oneline`
Expected: ~18 commits — design-doc commit at the bottom, then bootstrap, then one per task, then this final-check task (next step's commit).

- [ ] **Step 9: Verify no application code accidentally created**

Run:
```bash
test ! -d services && test ! -f docker-compose.yml && test ! -f pyproject.toml && test ! -f package.json && echo "WORKSPACE CLEAN"
```
Expected: `WORKSPACE CLEAN`. (If any of those exist, scope creep occurred.)

- [ ] **Step 10: Final commit**

If any fix-ups were needed during this task, commit them now:

```bash
rtk git status
# if there are any unstaged changes from earlier verification fixes:
rtk git add -A
rtk git commit -m "$(cat <<'EOF'
workspace: final acceptance check fixes

Address any gaps surfaced by the §11 acceptance verification.

Co-Authored-By: Claude Opus 4.7 <noreply@anthropic.com>
EOF
)"
```

If no changes, skip the commit. Print: `Workspace acceptance: complete.`

---

## Self-review notes

The plan covers each of the design's §11 acceptance criteria via Task 18. It also covers each of the 26 day-one files via Tasks 1–17. No `TBD`, `TODO`, or "implement later" placeholders. Type/path consistency: `start-build-chain` (lowercase, with hyphen) used uniformly; frozen filenames `UPPER_SNAKE_CASE.md` uniformly; build-chain prompt filenames `NN-name.md` uniformly. The `system:gear` Redis key uses the same name across MASTER_SPEC, DOMAIN_RULES, ARCHITECTURE, and the prompt files. Event names match across `EVENT_SCHEMAS.md` and `WORKER_CONTRACTS.md`.
