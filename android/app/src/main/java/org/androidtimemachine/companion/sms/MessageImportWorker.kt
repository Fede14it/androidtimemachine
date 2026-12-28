package org.androidtimemachine.companion.sms

import android.content.ContentValues
import android.content.Context
import android.provider.Telephony
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.Operation
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import java.io.File
import java.io.IOException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
import kotlinx.serialization.ExperimentalSerializationApi
import kotlinx.serialization.json.decodeFromStream
import org.androidtimemachine.companion.R
import org.androidtimemachine.companion.backup.LongWorker
import org.androidtimemachine.companion.net.RestoreItems
import org.androidtimemachine.companion.net.RestoredMessages
import org.androidtimemachine.companion.net.ServerClient
import org.androidtimemachine.companion.restore.Confirmations

/** Writes the SMS of a backup while the app is, for these minutes only, the default one for messages. */
class MessageImportWorker(context: Context, parameters: WorkerParameters) : LongWorker(context, parameters) {
    override val notificationId = 4

    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val restoreId = inputData.getString(ID) ?: return@withContext Result.failure()
        val startedAt = System.currentTimeMillis()
        val file = app.staging.messages(restoreId)
        try {
            // Without the file, a previous attempt finished: losing the role can stop the app.
            if (file != null) {
                val outcome = try {
                    import(file)
                } catch (error: IllegalArgumentException) {
                    failed("il file dei messaggi non è leggibile: ${error.message}")
                } catch (error: IOException) {
                    failed("il file dei messaggi non è leggibile: ${error.message}")
                } catch (error: SecurityException) {
                    failed("Android non ha permesso la scrittura: ${error.message}")
                }
                app.staging.record(restoreId, RestoreItems(messages = outcome))
                val success = outcome.state == "imported"
                if (success) file.delete()
                record(
                    KIND, startedAt, success,
                    if (success) app.getString(R.string.sms_imported, outcome.imported, outcome.alreadyPresent, outcome.leftOut)
                    else app.getString(R.string.sms_failed, outcome.detail),
                )
            }
        } finally {
            // Also when it is cancelled: messages that arrive now belong to the person's own app.
            withContext(NonCancellable) { TemporarySmsApp.release(app) }
        }
        Confirmations(app).send()
        Result.success()
    }

    private fun failed(detail: String) = RestoredMessages("failed", detail = detail.take(1000))

    @OptIn(ExperimentalSerializationApi::class)
    private suspend fun import(file: File): RestoredMessages {
        if (!TemporarySmsApp.isDefault(app)) return failed("l'app non è quella predefinita per i messaggi")
        val exported = file.inputStream().buffered().use { ServerClient.json.decodeFromStream<ExportedMessages>(it) }.messages
        val plan = MessagePlan.of(exported, present())
        val threads = HashMap<String, Long>()
        var written = 0
        showProgress(app.getString(R.string.sms_importing, 0, plan.toImport.size), force = true)
        for (batch in plan.toImport.chunked(BATCH)) {
            currentCoroutineContext().ensureActive()
            val rows = batch.map { message ->
                val address = message.address!!
                ContentValues().apply {
                    put(Telephony.Sms.ADDRESS, address)
                    put(Telephony.Sms.THREAD_ID, threads.getOrPut(address) { Telephony.Threads.getOrCreateThreadId(app, address) })
                    put(Telephony.Sms.DATE, message.dateMs)
                    put(Telephony.Sms.TYPE, message.smsType)
                    put(Telephony.Sms.BODY, message.body.orEmpty())
                    put(Telephony.Sms.READ, if (message.read) 1 else 0)
                    put(Telephony.Sms.SEEN, 1)
                }
            }
            app.contentResolver.bulkInsert(Telephony.Sms.CONTENT_URI, rows.toTypedArray())
            written += batch.size
            showProgress(app.getString(R.string.sms_importing, written, plan.toImport.size))
        }
        // Android pretends to accept rows from an app without the role, so only reading them back counts.
        val missing = MessagePlan.of(exported, present()).toImport.size
        val imported = plan.toImport.size - missing
        return RestoredMessages(
            state = if (missing == 0) "imported" else "failed",
            imported = imported, alreadyPresent = plan.alreadyPresent, leftOut = plan.leftOut,
            detail = if (missing == 0) "" else "$missing messaggi non accettati da Android",
        )
    }

    private fun present(): List<MessageKey> {
        val columns = arrayOf(Telephony.Sms.ADDRESS, Telephony.Sms.DATE, Telephony.Sms.TYPE, Telephony.Sms.BODY)
        return app.contentResolver.query(Telephony.Sms.CONTENT_URI, columns, null, null, null)?.use { row ->
            buildList { while (row.moveToNext()) add(MessageKey.of(row.getString(0).orEmpty(), row.getLong(1), row.getInt(2), row.getString(3))) }
        }.orEmpty()
    }

    companion object {
        const val ID = "restore_id"
        const val KIND = "messages"
        const val WORK = "messages"
        private const val BATCH = 200

        fun start(context: Context, restoreId: String): Operation {
            val request = OneTimeWorkRequestBuilder<MessageImportWorker>().setInputData(workDataOf(ID to restoreId)).build()
            return WorkManager.getInstance(context).enqueueUniqueWork(WORK, ExistingWorkPolicy.KEEP, request)
        }
    }
}
