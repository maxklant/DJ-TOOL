import enum

from sqlalchemy.dialects.postgresql import ENUM


class TrackStatus(str, enum.Enum):
    DISCOVERED = "discovered"
    NORMALIZED = "normalized"
    SEARCHING = "searching"
    SCORED = "scored"
    DOWNLOADING = "downloading"
    DOWNLOADED = "downloaded"
    VALIDATING = "validating"
    PENDING_ENRICHMENT = "pending_enrichment"
    ENRICHING = "enriching"
    FINGERPRINTED = "fingerprinted"
    EXPORTED = "exported"
    REJECTED = "rejected"
    FAILED_REVIEW = "failed_review"


# Postgres-side enum binding. The migration owns CREATE TYPE — create_type=False
# ensures SQLAlchemy never tries to issue it again at metadata.create_all time.
# values_callable forces SQLAlchemy to store the lowercase value (e.g.
# 'discovered') instead of the Python member name ('DISCOVERED').
track_status_pg_enum = ENUM(
    TrackStatus,
    name="track_status",
    create_type=False,
    values_callable=lambda enum_cls: [member.value for member in enum_cls],
)
