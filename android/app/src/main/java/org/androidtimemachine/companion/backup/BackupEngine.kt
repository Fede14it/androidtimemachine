package org.androidtimemachine.companion.backup

import android.content.Context
import android.net.Uri
import android.os.Environment
import androidx.documentfile.provider.DocumentFile
import java.io.File
import java.io.FileNotFoundException
import java.io.IOException
import java.io.InputStream
import java.security.MessageDigest
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicLong
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import org.androidtimemachine.companion.CompanionApp
import org.androidtimemachine.companion.R
import org.androidtimemachine.companion.data.FileHash
import org.androidtimemachine.companion.net.BackupState
import org.androidtimemachine.companion.net.CategoryState
import org.androidtimemachine.companion.net.ClientError
import org.androidtimemachine.companion.net.CommitRequest
import org.androidtimemachine.companion.net.EntriesRequest
import org.androidtimemachine.companion.net.FileEntry
import org.androidtimemachine.companion.net.Policy
import org.androidtimemachine.companion.net.StartRequest
import org.androidtimemachine.companion.net.Upload
import org.androidtimemachine.companion.net.UploadPlan
import retrofit2.HttpException

/** The backup cannot run now, for a reason that will pass. */
class NotNowException(val reason: Int) : Exception()

/** Something to back up, wherever it comes from. */
private class Source(
    val path: String,
    val category: Category,
    val size: Long,
    val modifiedMs: Long,
    val open: () -> InputStream,
)

/**
 * Sends a complete picture of the phone: every file is announced, but only content that the server does
 * not have is uploaded. An interrupted run is simply repeated, and finds what it had already sent.
 *
 * A large amount of new content travels in steps. Each one is archived as a partial backup, then the picture
 * starts again from the first file: what is already archived costs only its announcement.
 */
class BackupEngine(private val app: CompanionApp, private val policy: Policy, private val report: suspend (Progress) -> Unit) {
    data class Progress(val files: Int, val sentBytes: Long, val archiving: Boolean = false)
    data class Summary(val files: Int, val sentBytes: Long, val errors: Int)

    private val context: Context get() = app
    private val hashes = app.database.hashes()
    private val errors = Errors()
    private val startedAt = System.currentTimeMillis()
    private val files = AtomicInteger()
    private val sent = AtomicLong()
    private var waitingBytes = 0L
    private var checkpointBytes = Long.MAX_VALUE

    /** Also read after a failure: a run that made progress deserves another one. */
    val sentBytes: Long get() = sent.get()

    suspend fun run(trigger: String): Summary = withContext(Dispatchers.IO) {
        val exports = File(context.cacheDir, "exports")
        try {
            while (!step(trigger, exports)) Unit
            hashes.purge(startedAt)
            Summary(files.get(), sentBytes, errors.size)
        } finally {
            exports.deleteRecursively()
        }
    }

    /** Returns true when the whole phone has been sent, false if there is more after this step. */
    private suspend fun step(trigger: String, exports: File): Boolean {
        exports.deleteRecursively()
        errors.clear()
        files.set(0)
        waitingBytes = 0
        val states = categories()
        val active = states.filter { it.included }.mapNotNull { Category.of(it.category) }.toSet()
        val backup = try {
            persistently { app.server.call { auth -> start(auth, StartRequest(trigger, states)) } }
        } catch (error: HttpException) {
            throw if (error.code() == 409) NotNowException(R.string.wait_server) else error
        }
        val chunkBytes = if (policy.maxUploadKbps == null) minOf(backup.maxChunkBytes, CHUNK_BYTES) else SLOW_CHUNK_BYTES

        checkpointBytes = backup.checkpointBytes
        val complete = coroutineScope {
            // The next files are read while the previous ones travel, so that the network never waits for the disk.
            val batches = Channel<Map<String, Pair<Source, FileEntry>>>(capacity = 1)
            val reading = launch {
                for (batch in batches(sources(active, exports))) batches.send(hash(batch))
                batches.close()
            }
            for (batch in batches) {
                checkBattery()
                val all = send(backup.backupId, batch, chunkBytes)
                report(Progress(files.get(), sentBytes))
                if (!all) {
                    reading.cancel()
                    return@coroutineScope false
                }
            }
            true
        }
        commit(backup.backupId, CommitRequest(files.get(), errors.first(MAX_ERRORS), partial = !complete))
        if (!complete) awaitArchived(backup.backupId)
        return complete
    }

