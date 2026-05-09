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
