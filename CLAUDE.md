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

## Auto-capture rules (project brain)

This project has a `.brain/` directory wired into the multi-brain system (added 2026-06-12). When you detect any of the following during work, write a file to the appropriate `.brain/` subfolder. No need to ask permission — these are write-once, append-only, and never block the user.

| Trigger phrase / signal | Folder | Filename pattern |
|---|---|---|
| User makes architecture or library choice ("let's use X", "going with Y", "decided on X") | `.brain/decisions/` | `YYYY-MM-DD-<slug>.md` |
| User describes a constraint or invariant ("the architecture is", "the data model is") | `.brain/architecture/` | `YYYY-MM-DD-<slug>.md` |
| TODO surfaces (you note something for later) | `.brain/todos/` | `open.md` (append section) |
| Learning: "turns out X", "the gotcha is Y", "we hit Y", "the trap is" | `.brain/learnings/` | `YYYY-MM-DD-<slug>.md` |
| Significant change in direction or refactor decision | `.brain/changes/` | `YYYY-MM-DD-<slug>.md` |
| Lesson seems reusable for OTHER projects (cross-cutting) | also write to `.brain/_promote/` | same filename, duplicate content |

Each file uses the matching template from `../Second Brain/_templates/brain-*.md`. Apply the four AI-first writing rules from `../Second Brain/40-standards/ai-first-writing.md` — recency markers on external claims, source URLs preserved verbatim, confidence levels (`stated|high|medium|speculation`), wikilinks for internal references.

**Hard rule:** never write to the vault directly from this project session. Cross-cutting promotion is always `.brain/_promote/` → `/vault-project-sync` → `Second Brain/00-inbox/` → human review.

**Compatible with the build-chain workflow:** auto-capture is orthogonal to the frozen contracts and the `CONTEXT_COMPRESSION` ritual. Decisions made during a build chain land in `.brain/decisions/`; the compression delta in `current-state.md` continues to track milestone state at the chain level. The two layers don't conflict — `.brain/` is granular (per-conversation), `current-state.md` is coarse (per-chain).

See `[[programming-brain:project-brain-workflow]]` (`Second Brain/30-playbooks/project-brain-workflow.md`) for the full lifecycle.
