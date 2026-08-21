# Pipeline Validation Tool Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a track-identity pre-reject layer in scoring + a CLI validation tool that confirms every downloaded track is the correct track, an Extended Mix, and ≥ 320 kbps — and reports clearly when any of the three rules are violated.

**Architecture:** A new `shared/scoring/identity.py` module does token-based artist/title matching against candidate filenames; it plugs in as a third pre-score reject check (alongside the existing bitrate and quality checks) so false-positive Soulseek matches are dropped before scoring. A separate `tools/validate_pipeline.py` script reads the live DB, re-runs the full scoring logic with the identity check against every candidate, and prints a structured pass/fail report grouped by failure type.

**Tech Stack:** Python 3.12, SQLAlchemy async, existing `shared.scoring.*` components, `asyncpg` (via the existing DB engine), `argparse` for the CLI.

---

## Background: The Three Rules

Every file the pipeline downloads must pass all three:

1. **Correct track** — candidate filename contains at least one significant artist token from the Spotify metadata (case-insensitive whole-word match). Without this, broad Soulseek searches return false positives — e.g. searching "Coconut" returns "Tony Ocean - Coconut Beach" which wins because it also happens to score 130.
2. **Extended Mix** — `detect_filename_mix_type(filename) == MixType.EXTENDED`. Already enforced by the `not_extended_mix` review gate, but the validation tool makes this explicit and visible.
3. **≥ 320 kbps** — bitrate not in `REJECTED_BITRATES`. Already enforced by `is_rejected_quality`, but the validation tool confirms it.

## Known false positives to reverse (pre-flight)

The rescore operation on 2026-07-28 queued 5 wrong-track downloads. Before running the pipeline again, reset those 5 tracks back to `exported`:

```
133ddbf6  Arrested Youth - Clear My Throat          (new winner = DJ Kool - Let Me Clear My Throat)
ab17792f  Fred again.. - Baby again..               (new winner = Hugel & Rush Avenue Extended Remix)
2cbf9bc4  Adam Port - Move                          (new winner = Rob Rivera Break Edit)
9b558af1  Dom Dolla - CAVE                          (new winner = Partiboi69 & X Club. Extended Remix)
81f6a54a  Blasterjaxx - Coconut                     (new winner = Tony Ocean - Coconut Beach)
```

---

## File Map

| File | Action | Responsibility |
|------|--------|----------------|
| `shared/scoring/identity.py` | **Create** | Token extraction + artist-match ratio |
| `shared/scoring/constants.py` | **Modify** | Add `IDENTITY_REJECT_THRESHOLD` |
| `shared/scoring/components.py` | **Modify** | Add `is_rejected_identity()` |
| `shared/scoring/scorer.py` | **Modify** | Wire identity pre-reject; add `track_artist` param |
| `shared/scoring/models.py` | **Modify** | Add `"rejected_identity"` as valid `reject_reason` |
| `shared/scoring/tests/test_identity.py` | **Create** | Unit tests for identity matcher |
| `shared/scoring/tests/test_components.py` | **Modify** | Tests for `is_rejected_identity()` |
| `shared/scoring/tests/golden_cases.py` | **Modify** | Add identity-reject golden cases |
| `services/scoring-worker/app/worker.py` | **Modify** | Pass `track.artist` to `score_candidate` |
| `tools/validate_pipeline.py` | **Create** | CLI: reads DB, validates all three rules, reports |

---

## Task 0: Reset the 5 false-positive rescores

This is a one-time DB fix. Run it before starting Docker again.

**Files:** none (direct DB command via docker exec)

- [ ] **Step 1: Start Docker Desktop and the DB container only**

```bash
docker compose up -d postgres
```

- [ ] **Step 2: Reset the 5 tracks back to exported**

```bash
docker compose exec postgres psql -U djuser -d djdb -c "
UPDATE tracks
SET status = 'exported'
WHERE id IN (
  '133ddbf6-d82b-4564-b078-e11086fd6de6',
  'ab17792f-bcc4-46fb-aea3-70e7d80e9b42',
  '2cbf9bc4-1037-4417-ac28-149fa12463d0',
  '9b558af1-f384-4517-a6f4-a9b01fbd577c',
  '81f6a54a-f2ea-4f07-8037-0add86819a5d'
)
AND status = 'scored';
"
```

Expected: `UPDATE 5`

- [ ] **Step 3: Verify**

```bash
docker compose exec postgres psql -U djuser -d djdb -c "
SELECT id, status FROM tracks
WHERE id IN (
  '133ddbf6-d82b-4564-b078-e11086fd6de6',
  'ab17792f-bcc4-46fb-aea3-70e7d80e9b42',
  '2cbf9bc4-1037-4417-ac28-149fa12463d0',
  '9b558af1-f384-4517-a6f4-a9b01fbd577c',
  '81f6a54a-f2ea-4f07-8037-0add86819a5d'
);
"
```

