---
name: start-build-chain
description: Print the file list to attach for build chain N (1-11) of the DJ Tool repo, plus the chain prompt itself. Argument is an integer 1 through 11. Use when starting a new build-chain session.
---

# /start-build-chain

When invoked with an argument N (an integer 1–11):

1. **Parse and validate N.** Apply the parsing rules in the "Argument parsing" section below. If the argument cannot be parsed to an integer in `1..11`, respond exactly with: `Invalid chain number: <input>. Valid range: 1..11.` and stop. Do nothing else.
2. **Locate the prompt file.** It is `prompts/build/NN-*.md` where NN is N zero-padded to 2 digits (e.g., 4 → `04`). Use the Glob tool with pattern `prompts/build/{NN}-*.md` to find the exact filename.
3. **Handle missing prompt file.** If Glob returns zero matches, respond exactly with: `Build chain prompt not found: prompts/build/<NN>-*.md does not exist.` and stop. Do not invent content; do not search elsewhere.
4. **Read the prompt file.** Read its full contents using the Read tool.
5. **Print the response.** Output plain markdown directly into the assistant message — do **not** wrap any of it in a code fence. The structure is:

    A level-1 heading: `# Build Chain N — <name>` where `<name>` is taken from the prompt file's own H1.

    Then a level-2 heading `## Files to attach to this session`, followed by a bulleted list. The list contains exactly the items in the prompt file's `## Required context (paste into session)` section — copy only the bullet items, not the section header itself, not the parenthetical.

    Then a level-2 heading `## Reminders`, with these three bullets verbatim:

    - Read CLAUDE_RULES.md before doing anything.
    - This chain is isolated. Do not touch the areas listed under "Out of scope".
    - End the session with the compression prompt and update current-state.md per CONTEXT_COMPRESSION.md.

    Then a level-2 heading `## Full chain prompt`, followed by the complete contents of the prompt file pasted verbatim. Because the prompt file is itself markdown that may contain code fences, do not surround it with additional fences — paste it as-is.

6. **Do not start work.** This skill only prepares the session — the user (or the next prompt) drives the actual build. After printing the response, stop.

## Argument parsing

Accept these forms (case-insensitive, surrounding whitespace ignored):

- Plain integer: `1`, `2`, … `11`.
- Leading-zero integer: `01`, `02`, … `09`.
- With "chain" prefix and optional space: `chain 4`, `chain4`, `chain 04`, `chain04`.

All map to the same integer N in `1..11`.

**Reject** (treat as invalid input): negative numbers, floats, zero, integers `> 11`, hyphenated forms (`chain-4`), suffixed forms (`4chain`), bare word `chain` (no digits), empty input, anything containing letters other than the literal prefix `chain`.

## Why this exists

The repo's planning workspace is built around the rule: each session attaches only the files relevant to its build chain. This slash command mechanizes that lookup so the user does not have to manually parse the chain prompt's required-context list.

## Example

User runs: `/start-build-chain 4`

Skill output (rendered as plain markdown in the assistant message — no enclosing code fence):

> # Build Chain 4 — Spotify Ingestion
>
> ## Files to attach to this session
>
> - CLAUDE.md
> - CLAUDE_RULES.md
> - MASTER_SPEC.md
> - ARCHITECTURE.md
> - EVENT_SCHEMAS.md  (sections: playlist.imported, track.discovered)
> - WORKER_CONTRACTS.md  (section: spotify-worker)
> - DATABASE_SCHEMA.md  (tables: playlists, tracks)
> - current-state.md
>
> ## Reminders
>
> - Read CLAUDE_RULES.md before doing anything.
> - This chain is isolated. Do not touch the areas listed under "Out of scope".
> - End the session with the compression prompt and update current-state.md per CONTEXT_COMPRESSION.md.
>
> ## Full chain prompt
>
> *(complete contents of prompts/build/04-spotify-ingestion.md pasted here verbatim — including any code fences and frontmatter — without an enclosing code fence)*
