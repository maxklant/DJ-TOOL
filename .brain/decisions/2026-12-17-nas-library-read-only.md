# NAS library is read-only for the DJ tool

- Date: 2026-12-17
- Confidence: stated
- Decision: the DJ tool indexes the homelab NAS library (`bibliotheek`) into a separate table `library_tracks` and never writes tags, moves or deletes files there. The homelab sorter owns the folder; Rekordbox depends on stable paths.
- Consequences: key analysis for NAS tracks (Chain 13) stores results in the database; writing them into files needs a separate, explicit decision. Missing files are flagged (`missing_since`), never deleted from the table.
- Related: [[ARCHITECTURE]] rev 2, [[DATABASE_SCHEMA]] rev 4, [[WORKER_CONTRACTS]] rev 4.
