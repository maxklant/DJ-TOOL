# Rekordbox playlists come in through the XML export

- Date: 2026-12-17
- Confidence: stated
- Decision: Rekordbox playlists are imported from the XML file Rekordbox writes with "Export Collection in xml format", uploaded through the Sets page. Each playlist becomes a set (`source = 'rekordbox'`) and a later import replaces it. The tool does not read Rekordbox's own database.
- Why: Max asked to load his Rekordbox playlists into the DJ tool. The XML export is Rekordbox's supported exchange format and needs no access to the laptop's Rekordbox folder.
- Consequences: Max re-exports and re-imports to sync; edits to an imported set are overwritten by the next import. Tracks whose files are only on the laptop are listed as missing until they reach the NAS.
- Related: [[MASTER_SPEC]] rev 3, [[ARCHITECTURE]] rev 7, [[2026-12-17-rekordbox-xml-via-mapped-share]].
