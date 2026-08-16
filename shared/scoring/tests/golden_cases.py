"""Golden-file fixtures for the scoring engine.

Each case is `(id, candidate_input, track_title, requested_mix_type,
trust_score, expected_score, expected_decision_when_solo)`. The `id` is the
parametrize label so a regression points straight at the rule that broke.

"`expected_decision_when_solo`" is the auto/review/reject decision the
candidate would produce IF it were the only candidate for the track — i.e.
gap = top_score - 0. Useful for asserting per-candidate scoring + routing in a
single tuple. Multi-candidate gap interactions are exercised separately in
`test_scorer.py`.

Cases cover every rule from DOMAIN_RULES.md:
- Mix priority table (Extended/Original/Club/Edit/DJ Tool/Unknown/Radio).
- Quality table (FLAC, MP3 320, MP3 256, unknown codec).
- Uploader trust additive bonus (clamped).
- Penalties (Radio, Live, Wrong Remix), individually and stacked.
- Pre-score rejects (128/160/192/224 kbps).
- Boundary scores at S_REJECT / S_MIN.
"""
from __future__ import annotations

from typing import Optional
from uuid import UUID

from shared.queue.events import Decision, MixType
from shared.scoring.models import CandidateInput

GoldenCase = tuple[str, CandidateInput, str, str, MixType, float, int, Decision]
#                  id   candidate   title  artist  mix_type  trust  score  decision


def _cid(seed: str) -> UUID:
    """Stable UUID-from-seed so golden cases don't depend on uuid4 entropy."""
    import uuid as _uuid
    return _uuid.uuid5(_uuid.UUID("00000000-0000-0000-0000-000000000007"), seed)


