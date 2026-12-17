from uuid import uuid4

import pytest

from shared.library.rekordbox_import import (
    LibraryMatcher, RekordboxXmlError, location_to_path, parse_rekordbox_xml, rel_under_root,
)
from shared.library.rekordbox_xml import XmlTrack, build_xml

XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS Version="1.0.0">
  <PRODUCT Name="rekordbox" Version="7.0.4" Company="AlphaTheta"/>
  <COLLECTION Entries="4">
    <TRACK TrackID="11" Name="Ocean (Extended Mix)" Artist="FISHER (OZ), AR/CO" TotalTime="372"
           Location="file://localhost/C:/Users/maxkl/Music/Fisher%20-%20Ocean.mp3"><TEMPO Inizio="0"/></TRACK>
    <TRACK TrackID="12" Name="Losing It" Artist="FISHER"
           Location="file://localhost/M:/bibliotheek/Tech%20House/FISHER%20-%20Losing%20It.mp3"/>
    <TRACK TrackID="13" Name="Unknown Song" Artist="Nobody" Location="file://localhost/C:/x/u.mp3"/>
    <TRACK TrackID="14" Name="Mac Track" Artist="A" Location="file://localhost/Users/max/Music/m.aiff"/>
  </COLLECTION>
  <PLAYLISTS>
    <NODE Type="0" Name="ROOT" Count="3">
      <NODE Type="0" Name="Gigs" Count="1">
        <NODE Type="1" Name="Zaterdag" KeyType="0" Entries="3">
          <TRACK Key="12"/><TRACK Key="11"/><TRACK Key="13"/>
        </NODE>
      </NODE>
      <NODE Type="1" Name="By location" KeyType="1" Entries="1">
        <TRACK Key="file://localhost/M:/bibliotheek/Tech%20House/FISHER%20-%20Losing%20It.mp3"/>
      </NODE>
      <NODE Type="0" Name="DJ-tool sets" Count="1">
        <NODE Type="1" Name="Own export" KeyType="0" Entries="1"><TRACK Key="12"/></NODE>
      </NODE>
    </NODE>
  </PLAYLISTS>
</DJ_PLAYLISTS>
"""


def test_location_to_path():
    assert location_to_path("file://localhost/C:/Users/maxkl/Music/A%20B.mp3") == "C:/Users/maxkl/Music/A B.mp3"
    assert location_to_path("file://localhost/Users/max/Music/m.aiff") == "/Users/max/Music/m.aiff"
    assert location_to_path("file://localhost/M:/bibliotheek/H%C3%A9.mp3") == "M:/bibliotheek/Hé.mp3"


def test_rel_under_root():
    assert rel_under_root("m:/Bibliotheek/House/a.mp3", "M:/bibliotheek") == "House/a.mp3"
    assert rel_under_root("M:\\bibliotheek\\House\\a.mp3", "M:/bibliotheek/") == "House/a.mp3"
    assert rel_under_root("C:/Music/a.mp3", "M:/bibliotheek") is None


def test_parse_playlists_in_order_with_folders():
    pls = parse_rekordbox_xml(XML)
    assert [p.path for p in pls] == ["Gigs / Zaterdag", "By location"]
    assert [t.title for t in pls[0].tracks] == ["Losing It", "Ocean (Extended Mix)", "Unknown Song"]
    assert pls[0].tracks[1].duration_s == 372
    assert pls[0].tracks[1].location == "C:/Users/maxkl/Music/Fisher - Ocean.mp3"
    assert [t.title for t in pls[1].tracks] == ["Losing It"]


def test_rejects_non_rekordbox_and_entities():
    with pytest.raises(RekordboxXmlError):
        parse_rekordbox_xml(b"<html/>")
    with pytest.raises(RekordboxXmlError):
        parse_rekordbox_xml(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><DJ_PLAYLISTS/>')
    with pytest.raises(RekordboxXmlError):
        parse_rekordbox_xml(b"not xml at all")


def test_matcher_location_first_then_names():
    losing, ocean = uuid4(), uuid4()
    m = LibraryMatcher([
        (losing, "Tech House/FISHER - Losing It.mp3", "Someone Else", "Different Title"),
        (ocean, "Tech House/x.mp3", "", "FISHER (OZ), AR_CO - Ocean (Extended Mix)"),
    ], root="M:/bibliotheek")
    pls = parse_rekordbox_xml(XML)
    got = [m.match(t) for t in pls[0].tracks]
    assert got == [losing, ocean, None]


def test_round_trip_with_own_export():
    """A file the tool exported (Chain 15) reads back to the same order."""
    t = lambda rel, title: XmlTrack(rel_path=rel, artist="A", title=title, genre=None, bpm=None,  # noqa: E731
                                    camelot_key=None, duration_ms=None, size_bytes=1, codec="mp3")
    raw = build_xml([("Set", [t("H/b c.mp3", "B"), t("H/a.mp3", "A")])])
    # rename the export folder as if Max moved the playlist in Rekordbox
    raw = raw.replace(b'Name="DJ-tool sets"', b'Name="Mine"')
    pls = parse_rekordbox_xml(raw)
    assert pls[0].path == "Mine / Set"
    assert [x.location for x in pls[0].tracks] == ["M:/bibliotheek/H/b c.mp3", "M:/bibliotheek/H/a.mp3"]
