package org.androidtimemachine.companion.adb

import android.annotation.SuppressLint
import android.content.Context
import android.database.ContentObserver
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import java.io.IOException
import java.net.InetSocketAddress
import java.net.NetworkInterface
import java.net.ServerSocket
import kotlin.coroutines.resume
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.flow.distinctUntilChangedBy
import kotlinx.coroutines.flow.firstOrNull
import kotlinx.coroutines.flow.flow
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

    /** A new number every time the person changes one of these settings, also beside this app on a split screen. */
    fun changes(): Flow<Long> = callbackFlow {
        val observer = object : ContentObserver(Handler(Looper.getMainLooper())) {
            override fun onChange(selfChange: Boolean) {
                trySend(System.nanoTime())
            }
        }
        for (setting in listOf(ENABLED, Settings.Global.DEVELOPMENT_SETTINGS_ENABLED)) {
            app.contentResolver.registerContentObserver(Settings.Global.getUriFor(setting), false, observer)
        }
        awaitClose { app.contentResolver.unregisterContentObserver(observer) }
    }

    /** [secret] is the code on the screen, or the password of a QR code. */
    suspend fun pair(secret: String, announced: Int? = null) {
        val port = announced ?: port(PAIRING) ?: throw WirelessOffException()
        withContext(Dispatchers.IO) {
            val identity = app.preferences.adbKey?.let(AdbIdentity::decode)
                ?: AdbIdentity.create().also { app.preferences.adbKey = it.encoded }
            AdbPairing.pair(port, secret, identity)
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

    class Announced(val name: String, val port: Int)

    /** Every time this phone gets ready to be paired: it shows a code, or has read a QR code, whose name it takes. */
    fun pairings(): Flow<Announced> = announced(PAIRING).distinctUntilChangedBy { it.port }

    private suspend fun port(type: String): Int? = withTimeoutOrNull(DISCOVERY_TIMEOUT_MS) { announced(type).firstOrNull()?.port }

    /** What this phone announces for [type]. It ends only if Android refuses the search. */
    private fun announced(type: String): Flow<Announced> = flow {
        val nsd = client()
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
            // One at a time, as older versions of Android require.
            for (service in found) {
                val resolved = resolve(service) ?: continue
                if (withContext(Dispatchers.IO) { resolved.isHere() }) emit(Announced(service.serviceName, resolved.port))
            }
        } finally {
            // Refused if the discovery never started.
            runCatching { nsd.stopServiceDiscovery(listener) }
        }
    }

    /** Null also for a phone that has left the network: it can still be announced, and Android waits for it forever. */
    private suspend fun resolve(service: NsdServiceInfo): NsdServiceInfo? {
        var answered = false
        val resolved = withTimeoutOrNull(RESOLUTION_TIMEOUT_MS) { client().resolve(service).also { answered = true } }
        // Until then the same client is refused any other question, and older versions of Android cannot take one back.
        if (!answered) client = null
        return resolved
    }

    /** Android keeps one for each context. */
    private fun client(): NsdManager = client
        ?: (app.createConfigurationContext(app.resources.configuration).getSystemService(Context.NSD_SERVICE) as NsdManager).also { client = it }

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
        private const val RESOLUTION_TIMEOUT_MS = 4_000L

        @Volatile private var client: NsdManager? = null

        val supported get() = Build.VERSION.SDK_INT >= 30
    }
}
