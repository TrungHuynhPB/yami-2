"""Runtime settings loaded from the environment."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://yami:yami@localhost:5432/yami"
    redis_url: str = "redis://localhost:6379/0"
    data_dir: Path = Path("data/sessions")

    max_assets: int = 30_000
    max_session_disk_mb: int = 2048
    max_download_bytes: int = 8_388_608
    max_upload_bytes: int = 32 * 1024 * 1024
    session_ttl_hours: int = 24
    # Delete a session this long after its last activity. Separate from session_ttl_hours.
    presence_timeout_seconds: int = 120 * 60
    worker_concurrency: int = 48
    batch_size: int = 128
    per_host_concurrency: int = 12
    adclarity_concurrency: int = 48
    hash_concurrency: int = 10
    cache_disk_high_water: float = 0.90
    http_timeout_seconds: float = 8.0
    processing_lock_seconds: int = 300
    sweeper_interval_seconds: int = 60

    phash_threshold: int = 3
    phash_loose_threshold: int = 3
    dhash_threshold: int = 10

    ocr_enabled: bool = False
    thumbnail_max_px: int = 320
    hash_max_px: int = 512

    adclarity_hosts: str = ""
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    heartbeat_path: Path = Path("data/worker-heartbeat")
    http_port: int = 8000

    log_level: str = "INFO"

    @property
    def max_session_disk_bytes(self) -> int:
        return self.max_session_disk_mb * 1024 * 1024

    @property
    def cache_dir(self) -> Path:
        return self.data_dir.parent / "cache"

    @property
    def extra_adclarity_hosts(self) -> set[str]:
        return {host.strip().lower() for host in self.adclarity_hosts.split(",") if host.strip()}

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