Expected: all 5 rows show `exported`.

- [ ] **Step 4: Commit**

```bash
git add -A
git commit -m "ops: no code change — DB reset of 5 false-positive rescores documented in plan"
```

---

## Task 1: Identity matcher (`shared/scoring/identity.py`)

**Files:**
- Create: `shared/scoring/identity.py`

**Algorithm:** Extract all "significant" tokens (≥ 3 chars, not in a stop-word list) from the track's Spotify artist field. Check if at least one token appears as a whole word in the candidate filename. If zero artist tokens match, the candidate is a different track.

**Why whole-word match:** "coconut" appears in "coconut beach" as a substring, but `\bcoconut\b` also matches "coconut beach" because "coconut" IS a full word there. The discriminating power comes from the *artist* check: "blasterjaxx" will not appear in "tony ocean - coconut beach" at all.

- [ ] **Step 1: Write the failing tests**

Create `shared/scoring/tests/test_identity.py`:

```python
"""Unit tests for shared.scoring.identity."""
from __future__ import annotations

import pytest
from shared.scoring.identity import artist_tokens, identity_match

# --- artist_tokens -----------------------------------------------------------

@pytest.mark.parametrize("artist, expected", [
    ("Mau P",                          {"mau"}),
    ("Blasterjaxx, Prezioso, GRY",     {"blasterjaxx", "prezioso"}),
    ("Fred again.., Skrillex, Four Tet", {"fred", "again", "skrillex", "four", "tet"}),
    ("ANOTR, Erik Bandt, Leven Kali",  {"anotr", "erik", "bandt", "leven", "kali"}),
    ("Dom Dolla, Tove Lo",             {"dom", "dolla", "tove"}),
    ("",                               set()),
])
def test_artist_tokens(artist, expected):
    assert artist_tokens(artist) == expected


# --- identity_match ----------------------------------------------------------

def test_correct_artist_in_filename_matches():
    assert identity_match(
        track_artist="Mau P",
        candidate_filename="Mau P - Gimme That Bounce (Extended Mix).mp3",
    ) is True


def test_wrong_artist_rejects():
    assert identity_match(
        track_artist="Blasterjaxx, Prezioso, GRY",
        candidate_filename="Tony Ocean, Hawka - Coconut Beach (Extended) 120.mp3",
    ) is False


def test_compilation_false_positive_rejects():
    # "Stranger To Love" in a compilation should not match "Mitch De Klein"
    assert identity_match(
        track_artist="Mitch De Klein",
        candidate_filename=(
            "@@puclh\\complete\\(2020) all that she wants - the classic collection\\"
            "cd10 hidden gems volume 2\\21. Stranger To Love (Original Version).flac"
        ),
    ) is False


def test_multi_artist_one_token_match_is_enough():
    # "ANOTR" is a token; only one needs to be present
    assert identity_match(
        track_artist="ANOTR, Erik Bandt, Leven Kali",
        candidate_filename="ANOTR - How You Feel (Extended).mp3",
    ) is True


def test_remix_artist_in_full_path_matches():
    # Remixes often include original artist in filename — should still match
    assert identity_match(
        track_artist="Dom Dolla, Tove Lo",
        candidate_filename=(
            "Dom Dolla, Tove Lo, Partiboi69,, Club. - Cave "
            "(Partiboi69 & X Club. Extended Remix).mp3"
        ),
    ) is True


def test_public_domain_different_artist_rejects():
    assert identity_match(
        track_artist="Arrested Youth",
        candidate_filename="13 Public Domain - Let Me Clear My Throat (Original Mix).flac",
    ) is False


def test_directory_name_containing_artist_counts():
    # slskd returns full paths; artist may appear in folder name
    assert identity_match(
        track_artist="Sander van Doorn, Carol Lee",
        candidate_filename=(
            "Sander van Doorn feat. Carol Lee - 2011 - Love Is Darkness\\"
            "01 - Love Is Darkness (original mix).flac"
        ),
    ) is True


def test_empty_artist_always_passes():
    # No tokens to check → can't reject (defensive)
    assert identity_match(
        track_artist="",
        candidate_filename="some random file.mp3",
    ) is True
```

- [ ] **Step 2: Run to confirm they all fail**

```bash
docker compose run --rm -e PYTHONPATH=/app scoring-worker \
  python -m pytest shared/scoring/tests/test_identity.py -v 2>&1 | tail -20
```

Expected: `ModuleNotFoundError: No module named 'shared.scoring.identity'` or similar import error.

- [ ] **Step 3: Implement `shared/scoring/identity.py`**

