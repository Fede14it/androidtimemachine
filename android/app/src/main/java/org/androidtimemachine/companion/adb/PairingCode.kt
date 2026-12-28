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
import org.androidtimemachine.companion.CompanionApp
import org.androidtimemachine.companion.R
import org.androidtimemachine.companion.backup.LongWorker

/**
 * Android shows the pairing code in a dialog of the settings and forgets it when the person leaves the dialog. So the
 * code is asked for in a notification, which opens over it.
 */
object PairingCode {
    internal const val NOTIFICATION = 6
    internal const val CODE = "code"

    fun ask(context: Context) = show(context, context.getString(R.string.wireless_code_help), asking = true)

    internal fun show(context: Context, text: String, asking: Boolean) {
        val notification = notification(context, text)
        if (asking) {
            // Android writes the answer into the intent, so it has to be mutable; it can only reach this app.
            val flags = PendingIntent.FLAG_UPDATE_CURRENT or if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0
            val reply = PendingIntent.getBroadcast(context, NOTIFICATION, Intent(context, PairingCodeReceiver::class.java), flags)
            val field = RemoteInput.Builder(CODE).setLabel(context.getString(R.string.wireless_code_hint)).build()
            notification.addAction(NotificationCompat.Action.Builder(0, context.getString(R.string.wireless_code_write), reply).addRemoteInput(field).build())
        }
        try {
            NotificationManagerCompat.from(context).notify(NOTIFICATION, notification.build())
        } catch (_: SecurityException) {
            // Not allowed: the app says so before it opens the settings.
        }
    }

    internal fun notification(context: Context, text: String) = NotificationCompat.Builder(context, CompanionApp.CHANNEL_PAIRING)
        .setSmallIcon(R.drawable.ic_notification)
        .setContentTitle(context.getString(R.string.wireless_code_title))
        .setContentText(text)
        .setStyle(NotificationCompat.BigTextStyle().bigText(text))
        .setContentIntent(LongWorker.openApp(context))
        .setOnlyAlertOnce(true)
}

class PairingCodeReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val code = RemoteInput.getResultsFromIntent(intent)?.getCharSequence(PairingCode.CODE)?.filter { it.isDigit() }?.toString().orEmpty()
        if (code.length != 6) {
            PairingCode.show(context, context.getString(R.string.wireless_code_wrong), asking = true)
            return
        }
        PairingCode.show(context, context.getString(R.string.wireless_pairing), asking = false)
        val request = OneTimeWorkRequestBuilder<PairingWorker>()
            .setInputData(workDataOf(PairingCode.CODE to code))
            .setExpedited(OutOfQuotaPolicy.RUN_AS_NON_EXPEDITED_WORK_REQUEST)
            .build()
        WorkManager.getInstance(context).enqueueUniqueWork("pairing", ExistingWorkPolicy.REPLACE, request)
    }
}

/** Runs while the settings are on screen and this app is not. */
class PairingWorker(context: Context, parameters: WorkerParameters) : CoroutineWorker(context, parameters) {
    override suspend fun doWork(): Result {
        val app = applicationContext as CompanionApp
        val problem = try {
            Wireless(app).pair(inputData.getString(PairingCode.CODE).orEmpty())
            null
        } catch (_: WrongCodeException) {
            app.getString(R.string.wireless_code_refused)
        } catch (_: WirelessOffException) {
            app.getString(R.string.wireless_code_closed)
        } catch (error: IOException) {
            app.getString(R.string.wireless_pairing_failed, error.message ?: error.toString())
        }
        PairingCode.show(app, problem ?: app.getString(R.string.wireless_paired), asking = problem != null)
        return if (problem == null) Result.success() else Result.failure()
    }

    override suspend fun getForegroundInfo() = ForegroundInfo(
        PairingCode.NOTIFICATION, PairingCode.notification(applicationContext, applicationContext.getString(R.string.wireless_pairing)).build(),
    )
}
