package org.androidtimemachine.companion.backup

import android.app.PendingIntent
import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.os.Build
import android.util.Log
import androidx.annotation.RequiresApi
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import org.androidtimemachine.companion.CompanionApp
import org.androidtimemachine.companion.R

/**
 * The backup asked for by the person, as a user-initiated data transfer.
 *
 * Android 15 stops a data sync service after 6 hours a day, too few for the first backup of a full phone. This
 * kind of job may run for 12 hours at a time, but exists only from Android 14 and only the open app can ask for it.
 */
@RequiresApi(Build.VERSION_CODES.UPSIDE_DOWN_CAKE)
class BackupJobService : JobService() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private var work: Job? = null
    private var lastUpdate = 0L

    override fun onStartJob(parameters: JobParameters): Boolean {
        val app = applicationContext as CompanionApp
        notify(parameters, getString(R.string.backup_running))
        work = scope.launch {
            val outcome = try {
                BackupRun(app) { text, force -> update(parameters, text, force) }
                    .execute(manual = true, attempt = app.preferences.failedAttempts)
            } catch (error: CancellationException) {
                throw error  // onStopJob has already answered for this job.
            } catch (error: Exception) {
                Log.e(TAG, "backup failed", error)
                BackupRun.Outcome.GIVE_UP
            }
            val again = outcome == BackupRun.Outcome.RETRY
            app.preferences.failedAttempts = if (again) app.preferences.failedAttempts + 1 else 0
            mutableProgress.value = if (again) getString(R.string.progress_waiting) else null
            jobFinished(parameters, again)
        }
        return true
    }

    /** Called when Android needs the job to stop, and when the person cancels it. */
    override fun onStopJob(parameters: JobParameters): Boolean {
        work?.cancel()
        val cancelled = parameters.stopReason == JobParameters.STOP_REASON_CANCELLED_BY_APP ||
            parameters.stopReason == JobParameters.STOP_REASON_USER
        // Asking again for a backup cancels this job too, but leaves a new one in its place.
        val waiting = !cancelled || scheduler(this).getPendingJob(JOB_ID) != null
        mutableProgress.value = if (waiting) getString(R.string.progress_waiting) else null
        return !cancelled
    }

    /** Nothing to do: requests do not name a network, and the failed ones are repeated. */
    override fun onNetworkChanged(parameters: JobParameters) = Unit

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }

    private fun update(parameters: JobParameters, text: String, force: Boolean) {
        val now = System.currentTimeMillis()
        if (!force && now - lastUpdate < 1000) return
        lastUpdate = now
        notify(parameters, text)
    }

    private fun notify(parameters: JobParameters, text: String) {
        mutableProgress.value = text
        val cancel = PendingIntent.getBroadcast(
            this, 0, Intent(this, CancelBackupReceiver::class.java), PendingIntent.FLAG_IMMUTABLE,
        )
        setNotification(parameters, NOTIFICATION, progressNotification(this, text, cancel), JOB_END_NOTIFICATION_POLICY_REMOVE)
    }

    companion object {
        private const val TAG = "BackupJob"
        private const val JOB_ID = 2_000_000_001  // WorkManager counts its own from 0.
        private const val NOTIFICATION = 4
        private val mutableProgress = MutableStateFlow<String?>(null)

        /** Null when no such backup is running or waiting. */
        val progress: StateFlow<String?> = mutableProgress.asStateFlow()

        /** Returns false if Android refuses, for example because the app is not on the screen. */
        fun start(context: Context, wifiOnly: Boolean): Boolean {
            val network = NetworkRequest.Builder()
                // Not NET_CAPABILITY_VALIDATED: the server may be on a Wi-Fi that does not reach the Internet.
                .addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
                .removeCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN)  // Excluded by default.
                .apply { if (wifiOnly) addCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED) }
                .build()
            val job = JobInfo.Builder(JOB_ID, ComponentName(context, BackupJobService::class.java))
                .setUserInitiated(true)
                .setRequiredNetwork(network)
                .setPersisted(true)
                .build()
            (context.applicationContext as CompanionApp).preferences.failedAttempts = 0
            val accepted = try {
                scheduler(context).schedule(job) == JobScheduler.RESULT_SUCCESS
            } catch (error: SecurityException) {
                Log.w(TAG, "not allowed now", error)
                false
            }
            if (accepted) mutableProgress.value = context.getString(R.string.progress_waiting)
            return accepted
        }

        fun cancel(context: Context) {
            scheduler(context).cancel(JOB_ID)
            mutableProgress.value = null
        }

        /** After the app was closed: a job may be waiting for the network or for its next attempt. */
        fun restoreProgress(context: Context) {
            if (mutableProgress.value == null && scheduler(context).getPendingJob(JOB_ID) != null) {
                mutableProgress.value = context.getString(R.string.progress_waiting)
            }
        }

        private fun scheduler(context: Context) = context.getSystemService(JobScheduler::class.java)
    }
}

/** The button in the notification. */
class CancelBackupReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) = Schedule.cancelNow(context)
}
