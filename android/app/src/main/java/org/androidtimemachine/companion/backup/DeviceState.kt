package org.androidtimemachine.companion.backup

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.wifi.WifiManager
import android.os.BatteryManager
import android.os.Build
import android.os.Environment
import android.os.PowerManager
import android.os.StatFs
import androidx.core.content.ContextCompat
import org.androidtimemachine.companion.BuildConfig
import org.androidtimemachine.companion.net.DeviceInfo

fun Context.isGranted(permissions: List<String>) =
    permissions.all { ContextCompat.checkSelfPermission(this, it) == PackageManager.PERMISSION_GRANTED }

fun Context.hasAllFilesAccess(): Boolean =
    if (Build.VERSION.SDK_INT >= 30) Environment.isExternalStorageManager()
    else isGranted(listOf(Manifest.permission.WRITE_EXTERNAL_STORAGE))

fun Context.isBatteryUnrestricted(): Boolean =
    getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(packageName)

fun Context.batteryPercent(): Int? =
    getSystemService(BatteryManager::class.java).getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY).takeIf { it in 0..100 }

fun Context.isCharging(): Boolean = getSystemService(BatteryManager::class.java).isCharging

/** Name of the current Wi-Fi network, or null when Android hides it because the position is not allowed. */
@Suppress("DEPRECATION")
fun Context.wifiName(): String? {
    val connectivity = getSystemService(ConnectivityManager::class.java)
    val capabilities = connectivity.getNetworkCapabilities(connectivity.activeNetwork) ?: return null
    if (!capabilities.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) return null
    return applicationContext.getSystemService(WifiManager::class.java).connectionInfo?.ssid
        ?.removeSurrounding("\"")?.takeIf { it.isNotEmpty() && it != WifiManager.UNKNOWN_SSID }
}

/** Samsung writes 80500 for One UI 8.5. */
@SuppressLint("PrivateApi")
private fun oneUiVersion(): String? = runCatching {
    val value = Class.forName("android.os.SystemProperties").getMethod("get", String::class.java)
        .invoke(null, "ro.build.version.oneui") as String
    value.toIntOrNull()?.let { "${it / 10000}.${it % 10000 / 100}" }
}.getOrNull()

fun Context.deviceInfo(): DeviceInfo {
    val storage = StatFs(Environment.getDataDirectory().path)
    return DeviceInfo(
        manufacturer = Build.MANUFACTURER,
        model = Build.MODEL,
        androidVersion = Build.VERSION.RELEASE,
        sdkInt = Build.VERSION.SDK_INT,
        oneUiVersion = oneUiVersion(),
        securityPatch = Build.VERSION.SECURITY_PATCH,
        storageTotalBytes = storage.totalBytes,
        storageUsedBytes = storage.totalBytes - storage.availableBytes,
        batteryPercent = batteryPercent(),
        charging = isCharging(),
        appVersion = BuildConfig.VERSION_NAME,
        permissions = mapOf(
            "all_files" to hasAllFilesAccess(),
            "contacts" to isGranted(Category.CONTACTS.permissions),
            "calendar" to isGranted(Category.CALENDAR.permissions),
            "sms" to isGranted(Category.MESSAGES.permissions),
            "call_log" to isGranted(Category.CALL_LOG.permissions),
            "notifications" to (Build.VERSION.SDK_INT < 33 || isGranted(listOf(Manifest.permission.POST_NOTIFICATIONS))),
            "battery_unrestricted" to isBatteryUnrestricted(),
        ),
    )
}