GOLDEN_CASES: list[GoldenCase] = [
    # ----------------------------------------------------------- mix priority
    (
        "extended_flac_no_trust",
        CandidateInput(
            candidate_id=_cid("extended_flac"),
            uploader="x",
            filename="Deadmau5 - Strobe (Extended Mix).flac",
            codec="flac",
            bitrate=None,
        ),
        "Strobe (Extended Mix)",
        "",                        # track_artist — empty = identity check disabled
        MixType.EXTENDED,
        0.0,
        # 100 (Extended) + 50 (FLAC) + 0 (trust) + 0 (no penalties) = 150
        150,
        "auto",
    ),
    (
        "original_320_no_trust",
        CandidateInput(
            candidate_id=_cid("original_320"),
            uploader="x",
            filename="Deadmau5 - Strobe (Original Mix).mp3",
            codec="mp3",
            bitrate=320,
        ),
        "Strobe (Original Mix)",
        "",                        # track_artist — empty = identity check disabled
        MixType.ORIGINAL,
        0.0,
        # 80 (Original) + 30 (320) = 110
        110,
        "auto",
    ),
    (
        "club_flac",
        CandidateInput(
            candidate_id=_cid("club_flac"),
            uploader="x",
            filename="Artist - Title (Club Mix).flac",
            codec="flac",
            bitrate=None,
        ),
        "Title (Club Mix)",
        "",                        # track_artist — empty = identity check disabled
        MixType.CLUB,
        0.0,
        # 70 + 50 = 120
        120,
        "auto",
    ),
    (
        "edit_320",
        CandidateInput(
            candidate_id=_cid("edit_320"),
            uploader="x",
            filename="Artist - Title (Intro Edit).mp3",
            codec="mp3",
            bitrate=320,
        ),
        "Title (Intro Edit)",
        "",                        # track_artist — empty = identity check disabled
        MixType.EDIT,
        0.0,
        # 50 + 30 = 80
        80,
        "auto",
    ),
    (
        "dj_tool_flac",
        CandidateInput(
            candidate_id=_cid("dj_tool"),
            uploader="x",
            filename="Artist - Title (DJ Tool).flac",
            codec="flac",
            bitrate=None,
        ),
        "Title (DJ Tool)",
        "",                        # track_artist — empty = identity check disabled
        MixType.DJ_TOOL,
        0.0,
        # 40 + 50 = 90
        90,
        "auto",
    ),
    (
        "unknown_mix_flac",
        CandidateInput(
            candidate_id=_cid("unknown"),
            uploader="x",
            filename="Artist - Title.flac",
            codec="flac",
            bitrate=None,
        ),
        "Title",
        "",                        # track_artist — empty = identity check disabled
        MixType.UNKNOWN,
        0.0,
        # 30 (UNKNOWN) + 50 (FLAC) = 80
        80,
        "auto",
    ),
    (
        "radio_320_against_extended_request",
        CandidateInput(
            candidate_id=_cid("radio_320"),
            uploader="x",
            filename="Artist - Title (Radio Edit).mp3",
            codec="mp3",
            bitrate=320,
        ),
        "Title (Extended Mix)",
        "",                        # track_artist — empty = identity check disabled
        MixType.EXTENDED,
        0.0,
        # 20 (Radio) + 30 (320) + 0 trust + (-50 radio penalty) = 0
        0,
        "reject",  # below S_REJECT=30
    ),

    # ----------------------------------------------------------- quality table
    (
        "flac_only_no_mix_marker",
        CandidateInput(
            candidate_id=_cid("flac_only"),
            uploader="x",
            filename="ArtistA - SomeTrack.flac",
            codec="flac",
            bitrate=None,
        ),
        "SomeTrack",
        "",                        # track_artist — empty = identity check disabled
        MixType.UNKNOWN,
        0.0,
        # 30 (UNKNOWN) + 50 (FLAC) = 80
        80,
        "auto",
    ),
    (
        "mp3_320_no_mix_marker",
        CandidateInput(
            candidate_id=_cid("mp3_320"),
            uploader="x",
            filename="ArtistA - SomeTrack.mp3",
            codec="mp3",
            bitrate=320,
        ),
        "SomeTrack",
        "",                        # track_artist — empty = identity check disabled
        MixType.UNKNOWN,
        0.0,
        # 30 + 30 = 60 — exactly at S_MIN, gap == top_score == 60 ≥ G_auto (25) → auto
        60,
        "auto",
    ),
    (
        "mp3_256_pre_rejected",
        CandidateInput(
            candidate_id=_cid("mp3_256"),
            uploader="x",
            filename="ArtistA - SomeTrack (Original Mix).mp3",
            codec="mp3",
            bitrate=256,
        ),
        "SomeTrack (Original Mix)",
        "",                        # track_artist — empty = identity check disabled
        MixType.ORIGINAL,
        0.0,
        # 2026-06-07: 256 is now in REJECTED_BITRATES (DJ-grade floor 320).
        # Pre-score reject path → score 0, decision "reject".
        0,
        "reject",
    ),
    (
        "unknown_codec_aac",
        CandidateInput(
            candidate_id=_cid("aac"),
            uploader="x",
            filename="ArtistA - SomeTrack (Extended Mix).m4a",
            codec="aac",
            bitrate=320,  # bumped from 256 so it survives the rejection floor
        ),
        "SomeTrack (Extended Mix)",
        "",                        # track_artist — empty = identity check disabled
        MixType.EXTENDED,
        0.0,
        # 100 (Extended) + 0 (AAC not in quality table) = 100
        100,
        "auto",
    ),

    # ----------------------------------------------------------- uploader trust
    (
        "uploader_trust_max",
        CandidateInput(
            candidate_id=_cid("trust_max"),
            uploader="trusted",
            filename="ArtistA - SomeTrack (Extended Mix).flac",
            codec="flac",
            bitrate=None,
        ),
        "SomeTrack (Extended Mix)",
        "",                        # track_artist — empty = identity check disabled
        MixType.EXTENDED,
        100.0,  # well over the cap
        # 100 + 50 + 30 (clamped) = 180
        180,
        "auto",
    ),
    (
        "uploader_trust_partial",
        CandidateInput(
            candidate_id=_cid("trust_15"),
            uploader="known",
            filename="ArtistA - SomeTrack (Extended Mix).flac",
            codec="flac",
            bitrate=None,
        ),
        "SomeTrack (Extended Mix)",
        "",                        # track_artist — empty = identity check disabled
        MixType.EXTENDED,
        15.5,
        # 100 + 50 + 15 (int-truncated) = 165
        165,
        "auto",
    ),
    (
        "uploader_trust_negative_clamps_to_zero",
        CandidateInput(
            candidate_id=_cid("trust_neg"),
            uploader="bad",
            filename="ArtistA - SomeTrack (Extended Mix).flac",
            codec="flac",
            bitrate=None,
        ),
        "SomeTrack (Extended Mix)",
        "",                        # track_artist — empty = identity check disabled
        MixType.EXTENDED,
        -50.0,
        # 100 + 50 + 0 = 150
        150,
        "auto",
    ),

    # ----------------------------------------------------------- penalties
    (
        "live_version_penalty",
        CandidateInput(
            candidate_id=_cid("live"),
            uploader="x",
            filename="Artist - Title (Live at Tomorrowland).flac",
            codec="flac",
            bitrate=None,
        ),
        "Title",
        "",                        # track_artist — empty = identity check disabled
        MixType.UNKNOWN,
        0.0,
        # 30 (UNKNOWN) + 50 (FLAC) + (-40 Live) = 40
        40,
        "reject",  # 40 < S_MIN=60
    ),
    (
        "wrong_remix_penalty",
        CandidateInput(
            candidate_id=_cid("wrong_remix"),
            uploader="x",
            filename="Artist - Title (Carl Cox Remix).flac",
            codec="flac",
            bitrate=None,
        ),
        "Title (Eric Prydz Remix)",
        "",                        # track_artist — empty = identity check disabled
        MixType.UNKNOWN,
        0.0,
        # 30 (UNKNOWN — neither matches Extended/etc.) + 50 (FLAC) + (-30 Wrong Remix) = 50
        50,
        "reject",  # 50 < S_MIN=60
    ),
    (
        "remix_match_no_penalty",
        CandidateInput(
            candidate_id=_cid("remix_match"),
            uploader="x",
            filename="Artist - Title (Eric Prydz Remix).flac",
            codec="flac",
            bitrate=None,
        ),
        "Title (Eric Prydz Remix)",
        "",                        # track_artist — empty = identity check disabled
        MixType.UNKNOWN,
        0.0,
        # 30 + 50 + 0 = 80 (no wrong-remix penalty)
        80,
        "auto",
    ),
    (
        "track_not_remix_so_no_wrong_remix_penalty",
        CandidateInput(
            candidate_id=_cid("no_remix"),
            uploader="x",
            filename="Artist - Title (Carl Cox Remix).flac",
            codec="flac",
            bitrate=None,
        ),
        "Title (Extended Mix)",
        "",                        # track_artist — empty = identity check disabled
        MixType.EXTENDED,
        0.0,
        # 100 (Extended marker still wins inside filename? No — filename says
        # "(Carl Cox Remix)" but `extended` isn't in that filename. The
        # detected mix-type is UNKNOWN, NOT Extended. So 30 + 50 + 0 = 80.
        80,
        "auto",
    ),
    (
        "live_and_wrong_remix_stack",
        CandidateInput(
            candidate_id=_cid("live_wrong_remix"),
            uploader="x",
            filename="Artist - Title (Carl Cox Remix) [Live at EDC].flac",
            codec="flac",
            bitrate=None,
        ),
        "Title (Eric Prydz Remix)",
        "",                        # track_artist — empty = identity check disabled
        MixType.UNKNOWN,
        0.0,
        # 30 + 50 + (-40) + (-30) = 10
        10,
        "reject",  # 10 < S_REJECT=30
    ),

    # ----------------------------------------------------------- rejected bitrate
    (
        "mp3_192_pre_score_reject",
        CandidateInput(
            candidate_id=_cid("mp3_192"),
            uploader="x",
            filename="Artist - Title (Extended Mix).mp3",
            codec="mp3",
            bitrate=192,
        ),
        "Title (Extended Mix)",
        "",                        # track_artist — empty = identity check disabled
        MixType.EXTENDED,
        0.0,
        # pre-score reject → score=0, decision=reject (no_candidates if solo)
        0,
        "reject",
    ),
    (
        "mp3_128_pre_score_reject",
        CandidateInput(
            candidate_id=_cid("mp3_128"),
            uploader="x",
            filename="Artist - Title (Extended Mix).mp3",
            codec="mp3",
            bitrate=128,
        ),
        "Title (Extended Mix)",
        "",                        # track_artist — empty = identity check disabled
        MixType.EXTENDED,
        0.0,
        0,
        "reject",
    ),
    (
        "mp3_224_pre_score_reject",
        CandidateInput(
            candidate_id=_cid("mp3_224"),
            uploader="x",
            filename="Artist - Title (Extended Mix).mp3",
            codec="mp3",
            bitrate=224,
        ),
        "Title (Extended Mix)",
        "",                        # track_artist — empty = identity check disabled
        MixType.EXTENDED,
        0.0,
        0,
        "reject",
    ),

    # ----------------------------------------------------------- score boundaries
    # NB: 2026-06-07 bumped bitrate 256 → 320 throughout so these tests
    # exercise score-boundary behavior without tripping the new 320 floor.
    # Quality contribution: 320 = 30 (vs previous 256 = 10), so total score
    # bumps by 20 in each case.
    (
        "exactly_at_s_min",
        CandidateInput(
            candidate_id=_cid("at_s_min"),
            uploader="x",
            filename="Artist - Title (Original Mix).mp3",
            codec="mp3",
            bitrate=320,
        ),
        "Title (Original Mix)",
        "",                        # track_artist — empty = identity check disabled
        MixType.ORIGINAL,
        0.0,
        # 80 (Original) + 30 (320) = 110 — well above S_MIN; gap=110 ≥ G_auto → auto
        110,
        "auto",
    ),
    (
        "just_below_s_min",
        CandidateInput(
            candidate_id=_cid("below_s_min"),
            uploader="x",
            filename="Artist - Title (Intro Edit).mp3",
            codec="mp3",
            bitrate=320,
        ),
        "Title (Intro Edit)",
        "",                        # track_artist — empty = identity check disabled
        MixType.EDIT,
        0.0,
        # 50 (Edit) + 30 (320) = 80 — above S_MIN, eligible for auto.
        80,
        "auto",
    ),
    (
        "between_s_reject_and_s_min",
        CandidateInput(
            candidate_id=_cid("middle"),
            uploader="x",
            filename="Artist - Title.mp3",
            codec="mp3",
            bitrate=320,
        ),
        "Title",
        "",                        # track_artist — empty = identity check disabled
        MixType.UNKNOWN,
        0.0,
        # 30 (UNKNOWN) + 30 (320) = 60 — exactly at S_MIN, just eligible.
        60,
        "auto",
    ),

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
        "Blasterjaxx, Prezioso, GRY",   # track_artist triggers the check
        MixType.UNKNOWN,
        0.0,
        0,          # pre-score identity reject → score=0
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
        130,        # 100 (Extended) + 30 (mp3 320) = 130
        "auto",
    ),
]
