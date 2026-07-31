---
type: project-links
project: dj-tool
updated: 2026-06-12
---

# Vault references — dj-tool

Pinned vault items relevant to this project. Updated by `/vault-project-init` and `/vault-recommend`. Manual edits are fine — Claude only appends, never rewrites your sections.

## MOCs

- `[[../Second Brain/05-maps/infra-MOC]]` — Docker Compose, Redis, Postgres, slskd: this project is infra-heavy (13-container stack)
- `[[../Second Brain/05-maps/automation-MOC]]` — event-driven pipeline of 9 Redis-streams workers; closest domain match for the orchestration model

## Patterns

- _None yet — `20-patterns/infra/` and `20-patterns/automation/` are empty. See Open below._

## Systems

- _None yet — `25-systems/` is empty._

## Playbooks

- `[[../Second Brain/30-playbooks/project-brain-workflow]]` — how `.brain/` capture works for this project

## Standards

- `[[../Second Brain/40-standards/core]]` — engineering defaults
- `[[../Second Brain/40-standards/vault-discipline]]` — anti-chaos rules
- `[[../Second Brain/40-standards/known-landmines]]` — cross-cutting gotchas
- `[[../Second Brain/40-standards/ai-first-writing]]` — note authorship
- `[[../Second Brain/40-standards/personality]]` — voice & behavior (added 2026-06-12)
- `[[../Second Brain/40-standards/principles]]` — orientation: why the always-included exist (added 2026-06-12, conditional)
- `[[../Second Brain/40-standards/quality-gate]]` — pre-delivery checklist; apply before declaring a build chain done (added 2026-06-12, conditional)
- `[[../Second Brain/40-standards/planning-levels]]` — L1/L2/L3 process picker; each build chain is L3 work (added 2026-06-12, conditional)

## ADRs

- `[[../Second Brain/50-adrs/2026-05-11-project-brain-system]]` — the brain system this project's `.brain/` participates in
- `[[../../../../Agentic Os/50-adrs/2026-06-12-three-brain-architecture]]` — meta: why three brains exist (cross-brain reference)

## Slash commands now available (post 2026-06-12 install)

- `/vault-retrospective [--quick]` — periodic: vault audit + cross-project promote scan + new-pattern prompt
- `/agentic-retrospective [--quick]` — multi-brain: registry drift + per-brain health + cross-brain candidates

## Bugs

- _None yet — `60-bugs/` is empty._

## Reference

- `[[../Second Brain/70-reference/docker]]` — empty folder; the right home for compose/Docker notes from this project
- `[[../Second Brain/70-reference/python]]` — empty folder; FastAPI/SQLAlchemy/async notes
- `[[../Second Brain/70-reference/react]]` — empty folder; React/Vite/TanStack notes
- `[[../Second Brain/70-reference/typescript]]` — empty folder

## Open

Gaps in the vault that this project is well-positioned to seed (candidates for `.brain/_promote/` → `/vault-project-sync`):

- **Docker Compose multi-worker stack pattern** — `x-worker-base` YAML anchor, sequential build to survive Docker Desktop, host bind-mount vs container-internal path split
- **Redis-streams worker pattern** — `BaseWorker` consumer-group contract, read-then-acquire to avoid slot starvation, gear-lever concurrency cap, leaked-counter recovery
- **slskd-as-compose-service** — `NO_AUTH` on an internal network, shared downloads volume between slskd and the consuming worker
- **OAuth bootstrap without a callback route** — CLI code-exchange flow, clipboard-based helper script to dodge PowerShell paste-wrap
- **Frozen-contract / build-chain workflow** — 11 sequential chains, `status: frozen` spec files, `arch-revision:` commits
