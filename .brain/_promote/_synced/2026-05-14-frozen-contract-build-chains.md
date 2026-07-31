---
type: architecture
project: dj-tool
created: 2026-05-14
updated: 2026-05-14
confidence: high
---

# Frozen-contract specs + 11 sequential build chains

## Context

This repo is a planning-first workspace: 8 spec `.md` files are treated as immutable contracts, and application code is produced in 11 numbered build chains, one per module, each in its own session with only its required context attached.

## Choice

Spec files carry `status: frozen` frontmatter and cannot be edited without an explicit user-authorized revision (bumps `revision: N`, updates `frozen_at`, commit prefixed `arch-revision:`). Each build chain has a prompt under `prompts/build/NN-*.md` with in-scope / out-of-scope / success-criteria sections; a chain marks `in-progress` → `done` in `build-roadmap.md`, and ends by writing a compressed delta into `current-state.md`.

## Why

- Keeps every session's context window small and scoped — a chain only attaches the files it needs.
- The frozen contracts prevent scope drift: a worker can't quietly change an event schema or DB column another chain depends on.
- `current-state.md` + `docs/history/` give a replayable milestone trail without re-reading all the code.

## Alternatives considered

- One long build session — rejected: context window blows up, cross-cutting changes go unreviewed.

## Consequences

- Wins: tight scoping, auditable history, contracts that survive 11 chains without rewrites.
- Costs: changing a frozen file is deliberately heavy (needs an `arch-revision:`). Currently outstanding: `WORKER_CONTRACTS.md` describes the old `BaseWorker` tick order and needs a revision after the 2026-05-14 `base.py` fix (see `.brain/learnings/2026-05-14-baseworker-read-then-acquire.md`).

## Reference

- `CLAUDE.md` — "File map" + "Architecture revision" sections
- `build-roadmap.md`, `current-state.md`, `CONTEXT_COMPRESSION.md`
- Source (verbatim, from `CLAUDE.md`):
  > **Frozen contracts (read in every relevant session, do not modify without explicit revision):** `MASTER_SPEC.md` … `CLAUDE_RULES.md`
  > Frozen files (`status: frozen` in YAML frontmatter) cannot be edited casually. To change one, the user must explicitly authorize a revision; the change bumps `revision: N` and updates `frozen_at`; the commit message is prefixed `arch-revision:`.

## Promote candidate?

YES — the "frozen-contract + sequential build-chain" workflow is reusable for any large AI-assisted build. Duplicate written to `.brain/_promote/`; vault target `30-playbooks/`.
