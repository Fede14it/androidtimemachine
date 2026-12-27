package org.androidtimemachine.companion.backup

import java.io.File
import org.androidtimemachine.companion.net.Policy

/** Which files the person left out. */
class Exclusions(policy: Policy) {
    private val folders = policy.excludedFolders.map { it.trim('/').lowercase() }.filter { it.isNotEmpty() }
    private val extensions = policy.excludedExtensions.map { it.lowercase() }.toSet()
    private val maxBytes = policy.maxFileMb?.let { it * 1024L * 1024L }

    /** `path` is relative to the shared storage, or to an added folder. */
    fun skipsFolder(path: String): Boolean = path.lowercase().let { lower ->
        folders.any { lower == it || lower.startsWith("$it/") }
    }

    fun skipsFile(path: String, size: Long): Boolean =
        path.substringAfterLast('.', "").lowercase() in extensions || (maxBytes != null && size > maxBytes)
}

data class FoundFile(val file: File, val relativePath: String, val category: Category)

/**
 * Walks the folders of the chosen categories.
 *
 * Some folders lie inside others, such as Pictures/Telegram in Pictures. The more specific category
 * takes them if it is active; otherwise they stay with the outer one, so that nothing is lost silently.
 */
class SharedStorage(private val root: File, categories: Set<Category>, private val exclusions: Exclusions) {
    private val owners: Map<String, Category> =
        categories.flatMap { category -> category.folders.map { it to category } }.toMap()

    fun files(onUnreadable: (String) -> Unit): Sequence<FoundFile> = sequence {
        for ((folder, category) in owners) yieldAll(walk(File(root, folder), folder, category, onUnreadable))
    }

    private fun walk(folder: File, path: String, category: Category, onUnreadable: (String) -> Unit): Sequence<FoundFile> =
        sequence {
            if (!folder.isDirectory || exclusions.skipsFolder(path)) return@sequence
            val children = folder.listFiles()
            if (children == null) {
                onUnreadable(path)
                return@sequence
            }
            for (child in children.sortedBy { it.name }) {
                val childPath = "$path/${child.name}"
                when {
                    child.isDirectory ->
                        if (childPath !in owners && child.name !in SKIPPED_FOLDERS) {
                            yieldAll(walk(child, childPath, category, onUnreadable))
                        }
                    child.isFile && !exclusions.skipsFile(childPath, child.length()) ->
                        yield(FoundFile(child, childPath, category))
                }
            }
        }

    private companion object {
        /** Thumbnails and recycle bins: Android and the apps rebuild or empty them on their own. */
        val SKIPPED_FOLDERS = setOf(".thumbnails", ".trash", ".Trash", ".trashed", ".Shared", ".cache", "cache")
    }
}