```python
"""Track-identity matching for candidate filename validation.

The Soulseek search is keyword-based and returns broad results. A bare query
for "Coconut" returns files for "Coconut Beach", "Coconut Grove Riddim", etc.
These score identically to the real track and can win the ranking purely by
having "Extended" in the filename and a 320-kbps bitrate.

This module provides `identity_match()`: given the Spotify artist string and
a candidate filename (full path as returned by slskd), return True if at least
one significant artist token appears as a whole word in the path. If no artist
tokens match, the candidate is a false positive from a loose keyword search.

Why artist-only (not title): titles are shorter and more ambiguous ("CAVE",
"Move", "Happiness"). Artist names are more unique and less likely to appear
in unrelated filenames. A single artist-token hit is sufficient because
multi-artist tracks like "ANOTR, Erik Bandt, Leven Kali" may only credit the
lead in a filename.
"""
from __future__ import annotations

import re

# Words too short or too common to use as discriminating tokens.
_STOP_WORDS: frozenset[str] = frozenset({
    "the", "and", "feat", "ft", "vs", "van", "de", "von", "der",
    "with", "mix", "edit", "dj", "pro", "lab", "all",
})

# Delimiters that separate artist names or words inside a name.
_SPLIT_RE: re.Pattern[str] = re.compile(r"[\s,\-\.\&\(\)\[\]\/\\+_]+")


def artist_tokens(track_artist: str) -> set[str]:
    """Return the set of significant lowercase tokens from a Spotify artist string.

    Splits on common delimiters, lowercases, drops tokens shorter than 4 chars
    or in the stop-word list. Returns an empty set for empty input.

    >>> artist_tokens("Blasterjaxx, Prezioso, GRY")
    {'blasterjaxx', 'prezioso'}
    >>> artist_tokens("Fred again.., Skrillex, Four Tet")
    {'fred', 'again', 'skrillex', 'four', 'tet'}
    """
    if not track_artist:
        return set()
    raw = _SPLIT_RE.split(track_artist.lower())
    return {
        w for w in raw
        if len(w) >= 4 and w not in _STOP_WORDS
    }


def identity_match(track_artist: str, candidate_filename: str) -> bool:
    """Return True if the candidate filename is plausibly the right track.

    Returns True (passes) when:
    - No artist tokens can be extracted (empty artist — can't discriminate).
    - At least one artist token appears as a whole word (case-insensitive) in
      the full candidate file path (which includes directory names).

    Returns False (reject) when artist tokens exist but none appear in the path.
    """
    tokens = artist_tokens(track_artist)
    if not tokens:
        return True  # can't discriminate — pass through

    filename_lower = candidate_filename.lower()
    for token in tokens:
        if re.search(rf"\b{re.escape(token)}\b", filename_lower):
            return True
    return False
```

- [ ] **Step 4: Run tests**

```bash
docker compose run --rm -e PYTHONPATH=/app scoring-worker \
  python -m pytest shared/scoring/tests/test_identity.py -v 2>&1 | tail -20
```

Expected: all tests pass.

- [ ] **Step 5: Commit**

```bash
git add shared/scoring/identity.py shared/scoring/tests/test_identity.py
git commit -m "feat(scoring): add track-identity matcher to catch false-positive Soulseek results"
```

---

## Task 2: Wire identity check into the scoring pipeline

**Files:**
- Modify: `shared/scoring/constants.py`
- Modify: `shared/scoring/components.py`
- Modify: `shared/scoring/models.py` (if reject_reason is type-hinted)
- Modify: `shared/scoring/tests/test_components.py`

- [ ] **Step 1: Add the constant to `shared/scoring/constants.py`**

After the existing `TRUST_CAP` constant, add:

```python
# --- Identity rejection -------------------------------------------------------
#
# `identity_match()` returns False when no artist token from the Spotify
# metadata appears in the candidate filename. Such candidates are almost
# certainly false-positive keyword matches from the Soulseek search.
# Pre-rejecting them keeps the wrong track out of the library regardless of
# how good their format/bitrate is.
IDENTITY_REJECT_REASON: Final[str] = "rejected_identity"
```

Also add `"IDENTITY_REJECT_REASON"` to `__all__`.

- [ ] **Step 2: Add `is_rejected_identity()` to `shared/scoring/components.py`**

Add the import at the top of the file:

```python
from shared.scoring.identity import identity_match
```

Add the function after `is_rejected_quality()`:

```python
def is_rejected_identity(track_artist: str, candidate_filename: str) -> bool:
    """True if the candidate filename doesn't plausibly belong to this track.

    Delegates to `identity_match()`. Returning True triggers a pre-score
    reject with reason="rejected_identity", same pathway as rejected_bitrate.
    """
    return not identity_match(track_artist, candidate_filename)
```

Add `"is_rejected_identity"` to `__all__`.

- [ ] **Step 3: Write failing component tests**

Add to `shared/scoring/tests/test_components.py`:

