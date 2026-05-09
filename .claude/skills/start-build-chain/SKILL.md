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
