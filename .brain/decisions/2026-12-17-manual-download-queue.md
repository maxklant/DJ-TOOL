# Tracks the pipeline cannot get are fetched by hand, not by automation

- Date: 2026-12-17
- Confidence: stated
- Decision: Chain 16 is a manual queue. The tool lists wanted tracks, builds store search links and ticks entries off when the file reaches the NAS library. It does not download from stores or free-download pages and does not automate download gates (follow/like/repost to unlock a download).
- Why: download gates are an exchange between the artist and the listener; automating them breaks the platforms' terms and puts Max's accounts at risk. MASTER_SPEC rev 2 keeps it excluded.
- Consequences: getting a gated track stays a few clicks for Max; the tool saves the searching and the bookkeeping. Files enter the library through `inkomend` and the homelab sorter, like everything else.
- Related: [[MASTER_SPEC]] rev 2, [[ARCHITECTURE]] rev 6, [[2026-12-17-nas-library-read-only]].