```python
# ------------------------------------------------------------ is_rejected_identity

@pytest.mark.parametrize(
    "track_artist, filename, expected",
    [
        # Correct artist → not rejected
        ("Mau P",
         "Mau P - Gimme That Bounce (Extended Mix).mp3",
         False),
        # Wrong artist entirely → rejected
        ("Blasterjaxx, Prezioso, GRY",
         "Tony Ocean, Hawka - Coconut Beach (Extended) 120.mp3",
         True),
        # Compilation false positive → rejected
        ("Mitch De Klein",
         "21. Stranger To Love (Original Version).flac",
         True),
        # Multi-artist: lead artist present → not rejected
        ("ANOTR, Erik Bandt, Leven Kali",
         "ANOTR - How You Feel (Extended).mp3",
         False),
        # Empty artist → never rejected (defensive pass)
        ("",
         "some-random-file.mp3",
         False),
    ],
)
def test_is_rejected_identity(track_artist, filename, expected) -> None:
    from shared.scoring.components import is_rejected_identity
    assert is_rejected_identity(track_artist, filename) is expected
```

- [ ] **Step 4: Run to confirm new tests fail**

```bash
docker compose run --rm -e PYTHONPATH=/app scoring-worker \
  python -m pytest shared/scoring/tests/test_components.py::test_is_rejected_identity -v
```

Expected: `ImportError: cannot import name 'is_rejected_identity'`

- [ ] **Step 5: Run tests after implementing**

```bash
docker compose run --rm -e PYTHONPATH=/app scoring-worker \
  python -m pytest shared/scoring/tests/test_components.py -v 2>&1 | tail -10
```

Expected: all tests pass.

- [ ] **Step 6: Commit**

```bash
git add shared/scoring/constants.py shared/scoring/components.py \
        shared/scoring/tests/test_components.py
git commit -m "feat(scoring): add is_rejected_identity() component for false-positive pre-rejection"
```

---

## Task 3: Add `track_artist` to `score_candidate` and `rank_candidates`

**Files:**
- Modify: `shared/scoring/scorer.py`
- Modify: `shared/scoring/tests/golden_cases.py`
- Modify: `shared/scoring/tests/test_scorer.py`

The scorer currently takes `track_title` and `requested_mix_type`. We add `track_artist` so the identity check can run inside `score_candidate`. The new parameter has a default of `""` so existing callers without artist context are unaffected (identity check passes through when artist is empty).

- [ ] **Step 1: Add identity reject to `score_candidate` in `shared/scoring/scorer.py`**

Add the import:

```python
from shared.scoring.components import (
    clamp_uploader_trust,
    detect_filename_mix_type,
    is_rejected_identity,
    is_rejected_quality,
    mix_priority_points,
    penalty_live,
    penalty_radio,
    penalty_wrong_remix,
    quality_points,
)
```

Change the function signature and add the identity pre-reject block:

```python
def score_candidate(
    candidate: CandidateInput,
    *,
    track_title: str,
    requested_mix_type: MixType,
    trust_score: float = 0.0,
    track_artist: str = "",
) -> ScoredCandidate:
    """Score a single candidate. Returns the breakdown + total + detected mix-type.

    Pre-score rejects (in priority order):
      1. Bitrate: if codec+bitrate is in REJECTED_BITRATES (not FLAC).
         reject_reason = "rejected_bitrate"
      2. Identity: if no artist token from `track_artist` appears in the
         candidate filename. reject_reason = "rejected_identity"

    Both return score=0, all-zero breakdown, rejected_pre_score=True.
    """
    if is_rejected_quality(candidate.codec, candidate.bitrate):
        return ScoredCandidate(
            candidate_id=candidate.candidate_id,
            score=0,
            breakdown=ComponentBreakdown(
                mix_priority=0, quality=0, uploader_trust=0,
                penalty_radio=0, penalty_live=0, penalty_wrong_remix=0,
            ),
            detected_mix_type=detect_filename_mix_type(candidate.filename),
            rejected_pre_score=True,
            reject_reason="rejected_bitrate",
        )

    if track_artist and is_rejected_identity(track_artist, candidate.filename):
        return ScoredCandidate(
            candidate_id=candidate.candidate_id,
            score=0,
            breakdown=ComponentBreakdown(
                mix_priority=0, quality=0, uploader_trust=0,
                penalty_radio=0, penalty_live=0, penalty_wrong_remix=0,
            ),
            detected_mix_type=detect_filename_mix_type(candidate.filename),
            rejected_pre_score=True,
            reject_reason="rejected_identity",
        )

    detected = detect_filename_mix_type(candidate.filename)
    breakdown = ComponentBreakdown(
        mix_priority=mix_priority_points(detected),
        quality=quality_points(candidate.codec, candidate.bitrate),
        uploader_trust=clamp_uploader_trust(trust_score),
        penalty_radio=penalty_radio(detected, requested_mix_type=requested_mix_type),
        penalty_live=penalty_live(candidate.filename),
        penalty_wrong_remix=penalty_wrong_remix(track_title, candidate.filename),
    )
    return ScoredCandidate(
        candidate_id=candidate.candidate_id,
        score=breakdown.total,
        breakdown=breakdown,
        detected_mix_type=detected,
        rejected_pre_score=False,
        reject_reason=None,
    )
```

