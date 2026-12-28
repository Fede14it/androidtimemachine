package org.androidtimemachine.companion.restore

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageInstaller
import android.content.pm.PackageManager
import android.graphics.drawable.Drawable
import android.os.Build
import androidx.core.content.ContextCompat
import androidx.core.content.IntentCompat
import androidx.core.content.pm.PackageInfoCompat
import java.io.IOException
import kotlin.coroutines.resume
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext

sealed interface InstallResult {
    data object Installed : InstallResult

    /** The person answered no to Android's question. */
    data object Declined : InstallResult
    data class Failed(val reason: String) : InstallResult
}

/** Reinstalls applications through Android's own installer, which asks the person to confirm each one. */
class AppInstaller(private val context: Context) {
    private val packages = context.packageManager

    fun installedVersion(name: String): Long? = try {
        PackageInfoCompat.getLongVersionCode(packages.getPackageInfo(name, 0))
    } catch (_: PackageManager.NameNotFoundException) {
        null
    }

    /** Name and icon as the package itself gives them. */
    fun describe(app: StagedApp): Pair<String, Drawable?> {
        val file = app.files.run { find { it.name == "base.apk" } ?: firstOrNull() } ?: return app.name to null
        val info = packages.getPackageArchiveInfo(file.path, 0)?.applicationInfo ?: return app.name to null
        info.sourceDir = file.path
        info.publicSourceDir = file.path
        return runCatching { info.loadLabel(packages).toString() to info.loadIcon(packages) }.getOrDefault(app.name to null)
    }

    suspend fun install(app: StagedApp): InstallResult = withContext(Dispatchers.IO) {
        val installer = packages.packageInstaller
        // Left by a confirmation that never got an answer.
        for (session in installer.mySessions) runCatching { installer.abandonSession(session.sessionId) }
        val files = app.files
        val parameters = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL).apply {
            setAppPackageName(app.name)
            setSize(files.sumOf { it.length() })
            setInstallReason(PackageManager.INSTALL_REASON_DEVICE_RESTORE)
            if (Build.VERSION.SDK_INT >= 31) setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_REQUIRED)
        }
        var id: Int? = null
        try {
            id = installer.createSession(parameters)
            installer.openSession(id).use { session ->
                for (file in files) {
                    session.openWrite(file.name, 0, file.length()).use { output ->
                        file.inputStream().use { it.copyTo(output, 1024 * 1024) }
                        session.fsync(output)
                    }
                }
                commit(session, id)
            }
        } catch (error: IOException) {
            abandon(installer, id)
            InstallResult.Failed("spazio insufficiente o file non leggibile: ${error.message}")
        } catch (error: SecurityException) {
            abandon(installer, id)
            InstallResult.Failed("installazione non consentita: ${error.message}")
        }
    }

    private fun abandon(installer: PackageInstaller, id: Int?) {
        if (id != null) runCatching { installer.abandonSession(id) }
    }

    private suspend fun commit(session: PackageInstaller.Session, id: Int): InstallResult = suspendCancellableCoroutine { answer ->
        val action = "${context.packageName}.INSTALL_RESULT.$id"
        val receiver = object : BroadcastReceiver() {
            override fun onReceive(receiverContext: Context, intent: Intent) {
                val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)
                if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
                    val question = IntentCompat.getParcelableExtra(intent, Intent.EXTRA_INTENT, Intent::class.java)
                    if (question != null) context.startActivity(question.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                    return
                }
                context.unregisterReceiver(this)
                if (answer.isActive) answer.resume(result(status, intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE)))
            }
        }
        ContextCompat.registerReceiver(context, receiver, IntentFilter(action), ContextCompat.RECEIVER_NOT_EXPORTED)
        answer.invokeOnCancellation {
            runCatching { context.unregisterReceiver(receiver) }
            abandon(packages.packageInstaller, id)
        }
        // The system adds its answer to the intent, so it has to be mutable; it can only reach this app.
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0
        val reply = PendingIntent.getBroadcast(context, id, Intent(action).setPackage(context.packageName), flags)
        session.commit(reply.intentSender)
    }

    companion object {
        fun result(status: Int, message: String?): InstallResult {
            val reason = when (status) {
                PackageInstaller.STATUS_SUCCESS -> return InstallResult.Installed
                PackageInstaller.STATUS_FAILURE_ABORTED -> return InstallResult.Declined
                PackageInstaller.STATUS_FAILURE_BLOCKED -> "bloccata dal telefono"
                PackageInstaller.STATUS_FAILURE_CONFLICT -> "è già installata una versione più recente o con un'altra firma"
                PackageInstaller.STATUS_FAILURE_INCOMPATIBLE -> "non compatibile con questo telefono"
                PackageInstaller.STATUS_FAILURE_INVALID -> "pacchetto non valido o incompleto"
                PackageInstaller.STATUS_FAILURE_STORAGE -> "spazio insufficiente"
                else -> "rifiutata da Android"
            }
            return InstallResult.Failed(if (message.isNullOrBlank()) reason else "$reason ($message)")
        }
    }
}