    private suspend fun commit(backupId: String, request: CommitRequest) {
        try {
            persistently {
                app.server.call { auth ->
                    val answer = commit(auth, backupId, request)
                    if (!answer.isSuccessful) throw HttpException(answer)
                }
            }
        } catch (error: HttpException) {
            // Refused as already done, if the answer to an earlier attempt was lost.
            if (error.code() != 409 || state(backupId).status !in COMMITTED) throw error
        }
    }

    private suspend fun state(backupId: String): BackupState = persistently { app.server.call { auth -> backup(auth, backupId) } }

    private suspend fun awaitArchived(backupId: String) {
        while (true) {
            report(Progress(files.get(), sentBytes, archiving = true))
            val state = state(backupId)
            if (state.status == "published") return
            if (state.status == "failed") throw IOException(state.error)
            delay(ARCHIVE_POLL_MS)
        }
    }

    private fun categories(): List<CategoryState> = Category.entries.filter { it.key in policy.categories }.map { category ->
        val missing = when {
            category.folders.isNotEmpty() && !context.hasAllFilesAccess() -> R.string.reason_no_file_access
            category == Category.CUSTOM && app.preferences.folders.isEmpty() -> R.string.reason_no_folders
            !context.isGranted(category.permissions) -> R.string.reason_no_permission
            else -> null
        }
        CategoryState(category.key, missing == null, missing?.let(context::getString))
    }

    // --- what to send --------------------------------------------------------------------------------

    private fun sources(active: Set<Category>, exports: File): Sequence<Source> = sequence {
        val exclusions = Exclusions(policy)
        val shared = SharedStorage(Environment.getExternalStorageDirectory(), active, exclusions)
        yieldAll(shared.files { errors += ClientError("storage/$it", "cartella non leggibile") }.map { found ->
            source("storage/${found.relativePath}", found.category, found.file)
        })
        if (Category.CUSTOM in active) {
            for (tree in app.preferences.folders) yieldAll(documents(Uri.parse(tree), exclusions))
        }
        val exporters = Exporters(context, exports)
        for (category in active) {
            val exported = try {
                exporters.export(category)
            } catch (error: Exception) {
                errors += ClientError("data/${category.key}", error.message ?: error.javaClass.simpleName)
                emptyList()
            }
            yieldAll(exported.asSequence().map { source(it.path, category, it.file) })
        }
        if (Category.APKS in active) yieldAll(Exporters.installedApks(context).map { source(it.path, Category.APKS, it.file) })
    }

    private fun source(path: String, category: Category, file: File) =
        Source(path, category, file.length(), file.lastModified().coerceAtLeast(0), file::inputStream)

    private fun documents(tree: Uri, exclusions: Exclusions): Sequence<Source> = sequence {
        val root = DocumentFile.fromTreeUri(context, tree)
        val name = root?.name
        if (root == null || name == null || !root.canRead()) {
            errors += ClientError("external/${tree.lastPathSegment}", "cartella non più accessibile")
            return@sequence
        }
        yieldAll(walk(root, name, exclusions))
    }

    private fun walk(folder: DocumentFile, path: String, exclusions: Exclusions): Sequence<Source> = sequence {
        for (child in folder.listFiles()) {
            val childPath = "$path/${child.name ?: continue}"
            if (child.isDirectory) {
                if (!exclusions.skipsFolder(childPath)) yieldAll(walk(child, childPath, exclusions))
            } else if (child.isFile && !exclusions.skipsFile(childPath, child.length())) {
                yield(
                    Source("external/$childPath", Category.CUSTOM, child.length(), child.lastModified().coerceAtLeast(0)) {
                        context.contentResolver.openInputStream(child.uri) ?: throw FileNotFoundException(childPath)
                    },
                )
            }
        }
    }

    /** Limited in bytes too: the first of many large videos should not wait until all of them have been read. */
    private fun batches(sources: Sequence<Source>): Sequence<List<Source>> = sequence {
        var batch = mutableListOf<Source>()
        for (source in sources) {
            batch += source
            if (batch.size >= BATCH || batch.sumOf { it.size } >= BATCH_BYTES) {
                yield(batch)
                batch = mutableListOf()
            }
        }
        if (batch.isNotEmpty()) yield(batch)
    }

    // --- sending -------------------------------------------------------------------------------------