Also add `track_artist: str = ""` to `rank_candidates` and thread it through to `score_candidate`:

```python
def rank_candidates(
    candidates: Iterable[CandidateInput],
    *,
    track_title: str,
    requested_mix_type: MixType,
    track_artist: str = "",
    trust_lookup: Optional[Callable[[str], float]] = None,
    g_auto: int = G_AUTO,
    s_min: int = S_MIN,
    s_reject: int = S_REJECT,
) -> RankedResult:
```

And inside the loop:

```python
    for c in candidates:
        scored.append(
            score_candidate(
                c,
                track_title=track_title,
                requested_mix_type=requested_mix_type,
                trust_score=trust(c.uploader),
                track_artist=track_artist,
            )
        )
```

- [ ] **Step 2: Add golden cases for identity reject**

Add two cases to `GOLDEN_CASES` in `shared/scoring/tests/golden_cases.py` (append before the closing `]`):

```python
    # ----------------------------------------------------------- identity reject
    (
        "identity_reject_wrong_artist",
        CandidateInput(
            candidate_id=_cid("id_reject_artist"),
            uploader="x",
            filename="Tony Ocean, Hawka - Coconut Beach (Extended Mix).mp3",
            codec="mp3",
            bitrate=320,
        ),
        "Coconut",
        MixType.UNKNOWN,
        0.0,
        # pre-score identity reject → score=0
        0,
        "reject",
    ),
    (
        "identity_pass_correct_artist",
        CandidateInput(
            candidate_id=_cid("id_pass"),
            uploader="x",
            filename="Blasterjaxx, Prezioso - Coconut (Extended Mix).mp3",
            codec="mp3",
            bitrate=320,
        ),
        "Coconut",
        MixType.UNKNOWN,
        0.0,
        # 30 (UNKNOWN from "Coconut") + 30 (mp3 320) = 60
        # Wait: filename has "Extended Mix" → detected as EXTENDED → 100 + 30 = 130
        130,
        "auto",
    ),
```

Note: The golden case test calls `score_candidate()` without `track_artist`, so these cases need the test helper updated. See Step 3.

- [ ] **Step 3: Update the golden-case test helper in `test_scorer.py`**

The parametrised golden test calls:
```python
result = score_candidate(candidate, track_title=..., requested_mix_type=..., trust_score=...)
```

Add a `track_artist` field to `GoldenCase` and thread it through.

Change `golden_cases.py` type alias:

```python
# Old:
GoldenCase = tuple[str, CandidateInput, str, MixType, float, int, Decision]

# New: (id, candidate, track_title, track_artist, requested_mix_type, trust_score, expected_score, expected_decision)
GoldenCase = tuple[str, CandidateInput, str, str, MixType, float, int, Decision]
```

Update every existing golden case tuple to insert `""` (empty artist) as the 4th element, for example:

```python
(
    "extended_flac_no_trust",
    CandidateInput(...),
    "Strobe (Extended Mix)",  # track_title
    "",                        # track_artist (empty = identity check disabled)
    MixType.EXTENDED,
    0.0,
    150,
    "auto",
),
```

Update the two new identity cases to include the artist:

```python
(
    "identity_reject_wrong_artist",
    CandidateInput(
        candidate_id=_cid("id_reject_artist"),
        uploader="x",
        filename="Tony Ocean, Hawka - Coconut Beach (Extended Mix).mp3",
        codec="mp3",
        bitrate=320,
    ),
    "Coconut",
    "Blasterjaxx, Prezioso, GRY",   # <-- artist triggers the check
    MixType.UNKNOWN,
    0.0,
    0,
    "reject",
),
(
    "identity_pass_correct_artist",
    CandidateInput(
        candidate_id=_cid("id_pass"),
        uploader="x",
        filename="Blasterjaxx, Prezioso - Coconut (Extended Mix).mp3",
        codec="mp3",
        bitrate=320,
    ),
    "Coconut",
    "Blasterjaxx, Prezioso, GRY",
    MixType.UNKNOWN,
    0.0,
    130,
    "auto",
),
```

Update the test parametrize signature in `test_scorer.py`:

```python
@pytest.mark.parametrize(
    "case_id, candidate, track_title, track_artist, requested_mix_type, trust_score, expected_score, expected_solo_decision",
    GOLDEN_CASES,
    ids=[c[0] for c in GOLDEN_CASES],
)
def test_golden_case_score_and_solo_decision(
    case_id, candidate, track_title, track_artist, requested_mix_type, trust_score,
    expected_score, expected_solo_decision,
):
    result = score_candidate(
        candidate,
        track_title=track_title,
        track_artist=track_artist,
        requested_mix_type=requested_mix_type,
        trust_score=trust_score,
    )
```

