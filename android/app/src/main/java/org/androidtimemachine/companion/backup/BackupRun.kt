package org.androidtimemachine.companion.backup

import android.app.Notification
import android.app.PendingIntent
import android.content.Context
import android.text.format.Formatter
import androidx.core.app.NotificationCompat
import java.io.IOException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.withTimeoutOrNull
import org.androidtimemachine.companion.CompanionApp
import org.androidtimemachine.companion.R
import org.androidtimemachine.companion.data.Run
import org.androidtimemachine.companion.net.NotAuthorizedException
import org.androidtimemachine.companion.net.Policy
import retrofit2.HttpException

/** One attempt at a backup, whoever asked Android to run it. */
class BackupRun(private val app: CompanionApp, private val show: suspend (text: String, force: Boolean) -> Unit) {
    enum class Outcome { DONE, RETRY, GIVE_UP }

    /** [attempt] counts the failures in a row, from 0. */
    suspend fun execute(manual: Boolean, attempt: Int): Outcome {
        // The server gives up the open backup of a phone when it starts another one: two would undo each other.
        // One that Android has just stopped needs a moment to end.
        val free = running.tryLock() || manual && withTimeoutOrNull(STOPPING_MS) { running.lock() } != null
        if (!free) return if (manual) Outcome.RETRY else Outcome.DONE
        try {
            return attempt(manual, attempt)
        } finally {
            running.unlock()
        }
    }

    private suspend fun attempt(manual: Boolean, attempt: Int): Outcome {
        val startedAt = System.currentTimeMillis()
        var policy = Policy()
        var engine: BackupEngine? = null
        return try {
            show(app.getString(R.string.backup_running), true)
            policy = Schedule.synchronize(app).policy
            if (!manual && policy.allowedSsids.isNotEmpty() && app.wifiName() !in policy.allowedSsids) {
                throw NotNowException(R.string.wait_network)
            }
            val trigger = if (manual) "manual" else if (attempt > 0) "retry" else "scheduled"
            engine = BackupEngine(app, policy) { progress ->
                show(
                    if (progress.archiving) app.getString(R.string.progress_archive, size(progress.sentBytes))
                    else if (progress.sentBytes == 0L) app.getString(R.string.progress_scan, progress.files)
                    else app.getString(R.string.progress_upload, size(progress.sentBytes), progress.files),
                    false,
                )
            }
            val summary = engine.run(trigger)
            val message = if (summary.errors == 0) app.getString(R.string.result_ok, summary.files, size(summary.sentBytes))
            else app.getString(R.string.result_ok_errors, summary.files, size(summary.sentBytes), summary.errors)
            record(startedAt, true, message)
            Outcome.DONE
        } catch (error: CancellationException) {
            throw error
        } catch (_: NotAuthorizedException) {
            record(startedAt, false, app.getString(R.string.revoked_title))
            Outcome.GIVE_UP
        } catch (error: Exception) {
            val message = when (error) {
                is NotNowException -> app.getString(error.reason)
                is HttpException if error.code() == 507 -> app.getString(R.string.server_full)
                is HttpException -> "HTTP ${error.code()}"
                is IOException -> app.getString(R.string.server_unreachable)
                else -> error.toString()
            }
            // Recorded once, not at every attempt of the same run.
            if (attempt == 0 || attempt >= policy.maxRetries) record(startedAt, false, message)
            // Android itself interrupts a long backup many times: only attempts that got nowhere count.
            if (attempt < policy.maxRetries || (engine?.sentBytes ?: 0) > 0) Outcome.RETRY else Outcome.GIVE_UP
        }
    }

    private fun size(bytes: Long) = Formatter.formatShortFileSize(app, bytes)

    private suspend fun record(startedAt: Long, success: Boolean, message: String) = app.database.runs().add(
        Run(kind = KIND, startedAt = startedAt, finishedAt = System.currentTimeMillis(), success = success, message = message),
    )

    /** What [whileIdle] ran and returned. */
    class Ran<T>(val value: T)

    companion object {
        const val KIND = "backup"

        /** Runs [block] while no backup can start, or returns null if one is running. */
        suspend fun <T> whileIdle(block: suspend () -> T): Ran<T>? {
            if (!running.tryLock()) return null
            try {
                return Ran(block())
            } finally {
                running.unlock()
            }
        }

        private const val STOPPING_MS = 30_000L
        private val running = Mutex()
    }
}

/** What the person sees while a long operation goes on, with the button that stops it. */
fun progressNotification(context: Context, text: String, cancel: PendingIntent): Notification =
    NotificationCompat.Builder(context, CompanionApp.CHANNEL_WORK)
        .setSmallIcon(R.drawable.ic_notification)
        .setContentTitle(context.getString(R.string.app_name))
        .setContentText(text)
        .setOngoing(true)
        .setContentIntent(LongWorker.openApp(context))
        .addAction(0, context.getString(R.string.cancel), cancel)
        .build()