    private suspend fun hash(batch: List<Source>): Map<String, Pair<Source, FileEntry>> {
        val entries = LinkedHashMap<String, Pair<Source, FileEntry>>()
        for (source in batch) {
            currentCoroutineContext().ensureActive()
            if (!isValidPath(source.path)) {
                errors += ClientError(source.path, "nome non supportato")
                continue
            }
            hashOrReport(source)?.let { entries[source.path] = source to it }
        }
        return entries
    }

    /** Returns false if it stopped because the server has to archive what it received. */
    private suspend fun send(backupId: String, entries: Map<String, Pair<Source, FileEntry>>, chunkBytes: Int): Boolean {
        if (entries.isEmpty()) return true
        files.addAndGet(entries.size)
        val bySha = entries.values.associateBy { it.second.sha256 }
        val plan = announce(backupId, entries.values.map { it.second })
        waitingBytes += plan.waitingBytes
        // Small files spend most of their time waiting for the answer. A bandwidth limit holds for one at a time.
        val slots = Semaphore(if (policy.maxUploadKbps == null) PARALLEL_UPLOADS else 1)
        return coroutineScope {
            for (item in plan.uploads) {
                slots.acquire()
                // Between two files, so that one larger than a whole step still goes through.
                if (waitingBytes >= checkpointBytes) return@coroutineScope false
                val (source, entry) = bySha.getValue(item.sha256)
                waitingBytes += entry.size
                launch {
                    uploadOrReport(backupId, source, entry, item, chunkBytes, attempt = 0)
                    slots.release()  // Not after a failure: it cancels the others too.
                }
            }
            true
        }
    }

    private suspend fun announce(backupId: String, entries: List<FileEntry>): UploadPlan =
        persistently { app.server.call { auth -> announce(auth, backupId, EntriesRequest(entries)) } }

    /** A short loss of the network should not cost a new reading of the whole phone. */
    private suspend fun <T> persistently(request: suspend () -> T): T {
        for (wait in RETRY_WAITS_MS) {
            try {
                return request()
            } catch (_: IOException) {
                delay(wait)
            }
        }
        return request()
    }

    /** A file that changes while it is read is read again, then given up on and reported. */
    private suspend fun uploadOrReport(
        backupId: String, source: Source, entry: FileEntry, item: Upload, chunkBytes: Int, attempt: Int,
    ) {
        val changed = try {
            upload(backupId, source, entry, item.offset, chunkBytes)
        } catch (error: HttpException) {
            if (error.code() != 422) throw error
            true
        }
        if (!changed) return
        hashes.touch(source.path, 0)
        val again = if (attempt < 2) hashOrReport(source, useCache = false) else null
        if (again == null) {
            errors.addOnce(ClientError(source.path, "il file cambia durante la lettura"))
            files.decrementAndGet()
            return
        }
        announce(backupId, listOf(again)).uploads.firstOrNull()?.let {
            uploadOrReport(backupId, source, again, it, chunkBytes, attempt + 1)
        }
    }

    /** Returns true if the file no longer has the announced content. */
    private suspend fun upload(backupId: String, source: Source, entry: FileEntry, from: Long, chunkBytes: Int): Boolean {
        var offset = from
        var input = openAt(source, offset) ?: return true
        try {
            val buffer = ByteArray((entry.size - offset).coerceIn(1, chunkBytes.toLong()).toInt())
            while (true) {
                currentCoroutineContext().ensureActive()
                val length = readUpTo(input, buffer) ?: return true
                if (length == 0 && offset < entry.size) return true  // The file has become shorter.
                val started = System.nanoTime()
                val body = buffer.toRequestBody(BINARY, 0, length)
                val checksum = hex(MessageDigest.getInstance("SHA-256").apply { update(buffer, 0, length) }.digest())
                val result = try {
                    persistently { app.server.call { auth -> upload(auth, backupId, entry.sha256, offset, checksum, body) } }
                } catch (error: HttpException) {
                    if (error.code() != 409) throw error
                    // An earlier answer was lost: ask again from where the server really is.
                    val current = announce(backupId, listOf(entry)).uploads.firstOrNull() ?: return false
                    if (current.offset == offset) throw error
                    offset = current.offset
                    input.close()
                    input = openAt(source, offset) ?: return true
                    continue
                }
                sent.addAndGet(length.toLong())
                report(Progress(files.get(), sentBytes))
                if (result.complete) return false
                offset = result.offset
                throttle(length, started)
            }
        } finally {
            input.close()
        }
    }