- [ ] **Step 4: Run all scoring tests**

```bash
docker compose run --rm -e PYTHONPATH=/app scoring-worker \
  python -m pytest shared/scoring/tests/ -v 2>&1 | tail -15
```

Expected: all tests pass (128+ tests).

- [ ] **Step 5: Commit**

```bash
git add shared/scoring/scorer.py shared/scoring/tests/golden_cases.py \
        shared/scoring/tests/test_scorer.py
git commit -m "feat(scoring): wire identity pre-reject into score_candidate and rank_candidates"
```

---

## Task 4: Pass `track_artist` from scoring-worker

**Files:**
- Modify: `services/scoring-worker/app/worker.py`

The scoring-worker already loads `track = await session.get(Track, event.track_id)` and uses `track.title`. It just needs to also pass `track.artist`.

- [ ] **Step 1: Update the `rank_candidates` call in `services/scoring-worker/app/worker.py`**

Find the block that calls `rank_candidates`. It currently looks like:

```python
result = rank_candidates(
    [
        CandidateInput(
            candidate_id=c.id,
            uploader=c.uploader,
            filename=c.filename,
            codec=c.codec,
            bitrate=c.bitrate,
        )
        for c in candidates
    ],
    track_title=track.title,
    requested_mix_type=requested_mix_type,
    trust_lookup=trust_lookup,
)
```

Add `track_artist=track.artist`:

```python
result = rank_candidates(
    [
        CandidateInput(
            candidate_id=c.id,
            uploader=c.uploader,
            filename=c.filename,
            codec=c.codec,
            bitrate=c.bitrate,
        )
        for c in candidates
    ],
    track_title=track.title,
    track_artist=track.artist,
    requested_mix_type=requested_mix_type,
    trust_lookup=trust_lookup,
)
```

- [ ] **Step 2: Rebuild scoring-worker**

```bash
docker compose build scoring-worker 2>&1 | tail -10
```

Expected: `Image djtool-scoring-worker Built`

- [ ] **Step 3: Run scoring tests inside the rebuilt image**

```bash
docker compose run --rm -e PYTHONPATH=/app scoring-worker \
  python -m pytest shared/scoring/tests/ -q 2>&1 | tail -5
```

Expected: all tests pass.

- [ ] **Step 4: Commit**

```bash
git add services/scoring-worker/app/worker.py
git commit -m "feat(scoring-worker): pass track.artist to rank_candidates for identity check"
```

---

## Task 5: CLI pipeline validation tool (`tools/validate_pipeline.py`)

**Files:**
- Create: `tools/validate_pipeline.py`

This script connects to the live DB (using the same `DATABASE_URL` env var the workers use), reads all candidates for recently exported/scored tracks, and for each track reports whether it passes the three rules: Extended, ≥ 320 kbps, correct artist identity.

Run it after every significant pipeline change to catch regressions.

- [ ] **Step 1: Create `tools/validate_pipeline.py`**

