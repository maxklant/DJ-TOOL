import xml.etree.ElementTree as ET

from shared.library.rekordbox_xml import XmlTrack, build_xml, camelot_to_tonality, location


def _t(rel, key="8A", bpm=128.0, codec="flac"):
    return XmlTrack(rel_path=rel, artist="Artiest & Co", title="Titel (Extended Mix)", genre="Techno",
                    bpm=bpm, camelot_key=key, duration_ms=361_400, size_bytes=12_345, codec=codec,
                    bitrate_kbps=900, sample_rate=44100)


def test_tonality_from_camelot():
    assert camelot_to_tonality("8A") == "Am"
    assert camelot_to_tonality("8B") == "C"
    assert camelot_to_tonality("12A") == "Dbm"
    assert camelot_to_tonality("1B") == "B"
    assert camelot_to_tonality(None) is None
    assert camelot_to_tonality("13A") is None


def test_location_is_a_file_url_with_escaping():
    assert location("M:/bibliotheek", "Techno/A B - C (Mix).flac") == \
        "file://localhost/M:/bibliotheek/Techno/A%20B%20-%20C%20%28Mix%29.flac"
    assert location("M:\\bibliotheek\\", "/Hé.mp3") == "file://localhost/M:/bibliotheek/H%C3%A9.mp3"


def test_build_xml_collection_and_playlists():
    a, b, c = _t("Techno/a.flac"), _t("House/b.mp3", key=None, bpm=None, codec="mp3"), _t("Techno/c.flac", key="9A")
    raw = build_xml([("Zaterdag", [a, b]), ("Zondag", [b, c, a])])
    assert raw.startswith(b"<?xml")
    doc = ET.fromstring(raw)
    tracks = doc.find("COLLECTION").findall("TRACK")
    assert doc.find("COLLECTION").get("Entries") == "3"
    assert [t.get("TrackID") for t in tracks] == ["1", "2", "3"]
    first = tracks[0]
    assert first.get("Name") == "Titel (Extended Mix)"
    assert first.get("Artist") == "Artiest & Co"
    assert first.get("AverageBpm") == "128.00"
    assert first.get("Tonality") == "Am"
    assert first.get("TotalTime") == "361"
    assert first.get("Kind") == "FLAC File"
    assert first.get("Location") == "file://localhost/M:/bibliotheek/Techno/a.flac"
    assert tracks[1].get("Tonality") is None and tracks[1].get("AverageBpm") is None
    assert tracks[1].get("Kind") == "MP3 File"

    folder = doc.find("PLAYLISTS/NODE/NODE")
    assert folder.get("Name") == "DJ-tool sets" and folder.get("Count") == "2"
    lists = folder.findall("NODE")
    assert [n.get("Name") for n in lists] == ["Zaterdag", "Zondag"]
    assert [t.get("Key") for t in lists[1].findall("TRACK")] == ["2", "3", "1"]
    assert lists[1].get("Entries") == "3" and lists[1].get("Type") == "1"


def test_same_input_same_bytes():
    pl = [("X", [_t("a.flac"), _t("b.flac")])]
    assert build_xml(pl) == build_xml(pl)


def test_custom_root():
    doc = ET.fromstring(build_xml([("X", [_t("a.flac")])], root="Z:/muziek/bibliotheek"))
    assert doc.find("COLLECTION/TRACK").get("Location") == "file://localhost/Z:/muziek/bibliotheek/a.flac"