    private fun openAt(source: Source, offset: Long): InputStream? = try {
        source.open().also { input ->
            var left = offset
            while (left > 0) {
                val skipped = input.skip(left)
                if (skipped <= 0) throw IOException("file più corto del previsto")
                left -= skipped
            }
        }
    } catch (_: IOException) {
        null
    }

    private fun readUpTo(input: InputStream, buffer: ByteArray): Int? = try {
        var length = 0
        while (length < buffer.size) {
            val count = input.read(buffer, length, buffer.size - length)
            if (count < 0) break
            length += count
        }
        length
    } catch (_: IOException) {
        null
    }

    private suspend fun throttle(bytes: Int, startedNs: Long) {
        val limit = policy.maxUploadKbps ?: return
        val due = bytes * 8L / limit  // kbit/s, so the result is in milliseconds.
        val spent = (System.nanoTime() - startedNs) / 1_000_000
        if (due > spent) delay(due - spent)
    }

    private fun checkBattery() {
        val percent = context.batteryPercent() ?: return
        if (percent < policy.minBatteryPercent && !context.isCharging()) throw NotNowException(R.string.wait_battery)
    }

    // --- hashing -------------------------------------------------------------------------------------

    private suspend fun hashOrReport(source: Source, useCache: Boolean = true): FileEntry? {
        val known = if (useCache) hashes.find(source.path) else null
        if (known != null && known.size == source.size && known.modifiedMs == source.modifiedMs) {
            hashes.touch(source.path, startedAt)
            return FileEntry(source.path, source.category.key, known.sha256, source.size, source.modifiedMs)
        }
        val (sha256, size) = try {
            digest(source)
        } catch (error: IOException) {
            errors += ClientError(source.path, error.message?.take(MAX_MESSAGE) ?: "file non leggibile")
            return null
        } catch (error: SecurityException) {
            errors += ClientError(source.path, "accesso negato")
            return null
        }
        // If the size differs the file is changing: do not remember a hash that may already be old.
        if (size == source.size) hashes.put(FileHash(source.path, size, source.modifiedMs, sha256, startedAt))
        return FileEntry(source.path, source.category.key, sha256, size, source.modifiedMs)
    }

    private suspend fun digest(source: Source): Pair<String, Long> {
        val digest = MessageDigest.getInstance("SHA-256")
        val buffer = ByteArray(256 * 1024)
        var size = 0L
        source.open().use { input ->
            while (true) {
                currentCoroutineContext().ensureActive()
                val count = input.read(buffer)
                if (count < 0) break
                digest.update(buffer, 0, count)
                size += count
            }
        }
        return hex(digest.digest()) to size
    }

    /** Files are uploaded together, and each of them may fail. */
    private class Errors {
        private val list = mutableListOf<ClientError>()
        val size: Int get() = synchronized(list) { list.size }

        operator fun plusAssign(error: ClientError) = synchronized(list) { list += error }
        fun addOnce(error: ClientError) = synchronized(list) { if (list.none { it.path == error.path }) list += error }
        fun first(count: Int): List<ClientError> = synchronized(list) { list.take(count) }
        fun clear() = synchronized(list) { list.clear() }
    }

    companion object {
        private const val BATCH = 200
        private const val BATCH_BYTES = 256L * 1024 * 1024
        private const val PARALLEL_UPLOADS = 4
        private const val CHUNK_BYTES = 8 * 1024 * 1024
        private const val SLOW_CHUNK_BYTES = 256 * 1024
        private const val ARCHIVE_POLL_MS = 5_000L
        private val COMMITTED = setOf("queued", "processing", "published")
        private val RETRY_WAITS_MS = listOf(1_000L, 5_000L, 15_000L, 30_000L)
        private const val MAX_ERRORS = 5000
        private const val MAX_MESSAGE = 200
        private val BINARY = "application/octet-stream".toMediaType()

        fun hex(bytes: ByteArray) = bytes.joinToString("") { "%02x".format(it) }

        /** The same rules as the server, so that one odd name does not fail a whole batch. */
        fun isValidPath(path: String): Boolean = path.toByteArray().size <= 4000 && path.split('/').all { part ->
            part.isNotEmpty() && part != "." && part != ".." && part.toByteArray().size <= 255 &&
                part.none { it.code < 32 || it.code == 127 } && String(part.toByteArray()) == part
        }
    }
}
