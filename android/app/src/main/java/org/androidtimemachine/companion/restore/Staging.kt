package org.androidtimemachine.companion.restore

import java.io.File
import org.androidtimemachine.companion.net.RestoreItems
import org.androidtimemachine.companion.net.ServerClient

/** An application received from a backup, waiting for the person to install it. */
data class StagedApp(val restoreId: String, val name: String, val version: Long, val folder: File) {
    val files: List<File> get() = folder.listFiles().orEmpty().filter { it.extension == "apk" }.sortedBy { it.name }
}

/**
 * What a restore received and cannot finish alone: Android wants the person to confirm applications and
 * messages. It stays in the private storage, where no other app can alter a package before its installation.
 *
 * <restore>.part/   still downloading, never offered to the person
 * <restore>/        apks/<package>/<version>/..., messages.json, and the outcomes not sent yet
 */
class Staging(private val root: File) {
    private fun ready(restoreId: String) = File(root, restoreId)
    private fun partial(restoreId: String) = File(root, "$restoreId.part")

    /** Where a file of the backup is kept, or null if its path is not one of an application or of the messages. */
    fun fileFor(restoreId: String, path: String): File? {
        val base = ready(restoreId).takeIf { it.exists() } ?: partial(restoreId)
        if (path == MESSAGES) return File(base, MESSAGES_FILE)
        val parts = path.split('/')
        val valid = parts.size == 4 && parts[2].toLongOrNull() != null && parts.none { it.isEmpty() || it == "." || it == ".." }
        return if (valid && path.endsWith(".apk")) File(base, path) else null
    }

    /** Offers the received items to the person, all at once. */
    fun publish(restoreId: String) {
        val folder = partial(restoreId)
        if (folder.exists() && !ready(restoreId).exists()) check(folder.renameTo(ready(restoreId))) { "impossibile preparare le app" }
    }

    /** Removes what restores cancelled halfway left behind. */
    fun dropUnfinished(except: String) {
        root.listFiles().orEmpty().filter { it.name.endsWith(".part") && it != partial(except) }.forEach { it.deleteRecursively() }
    }

    private fun published() = root.listFiles().orEmpty().filter { it.isDirectory && !it.name.endsWith(".part") }.sortedBy { it.name }

    fun apps(): List<StagedApp> = published().flatMap { restore ->
        File(restore, "apks").listFiles().orEmpty().flatMap { app ->
            app.listFiles().orEmpty().mapNotNull { version ->
                version.name.toLongOrNull()?.let { StagedApp(restore.name, app.name, it, version) }
            }
        }
    }.filter { it.files.isNotEmpty() }.sortedBy { it.name }

    fun messages(restoreId: String): File? = File(ready(restoreId), MESSAGES_FILE).takeIf { it.exists() }

    /** Restores with messages to import. */
    fun messages(): List<String> = published().map { it.name }.filter { messages(it) != null }

    fun removeApp(app: StagedApp) {
        app.folder.parentFile?.deleteRecursively()
    }

    /** Keeps an outcome until the server knows it. */
    @Synchronized
    fun record(restoreId: String, items: RestoreItems) {
        val file = File(ready(restoreId).apply { mkdirs() }, OUTCOMES_FILE)
        val known = read(file)
        val names = items.apps.map { it.name }
        val merged = RestoreItems(known.apps.filter { it.name !in names } + items.apps, items.messages ?: known.messages)
        val temporary = File(file.path + ".tmp")
        temporary.writeText(ServerClient.json.encodeToString(RestoreItems.serializer(), merged))
        check(temporary.renameTo(file)) { "impossibile salvare l'esito" }
    }

    private fun read(file: File): RestoreItems =
        if (file.exists()) ServerClient.json.decodeFromString(RestoreItems.serializer(), file.readText()) else RestoreItems()

    fun unsent(): Map<String, RestoreItems> = published()
        .filter { File(it, OUTCOMES_FILE).exists() }.associate { it.name to read(File(it, OUTCOMES_FILE)) }

    /** The server knows these outcomes. A restore with nothing left to confirm disappears. */
    @Synchronized
    fun sent(restoreId: String, items: RestoreItems) {
        val folder = ready(restoreId)
        val file = File(folder, OUTCOMES_FILE)
        if (read(file) != items) return  // Something else happened while they were being sent.
        file.delete()
        if (messages(restoreId) == null && apps().none { it.restoreId == restoreId }) folder.deleteRecursively()
    }

    companion object {
        const val MESSAGES = "data/messages/messages.json"
        private const val MESSAGES_FILE = "messages.json"
        private const val OUTCOMES_FILE = "outcomes.json"

        fun handles(path: String) = path == MESSAGES || path.startsWith("apks/")
    }
}
