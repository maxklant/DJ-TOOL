"""Golden-file fixtures for `normalize_query`.

Each case is `(id, artist, title, expected_normalized_query)`. Adding a new
edge case to the spec means adding a tuple here. The id is the parametrize
label so a regression points straight at the rule that broke.

Cases cover every rule from DOMAIN_RULES.md > "Search expansion / Normalization":
- Strip punctuation (commas, parens, brackets, quotes, apostrophes, dashes,
  slashes, colons, exclamation, question, period).
- Reorder multi-artist alphabetically (so "A & B" and "B & A" collapse).
- Drop feat / ft / featuring / with + the artist that follows.
- Normalize remix tags ("(Eric Prydz Remix)" → "eric prydz remix").
- Normalize deluxe / remaster / anniversary suffixes (drop them).
- Lowercase + trim + collapse internal whitespace.
"""

from __future__ import annotations

NormalizationCase = tuple[str, str, str, str]

GOLDEN_CASES: list[NormalizationCase] = [
    # ----------------------------------------------- lowercase + trim
    ("lowercase_basic",            "Deadmau5", "Strobe",                  "deadmau5 strobe"),
    ("uppercase_artist",           "DEADMAU5", "Strobe",                  "deadmau5 strobe"),
    ("uppercase_title",            "Deadmau5", "STROBE",                  "deadmau5 strobe"),
    ("trim_whitespace_artist",     "  Deadmau5  ", "Strobe",              "deadmau5 strobe"),
    ("trim_whitespace_title",      "Deadmau5", "  Strobe  ",              "deadmau5 strobe"),
    ("collapse_internal_spaces",   "Deadmau5", "Strobe   The   Long",     "deadmau5 strobe the long"),

    # ----------------------------------------------- punctuation strip
    ("strip_exclamation",          "Deadmau5", "Strobe!",                 "deadmau5 strobe"),
    ("strip_question",             "Deadmau5", "Strobe?",                 "deadmau5 strobe"),
    ("strip_period_trailing",      "Deadmau5", "Strobe.",                 "deadmau5 strobe"),
    ("strip_apostrophe",           "Deadmau5", "Don't Stop",              "deadmau5 dont stop"),
    ("strip_double_quote",         "Deadmau5", "\"Strobe\"",              "deadmau5 strobe"),
    ("strip_comma_in_title",       "Deadmau5", "Hello, World",            "deadmau5 hello world"),
    ("strip_ampersand_in_title",   "Deadmau5", "Rock & Roll",             "deadmau5 rock roll"),

    # ----------------------------------------------- separator normalization (dash, slash, colon)
    ("dash_in_title",              "Deadmau5", "Strobe - The Long Version",     "deadmau5 strobe the long version"),
    ("slash_in_title",             "Deadmau5", "Strobe / The Long Version",     "deadmau5 strobe the long version"),
    ("colon_in_title",             "Deadmau5", "Strobe: The Long Version",      "deadmau5 strobe the long version"),
    ("emdash_in_title",            "Deadmau5", "Strobe — The Long Version",     "deadmau5 strobe the long version"),

    # ----------------------------------------------- bracket unwrapping (kept content)
    ("unwrap_parens_extended",     "Deadmau5", "Strobe (Extended Mix)",   "deadmau5 strobe extended mix"),
    ("unwrap_brackets_extended",   "Deadmau5", "Strobe [Extended Mix]",   "deadmau5 strobe extended mix"),
    ("unwrap_parens_remix",        "Deadmau5", "Strobe (Eric Prydz Remix)", "deadmau5 strobe eric prydz remix"),
    ("unwrap_brackets_remix",      "Deadmau5", "Strobe [Sasha Remix]",    "deadmau5 strobe sasha remix"),
    ("dash_remix",                 "Deadmau5", "Strobe - Eric Prydz Remix", "deadmau5 strobe eric prydz remix"),

    # ----------------------------------------------- drop deluxe / remaster / anniversary
    ("drop_deluxe",                "Deadmau5", "Strobe (Deluxe)",                       "deadmau5 strobe"),
    ("drop_deluxe_edition",        "Deadmau5", "Strobe (Deluxe Edition)",               "deadmau5 strobe"),
    ("drop_remastered",            "Deadmau5", "Strobe (Remastered)",                   "deadmau5 strobe"),
    ("drop_remastered_year",       "Deadmau5", "Strobe (Remastered 2020)",              "deadmau5 strobe"),
    ("drop_year_remaster",         "Deadmau5", "Strobe (2020 Remaster)",                "deadmau5 strobe"),
    ("drop_anniversary_edition",   "Deadmau5", "Strobe (Anniversary Edition)",          "deadmau5 strobe"),
    ("drop_expanded_edition",      "Deadmau5", "Strobe (Expanded Edition)",             "deadmau5 strobe"),

    # ----------------------------------------------- drop feat/ft/featuring (in title)
    ("drop_feat_dot_in_title",     "Deadmau5", "Strobe feat. Sasha",                    "deadmau5 strobe"),
    ("drop_ft_dot_in_title",       "Deadmau5", "Strobe ft. Sasha",                      "deadmau5 strobe"),
    ("drop_feat_no_dot_in_title",  "Deadmau5", "Strobe feat Sasha",                     "deadmau5 strobe"),
    ("drop_featuring_in_title",    "Deadmau5", "Strobe featuring Sasha",                "deadmau5 strobe"),
    ("drop_feat_in_parens",        "Deadmau5", "Strobe (feat. Sasha)",                  "deadmau5 strobe"),
    ("drop_with_in_parens",        "Deadmau5", "Strobe (with Sasha)",                   "deadmau5 strobe"),
    ("feat_keeps_other_brackets",  "Deadmau5", "Strobe (feat. Sasha) (Extended Mix)",   "deadmau5 strobe extended mix"),
    ("feat_inline_with_brackets",  "Deadmau5", "Strobe feat. Sasha (Extended Mix)",     "deadmau5 strobe extended mix"),

    # ----------------------------------------------- drop feat/ft/with (in artist)
    ("drop_feat_in_artist",        "Deadmau5 feat. Sasha", "Strobe", "deadmau5 strobe"),
    ("drop_ft_in_artist",          "Deadmau5 ft. Sasha",   "Strobe", "deadmau5 strobe"),
    ("drop_with_in_artist",        "Deadmau5 with Sasha",  "Strobe", "deadmau5 strobe"),
    ("drop_featuring_in_artist",   "Deadmau5 featuring Sasha", "Strobe", "deadmau5 strobe"),

    # ----------------------------------------------- multi-artist reorder (alphabetical collapse)
    ("reorder_amp_two",            "Justice & Daft Punk",        "Title", "daft punk justice title"),
    ("reorder_amp_three",          "C & A & B",                  "Title", "a b c title"),
    ("reorder_comma_two",          "Justice, Daft Punk",         "Title", "daft punk justice title"),
    ("reorder_vs_dot",             "Justice vs. Daft Punk",      "Title", "daft punk justice title"),
    ("reorder_vs_no_dot",          "Justice vs Daft Punk",       "Title", "daft punk justice title"),
    ("reorder_x",                  "Justice x Daft Punk",        "Title", "daft punk justice title"),
    ("reorder_and",                "Justice and Daft Punk",      "Title", "daft punk justice title"),
    ("collapse_a_amp_b_eq_b_amp_a","Daft Punk & Justice",        "Title", "daft punk justice title"),

    # ----------------------------------------------- combined / real-world
    ("combo_feat_and_extended",
     "A & B feat. C", "Hello (Extended Mix)", "a b hello extended mix"),
    ("combo_feat_and_remastered",
     "Deadmau5", "Strobe (feat. Sasha) (Extended Mix) (Remastered 2020)",
     "deadmau5 strobe extended mix"),
    ("combo_three_artists_radio_edit",
     "Daft Punk, Pharrell Williams, Nile Rodgers", "Get Lucky (Radio Edit)",
     "daft punk nile rodgers pharrell williams get lucky radio edit"),
    ("combo_remix_with_feat",
     "Deadmau5", "Strobe (feat. Sasha) (Eric Prydz Remix)",
     "deadmau5 strobe eric prydz remix"),

    # ----------------------------------------------- idempotence (already-normalized inputs)
    ("idempotent_lowercase",       "deadmau5", "strobe",                "deadmau5 strobe"),
    ("idempotent_full",            "deadmau5", "strobe extended mix",   "deadmau5 strobe extended mix"),
]
