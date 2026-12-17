from uuid import uuid4

from shared.library.wanted import (
    build_index, find_match, fold, match_key, primary_artist, search_links, search_query, split_title,
)


def test_fold():
    assert fold("Tiësto & Friends!") == "tiesto and friends"
    assert fold(None) == ""


def test_split_title_brackets_and_dash():
    assert split_title("Losing It (Extended Mix)") == ("losing it", "extended mix")
    assert split_title("Losing It - Extended Mix") == ("losing it", "extended mix")
    assert split_title("Song (feat. Someone) [VIP]") == ("song", "vip")
    assert split_title("Song feat. Someone") == ("song", "")
    assert split_title("Song (Original Mix)") == ("song", "")
    # a dash that is not a version stays part of the title
    assert split_title("Rhythm - Of The Night") == ("rhythm of the night", "")


def test_primary_artist():
    assert primary_artist("Fred again.., Baby Keem") == "fred again"
    assert primary_artist("Chase & Status feat. X") == "chase"
    assert primary_artist("Alok x Ava Max") == "alok"
    assert primary_artist("") == ""


def test_match_key_ignores_case_accents_and_original_mix():
    assert match_key("TIËSTO", "Lethal Industry (Original Mix)") == match_key("tiesto", "Lethal Industry")
    assert match_key("A", "Song (Extended Mix)") != match_key("A", "Song")


def test_find_match_rules():
    ext, radio, other = uuid4(), uuid4(), uuid4()
    idx = build_index([
        (radio, "Fred again.., Baby Keem", "leavemealone (Radio Edit)"),
        (ext, "Fred again.., Baby Keem", "leavemealone (Extended Mix)"),
        (other, "Somebody Else", "leavemealone"),
    ])
    # no version wanted: first track with the artist
    assert find_match("Fred again..", "leavemealone", idx) == radio
    # version wanted: only that version
    assert find_match("Fred again..", "leavemealone - Extended Mix", idx) == ext
    # second artist alone also matches (artist is among the credits)
    assert find_match("Baby Keem", "leavemealone (Extended Mix)", idx) == ext
    assert find_match("Fred again..", "leavemealone (VIP)", idx) is None
    assert find_match("Unknown", "leavemealone", idx) is None
    # word boundary: "AC" must not match "ACDC"
    idx2 = build_index([(other, "ACDC", "Thunder")])
    assert find_match("AC", "Thunder", idx2) is None


def test_search_links_only_build_urls():
    assert search_query("Fred again.., Baby Keem", "leavemealone (feat. X) (Extended Mix)") == \
        "Fred again.. leavemealone (Extended Mix)"
    links = search_links("Tiësto", "Lethal Industry")
    assert [l["label"] for l in links] == ["Beatport", "Traxsource", "Bandcamp", "SoundCloud", "Hypeddit"]
    assert links[0]["url"] == "https://www.beatport.com/search?q=Ti%C3%ABsto+Lethal+Industry"
    assert links[4]["url"].startswith("https://www.google.com/search?q=site%3Ahypeddit.com+")


def test_artist_hidden_in_the_title_of_untagged_files():
    from shared.library.wanted import split_artist_from_title
    assert split_artist_from_title("", "FISHER (OZ), AR_CO - Ocean (Extended Mix)") == \
        ("FISHER (OZ), AR_CO", "Ocean (Extended Mix)")
    assert split_artist_from_title("", "Song - Extended Mix") == ("", "Song - Extended Mix")
    assert split_artist_from_title("Real Artist", "A - B") == ("Real Artist", "A - B")
    lib = uuid4()
    idx = build_index([(lib, "", "FISHER (OZ), AR_CO - Ocean (Extended Mix)")])
    assert find_match("FISHER (OZ)", "Ocean (Extended Mix)", idx) == lib
