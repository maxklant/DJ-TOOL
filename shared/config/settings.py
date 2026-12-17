from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Canonical config for every dj-tool service.

    Required keys (POSTGRES_URL, REDIS_URL) must be present at boot.
    Worker-specific keys (Spotify, slskd, library paths) default empty so
    the api-service can start before those workers are wired up.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    postgres_url: str = Field(..., alias="POSTGRES_URL")
    redis_url: str = Field(..., alias="REDIS_URL")

    spotify_client_id: str = Field(default="", alias="SPOTIFY_CLIENT_ID")
    spotify_client_secret: str = Field(default="", alias="SPOTIFY_CLIENT_SECRET")
    spotify_redirect_uri: str = Field(default="", alias="SPOTIFY_REDIRECT_URI")
    spotify_token_path: str = Field(
        default="./data/spotify_tokens.json", alias="SPOTIFY_TOKEN_PATH"
    )

    slskd_host: str = Field(default="", alias="SLSKD_HOST")
    slskd_api_key: str = Field(default="", alias="SLSKD_API_KEY")
    slskd_downloads: str = Field(default="/downloads", alias="SLSKD_DOWNLOADS")

    # Rate-limit tuning per search-worker container. slskd 429s hard when
    # multiple workers all POST concurrently. With N replicas and K
    # concurrent per replica, the ceiling at slskd is N*K; keep it ~<=6.
    slskd_max_concurrent_searches: int = Field(
        default=2, alias="SLSKD_MAX_CONCURRENT_SEARCHES"
    )
    slskd_rate_limit_initial_backoff_s: float = Field(
        default=3.0, alias="SLSKD_RATE_LIMIT_INITIAL_BACKOFF_S"
    )
    slskd_rate_limit_max_retries: int = Field(
        default=6, alias="SLSKD_RATE_LIMIT_MAX_RETRIES"
    )

    # Test/dev override. When true, scoring-worker auto-accepts ANY track
    # whose top candidate has a positive score — bypasses the review queue
    # entirely (review/reject decisions are emitted as `decision="auto"`).
    # Use to drain large playlists end-to-end without manual swiping.
    # Tracks with `winner is None` still go to FAILED_REVIEW (nothing found).
    scoring_auto_accept_all: bool = Field(
        default=False, alias="SCORING_AUTO_ACCEPT_ALL"
    )

    music_library_path: str = Field(default="", alias="MUSIC_LIBRARY_PATH")
    archive_path: str = Field(default="", alias="ARCHIVE_PATH")
    export_path: str = Field(default="", alias="EXPORT_PATH")

    # Chain 12: read-only NAS library (the homelab sorter's `bibliotheek`).
    nas_library_path: str = Field(default="", alias="NAS_LIBRARY_PATH")
    library_scan_interval_s: int = Field(default=900, alias="LIBRARY_SCAN_INTERVAL_S")

    log_level: str = Field(default="INFO", alias="LOG_LEVEL")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
