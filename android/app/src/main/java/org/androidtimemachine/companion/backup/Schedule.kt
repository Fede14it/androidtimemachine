package org.androidtimemachine.companion.backup

import android.content.Context
import android.os.Build
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.Operation
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkInfo
import androidx.work.WorkManager
import androidx.work.workDataOf
import java.time.Duration
import java.time.Instant
import java.time.LocalTime
import java.time.ZonedDateTime
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.flow.first
import org.androidtimemachine.companion.CompanionApp
import org.androidtimemachine.companion.net.HeartbeatRequest
import org.androidtimemachine.companion.net.HeartbeatResponse
import org.androidtimemachine.companion.net.Policy
import org.androidtimemachine.companion.net.ServerClient
import org.androidtimemachine.companion.update.UpdateWorker

/** Plans work with WorkManager. Times are wishes: Doze and the constraints decide the actual moment. */
object Schedule {
    const val MANUAL = "backup-manual"
    const val PERIODIC = "backup-periodic"
    private const val SYNC = "sync"

    /**
     * Returns null where Android runs it as a [BackupJobService], which may run for longer.
     *
     * Replaces an attempt that is waiting for its next retry; the app offers this only when nothing runs.
     */
    fun runNow(context: Context, wifiOnly: Boolean = false): Operation? {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE && BackupJobService.start(context, wifiOnly)) return null
        // The choice made in the dashboard holds here too: a first backup would use up a mobile data plan.
        val network = if (wifiOnly) NetworkType.UNMETERED else NetworkType.CONNECTED
        val request = OneTimeWorkRequestBuilder<BackupWorker>()
            .addTag(MANUAL)
            .setConstraints(Constraints(requiredNetworkType = network))
            .setInputData(workDataOf(BackupWorker.TRIGGER to "manual"))
            .setBackoffCriteria(BackoffPolicy.LINEAR, 1, TimeUnit.MINUTES)
            .build()
        return WorkManager.getInstance(context).enqueueUniqueWork(MANUAL, ExistingWorkPolicy.REPLACE, request)
    }

    fun apply(context: Context, policy: Policy) {
        val manager = WorkManager.getInstance(context)
        val sync = PeriodicWorkRequestBuilder<SyncWorker>(1, TimeUnit.HOURS)
            .setConstraints(Constraints(requiredNetworkType = NetworkType.CONNECTED))
            .build()
        manager.enqueueUniquePeriodicWork(SYNC, ExistingPeriodicWorkPolicy.KEEP, sync)
        if (!policy.enabled) {
            manager.cancelUniqueWork(PERIODIC)
            return
        }
        val constraints = Constraints.Builder()
            .setRequiredNetworkType(if (policy.wifiOnly) NetworkType.UNMETERED else NetworkType.CONNECTED)
            .setRequiresCharging(policy.chargingOnly)
            .build()
        val request = PeriodicWorkRequestBuilder<BackupWorker>(policy.intervalHours.toLong(), TimeUnit.HOURS)
            .setConstraints(constraints)
            .setInputData(workDataOf(BackupWorker.TRIGGER to "scheduled"))
            .setInitialDelay(initialDelay(policy, ZonedDateTime.now()))
            // Not exponential: a long backup is interrupted many times, and the wait would grow to hours.
            .setBackoffCriteria(BackoffPolicy.LINEAR, 10, TimeUnit.MINUTES)
            .build()
        manager.enqueueUniquePeriodicWork(PERIODIC, ExistingPeriodicWorkPolicy.UPDATE, request)
    }

    /** Stops the backup asked for by the person. */
    fun cancelNow(context: Context) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) BackupJobService.cancel(context)
        WorkManager.getInstance(context).cancelUniqueWork(MANUAL)
    }

    fun cancelAll(context: Context) {
        cancelNow(context)
        WorkManager.getInstance(context).run {
            cancelUniqueWork(PERIODIC)
            cancelUniqueWork(SYNC)
            cancelUniqueWork(UpdateWorker.WORK)
        }
    }

    /** The preferred hour only makes sense when backups are at least a day apart. */
    fun initialDelay(policy: Policy, now: ZonedDateTime): Duration {
        val hour = policy.preferredHour
        if (hour == null || policy.intervalHours < 24) return Duration.ZERO
        val today = now.with(LocalTime.of(hour, 0))
        return Duration.between(now, if (today.isAfter(now)) today else today.plusDays(1))
    }

    suspend fun nextRun(context: Context): Instant? =
        WorkManager.getInstance(context).getWorkInfosForUniqueWorkFlow(PERIODIC).first()
            .firstOrNull { it.state == WorkInfo.State.ENQUEUED }
            ?.nextScheduleTimeMillis?.takeIf { it in 1 until Long.MAX_VALUE }?.let(Instant::ofEpochMilli)

    /** Tell the server how the phone is and adopt the settings chosen in the dashboard. */
    suspend fun synchronize(app: CompanionApp): HeartbeatResponse {
        val request = HeartbeatRequest(app.deviceInfo(), nextRun(app)?.toString())
        val answer = app.server.call { auth -> heartbeat(auth, request) }
        val policy = ServerClient.json.encodeToString(Policy.serializer(), answer.policy)
        if (policy != app.preferences.policyJson) {
            app.preferences.policyJson = policy
            apply(app, answer.policy)
        }
        UpdateWorker.offer(app, answer.appRelease, answer.policy)
        return answer
    }
}
