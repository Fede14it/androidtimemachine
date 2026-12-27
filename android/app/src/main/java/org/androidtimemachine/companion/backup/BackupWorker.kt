package org.androidtimemachine.companion.backup

import android.app.Notification
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.text.format.Formatter
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.work.CoroutineWorker
import androidx.work.ForegroundInfo
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import java.io.IOException
import kotlinx.coroutines.CancellationException
import org.androidtimemachine.companion.CompanionApp
import org.androidtimemachine.companion.R
import org.androidtimemachine.companion.data.Run
import org.androidtimemachine.companion.net.NotAuthorizedException
import org.androidtimemachine.companion.net.Policy
import org.androidtimemachine.companion.ui.MainActivity
import retrofit2.HttpException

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
        NotificationCompat.Builder(applicationContext, CompanionApp.CHANNEL_WORK)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(applicationContext.getString(R.string.app_name))
            .setContentText(text)
            .setOngoing(true)
            .setContentIntent(openApp(applicationContext))
            .addAction(0, applicationContext.getString(R.string.cancel), WorkManager.getInstance(applicationContext).createCancelPendingIntent(id))
            .build()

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
        val startedAt = System.currentTimeMillis()
        val manual = inputData.getString(TRIGGER) == "manual"
        var policy = Policy()
        var engine: BackupEngine? = null
        return try {
            showProgress(app.getString(R.string.backup_running), force = true)
            policy = Schedule.synchronize(app).policy
            if (!manual && policy.allowedSsids.isNotEmpty() && app.wifiName() !in policy.allowedSsids) {
                throw NotNowException(R.string.wait_network)
            }
            val trigger = if (manual) "manual" else if (runAttemptCount > 0) "retry" else "scheduled"
            engine = BackupEngine(app, policy) { progress ->
                showProgress(
                    if (progress.archiving) app.getString(R.string.progress_archive, size(progress.sentBytes))
                    else if (progress.sentBytes == 0L) app.getString(R.string.progress_scan, progress.files)
                    else app.getString(R.string.progress_upload, size(progress.sentBytes), progress.files),
                )
            }
            val summary = engine.run(trigger)
            val message = if (summary.errors == 0) app.getString(R.string.result_ok, summary.files, size(summary.sentBytes))
            else app.getString(R.string.result_ok_errors, summary.files, size(summary.sentBytes), summary.errors)
            record(KIND, startedAt, true, message)
            Result.success()
        } catch (error: CancellationException) {
            throw error
        } catch (_: NotAuthorizedException) {
            record(KIND, startedAt, false, app.getString(R.string.revoked_title))
            Result.failure()
        } catch (error: Exception) {
            val message = when (error) {
                is NotNowException -> app.getString(error.reason)
                is HttpException if error.code() == 507 -> app.getString(R.string.server_full)
                is HttpException -> "HTTP ${error.code()}"
                is IOException -> app.getString(R.string.server_unreachable)
                else -> error.toString()
            }
            // Recorded once, not at every attempt of the same run.
            if (runAttemptCount == 0 || runAttemptCount >= policy.maxRetries) record(KIND, startedAt, false, message)
            // Android itself interrupts a long backup many times: only attempts that got nowhere count.
            if (runAttemptCount < policy.maxRetries || (engine?.sentBytes ?: 0) > 0) Result.retry() else Result.failure()
        }
    }

    private fun size(bytes: Long) = Formatter.formatShortFileSize(app, bytes)

    companion object {
        const val TRIGGER = "trigger"
        const val KIND = "backup"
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
