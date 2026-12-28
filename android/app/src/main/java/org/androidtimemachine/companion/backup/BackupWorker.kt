package org.androidtimemachine.companion.backup

import android.app.Notification
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.work.CoroutineWorker
import androidx.work.ForegroundInfo
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import kotlinx.coroutines.CancellationException
import org.androidtimemachine.companion.CompanionApp
import org.androidtimemachine.companion.R
import org.androidtimemachine.companion.data.Run
import org.androidtimemachine.companion.ui.MainActivity

/** Shared by long operations: a foreground service if Android allows one, plain background work if not. */
abstract class LongWorker(context: Context, parameters: WorkerParameters) : CoroutineWorker(context, parameters) {
    protected val app get() = applicationContext as CompanionApp
    protected abstract val notificationId: Int
    private var lastUpdate = 0L

    protected suspend fun showProgress(text: String, force: Boolean = false) {
        val now = System.currentTimeMillis()
        if (!force && now - lastUpdate < 1000) return
        lastUpdate = now
        setProgress(workDataOf(PROGRESS to text))
        try {
            setForeground(ForegroundInfo(notificationId, notification(text), ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC))
        } catch (_: IllegalStateException) {
            // Started in the background without the battery exemption, or the daily quota is used up.
            // The work goes on within WorkManager's limit, and the next run resumes the uploads.
        }
    }

    private fun notification(text: String): Notification =
        progressNotification(applicationContext, text, WorkManager.getInstance(applicationContext).createCancelPendingIntent(id))

    protected suspend fun record(kind: String, startedAt: Long, success: Boolean, message: String) =
        app.database.runs().add(
            Run(kind = kind, startedAt = startedAt, finishedAt = System.currentTimeMillis(), success = success, message = message),
        )

    companion object {
        const val PROGRESS = "progress"

        fun openApp(context: Context): PendingIntent = PendingIntent.getActivity(
            context, 0, Intent(context, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE,
        )
    }
}

class BackupWorker(context: Context, parameters: WorkerParameters) : LongWorker(context, parameters) {
    override val notificationId = 1

    override suspend fun doWork(): Result {
        val manual = inputData.getString(TRIGGER) == "manual"
        return when (BackupRun(app, ::showProgress).execute(manual, runAttemptCount)) {
            BackupRun.Outcome.DONE -> Result.success()
            BackupRun.Outcome.RETRY -> Result.retry()
            BackupRun.Outcome.GIVE_UP -> Result.failure()
        }
    }

    companion object {
        const val TRIGGER = "trigger"
    }
}

/** Hourly contact with the server: state, settings and restores waiting for this phone. */
class SyncWorker(context: Context, parameters: WorkerParameters) : CoroutineWorker(context, parameters) {
    override suspend fun doWork(): Result {
        val app = applicationContext as CompanionApp
        if (!app.server.isPaired) return Result.success()
        return try {
            if (Schedule.synchronize(app).restores.isNotEmpty()) notifyRestore()
            Result.success()
        } catch (error: CancellationException) {
            throw error
        } catch (_: Exception) {
            Result.success()  // It runs again in an hour.
        }
    }

    private fun notifyRestore() {
        val notification = NotificationCompat.Builder(applicationContext, CompanionApp.CHANNEL_ALERTS)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(applicationContext.getString(R.string.app_name))
            .setContentText(applicationContext.getString(R.string.restore_ready))
            .setContentIntent(LongWorker.openApp(applicationContext))
            .setAutoCancel(true)
            .build()
        try {
            NotificationManagerCompat.from(applicationContext).notify(3, notification)
        } catch (_: SecurityException) {
            // Notifications are not allowed; the app shows the restore when it is opened.
        }
    }
}