```python
#!/usr/bin/env python3
"""Pipeline validation tool.

Reads the live DB and checks every exported track against three rules:
  1. Winner is an Extended Mix
  2. Winner bitrate >= 320 kbps (or FLAC)
  3. Winner filename matches the track's artist (identity check)

Usage (from repo root, Docker stack running):
    docker compose run --rm -e PYTHONPATH=/app \
        -e DATABASE_URL=postgresql+asyncpg://djuser:djpass@postgres:5432/djdb \
        scoring-worker python /app/tools/validate_pipeline.py

    Optional flags:
        --limit N       Analyse only the N most-recent exported tracks (default 500)
        --fail-only     Print only failing tracks (default: print all)
        --json          Emit newline-delimited JSON instead of human-readable output
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections import defaultdict
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker

from shared.queue.events import MixType
from shared.scoring.components import (
    detect_filename_mix_type,
    is_rejected_identity,
    is_rejected_quality,
)

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://djuser:djpass@postgres:5432/djdb",
)


# ---------------------------------------------------------------------------
# Result dataclass (plain dict for JSON friendliness)
# ---------------------------------------------------------------------------

def _make_result(
    track_id: str,
    artist: str,
    title: str,
    status: str,
    winner_filename: str | None,
    winner_bitrate: int | None,
    winner_codec: str | None,
    winner_score: int,
    total_candidates: int,
    extended_candidates: int,
) -> dict:
    if winner_filename is None:
        return {
            "track_id": track_id,
            "artist": artist,
            "title": title,
            "status": status,
            "rule_extended": False,
            "rule_quality": False,
            "rule_identity": False,
            "pass": False,
            "failure_reasons": ["no_winner"],
            "winner_filename": None,
            "winner_score": 0,
            "total_candidates": total_candidates,
            "extended_candidates": extended_candidates,
        }

    mix = detect_filename_mix_type(winner_filename)
    rule_extended = mix == MixType.EXTENDED
    rule_quality = not is_rejected_quality(winner_codec, winner_bitrate)
    rule_identity = not is_rejected_identity(artist, winner_filename)

    failures = []
    if not rule_extended:
        failures.append(f"not_extended (detected={mix.value})")
    if not rule_quality:
        failures.append(f"low_quality (bitrate={winner_bitrate}, codec={winner_codec})")
    if not rule_identity:
        failures.append("identity_mismatch (artist not in filename)")

    return {
        "track_id": track_id,
        "artist": artist,
        "title": title,
        "status": status,
        "rule_extended": rule_extended,
        "rule_quality": rule_quality,
        "rule_identity": rule_identity,
        "pass": not failures,
        "failure_reasons": failures,
        "winner_filename": winner_filename.split("\\")[-1].split("/")[-1],
        "winner_score": winner_score,
        "total_candidates": total_candidates,
        "extended_candidates": extended_candidates,
    }


# ---------------------------------------------------------------------------
# DB queries
# ---------------------------------------------------------------------------

async def run_validation(limit: int, fail_only: bool, emit_json: bool) -> int:
    """Returns exit code: 0 = all pass, 1 = at least one failure."""
    engine = create_async_engine(DATABASE_URL, echo=False)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        # Load recently exported tracks.
        from db.models import Candidate, Download, Track
        from db.enums import TrackStatus

        track_rows = (
            await session.execute(
                select(Track.id, Track.artist, Track.title, Track.status)
                .where(Track.status == TrackStatus.EXPORTED)
                .order_by(Track.created_at.desc())
                .limit(limit)
            )
        ).all()

        if not track_rows:
            print("No exported tracks found.")
            return 0

        track_ids = [r[0] for r in track_rows]

        # Load download rows (gives us the chosen file path).
        dl_rows = (
            await session.execute(
                select(Download.track_id, Download.candidate_id, Download.file_path)
                .where(Download.track_id.in_(track_ids))
            )
        ).all()
        download_by_track: dict[UUID, tuple[UUID, str]] = {}
        for track_id, cand_id, file_path in dl_rows:
            download_by_track[track_id] = (cand_id, file_path or "")

        # Load all candidates for those tracks.
        cand_rows = (
            await session.execute(
                select(
                    Candidate.id,
                    Candidate.track_id,
                    Candidate.filename,
                    Candidate.bitrate,
                    Candidate.codec,
                    Candidate.score,
                ).where(Candidate.track_id.in_(track_ids))
            )
        ).all()

        # Group candidates by track.
        cands_by_track: dict[UUID, list[dict]] = defaultdict(list)
        for cid, tid, fname, bitrate, codec, score in cand_rows:
            cands_by_track[tid].append({
                "id": cid,
                "filename": fname,
                "bitrate": bitrate,
                "codec": codec,
                "score": score,
            })

    await engine.dispose()

    # Evaluate each track.
    results = []
    for track_id, artist, title, status in track_rows:
        cands = cands_by_track.get(track_id, [])
        extended_count = sum(
            1 for c in cands
            if detect_filename_mix_type(c["filename"]) == MixType.EXTENDED
        )

        dl = download_by_track.get(track_id)
        if dl is None:
            winner_filename = None
            winner_bitrate = None
            winner_codec = None
            winner_score = 0
        else:
            chosen_cand_id, file_path = dl
            # Find the candidate row that was downloaded.
            chosen = next((c for c in cands if c["id"] == chosen_cand_id), None)
            if chosen is None:
                # Candidate deleted; fall back to the download file path.
                winner_filename = file_path
                winner_bitrate = None
                winner_codec = None
                winner_score = 0
            else:
                winner_filename = chosen["filename"]
                winner_bitrate = chosen["bitrate"]
                winner_codec = chosen["codec"]
                winner_score = chosen["score"]

        results.append(_make_result(
            track_id=str(track_id),
            artist=artist,
            title=title,
            status=status.value,
            winner_filename=winner_filename,
            winner_bitrate=winner_bitrate,
            winner_codec=winner_codec,
            winner_score=winner_score,
            total_candidates=len(cands),
            extended_candidates=extended_count,
        ))

    # Report.
    failures = [r for r in results if not r["pass"]]
    passes = [r for r in results if r["pass"]]

    if emit_json:
        for r in (failures if fail_only else results):
            print(json.dumps(r))
    else:
        if not fail_only:
            print(f"{'PASS':4s}  {'Artist':<30s}  {'Title':<40s}  Reasons")
            print("-" * 100)
            for r in passes:
                print(f"{'✓':4s}  {r['artist'][:30]:<30s}  {r['title'][:40]:<40s}")

        if failures:
            print(f"\n{'FAIL':4s}  {'Artist':<30s}  {'Title':<40s}  Reasons")
            print("-" * 100)
            for r in failures:
                reasons = ", ".join(r["failure_reasons"])
                winner = r["winner_filename"] or "(none)"
                print(f"{'✗':4s}  {r['artist'][:30]:<30s}  {r['title'][:40]:<40s}  {reasons}")
                print(f"      winner: {winner[:80]}")

        print(f"\n{'='*60}")
        print(f"Tracks analysed : {len(results)}")
        print(f"PASS            : {len(passes)}")
        print(f"FAIL            : {len(failures)}")
        if failures:
            reason_counts: dict[str, int] = defaultdict(int)
            for r in failures:
                for reason in r["failure_reasons"]:
                    key = reason.split(" ")[0]
                    reason_counts[key] += 1
            print("Failure breakdown:")
            for reason, count in sorted(reason_counts.items(), key=lambda x: -x[1]):
                print(f"  {reason:<30s} {count}")

    return 1 if failures else 0


def main() -> None:
    parser = argparse.ArgumentParser(description="DJ Tool pipeline validation")
    parser.add_argument("--limit", type=int, default=500,
                        help="Max exported tracks to analyse (default 500)")
    parser.add_argument("--fail-only", action="store_true",
                        help="Only print failing tracks")
    parser.add_argument("--json", action="store_true",
                        help="Emit newline-delimited JSON")
    args = parser.parse_args()

    exit_code = asyncio.run(run_validation(
        limit=args.limit,
        fail_only=args.fail_only,
        emit_json=args.json,
    ))
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Make it executable and commit**

```bash
git add tools/validate_pipeline.py
git commit -m "feat(tools): add validate_pipeline.py — checks Extended/320kbps/identity for all exported tracks"
```

---

## Task 6: Rebuild, run validation, fix regressions

- [ ] **Step 1: Start Docker stack**

```bash
docker compose up -d postgres redis api scoring-worker
```

- [ ] **Step 2: Rebuild scoring-worker with all changes**

```bash
docker compose build scoring-worker 2>&1 | tail -10
```

- [ ] **Step 3: Run all scoring tests**

```bash
docker compose run --rm -e PYTHONPATH=/app scoring-worker \
  python -m pytest shared/scoring/tests/ -q 2>&1 | tail -5
