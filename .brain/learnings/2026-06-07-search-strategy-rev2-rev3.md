---
type: learning
project: dj-tool
created: 2026-06-07
confidence: high
---

# Soulseek search expansion: bare query beats fancy suffixes, multi-alias beats single canonical

## What happened

V1 search-worker fired 5 query variants per track, all built by appending
`Extended Mix FLAC` / `Club Mix` / `Original Mix` / `FLAC` / `320` to the
canonical `<artist> <track>`. Empirical probing showed **0 hits for ~78% of
obscure EDM uploads** because Soulseek uploaders rarely name files with
those exact phrases. Tracks like `AYYBO - Certified`, `Grenno - Get Em`,
`Korky Buchek - Keepin' On` all sat at 0 candidates → failed_review.

Bare `<artist> <track>` returned 30-200× more files on the same probes.

**Then a second failure emerged**: with multi-artist tracks (`Dom Dolla,
Nelly Furtado - Eat Your Man (with Nelly Furtado)`) and remix tags
(`Grooveyard, Firebeatz - Mary Go Wild (Firebeatz Remix)`), the canonical
query bundled too many tokens. `dom dolla nelly furtado eat your man` got
0 hits; `dom dolla eat your man` got 88. `firebeatz grooveyard mary go
wild firebeatz remix` got 7; `firebeatz mary go wild` got 11.

## Lesson

Soulseek's full-text match is **token-AND** style. Every extra token in
the query removes matches. The right shape is multi-strategy:

1. **Strategy 1 — Format hint suffix on without-mix base**: `<artist>
   <track>`, `<artist> <track> FLAC`, `<artist> <track> Extended`.
2. **Strategy 2 — Filename-style reversal**: `<title> <artist>` matches
   uploaders who put title first.
3. **Strategy 3 — Title only**: catches bootleg / unofficial rips that
   strip artist name.
4. **Strategy 4 — Lead artist (or remixer) + core title**: for multi-artist
   tracks, drops the comma-list mess. For remix tracks, uses the REMIXER
   name + title-without-the-remix-paren.
5. **Strategy 5 — Title-then-remixer (remix only)**: mirrors `Track Name
   (Remixer Remix).flac` convention.

The normalization-worker emits all of these as `aliases[]`. The
search-worker fires the primary (without-mix) with bare/FLAC/Extended
suffixes, then every remaining alias bare-only. Total: 5-8 unique queries
per track, picking up the strategy that fits whichever filename
convention this particular uploader used.

## Why it matters

- Without this multi-alias plan, ~80% of any EDM playlist sits in
  failed_review even though the tracks ARE on Soulseek under standard
  filenames.
- Rev-2 alone (bare + suffix) jumped candidate coverage from 42% to 75%.
  Rev-3 (multi-alias with lead-artist/remixer variants) pushed it to 92%.
- Stripping `(Firebeatz Remix)` parens entirely would have rescued nothing
  — it'd match the ORIGINAL track (different song). Keeping remixer info
  via `<remixer> <core-title>` is the surgical fix.
- Diacritics matter: slskd's index is ASCII-friendly. `Malóne` returns
  fewer hits than `Malone` even when the underlying filename uses plain
  ASCII. NFKD normalize + drop combining marks fixed this for free.

## Reference

- `shared/normalization/aliases.py` — `generate_aliases`, `_extract_remixer`,
  `_strip_remixer_parens`, `_first_artist`.
- `services/search-worker/app/query_plan.py` — `build_queries`, fires
  primary's suffix expansion + every alias bare.
- DOMAIN_RULES.md rev 3 has the formal contract.
- Empirical probe data captured in
  `services/search-worker/app/probe_filters.py` (one-shot script).

## Promote candidate?

Yes — the pattern `multi-strategy query expansion against a token-AND
full-text index` is reusable beyond Soulseek (Spotify search, Discogs,
Beatport API). Worth promoting to `Second Brain/20-patterns/search/`.
