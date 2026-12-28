package org.androidtimemachine.companion.restore

import java.io.File
import org.androidtimemachine.companion.net.RestoreFile

/**
 * The copies of its chats that WhatsApp leaves in the shared storage. They are encrypted: only WhatsApp can open
 * them, and it looks for them by name when it is set up for the first time.
 */
object WhatsAppChats {
    enum class Room {
        READY,

        /** The person wants to keep what is on the phone. */
        KEPT,
        BLOCKED,
    }

    private val roots = mapOf(
        "com.whatsapp" to "Android/media/com.whatsapp/WhatsApp",
        "com.whatsapp.w4b" to "Android/media/com.whatsapp.w4b/WhatsApp Business",
    )
    private val folders = roots.values.flatMap { listOf("storage/$it/Databases", "storage/$it/Backups") }
    val packages: Set<String> get() = roots.keys

    fun label(name: String): String = roots.getValue(name).substringAfterLast('/')

    /** The folder of a file that belongs to a copy, or null. */
    fun folderOf(path: String): String? = folders.find { path.startsWith("$it/") }

    /** Applications whose chats are among these paths. */
    fun packagesOf(paths: List<String>): Set<String> = roots.filterValues { root ->
        paths.any { it.startsWith("storage/$root/Databases/msgstore") }
    }.keys

    fun isPresent(storage: File, name: String): Boolean =
        File(storage, "${roots.getValue(name)}/Databases").listFiles().orEmpty().any { it.name.startsWith("msgstore") }

    /**
     * Prepares the folders that a restore writes. The files of a copy go together and keep their names, or WhatsApp
     * does not find them, or finds the wrong ones: when a folder holds anything else, the whole folder is set aside.
     */
    fun makeRoom(target: RestoreTarget, files: List<RestoreFile>, conflictPolicy: String, sha256: (File) -> String): Map<String, Room> =
        files.filter { folderOf(it.path) != null }.groupBy { folderOf(it.path)!! }.mapValues { (folder, copy) ->
            val present = target.fileFor(folder) ?: return@mapValues Room.BLOCKED
            val expected = copy.associateBy { target.fileFor(it.path) }
            val other = present.walkTopDown().filter { it.isFile && it.length() > 0 && !it.name.startsWith(".atm-") }.any { file ->
                val wanted = expected[file]
                wanted == null || wanted.size != file.length() || wanted.sha256 != sha256(file)
            }
            when {
                !other -> Room.READY
                conflictPolicy == "skip" -> Room.KEPT
                present.renameTo(asideName(present)) -> Room.READY
                else -> Room.BLOCKED
            }
        }

    private fun asideName(folder: File): File = generateSequence(1) { it + 1 }
        .map { File(folder.parentFile, "${folder.name} (precedente${if (it == 1) "" else " $it"})") }
        .first { !it.exists() }
}
