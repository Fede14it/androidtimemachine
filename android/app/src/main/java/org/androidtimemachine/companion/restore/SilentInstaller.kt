package org.androidtimemachine.companion.restore

import android.content.Context
import android.os.Process
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import java.io.File
import java.io.IOException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
import org.androidtimemachine.companion.R
import org.androidtimemachine.companion.adb.AdbConnection
import org.androidtimemachine.companion.adb.NotPairedException
import org.androidtimemachine.companion.adb.Wireless
import org.androidtimemachine.companion.adb.WirelessOffException
import org.androidtimemachine.companion.backup.LongWorker

/** Installs through wireless debugging, where Android does not ask the person about each application. */
class SilentInstaller(private val connection: AdbConnection, private val user: Int) {
    /** [onBlock] can throw to stop. Nothing from the backup enters the commands: its names could contain anything. */
    fun install(files: List<File>, onBlock: () -> Unit = {}): InstallResult {
        // Without --user, Android would install also in the work profile and in Samsung's Secure Folder.
        val created = connection.run("cmd package install-create --user $user --install-reason $DEVICE_RESTORE -S ${files.sumOf { it.length() }}")
        val session = SESSION.find(created)?.groupValues?.get(1) ?: return result(created)
        var finished = false
        try {
            files.forEachIndexed { index, file ->
                val written = file.inputStream().use {
                    connection.run("cmd package install-write -S ${file.length()} $session $index.apk -", it) { onBlock() }
                }
                if (!written.startsWith("Success")) return result(written)
            }
            val committed = connection.run("cmd package install-commit $session")
            finished = true
            return result(committed)
        } finally {
            if (!finished) runCatching { connection.run("cmd package install-abandon $session") }
        }
    }

    companion object {
        private const val DEVICE_RESTORE = 2
        private val SESSION = Regex("""^Success.*\[(\d+)]""")

        fun result(answer: String): InstallResult {
            if (answer.startsWith("Success")) return InstallResult.Installed
            val reason = when {
                "VERSION_DOWNGRADE" in answer -> "è già installata una versione più recente"
                "UPDATE_INCOMPATIBLE" in answer -> "è già installata con un'altra firma"
                "INSUFFICIENT_STORAGE" in answer || "not enough space" in answer -> "spazio insufficiente"
                "NO_MATCHING_ABIS" in answer || "OLDER_SDK" in answer || "DEPRECATED_SDK_VERSION" in answer ||
                    "MISSING_SHARED_LIBRARY" in answer -> "non compatibile con questo telefono"
                "MISSING_SPLIT" in answer || "PARSE_FAILED" in answer || "INVALID_APK" in answer -> "pacchetto non valido o incompleto"
                "VERIFICATION" in answer || "USER_RESTRICTED" in answer -> "bloccata dal telefono"
                else -> "rifiutata da Android"
            }
            return InstallResult.Failed(if (answer.isBlank()) reason else "$reason (${answer.lines().first().take(300)})")
        }
    }
}

/** Installs all the applications that wait, also while the person does something else. */
class SilentInstallWorker(context: Context, parameters: WorkerParameters) : LongWorker(context, parameters) {
    override val notificationId = 7

    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val startedAt = System.currentTimeMillis()
        val confirmations = Confirmations(app)
        val installer = AppInstaller(app)
        val failed = mutableListOf<String>()
        var installed = 0
        val problem = try {
            showProgress(app.getString(R.string.wireless_connecting), force = true)
            val apps = confirmations.apps()
            Wireless(app).connect().use { connection ->
                app.preferences.wirelessUsed = true
                val silent = SilentInstaller(connection, Process.myUid() / USER_RANGE)
                apps.forEachIndexed { index, staged ->
                    val context = currentCoroutineContext()
                    context.ensureActive()
                    val label = installer.describe(staged).first
                    showProgress(app.getString(R.string.wireless_installing, index + 1, apps.size, label), force = true)
                    val result = confirmations.install(staged) {
                        val result = silent.install(it.files) { context.ensureActive() }
                        // Android said yes: the application has to be there.
                        if (result == InstallResult.Installed && installer.installedVersion(it.name) != it.version) {
                            InstallResult.Failed("Android la dà per installata, ma non c'è nella versione del backup")
                        } else {
                            result
                        }
                    }
                    if (result is InstallResult.Failed) failed += "$label: ${result.reason}" else installed++
                }
            }
            null
        } catch (error: CancellationException) {
            throw error
        } catch (_: NotPairedException) {
            app.getString(R.string.wireless_not_paired)
        } catch (_: WirelessOffException) {
            app.getString(R.string.wireless_not_found)
        } catch (error: IOException) {
            app.getString(R.string.wireless_lost, error.message ?: error.toString())
        }
        val counts = app.getString(R.string.wireless_done, installed, failed.size)
        val message = (listOfNotNull(problem, counts.takeIf { problem == null || installed + failed.size > 0 }) + failed).joinToString("\n")
        record(KIND, startedAt, problem == null && failed.isEmpty(), message)
        confirmations.send()
        Result.success()
    }

    companion object {
        const val WORK = "silent_install"
        const val KIND = "apps"
        /** Android numbers applications from a multiple of this for each user of the phone. */
        private const val USER_RANGE = 100_000

        fun start(context: Context) {
            WorkManager.getInstance(context).enqueueUniqueWork(WORK, ExistingWorkPolicy.KEEP, OneTimeWorkRequestBuilder<SilentInstallWorker>().build())
        }
    }
}
