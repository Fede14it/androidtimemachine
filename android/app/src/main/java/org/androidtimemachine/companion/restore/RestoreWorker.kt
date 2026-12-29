package org.androidtimemachine.companion.restore

import android.content.Context
import android.media.MediaScannerConnection
import android.os.Environment
import android.os.StatFs
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.Operation
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import java.io.File
import java.io.IOException
import java.io.InputStream
import java.security.MessageDigest
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
import org.androidtimemachine.companion.R
import org.androidtimemachine.companion.alert
import org.androidtimemachine.companion.backup.BackupEngine
import org.androidtimemachine.companion.backup.LongWorker
import org.androidtimemachine.companion.net.ClientError
import org.androidtimemachine.companion.net.RestoreFile
import org.androidtimemachine.companion.net.RestoreReport
import org.androidtimemachine.companion.net.RestoredApp
import org.androidtimemachine.companion.net.RestoredMessages
import retrofit2.HttpException

/** Writes the files chosen in the dashboard, after the person confirmed on the phone. */
class RestoreWorker(context: Context, parameters: WorkerParameters) : LongWorker(context, parameters) {
    override val notificationId = 2
    private val storage = Environment.getExternalStorageDirectory()
    private val target = RestoreTarget(storage)
    private val installer = AppInstaller(context)

