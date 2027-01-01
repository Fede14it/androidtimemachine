package org.androidtimemachine.companion.restore

import java.io.File
import kotlinx.serialization.builtins.ListSerializer
import org.androidtimemachine.companion.net.PlayApp
import org.androidtimemachine.companion.net.RestoreItems
import org.androidtimemachine.companion.net.ServerClient

/** An application received from a backup, waiting for the person to install it. */
data class StagedApp(val restoreId: String, val name: String, val version: Long, val folder: File) {
    val files: List<File> get() = folder.listFiles().orEmpty().filter { it.extension == "apk" }.sortedBy { it.name }
}

/** An application of a backup that the person has to install from the Play Store. */
data class StoreApp(val restoreId: String, val name: String, val label: String)

/**
 * What a restore received and cannot finish alone: Android wants the person to confirm applications and
 * messages. It stays in the private storage, where no other app can alter a package before its installation.
 *
 * <restore>.part/   still downloading, never offered to the person
 * <restore>/        apks/<package>/<version>/..., messages.json, play.json with the
 *                   applications to take from the store, and the outcomes not sent yet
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

    /** Keeps the applications to install from the store. They are offered with the rest, by [publish]. */
    @Synchronized
    fun keepStoreApps(restoreId: String, apps: List<PlayApp>) {
        val base = ready(restoreId).takeIf { it.exists() } ?: partial(restoreId)
        write(File(base.apply { mkdirs() }, STORE_FILE), ServerClient.json.encodeToString(STORE_FORMAT, apps))
    }

    private fun storeApps(folder: File): List<PlayApp> =
        File(folder, STORE_FILE).takeIf { it.exists() }?.let { ServerClient.json.decodeFromString(STORE_FORMAT, it.readText()) }.orEmpty()

    @Synchronized
    fun storeApps(): List<StoreApp> =
        published().flatMap { folder -> storeApps(folder).map { StoreApp(folder.name, it.name, it.label) } }.sortedBy { it.label.lowercase() }

    @Synchronized
    fun removeStoreApp(app: StoreApp) {
        val folder = ready(app.restoreId)
        if (folder.exists()) keepStoreApps(app.restoreId, storeApps(folder).filter { it.name != app.name })
    }

    private fun write(file: File, text: String) {
        val temporary = File(file.path + ".tmp")
        temporary.writeText(text)
        check(temporary.renameTo(file)) { "impossibile salvare ${file.name}" }
    }

    fun messages(restoreId: String): File? = File(ready(restoreId), MESSAGES_FILE).takeIf { it.exists() }

    /** Restores with messages to import. */
    fun messages(): List<String> = published().map { it.name }.filter { messages(it) != null }

    /** One at a time: a folder that disappears while it is being removed makes the other removal fail. */
    @Synchronized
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
        write(file, ServerClient.json.encodeToString(RestoreItems.serializer(), merged))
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
        if (messages(restoreId) == null && apps().none { it.restoreId == restoreId } && storeApps(folder).isEmpty()) folder.deleteRecursively()
    }

    companion object {
        const val MESSAGES = "data/messages/messages.json"
        private const val MESSAGES_FILE = "messages.json"
        private const val STORE_FILE = "play.json"
        private val STORE_FORMAT = ListSerializer(PlayApp.serializer())
        private const val OUTCOMES_FILE = "outcomes.json"

        fun handles(path: String) = path == MESSAGES || path.startsWith("apks/")
    }
}
