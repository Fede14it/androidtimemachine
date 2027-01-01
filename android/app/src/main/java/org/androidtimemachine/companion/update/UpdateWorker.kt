package org.androidtimemachine.companion.update

import android.content.Context
import android.util.Log
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkInfo
import androidx.work.WorkManager
import androidx.work.WorkQuery
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.withContext
import org.androidtimemachine.companion.BuildConfig
import org.androidtimemachine.companion.CompanionApp
import org.androidtimemachine.companion.R
import org.androidtimemachine.companion.backup.BackupRun
import org.androidtimemachine.companion.net.AppRelease
import org.androidtimemachine.companion.net.NotAuthorizedException
import org.androidtimemachine.companion.net.Policy
import org.androidtimemachine.companion.net.ServerClient
import org.androidtimemachine.companion.restore.InstallResult
import org.androidtimemachine.companion.restore.RestoreWorker
import org.androidtimemachine.companion.restore.SilentInstallWorker
import org.androidtimemachine.companion.sms.MessageImportWorker
import retrofit2.HttpException

/** Updates the app when nobody is using it, since Android closes it, and never in the middle of another operation. */
class UpdateWorker(context: Context, parameters: WorkerParameters) : CoroutineWorker(context, parameters) {
    private val app = context.applicationContext as CompanionApp

    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val release = ServerClient.json.decodeFromString<AppRelease>(inputData.getString(RELEASE) ?: return@withContext Result.failure())
        val asked = inputData.getBoolean(ASKED, false)
        if (release.versionCode <= BuildConfig.VERSION_CODE) return@withContext Result.success()
        val update = SelfUpdate(app)
        try {
            val file = update.download(release)
            update.check(file, release)
            if ((app.onScreen && !asked) || othersAtWork()) return@withContext later()
            // Held while Android replaces the app: a backup that started now would be cut short.
            val result = BackupRun.whileIdle {
                // Whatever happens, Android's questions and its refusals do not come back every hour.
                app.preferences.updateHeldUntil = System.currentTimeMillis() + HOLD_MS
                update.install(file)
            } ?: return@withContext later()
            if (result.value == InstallResult.Installed) app.preferences.updateHeldUntil = 0
            Result.success()
        } catch (error: CancellationException) {
            throw error
        } catch (error: UpdateRefusedException) {
            refuse(error.message)
        } catch (error: NotAuthorizedException) {
            Log.w(TAG, "not downloaded", error)
            Result.failure()
        } catch (error: HttpException) {
            Log.w(TAG, "not downloaded", error)
            Result.failure()  // The next contact with the server says what there is now.
        } catch (error: IOException) {
            Log.w(TAG, "tried again later", error)
            if (asked) app.preferences.updateError = app.getString(R.string.server_unreachable)
            later()
        } catch (error: SecurityException) {
            refuse(error.message)
        }
    }

    private fun refuse(reason: String?): Result {
        Log.w(TAG, "refused: $reason")
        app.preferences.updateError = reason
        app.preferences.updateHeldUntil = System.currentTimeMillis() + HOLD_MS
        return Result.failure()
    }

    /** A few close attempts, for a person who is about to put the phone down; then the hourly contact starts again. */
    private fun later() = if (runAttemptCount < 5) Result.retry() else Result.failure()

    private suspend fun othersAtWork() = WorkManager.getInstance(app)
        .getWorkInfosFlow(WorkQuery.fromUniqueWorkNames(RestoreWorker.WORK, SilentInstallWorker.WORK, MessageImportWorker.WORK))
        .first().any { it.state == WorkInfo.State.RUNNING }

    companion object {
        const val WORK = "app-update"
        private const val TAG = "UpdateWorker"
        private const val RELEASE = "release"
        private const val ASKED = "asked"
        private const val HOLD_MS = 24 * 60 * 60 * 1000L

        /** Called at every contact with the server. */
        fun offer(app: CompanionApp, release: AppRelease?, policy: Policy) {
            if (release == null || release.versionCode <= BuildConfig.VERSION_CODE) return
            if (System.currentTimeMillis() < app.preferences.updateHeldUntil) return
            enqueue(app, release, if (policy.wifiOnly) NetworkType.UNMETERED else NetworkType.CONNECTED, asked = false)
        }

        /** The person wants it now, on whatever network there is. */
        fun start(app: CompanionApp, release: AppRelease) {
            app.preferences.updateError = null
            enqueue(app, release, NetworkType.CONNECTED, asked = true)
        }

        private fun enqueue(app: CompanionApp, release: AppRelease, network: NetworkType, asked: Boolean) {
            val request = OneTimeWorkRequestBuilder<UpdateWorker>()
                .setConstraints(Constraints(requiredNetworkType = network))
                .setInputData(workDataOf(RELEASE to ServerClient.json.encodeToString(AppRelease.serializer(), release), ASKED to asked))
                .setBackoffCriteria(BackoffPolicy.LINEAR, 30, TimeUnit.SECONDS)
                .build()
            WorkManager.getInstance(app).enqueueUniqueWork(WORK, if (asked) ExistingWorkPolicy.REPLACE else ExistingWorkPolicy.KEEP, request)
        }
    }
}
