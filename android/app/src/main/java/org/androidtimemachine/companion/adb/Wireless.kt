package org.androidtimemachine.companion.adb

import android.annotation.SuppressLint
import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.os.Build
import android.provider.Settings
import java.io.IOException
import java.net.InetSocketAddress
import java.net.NetworkInterface
import java.net.ServerSocket
import kotlin.coroutines.resume
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import org.androidtimemachine.companion.CompanionApp

/** Wireless debugging is off, or the phone is not on a Wi-Fi network. */
class WirelessOffException : IOException("wireless debugging not found")

/** "Wireless debugging" of this phone. Android gives it a port at random, and announces it on the local network. */
class Wireless(private val app: CompanionApp) {
    /** Null when Android does not say. */
    @SuppressLint("PrivateApi")
    fun isOn(): Boolean? = runCatching { Settings.Global.getInt(app.contentResolver, ENABLED, 0) == 1 }.getOrNull()

    fun developerOptions(): Boolean = Settings.Global.getInt(app.contentResolver, Settings.Global.DEVELOPMENT_SETTINGS_ENABLED, 0) == 1

    suspend fun pair(code: String) {
        val port = port(PAIRING) ?: throw WirelessOffException()
        withContext(Dispatchers.IO) {
            val identity = app.preferences.adbKey?.let(AdbIdentity::decode)
                ?: AdbIdentity.create().also { app.preferences.adbKey = it.encoded }
            AdbPairing.pair(port, code, identity)
            app.preferences.adbPaired = true
        }
    }

    suspend fun connect(): AdbConnection {
        val key = app.preferences.adbKey ?: throw NotPairedException()
        val port = port(CONNECTION) ?: throw WirelessOffException()
        return withContext(Dispatchers.IO) {
            try {
                AdbConnection.open(port, AdbIdentity.decode(key))
            } catch (error: NotPairedException) {
                app.preferences.adbPaired = false
                throw error
            }
        }
    }

    /** Off again, for who turned it on only for this. */
    suspend fun turnOff() {
        try {
            withContext(Dispatchers.IO) { connect().use { it.run("settings put global $ENABLED 0") } }
        } catch (error: CancellationException) {
            throw error
        } catch (_: IOException) {
            // Already off, or it closed the connection because it was turning off.
        }
    }

    private suspend fun port(type: String): Int? {
        val nsd = app.getSystemService(Context.NSD_SERVICE) as NsdManager
        val found = Channel<NsdServiceInfo>(Channel.UNLIMITED)
        val listener = object : NsdManager.DiscoveryListener {
            override fun onServiceFound(service: NsdServiceInfo) {
                found.trySend(service)
            }

            override fun onServiceLost(service: NsdServiceInfo) = Unit
            override fun onDiscoveryStarted(type: String) = Unit
            override fun onDiscoveryStopped(type: String) = Unit
            override fun onStopDiscoveryFailed(type: String, error: Int) = Unit
            override fun onStartDiscoveryFailed(type: String, error: Int) {
                found.close()
            }
        }
        nsd.discoverServices(type, NsdManager.PROTOCOL_DNS_SD, listener)
        try {
            return withTimeoutOrNull(DISCOVERY_TIMEOUT_MS) {
                // One at a time, as older versions of Android require.
                for (service in found) {
                    val resolved = nsd.resolve(service) ?: continue
                    if (withContext(Dispatchers.IO) { resolved.isHere() }) return@withTimeoutOrNull resolved.port
                }
                null
            }
        } finally {
            // Refused if the discovery never started.
            runCatching { nsd.stopServiceDiscovery(listener) }
        }
    }

    @Suppress("DEPRECATION")  // What replaces it needs Android 14.
    private suspend fun NsdManager.resolve(service: NsdServiceInfo): NsdServiceInfo? = suspendCancellableCoroutine { answer ->
        resolveService(service, object : NsdManager.ResolveListener {
            override fun onResolveFailed(service: NsdServiceInfo, error: Int) {
                if (answer.isActive) answer.resume(null)
            }

            override fun onServiceResolved(service: NsdServiceInfo) {
                if (answer.isActive) answer.resume(service)
            }
        })
    }

    /** Other phones announce themselves in the same way, and a port closed a moment ago can still be announced. */
    @Suppress("DEPRECATION")
    private fun NsdServiceInfo.isHere(): Boolean {
        val address = host ?: return false
        if (NetworkInterface.getByInetAddress(address) == null) return false
        return try {
            ServerSocket().use { it.bind(InetSocketAddress("127.0.0.1", port)) }
            false
        } catch (_: IOException) {
            true
        }
    }

    companion object {
        private const val ENABLED = "adb_wifi_enabled"
        private const val PAIRING = "_adb-tls-pairing._tcp"
        private const val CONNECTION = "_adb-tls-connect._tcp"
        private const val DISCOVERY_TIMEOUT_MS = 20_000L

        val supported get() = Build.VERSION.SDK_INT >= 30
    }
}
