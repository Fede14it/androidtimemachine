package org.androidtimemachine.companion.adb

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.app.RemoteInput
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.ForegroundInfo
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.OutOfQuotaPolicy
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import java.io.IOException
import java.security.SecureRandom
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.firstOrNull
import kotlinx.coroutines.withTimeoutOrNull
import org.androidtimemachine.companion.CompanionApp
import org.androidtimemachine.companion.R
import org.androidtimemachine.companion.backup.LongWorker
import org.androidtimemachine.companion.net.PairingOffer
import retrofit2.HttpException

/**
 * Android shows the pairing code in a dialog of the settings and forgets it when the person leaves the dialog, even
 * only to look at the recent apps. So it can be written without leaving it: in a notification that appears over it, or in
 * this app beside the settings on a split screen. A QR code needs no dialog, but another screen that shows it.
 */
object PairingCode {
    internal const val NOTIFICATION = 6
    internal const val CODE = "code"
    internal const val SERVICE = "service"
    internal const val PASSWORD = "password"
    private const val WATCH = "pairing-watch"

    private val lastMessage = MutableStateFlow<String?>(null)

    /** What became of the last attempt, for who looks at the app instead of the notification. */
    val message: StateFlow<String?> = lastMessage

    fun clearMessage() {
        lastMessage.value = null
    }

    fun ask(context: Context) {
        clearMessage()
        show(context, context.getString(R.string.wireless_code_help), asking = true)
        watch(context)
    }

    /** From now on the notification comes back in front whenever a code appears, and [offer] is accepted once read. */
    internal fun watch(context: Context, offer: PairingOffer? = null) {
        val request = OneTimeWorkRequestBuilder<PairingWatcher>()
            .setInputData(workDataOf(SERVICE to offer?.service, PASSWORD to offer?.password))
            .build()
        WorkManager.getInstance(context).enqueueUniqueWork(WATCH, ExistingWorkPolicy.REPLACE, request)
    }

    /** Lets the server's dashboard show a QR code, and waits for this phone to read it. */
    suspend fun offer(app: CompanionApp) {
        val offer = PairingOffer("atm-${random(8)}", random(24))
        app.server.call { auth ->
            val answer = offerPairing(auth, offer)
            if (!answer.isSuccessful) throw HttpException(answer)
        }
        watch(app, offer)
        lastMessage.value = app.getString(R.string.wireless_qr_ready)
    }

    private fun random(length: Int): String {
        val characters = ('a'..'z') + ('A'..'Z') + ('0'..'9')
        val source = SecureRandom()
        return String(CharArray(length) { characters[source.nextInt(characters.size)] })
    }

    fun submit(context: Context, code: String) {
        WorkManager.getInstance(context).cancelUniqueWork(WATCH)
        if (code.length != 6) {
            report(context, context.getString(R.string.wireless_code_wrong), asking = true)
            watch(context)
            return
        }
        report(context, context.getString(R.string.wireless_pairing), asking = false)
        val request = OneTimeWorkRequestBuilder<PairingWorker>()
            .setInputData(workDataOf(CODE to code))
            .setExpedited(OutOfQuotaPolicy.RUN_AS_NON_EXPEDITED_WORK_REQUEST)
            .build()
        WorkManager.getInstance(context).enqueueUniqueWork("pairing", ExistingWorkPolicy.REPLACE, request)
    }

    /** Pairs and tells the person how it went. Returns whether it worked. */
    internal suspend fun attempt(app: CompanionApp, refused: Int, pair: suspend (Wireless) -> Unit): Boolean {
        val problem = try {
            pair(Wireless(app))
            null
        } catch (_: WrongCodeException) {
            app.getString(refused)
        } catch (_: WirelessOffException) {
            app.getString(R.string.wireless_code_closed)
        } catch (error: IOException) {
            app.getString(R.string.wireless_pairing_failed, error.message ?: error.toString())
        }
        report(app, problem ?: app.getString(R.string.wireless_paired), asking = problem != null)
        return problem == null
    }

    private fun report(context: Context, text: String, asking: Boolean) {
        lastMessage.value = text
        show(context, text, asking)
    }

    internal fun show(context: Context, text: String, asking: Boolean, inFront: Boolean = false) {
        val notification = notification(context, text).setOnlyAlertOnce(!inFront)
        if (asking) {
            // A touch must not open this app: Android would close the dialog with the code.
            notification.setContentIntent(null)
            // Android writes the answer into the intent, so it has to be mutable; it can only reach this app.
            val flags = PendingIntent.FLAG_UPDATE_CURRENT or if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0
            val reply = PendingIntent.getBroadcast(context, NOTIFICATION, Intent(context, PairingCodeReceiver::class.java), flags)
            val field = RemoteInput.Builder(CODE).setLabel(context.getString(R.string.wireless_code_hint)).build()
            notification.addAction(NotificationCompat.Action.Builder(0, context.getString(R.string.wireless_code_write), reply).addRemoteInput(field).build())
        }
        try {
            NotificationManagerCompat.from(context).notify(NOTIFICATION, notification.build())
        } catch (_: SecurityException) {
            // Not allowed: the code can still be written in the app, on a split screen.
        }
    }

    internal fun notification(context: Context, text: String) = NotificationCompat.Builder(context, CompanionApp.CHANNEL_PAIRING)
        .setSmallIcon(R.drawable.ic_notification)
        .setContentTitle(context.getString(R.string.wireless_code_title))
        .setContentText(text)
        .setStyle(NotificationCompat.BigTextStyle().bigText(text))
        .setContentIntent(LongWorker.openApp(context))
}

class PairingCodeReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val answer = RemoteInput.getResultsFromIntent(intent)?.getCharSequence(PairingCode.CODE)
        PairingCode.submit(context, answer?.filter { it.isDigit() }?.toString().orEmpty())
    }
}

/** Waits for a code while the settings are on screen, for about as long as Android lets a background job run. */
class PairingWatcher(context: Context, parameters: WorkerParameters) : CoroutineWorker(context, parameters) {
    override suspend fun doWork(): Result {
        val app = applicationContext as CompanionApp
        val password = inputData.getString(PairingCode.PASSWORD)
        withTimeoutOrNull(WATCH_MS) {
            Wireless(app).pairings().firstOrNull { announced ->
                if (password != null && announced.name == inputData.getString(PairingCode.SERVICE)) {
                    val paired = PairingCode.attempt(app, R.string.wireless_qr_refused) { it.pair(password, announced.port) }
                    // Not needed any more, and it would expire by itself in a few minutes.
                    if (paired) runCatching { app.server.call { auth -> withdrawPairing(auth) } }
                    paired
                } else {
                    PairingCode.show(app, app.getString(R.string.wireless_code_shown), asking = true, inFront = true)
                    false
                }
            }
        }
        return Result.success()
    }

    private companion object {
        const val WATCH_MS = 9 * 60_000L
    }
}

/** Runs while the settings are on screen and this app is not. */
class PairingWorker(context: Context, parameters: WorkerParameters) : CoroutineWorker(context, parameters) {
    override suspend fun doWork(): Result {
        val app = applicationContext as CompanionApp
        val code = inputData.getString(PairingCode.CODE).orEmpty()
        if (PairingCode.attempt(app, R.string.wireless_code_refused) { it.pair(code) }) return Result.success()
        PairingCode.watch(app)
        return Result.failure()
    }

    override suspend fun getForegroundInfo() = ForegroundInfo(
        PairingCode.NOTIFICATION, PairingCode.notification(applicationContext, applicationContext.getString(R.string.wireless_pairing)).build(),
    )
}
