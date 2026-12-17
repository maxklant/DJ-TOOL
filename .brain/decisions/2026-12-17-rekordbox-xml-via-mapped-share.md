# Sets reach Rekordbox as XML pointing at the mapped NAS share

- Date: 2026-12-17
- Confidence: stated
- Decision: the DJ tool exports sets as Rekordbox XML; track locations use the NAS share as the laptop maps it (`M:/bibliotheek`, configurable via `REKORDBOX_LIBRARY_ROOT`). The tool never writes Rekordbox's database and never copies audio to the laptop.
- Why: Max wants to use the server's music in Rekordbox. XML is Rekordbox's supported import format; pointing at the share keeps one copy of every file.
- Consequences: Rekordbox needs the share mapped as M:. Moving files on the NAS (the sorter's re-sort) breaks exported paths until the next export.
- Related: [[ARCHITECTURE]] rev 5, [[2026-12-17-nas-library-read-only]].
