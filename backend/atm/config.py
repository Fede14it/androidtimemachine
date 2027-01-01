"""Runtime configuration. Every value comes from an ATM_* environment variable."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ATM_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://atm:atm@localhost:5432/atm"
    redis_url: str = "redis://localhost:6379/0"
    public_url: str = "http://localhost:8080"

    # Signs access tokens. Rotating it only signs everybody out.
    secret_key: SecretStr
    # Encrypts repository passwords. Losing it makes every backup unreadable.
    master_key: SecretStr

    data_dir: Path = Path("/data")
    # Staging and cache may live on a faster local disk than the repositories.
    staging_dir: Path | None = None
    cache_dir: Path | None = None
    cache_max_bytes: int = 5 * 1024**3
    cache_ttl_seconds: int = 3600
    min_free_bytes: int = 5 * 1024**3

    restic_binary: str = "restic"
    max_chunk_bytes: int = 16 * 1024**2
    max_file_bytes: int = 64 * 1024**3
    # A phone with more new data than this sends it in steps, each archived before the next one: otherwise
    # the first backup would need its whole size twice, in the staging area and in the repository.
    checkpoint_bytes: int = Field(32 * 1024**3, ge=1)
    max_entries_per_backup: int = 1_000_000

    access_token_minutes: int = 15
    refresh_token_days: int = 14
    device_refresh_token_days: int = 180
    enrollment_minutes: int = 10
    download_ticket_minutes: int = 10
    cookie_secure: bool = True

    admin_username: str | None = None
    admin_password: SecretStr | None = None
    local_login_enabled: bool = True

    oidc_issuer: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: SecretStr | None = None
    oidc_admin_group: str = "atm-admins"
    oidc_readonly_group: str = "atm-readonly"
    oidc_allowed_group: str | None = None

    login_attempts_per_minute: int = 10
    device_offline_minutes: int = 24 * 60
    stale_backup_hours: int = 24
    metrics_token: SecretStr | None = None
    # The service that runs virtual phones, on its own machine and on an internal network.
    virtual_url: str | None = None
    virtual_token: SecretStr | None = None
    docs_enabled: bool = True
    # Where the releases of the companion are published. Empty: the phones are not offered any.
    github_repository: str | None = "Fede14it/androidtimemachine"
    # Needed only while that repository is private.
    github_token: SecretStr | None = None
    github_api: str = "https://api.github.com"

    @field_validator("secret_key", "master_key")
    @classmethod
    def _strong(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("must be at least 32 characters, e.g. `openssl rand -hex 32`")
        return value

    @field_validator(
        "staging_dir", "cache_dir", "admin_username", "admin_password", "oidc_issuer", "oidc_client_id",
        "oidc_client_secret", "oidc_allowed_group", "metrics_token", "virtual_url", "virtual_token",
        "github_repository", "github_token",
        mode="before",
    )  # fmt: skip
    @classmethod
    def _empty_is_unset(cls, value: object) -> object:
        return None if value == "" else value

    @property
    def repositories_dir(self) -> Path:
        return self.data_dir / "repositories"

    @property
    def staging(self) -> Path:
        return self.staging_dir or self.data_dir / "staging"

    @property
    def cache(self) -> Path:
        return self.cache_dir or self.data_dir / "cache"

    @property
    def oidc_enabled(self) -> bool:
        return bool(self.oidc_issuer and self.oidc_client_id)


class RetentionPolicy(BaseSettings):
    """Default retention; each device can override it."""

    model_config = SettingsConfigDict(env_prefix="ATM_RETENTION_", extra="ignore")

    # Keep everything this recent: two manual backups in one hour must not replace each other.
    keep_all_hours: int = Field(24, ge=0, le=24 * 365)
    hourly: int = Field(24, ge=0, le=1000)
    daily: int = Field(30, ge=0, le=1000)
    weekly: int = Field(12, ge=0, le=1000)
    monthly: int = Field(12, ge=0, le=1000)
    yearly: int = Field(5, ge=0, le=100)


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
