package org.androidtimemachine.companion.restore

import java.io.File

/** Where a file of a snapshot goes on this phone. */
class RestoreTarget(storage: File) {
    private val root = storage.canonicalFile

    /** Null for a path that would end up outside the shared storage. */
    fun fileFor(path: String): File? {
        val area = path.substringBefore('/')
        val rest = path.substringAfter('/', "")
        val relative = when (area) {
            "storage" -> rest
            // The original location cannot be written back directly, so these go to a visible folder.
            "external", "data", "apks" -> "$FOLDER/$path"
            else -> return null
        }
        if (rest.isEmpty()) return null
        return File(root, relative).canonicalFile.takeIf { it.path.startsWith(root.path + File.separator) }
    }

    /** A free name next to an existing file: "foto (ripristinato).jpg", then "foto (ripristinato 2).jpg". */
    fun freeName(existing: File): File {
        val suffix = if (existing.extension.isEmpty()) "" else ".${existing.extension}"
        return generateSequence(1) { it + 1 }
            .map { File(existing.parentFile, "${existing.nameWithoutExtension} (ripristinato${if (it == 1) "" else " $it"})$suffix") }
            .first { !it.exists() }
    }

    companion object {
        const val FOLDER = "Documents/AndroidTimeMachine"
        const val CONTACTS = "$FOLDER/data/contacts/contacts.vcf"
    }
}
