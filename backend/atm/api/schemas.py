import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from atm.engine.paths import validate_client_path

Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
ClientPath = Annotated[str, AfterValidator(validate_client_path)]
Category = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")]


class RetentionBody(BaseModel):
    keep_all_hours: int = Field(24, ge=0, le=24 * 365)
    hourly: int = Field(ge=0, le=1000)
    daily: int = Field(ge=0, le=1000)
    weekly: int = Field(ge=0, le=1000)
    monthly: int = Field(ge=0, le=1000)
    yearly: int = Field(ge=0, le=100)


class BackupPolicy(BaseModel):
    """Automation settings. The phone reads them and applies them through WorkManager."""

    enabled: bool = True
    interval_hours: int = Field(24, ge=1, le=24 * 30)
    # A preference: Android decides the actual time.
    preferred_hour: int | None = Field(2, ge=0, le=23)
    wifi_only: bool = True
    allowed_ssids: list[Annotated[str, Field(max_length=64)]] = Field([], max_length=50)
    charging_only: bool = True
    min_battery_percent: int = Field(30, ge=0, le=100)
    max_upload_kbps: int | None = Field(None, ge=64)
    max_file_mb: int | None = Field(None, ge=1)
    max_retries: int = Field(5, ge=0, le=20)
    categories: list[Category] = Field(
        [
            "dcim", "pictures", "movies", "music", "documents", "download", "recordings", "whatsapp",
            "telegram", "contacts", "calendar", "app_inventory",
        ],
        max_length=50,
    )  # fmt: skip
    excluded_folders: list[Annotated[str, Field(max_length=1000)]] = Field([], max_length=500)
    excluded_extensions: list[Annotated[str, Field(pattern=r"^[A-Za-z0-9_]{1,20}$")]] = Field(
        [], max_length=200
    )


class DeviceInfo(BaseModel):
    """What the companion app can read without special access. Unknown keys are dropped."""

    manufacturer: str | None = Field(None, max_length=100)
    model: str | None = Field(None, max_length=100)
    android_version: str | None = Field(None, max_length=50)
    sdk_int: int | None = None
    one_ui_version: str | None = Field(None, max_length=50)
    security_patch: str | None = Field(None, max_length=50)
    storage_total_bytes: int | None = None
    storage_used_bytes: int | None = None
    battery_percent: int | None = Field(None, ge=0, le=100)
    charging: bool | None = None
    app_version: str | None = Field(None, max_length=50)
    permissions: dict[str, bool] = Field(default_factory=dict, max_length=50)


class DeviceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    status: str
    info: dict[str, Any]
    created_at: datetime
    last_seen_at: datetime | None
    next_backup_at: datetime | None


class CategoryState(BaseModel):
    category: Category
    included: bool
    reason: str | None = Field(None, max_length=300)


class ClientError(BaseModel):
    path: str = Field(max_length=4000)
    error: str = Field(max_length=300)


class FileEntry(BaseModel):
    path: ClientPath
    category: Category
    sha256: Sha256
    size: int = Field(ge=0)
    mtime_ms: int = Field(ge=0, le=253_402_300_799_000)


class BackupResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    device_id: uuid.UUID
    seq: int | None
    snapshot_id: str | None
    status: str
    trigger: str
    protected: bool
    partial: bool
    integrity: str
    verified_at: datetime | None
    started_at: datetime
    committed_at: datetime | None
    finished_at: datetime | None
    categories: list[dict[str, Any]]
    client_errors: list[dict[str, Any]]
    error: str | None
    logical_bytes: int
    file_count: int
    uploaded_bytes: int
    stored_bytes: int
    files_added: int
    files_modified: int
    files_deleted: int
    files_renamed: int
    apps_added: list[str]
    apps_removed: list[str]


class FileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    path: str
    name: str
    category: str
    sha256: str
    size: int
    mtime_ms: int


class JobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    device_id: uuid.UUID | None
    status: str
    attempts: int
    max_attempts: int
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    result: dict[str, Any] | None
    error: str | None


ConflictPolicy = Literal["skip", "rename", "overwrite"]


class RestoreResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    backup_id: uuid.UUID
    target_device_id: uuid.UUID
    paths: list[str]
    conflict_policy: str
    status: str
    report: dict[str, Any] | None
    created_at: datetime
    finished_at: datetime | None
