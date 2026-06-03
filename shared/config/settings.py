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

    music_library_path: str = Field(default="", alias="MUSIC_LIBRARY_PATH")
    archive_path: str = Field(default="", alias="ARCHIVE_PATH")
    export_path: str = Field(default="", alias="EXPORT_PATH")

    log_level: str = Field(default="INFO", alias="LOG_LEVEL")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
