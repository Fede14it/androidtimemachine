package org.androidtimemachine.companion.net

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
data class PairingCode(val v: Int, val url: String, val token: String)

@Serializable
data class DeviceInfo(
    val manufacturer: String,
    val model: String,
    @SerialName("android_version") val androidVersion: String,
    @SerialName("sdk_int") val sdkInt: Int,
    @SerialName("one_ui_version") val oneUiVersion: String?,
    @SerialName("security_patch") val securityPatch: String?,
    @SerialName("storage_total_bytes") val storageTotalBytes: Long,
    @SerialName("storage_used_bytes") val storageUsedBytes: Long,
    @SerialName("battery_percent") val batteryPercent: Int?,
    val charging: Boolean?,
    @SerialName("app_version") val appVersion: String,
    val permissions: Map<String, Boolean>,
)

@Serializable
data class EnrollRequest(
    val token: String,
    @SerialName("installation_id") val installationId: String,
    val name: String,
    val info: DeviceInfo,
)

@Serializable
data class RefreshRequest(@SerialName("refresh_token") val refreshToken: String)

@Serializable
data class Tokens(
    @SerialName("access_token") val accessToken: String,
    @SerialName("expires_in") val expiresInSeconds: Long,
    @SerialName("refresh_token") val refreshToken: String,
)

@Serializable
data class DeviceStatus(val status: String, val name: String)

@Serializable
data class HeartbeatRequest(
    val info: DeviceInfo,
    @SerialName("next_backup_at") val nextBackupAt: String?,
)

@Serializable
data class HeartbeatResponse(
    val policy: Policy,
    val restores: List<String>,
    /** The version of this app that the server has, or null. It may be the one installed, or an older one. */
    @SerialName("app_release") val appRelease: AppRelease? = null,
)

@Serializable
data class AppRelease(
    @SerialName("version_code") val versionCode: Long,
    @SerialName("version_name") val versionName: String,
    val size: Long,
    val sha256: String,
)

@Serializable
data class Policy(
    val enabled: Boolean = true,
    @SerialName("interval_hours") val intervalHours: Int = 24,
    @SerialName("preferred_hour") val preferredHour: Int? = 2,
    @SerialName("wifi_only") val wifiOnly: Boolean = true,
    @SerialName("allowed_ssids") val allowedSsids: List<String> = emptyList(),
    @SerialName("charging_only") val chargingOnly: Boolean = true,
    @SerialName("min_battery_percent") val minBatteryPercent: Int = 30,
    @SerialName("max_upload_kbps") val maxUploadKbps: Int? = null,
    @SerialName("max_file_mb") val maxFileMb: Int? = null,
    @SerialName("max_retries") val maxRetries: Int = 5,
    val categories: List<String> = emptyList(),
    @SerialName("excluded_folders") val excludedFolders: List<String> = emptyList(),
    @SerialName("excluded_extensions") val excludedExtensions: List<String> = emptyList(),
)

@Serializable
data class CategoryState(val category: String, val included: Boolean, val reason: String? = null)

@Serializable
data class StartRequest(val trigger: String, val categories: List<CategoryState>)

@Serializable
data class StartResponse(
    @SerialName("backup_id") val backupId: String,
    @SerialName("max_chunk_bytes") val maxChunkBytes: Int,
    /** New content after which the server wants to archive what it has, before receiving more. */
    @SerialName("checkpoint_bytes") val checkpointBytes: Long = Long.MAX_VALUE,
)

@Serializable
data class FileEntry(
    val path: String,
    val category: String,
    val sha256: String,
    val size: Long,
    @SerialName("mtime_ms") val modifiedMs: Long,
)

@Serializable
data class EntriesRequest(val entries: List<FileEntry>)

@Serializable
data class UploadPlan(
    val uploads: List<Upload>,
    /** Received by an earlier, interrupted backup and not archived yet. */
    @SerialName("waiting_bytes") val waitingBytes: Long = 0,
)

@Serializable
data class BackupState(val status: String, val error: String? = null)

@Serializable
data class Upload(val sha256: String, val offset: Long)

@Serializable
data class ChunkResult(val offset: Long, val complete: Boolean)

@Serializable
data class ClientError(val path: String, val error: String)

@Serializable
data class CommitRequest(
    @SerialName("file_count") val fileCount: Int,
    val errors: List<ClientError>,
    val partial: Boolean = false,
)

@Serializable
data class RestorePlan(
    val id: String,
    @SerialName("conflict_policy") val conflictPolicy: String,
    @SerialName("total_bytes") val totalBytes: Long,
    val files: List<RestoreFile>,
    @SerialName("play_apps") val playApps: List<PlayApp> = emptyList(),
)

/** An application of the backup to reinstall from the Play Store: nothing of it is downloaded from the server. */
@Serializable
data class PlayApp(@SerialName("package") val name: String, val label: String)

@Serializable
data class RestoreFile(
    val id: Long,
    val path: String,
    val sha256: String,
    val size: Long,
    @SerialName("mtime_ms") val modifiedMs: Long,
)

@Serializable
data class RestoreReport(
    val restored: Int,
    val skipped: Int,
    val failed: List<ClientError>,
    val apps: List<RestoredApp>,
    val messages: RestoredMessages?,
)

/** State is "waiting", "installed", "already_installed", "failed" or "discarded"; source is "backup" or "play". */
@Serializable
data class RestoredApp(
    @SerialName("package") val name: String,
    val state: String,
    val detail: String = "",
    val source: String = "backup",
)

/** State is "waiting", "imported", "failed" or "discarded". */
@Serializable
data class RestoredMessages(
    val state: String,
    val imported: Int = 0,
    @SerialName("already_present") val alreadyPresent: Int = 0,
    @SerialName("left_out") val leftOut: Int = 0,
    val detail: String = "",
)

@Serializable
data class RestoreItems(val apps: List<RestoredApp> = emptyList(), val messages: RestoredMessages? = null)

/** Written in a QR code by the server's dashboard, for the settings of this phone. Letters, digits and hyphens only. */
@Serializable
data class PairingOffer(val service: String, val password: String)
