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
