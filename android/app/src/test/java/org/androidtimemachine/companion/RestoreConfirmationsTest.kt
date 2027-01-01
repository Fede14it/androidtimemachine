package org.androidtimemachine.companion

import android.content.pm.PackageInstaller
import java.io.File
import java.util.concurrent.CompletableFuture
import java.util.concurrent.CyclicBarrier
import org.androidtimemachine.companion.net.PlayApp
import org.androidtimemachine.companion.net.RestoreItems
import org.androidtimemachine.companion.net.RestorePlan
import org.androidtimemachine.companion.net.RestoredApp
import org.androidtimemachine.companion.net.RestoredMessages
import org.androidtimemachine.companion.net.ServerClient
import org.androidtimemachine.companion.restore.AppInstaller
import org.androidtimemachine.companion.restore.InstallResult
import org.androidtimemachine.companion.restore.Staging
import org.androidtimemachine.companion.sms.ExportedMessage
import org.androidtimemachine.companion.sms.ExportedMessages
import org.androidtimemachine.companion.sms.MessageKey
import org.androidtimemachine.companion.sms.MessagePlan
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class RestoreConfirmationsTest {
    @get:Rule
    val folder = TemporaryFolder()
    private val staging by lazy { Staging(folder.root) }

    private fun receive(restore: String, path: String) =
        staging.fileFor(restore, path)!!.apply { parentFile!!.mkdirs() }.writeText("contenuto")

    @Test
    fun `applications are offered only when the whole restore is there`() {
        receive("r1", "apks/org.example.a/12/base.apk")
        receive("r1", "apks/org.example.a/12/split_config.it.apk")
        receive("r1", Staging.MESSAGES)
        assertTrue(staging.apps().isEmpty())
        assertTrue(staging.messages().isEmpty())
        staging.publish("r1")
        val app = staging.apps().single()
        assertEquals(Triple("r1", "org.example.a", 12L), Triple(app.restoreId, app.name, app.version))
        assertEquals(listOf("base.apk", "split_config.it.apk"), app.files.map { it.name })
        assertEquals(listOf("r1"), staging.messages())
        // A repeated attempt finds the files where they are now.
        assertTrue(staging.fileFor("r1", "apks/org.example.a/12/base.apk")!!.exists())
    }

    @Test
    fun `an application settled twice at once disappears without an error`() {
        // The screen does it when it comes back, and so does the end of the installation.
        repeat(500) { version ->
            receive("r1", "apks/org.example.a/$version/base.apk")
            staging.publish("r1")
            val app = staging.apps().single()
            val start = CyclicBarrier(2)
            val both = List(2) {
                CompletableFuture.runAsync {
                    start.await()
                    staging.removeApp(app)
                }
            }
            both.forEach { it.get() }
            assertTrue(staging.apps().isEmpty())
        }
    }

    @Test
    fun `unexpected paths are refused`() {
        for (path in listOf("apks/../../../x.apk", "apks/a/../b.apk", "apks/a/1/../b.apk", "apks/a/uno/b.apk", "apks/a/1/b.txt", "apks/a/b.apk")) {
            assertNull(path, staging.fileFor("r1", path))
        }
    }

    @Test
    fun `cancelled downloads are removed and the others stay`() {
        receive("old", "apks/org.example.a/1/base.apk")
        receive("current", "apks/org.example.b/1/base.apk")
        staging.dropUnfinished(except = "current")
        assertEquals(listOf("current.part"), folder.root.list()!!.toList())
    }

    @Test
    fun `outcomes wait for the server and nothing is left at the end`() {
        receive("r1", "apks/org.example.a/1/base.apk")
        receive("r1", "apks/org.example.b/1/base.apk")
        staging.publish("r1")
        val (first, second) = staging.apps()
        staging.record("r1", RestoreItems(listOf(RestoredApp(first.name, "failed", "spazio"))))
        staging.record("r1", RestoreItems(listOf(RestoredApp(first.name, "installed"))))
        staging.removeApp(first)
        val sending = staging.unsent().getValue("r1")
        assertEquals(listOf(RestoredApp(first.name, "installed")), sending.apps)
        // An outcome that arrives while the previous ones travel is not lost.
        staging.record("r1", RestoreItems(messages = RestoredMessages("imported", 3)))
        staging.sent("r1", sending)
        assertEquals(3, staging.unsent().getValue("r1").messages?.imported)
        staging.sent("r1", staging.unsent().getValue("r1"))
        assertTrue(File(folder.root, "r1").exists())
        staging.record("r1", RestoreItems(listOf(RestoredApp(second.name, "discarded"))))
        staging.removeApp(second)
        staging.sent("r1", staging.unsent().getValue("r1"))
        assertFalse(File(folder.root, "r1").exists())
    }

    @Test
    fun `applications of the store wait like the others and leave nothing behind`() {
        staging.keepStoreApps("r1", listOf(PlayApp("org.example.b", "Zeta"), PlayApp("org.example.a", "alfa")))
        assertTrue(staging.storeApps().isEmpty())
        staging.publish("r1")
        val (first, second) = staging.storeApps()
        assertEquals(listOf("alfa", "Zeta"), listOf(first.label, second.label))
        staging.record("r1", RestoreItems(listOf(RestoredApp(first.name, "installed", source = "play"))))
        staging.removeStoreApp(first)
        staging.sent("r1", staging.unsent().getValue("r1"))
        assertEquals(listOf(second), staging.storeApps())
        staging.record("r1", RestoreItems(listOf(RestoredApp(second.name, "discarded", source = "play"))))
        staging.removeStoreApp(second)
        staging.sent("r1", staging.unsent().getValue("r1"))
        assertFalse(File(folder.root, "r1").exists())
        // Removing it twice does not bring the folder back.
        staging.removeStoreApp(second)
        assertFalse(File(folder.root, "r1").exists())
    }

    @Test
    fun `plans with and without the store are readable`() {
        val plan = """{"id":"1","conflict_policy":"skip","total_bytes":0,"files":[]"""
        val app = """{"package":"org.example.a","label":"Prima"}"""
        assertEquals(emptyList<PlayApp>(), ServerClient.json.decodeFromString<RestorePlan>("$plan}").playApps)
        assertEquals(listOf(PlayApp("org.example.a", "Prima")), ServerClient.json.decodeFromString<RestorePlan>("$plan,\"play_apps\":[$app]}").playApps)
    }

    private fun sms(address: String?, date: Long, type: String = "inbox", body: String = "ciao") = ExportedMessage("sms", address, date, type, body)

    @Test
    fun `only missing messages are imported and repeating adds no copies`() {
        val exported = listOf(
            sms("+39 333 1234567", 1), sms("3331234567", 2, "sent"), sms("BANCA", 3), sms("BANCA", 3),
            sms("333", 4, "draft"), sms(null, 5), sms("3331234567", 6).copy(kind = "mms"), sms("3331234567", 7, "outbox"),
        )
        val plan = MessagePlan.of(exported, listOf(MessageKey.of("3331234567", 1, 1, "ciao"), MessageKey.of("banca", 3, 1, "ciao")))
        assertEquals(listOf(2L, 3L, 7L), plan.toImport.map { it.dateMs })
        assertEquals(2 to 3, plan.alreadyPresent to plan.leftOut)
        // Never as outgoing, or the phone could send it now.
        assertEquals(5, plan.toImport.last().smsType)
        val written = plan.toImport.map { MessageKey.of(it.address!!, it.dateMs, it.smsType!!, it.body) }
        val again = MessagePlan.of(exported, written + MessageKey.of("3331234567", 1, 1, "ciao") + MessageKey.of("BANCA", 3, 1, "ciao"))
        assertTrue(again.toImport.isEmpty())
        // The same instant and text sent to two people are two messages.
        assertEquals(1, MessagePlan.of(listOf(sms("3331111111", 1), sms("3332222222", 1)), listOf(MessageKey.of("3331111111", 1, 1, "ciao"))).toImport.size)
    }

    @Test
    fun `messages of a backup are readable`() {
        val json = """{"messages":[{"kind":"sms","id":1,"thread_id":2,"address":null,"contact_name":null,"date_ms":5,"type":"sent","body":null,"read":true},
            {"kind":"mms","id":1,"thread_id":2,"address":"1","date_ms":5,"type":"inbox","body":"","attachments":["x"]}]}"""
        assertEquals(listOf("sms", "mms"), ServerClient.json.decodeFromString<ExportedMessages>(json).messages.map { it.kind })
    }

    @Test
    fun `answers of the installer`() {
        assertEquals(InstallResult.Installed, AppInstaller.result(PackageInstaller.STATUS_SUCCESS, null))
        assertEquals(InstallResult.Declined, AppInstaller.result(PackageInstaller.STATUS_FAILURE_ABORTED, "User rejected permissions"))
        val failed = AppInstaller.result(PackageInstaller.STATUS_FAILURE_INCOMPATIBLE, "INSTALL_FAILED_NO_MATCHING_ABIS") as InstallResult.Failed
        assertNotNull(failed)
        assertTrue("INSTALL_FAILED_NO_MATCHING_ABIS" in failed.reason)
    }
}
