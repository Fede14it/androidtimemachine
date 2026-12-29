package org.androidtimemachine.companion

import java.io.File
import org.androidtimemachine.companion.backup.Category
import org.androidtimemachine.companion.backup.Exclusions
import org.androidtimemachine.companion.backup.SharedStorage
import org.androidtimemachine.companion.net.Policy
import org.androidtimemachine.companion.net.RestoreFile
import org.androidtimemachine.companion.restore.RestoreTarget
import org.androidtimemachine.companion.restore.WhatsAppChats
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class StorageTest {
    @get:Rule
    val folder = TemporaryFolder()
    private val root get() = folder.root.canonicalFile

    private fun write(path: String, size: Int = 1) =
        File(root, path).apply { parentFile!!.mkdirs() }.writeBytes(ByteArray(size))

    private fun scan(categories: Set<Category>, policy: Policy = Policy()): Map<String, Category> =
        SharedStorage(root, categories, Exclusions(policy)).files { error("unreadable $it") }.associate { it.relativePath to it.category }

    @Test
    fun `nested folders belong to the most specific active category`() {
        write("Pictures/a.jpg")
        write("Pictures/Telegram/b.jpg")
        assertEquals(
            mapOf("Pictures/a.jpg" to Category.PICTURES, "Pictures/Telegram/b.jpg" to Category.TELEGRAM),
            scan(setOf(Category.PICTURES, Category.TELEGRAM)),
        )
        // Without the Telegram category its files are still photos of the phone.
        assertEquals(setOf("Pictures/a.jpg", "Pictures/Telegram/b.jpg"), scan(setOf(Category.PICTURES)).keys)
    }

    @Test
    fun `exclusions and recycle bins are skipped`() {
        write("DCIM/Camera/a.jpg")
        write("DCIM/Camera/a.TMP")
        write("DCIM/Private/b.jpg")
        write("DCIM/Private2/c.jpg")
        write("DCIM/.thumbnails/d.jpg")
        write("DCIM/big.mp4", 1024 * 1024 + 1)
        val policy = Policy(excludedFolders = listOf("/dcim/private/"), excludedExtensions = listOf("tmp"), maxFileMb = 1)
        assertEquals(setOf("DCIM/Camera/a.jpg", "DCIM/Private2/c.jpg"), scan(setOf(Category.DCIM), policy).keys)
    }

    @Test
    fun `restored files never leave the shared storage`() {
        val target = RestoreTarget(root)
        assertEquals(File(root, "DCIM/a.jpg"), target.fileFor("storage/DCIM/a.jpg"))
        assertEquals(File(root, RestoreTarget.CONTACTS), target.fileFor("data/contacts/contacts.vcf"))
        for (path in listOf("storage/../../etc/passwd", "data/../../../../x", "storage", ".atm/manifest.json", "/etc/passwd")) {
            assertNull(path, target.fileFor(path))
        }
    }

    @Test
    fun `an existing file is kept and the restored one gets a free name`() {
        write("DCIM/a.b.jpg")
        write("DCIM/a.b (ripristinato).jpg")
        assertEquals("a.b (ripristinato 2).jpg", RestoreTarget(root).freeName(File(root, "DCIM/a.b.jpg")).name)
    }

    private val chats = "Android/media/com.whatsapp/WhatsApp/Databases"

    /** Room for a copy with one database that contains `content`, which also stands for its hash. */
    private fun makeRoom(policy: String, content: String = "nuovo"): Map<String, WhatsAppChats.Room> {
        val copy = RestoreFile(1, "storage/$chats/msgstore.db.crypt15", content, content.length.toLong(), 0)
        return WhatsAppChats.makeRoom(RestoreTarget(root), listOf(copy), policy, File::readText)
    }

    @Test
    fun `the copy of the chats is in the backup and is restored under its own name`() {
        write("$chats/msgstore.db.crypt15")
        assertEquals(mapOf("$chats/msgstore.db.crypt15" to Category.WHATSAPP), scan(setOf(Category.WHATSAPP)))
        write("$chats/msgstore-2026-12-28.1.db.crypt15")
        assertEquals(mapOf("storage/$chats" to WhatsAppChats.Room.READY), makeRoom("rename"))
        // The names WhatsApp looks for are free, and nothing was lost.
        assertEquals(false, File(root, chats).exists())
        assertEquals(2, File(root, "$chats (precedente)").listFiles()!!.size)
        assertEquals(setOf("com.whatsapp"), WhatsAppChats.packagesOf(listOf("storage/$chats/msgstore.db.crypt15")))
    }

    @Test
    fun `an interrupted restore of the chats continues with the files already received`() {
        File(root, chats).mkdirs()
        File(root, "$chats/msgstore.db.crypt15").writeText("nuovo")
        assertEquals(mapOf("storage/$chats" to WhatsAppChats.Room.READY), makeRoom("rename"))
        assertEquals("nuovo", File(root, "$chats/msgstore.db.crypt15").readText())
    }

    @Test
    fun `the chats on the phone stay when the person wants to keep them`() {
        write("$chats/msgstore.db.crypt15")
        assertEquals(mapOf("storage/$chats" to WhatsAppChats.Room.KEPT), makeRoom("skip"))
        assertEquals(1, File(root, "$chats/msgstore.db.crypt15").length())
    }
}
