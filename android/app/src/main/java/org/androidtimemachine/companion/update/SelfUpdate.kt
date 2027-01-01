package org.androidtimemachine.companion.update

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInfo
import android.content.pm.PackageInstaller
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.IntentCompat
import androidx.core.content.pm.PackageInfoCompat
import java.io.File
import java.io.IOException
import java.security.MessageDigest
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull
import org.androidtimemachine.companion.BuildConfig
import org.androidtimemachine.companion.CompanionApp
import org.androidtimemachine.companion.R
import org.androidtimemachine.companion.alert
import org.androidtimemachine.companion.backup.BackupEngine
import org.androidtimemachine.companion.data.Run
import org.androidtimemachine.companion.net.AppRelease
import org.androidtimemachine.companion.restore.AppInstaller
import org.androidtimemachine.companion.restore.InstallResult

class UpdateRefusedException(message: String) : Exception(message)

/** Replaces this app with the release that the server offers. Android checks that both have the same signature. */
class SelfUpdate(private val app: CompanionApp) {
    private val folder = File(app.noBackupFilesDir, "update")

    /** The verified package, downloaded only if it is not here yet. */
    suspend fun download(release: AppRelease): File {
        val ready = File(folder, "${release.sha256}.apk")
        if (ready.length() == release.size && sha256(ready) == release.sha256) return ready
        folder.mkdirs()
        folder.listFiles().orEmpty().forEach { it.delete() }
        val partial = File(folder, "download.part")
        val received = app.server.call { appPackage() }.use { body ->
            partial.outputStream().use { output -> copy(body.byteStream(), release.size, output::write) }
        }
        // Also when a newer one took its place in the meantime: the next contact names that one.
        if (received != release.sha256) throw IOException("the package is not the one announced")
        if (!partial.renameTo(ready)) throw IOException("cannot write the package")
        return ready
    }

    /** Refuses what Android would refuse, and what it would accept but should not take the place of this app. */
    fun check(file: File, release: AppRelease) {
        val found = app.packageManager.getPackageArchiveInfo(file.path, PackageManager.GET_META_DATA)
            ?: throw UpdateRefusedException(app.getString(R.string.update_invalid))
        // Not FLAG_DEBUGGABLE: Android 15 leaves the flags of a package that is not installed at 0.
        val test = found.applicationInfo?.metaData?.getString(KIND) != "published"
        problem(app.packageName, BuildConfig.DEBUG, found, test, release)?.let { throw UpdateRefusedException(app.getString(it)) }
    }

    /**
     * Hands the package to Android, which from version 12 asks nothing. Returns what is known after a while, or
     * null if nothing is: a successful update closes this process before it can tell.
     */
    suspend fun install(file: File): InstallResult? {
        val installer = app.packageManager.packageInstaller
        // Earlier questions about the same update. Those about the applications of a backup stay.
        installer.mySessions.filter { it.appPackageName == app.packageName }.forEach { runCatching { installer.abandonSession(it.sessionId) } }
        val parameters = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL).apply {
            setAppPackageName(app.packageName)
            setSize(file.length())
            if (Build.VERSION.SDK_INT >= 31) setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
        }
        val answer = CompletableDeferred<InstallResult?>()
        waiting = answer
        val id = installer.createSession(parameters)
        try {
            installer.openSession(id).use { session ->
                session.openWrite("base.apk", 0, file.length()).use { output ->
                    file.inputStream().use { it.copyTo(output, 1024 * 1024) }
                    session.fsync(output)
                }
                // The system adds its answer to the intent, so it has to be mutable; it can only reach this app.
                val flags = PendingIntent.FLAG_UPDATE_CURRENT or if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0
                session.commit(PendingIntent.getBroadcast(app, id, Intent(app, UpdateReceiver::class.java), flags).intentSender)
            }
        } catch (error: Exception) {
            runCatching { installer.abandonSession(id) }
            throw error
        }
        return withTimeoutOrNull(ANSWER_MS) { answer.await() }
    }

    fun clear() {
        folder.deleteRecursively()
    }

    private suspend fun sha256(file: File) = file.inputStream().use { copy(it, Long.MAX_VALUE) { _, _, _ -> } }

    private suspend fun copy(input: java.io.InputStream, limit: Long, write: (ByteArray, Int, Int) -> Unit): String {
        val digest = MessageDigest.getInstance("SHA-256")
        val buffer = ByteArray(256 * 1024)
        var total = 0L
        while (true) {
            currentCoroutineContext().ensureActive()
            val count = input.read(buffer)
            if (count < 0) return BackupEngine.hex(digest.digest())
            total += count
            if (total > limit) throw IOException("the package is larger than announced")
            digest.update(buffer, 0, count)
            write(buffer, 0, count)
        }
    }

    companion object {
        const val ALERT = 8
        private const val KIND = "org.androidtimemachine.companion.KIND"
        private const val ANSWER_MS = 60_000L

        /** Set while [install] waits. The answer finds nobody if Android gives it after the process was started again. */
        @Volatile
        internal var waiting: CompletableDeferred<InstallResult?>? = null

        /** A test version and a published one do not replace each other: they accept different servers. */
        fun problem(packageName: String, test: Boolean, found: PackageInfo, foundTest: Boolean, release: AppRelease): Int? = when {
            found.packageName != packageName -> R.string.update_invalid
            PackageInfoCompat.getLongVersionCode(found) != release.versionCode -> R.string.update_invalid
            foundTest != test -> R.string.update_other_kind
            else -> null
        }
    }
}

/** Android's answer to an installation, and the first moment of the new version. */
class UpdateReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val app = context.applicationContext as CompanionApp
        if (intent.action == Intent.ACTION_MY_PACKAGE_REPLACED) return replaced(app)
        val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)
        if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
            val question = IntentCompat.getParcelableExtra(intent, Intent.EXTRA_INTENT, Intent::class.java) ?: return
            question.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            if (app.onScreen) {
                app.startActivity(question)
            } else {
                val open = PendingIntent.getActivity(app, SelfUpdate.ALERT, question, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
                app.alert(SelfUpdate.ALERT, app.getString(R.string.update_title), app.getString(R.string.update_confirm), open)
            }
            SelfUpdate.waiting?.complete(null)
            return
        }
        val result = AppInstaller.result(status, intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE))
        if (result is InstallResult.Failed) app.preferences.updateError = result.reason
        SelfUpdate.waiting?.complete(result)
    }

    private fun replaced(app: CompanionApp) {
        app.preferences.updateError = null
        app.preferences.updateHeldUntil = 0
        NotificationManagerCompat.from(app).cancel(SelfUpdate.ALERT)
        val pending = goAsync()
        CoroutineScope(Dispatchers.IO).launch {
            try {
                SelfUpdate(app).clear()
                val now = System.currentTimeMillis()
                val message = app.getString(R.string.update_done, BuildConfig.VERSION_NAME)
                app.database.runs().add(Run(kind = "update", startedAt = now, finishedAt = now, success = true, message = message))
            } finally {
                pending.finish()
            }
        }
    }
}