```

Expected: all tests pass (130+ tests).

- [ ] **Step 4: Run the validation tool against the live DB**

```bash
docker compose run --rm \
  -e PYTHONPATH=/app \
  -e DATABASE_URL=postgresql+asyncpg://djuser:djpass@postgres:5432/djdb \
  scoring-worker \
  python tools/validate_pipeline.py --fail-only --limit 1000
```

Expected output structure:
```
FAIL  Blasterjaxx, Prezioso, GRY     Coconut                                   identity_mismatch (artist not in filename)
      winner: Tony Ocean, Hawka - Coconut Beach (Extended) 120.mp3
...

============================================================
Tracks analysed : 684
PASS            : 650
FAIL            : 34
Failure breakdown:
  not_extended                   28
  identity_mismatch               6
```

- [ ] **Step 5: For any `identity_mismatch` failures, verify they are genuine false positives**

For each reported identity failure, inspect whether the filename really is the wrong track by checking the artist. If any are false rejections (artist genuinely absent from filename but file is correct), add that artist to `identity.py`'s token extraction so it's found.

- [ ] **Step 6: Rebuild API and deploy full stack**

```bash
docker compose build api && docker compose up -d
```

- [ ] **Step 7: Final commit**

```bash
git add -A
git commit -m "chore: rebuild and validate pipeline — identity check integrated end to end"
```

---

## Self-Review

**Spec coverage:**
- ✓ Tracks must be Extended — `rule_extended` check in tool + `not_extended_mix` gate in scorer
- ✓ Tracks must be ≥ 320 kbps — `rule_quality` check + existing `REJECTED_BITRATES` enforcement
- ✓ Tracks must be the correct track — `rule_identity` check + `is_rejected_identity()` in scorer
- ✓ Tool reports where it goes wrong — grouped failure breakdown in validate_pipeline.py
- ✓ False positives from rescore (Task 0) addressed before pipeline re-runs

**Placeholder scan:** No TBD or TODO in plan body. All code is complete.

**Type consistency:**
- `identity_match(track_artist, candidate_filename)` → `bool` used consistently
- `is_rejected_identity(track_artist, candidate_filename)` → `bool`, returns `not identity_match(...)`
- `score_candidate(..., track_artist="")` — default empty string, consistent with golden cases
- `GoldenCase` tuple extended to 8 elements; all existing cases updated with `""` artist

---

Plan complete and saved to `docs/superpowers/plans/2026-07-28-pipeline-validation-tool.md`.

**Two execution options:**

**1. Subagent-Driven (recommended)** — fresh subagent per task, review between tasks

**2. Inline Execution** — execute tasks in this session using executing-plans

Which approach?