    private enum class Outcome { RESTORED, SKIPPED }

    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val restoreId = inputData.getString(ID) ?: return@withContext Result.failure()
        val startedAt = System.currentTimeMillis()
        try {
            val plan = app.server.call { auth -> restorePlan(auth, restoreId) }
            app.staging.dropUnfinished(except = restoreId)
            val present = mutableSetOf<String>()
            val files = plan.files.filter { file ->
                val (name, version) = appOf(file.path) ?: return@filter true
                val installed = (installer.installedVersion(name) ?: -1) >= version
                if (installed) present += name
                !installed
            }
            val (inPlace, toInstall) = plan.playApps.partition { installer.installedVersion(it.name) != null }
            val missing = files.filter { destination(restoreId, it.path)?.length() != it.size }.sumOf { it.size }
            // Android copies an application before it installs it.
            val copy = files.groupBy { appOf(it.path)?.first }.filterKeys { it != null }.values.maxOfOrNull { app -> app.sumOf { it.size } } ?: 0
            if (StatFs(storage.path).availableBytes < missing + copy + SPACE_MARGIN) {
                record(KIND, startedAt, false, app.getString(R.string.restore_no_space))
                return@withContext Result.failure()
            }
            val chats = WhatsAppChats.makeRoom(target, files, plan.conflictPolicy, ::sha256)
            var restored = 0
            var skipped = 0
            val failed = mutableListOf<ClientError>()
            files.forEachIndexed { index, file ->
                currentCoroutineContext().ensureActive()
                showProgress(app.getString(R.string.restore_running, index + 1, files.size), force = index == 0)
                try {
                    when (chats[WhatsAppChats.folderOf(file.path)]) {
                        WhatsAppChats.Room.KEPT -> {
                            skipped++
                            return@forEachIndexed
                        }
                        WhatsAppChats.Room.BLOCKED -> throw FileRejectedException("impossibile spostare la copia di WhatsApp già presente")
                        else -> Unit
                    }
                    val staged = Staging.handles(file.path)
                    val outcome = restore(restoreId, file, if (staged) "overwrite" else plan.conflictPolicy)
                    // Applications and messages are not restored yet: the person has to confirm them.
                    if (!staged) if (outcome == Outcome.RESTORED) restored++ else skipped++
                } catch (error: HttpException) {
                    if (error.code() < 500) throw error  // Cancelled in the dashboard, or not allowed any more.
                    failed += ClientError(file.path, "copia sul server non leggibile")
                } catch (error: FileRejectedException) {
                    failed += ClientError(file.path, error.message.orEmpty())
                }
            }
            val broken = failed.mapNotNull { appOf(it.path)?.first }.toSet()
            for (file in files) if (appOf(file.path)?.first in broken) destination(restoreId, file.path)?.delete()
            if (toInstall.isNotEmpty()) app.staging.keepStoreApps(restoreId, toInstall)
            app.staging.publish(restoreId)
            val missed = failed.mapNotNull { WhatsAppChats.folderOf(it.path) }.toSet()
            val complete = files.map { it.path }.filter { path ->
                WhatsAppChats.folderOf(path)?.let { chats[it] == WhatsAppChats.Room.READY && it !in missed } == true
            }
            val reopened = WhatsAppChats.packagesOf(complete)
            if (reopened.isNotEmpty()) app.preferences.restoredChats += reopened
            val apps = present.map { RestoredApp(it, "already_installed") } +
                files.mapNotNull { appOf(it.path)?.first }.distinct()
                    .map { if (it in broken) RestoredApp(it, "failed", "pacchetto non ricevuto") else RestoredApp(it, "waiting") } +
                inPlace.map { RestoredApp(it.name, "already_installed", source = PlayStore.SOURCE) } +
                toInstall.map { RestoredApp(it.name, "waiting", source = PlayStore.SOURCE) }
            val messages = files.find { it.path == Staging.MESSAGES }?.let { file ->
                if (failed.any { it.path == file.path }) RestoredMessages("failed", detail = "file non ricevuto") else RestoredMessages("waiting")
            }
            val report = RestoreReport(restored, skipped, failed.take(5000), apps, messages)
            app.server.call { auth ->
                val answer = restoreReport(auth, restoreId, report)
                if (!answer.isSuccessful) throw HttpException(answer)
            }
            val waiting = apps.any { it.state == "waiting" } || messages?.state == "waiting" || reopened.isNotEmpty()
            val counts = app.getString(R.string.restore_done, restored, skipped, failed.size)
            record(KIND, startedAt, failed.isEmpty(), if (waiting) "$counts. ${app.getString(R.string.restore_confirm)}" else counts)
            if (waiting) {
                app.alert(ALERT_CONFIRM, app.getString(R.string.app_name), app.getString(R.string.restore_confirm))
            }
            Result.success()
        } catch (error: CancellationException) {
            throw error
        } catch (error: IOException) {
            // Files already written are recognized by their hash, so a retry continues from here.
            if (runAttemptCount < MAX_ATTEMPTS) Result.retry() else fail(startedAt, app.getString(R.string.server_unreachable))
        } catch (error: Exception) {
            fail(startedAt, if (error is HttpException) "HTTP ${error.code()}" else error.toString())
        }
    }

    private suspend fun fail(startedAt: Long, message: String): Result {
        record(KIND, startedAt, false, message)
        return Result.failure()
    }

    private class FileRejectedException(message: String) : Exception(message)

    private suspend fun restore(restoreId: String, file: RestoreFile, conflictPolicy: String): Outcome {
        val staged = Staging.handles(file.path)
        var destination = destination(restoreId, file.path) ?: throw FileRejectedException("percorso non valido")
        if (destination.exists()) {
            if (destination.isFile && destination.length() == file.size && sha256(destination) == file.sha256) return Outcome.SKIPPED
            when (conflictPolicy) {
                "overwrite" -> if (!destination.isFile) throw FileRejectedException("esiste una cartella con lo stesso nome")
                "rename" -> destination = target.freeName(destination)
                else -> return Outcome.SKIPPED
            }
        }
        destination.parentFile?.mkdirs()
        val temporary = try {
            File.createTempFile(".atm-", ".part", destination.parentFile)
        } catch (error: IOException) {
            throw FileRejectedException("cartella non scrivibile: ${error.message}")
        }
        try {
            val received = app.server.call { auth -> restoreFile(auth, restoreId, file.id) }.use { body ->
                copy(body.byteStream(), temporary)
            }
            if (received != file.sha256) throw FileRejectedException("il contenuto ricevuto non corrisponde all'originale")
            temporary.setLastModified(file.modifiedMs)
            // The existing file is replaced only now, when the new one is complete and verified.
            if (!temporary.renameTo(destination)) throw FileRejectedException("impossibile scrivere il file")
        } finally {
            temporary.delete()
        }
        if (!staged) MediaScannerConnection.scanFile(app, arrayOf(destination.path), null, null)
        return Outcome.RESTORED
    }

    private fun destination(restoreId: String, path: String): File? =
        if (Staging.handles(path)) app.staging.fileFor(restoreId, path) else target.fileFor(path)

    /** Package and version from a path such as apks/org.example/12/base.apk. */
    private fun appOf(path: String): Pair<String, Long>? {
        val parts = path.split('/')
        if (parts.size != 4 || parts[0] != "apks") return null
        return parts[2].toLongOrNull()?.let { parts[1] to it }
    }

    private suspend fun copy(input: InputStream, output: File): String = output.outputStream().use { stream ->
        val digest = MessageDigest.getInstance("SHA-256")
        val buffer = ByteArray(256 * 1024)
        while (true) {
            currentCoroutineContext().ensureActive()
            val count = input.read(buffer)
            if (count < 0) break
            digest.update(buffer, 0, count)
            stream.write(buffer, 0, count)
        }
        BackupEngine.hex(digest.digest())
    }

    private fun sha256(file: File): String = file.inputStream().use { input ->
        val digest = MessageDigest.getInstance("SHA-256")
        val buffer = ByteArray(256 * 1024)
        while (true) {
            val count = input.read(buffer)
            if (count < 0) break
            digest.update(buffer, 0, count)
        }
        BackupEngine.hex(digest.digest())
    }

    companion object {
        const val ID = "restore_id"
        const val KIND = "restore"
        const val WORK = "restore"
        const val ALERT_CONFIRM = 5
        private const val MAX_ATTEMPTS = 5
        private const val SPACE_MARGIN = 200L * 1024 * 1024

        fun start(context: Context, restoreId: String): Operation {
            val request = OneTimeWorkRequestBuilder<RestoreWorker>().setInputData(workDataOf(ID to restoreId)).build()
            return WorkManager.getInstance(context).enqueueUniqueWork(WORK, ExistingWorkPolicy.REPLACE, request)
        }
    }
}
