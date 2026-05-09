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
