package org.androidtimemachine.companion

import java.io.ByteArrayInputStream
import java.io.DataInputStream
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.Base64
import java.util.concurrent.CompletableFuture
import org.androidtimemachine.companion.adb.AdbConnection
import org.androidtimemachine.companion.adb.AdbIdentity
import org.androidtimemachine.companion.adb.AdbPairing
import org.androidtimemachine.companion.adb.NotPairedException
import org.androidtimemachine.companion.adb.Spake2
import org.androidtimemachine.companion.adb.WrongCodeException
import org.androidtimemachine.companion.restore.InstallResult
import org.androidtimemachine.companion.restore.SilentInstaller
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** Both sides are this project's own code here; tests/e2e/companion.py pairs with the real one of Android. */
class WirelessDebuggingTest {
    private val identity = AdbIdentity.create()

    private fun <T> phone(serve: (Socket) -> T): Pair<Int, CompletableFuture<T>> {
        val server = ServerSocket(0, 1, InetAddress.getByName("127.0.0.1"))
        return server.localPort to CompletableFuture.supplyAsync { server.use { it.accept().use(serve) } }
    }

    @Test
    fun `the exchange gives the same key only with the same password`() {
        val client = Spake2(Spake2.Role.CLIENT, "a".toByteArray(), "b".toByteArray(), "123456".toByteArray())
        val server = Spake2(Spake2.Role.SERVER, "b".toByteArray(), "a".toByteArray(), "123456".toByteArray())
        val other = Spake2(Spake2.Role.SERVER, "b".toByteArray(), "a".toByteArray(), "123457".toByteArray())
        assertArrayEquals(client.key(server.message), server.key(client.message))
        assertFalse(client.key(other.message).contentEquals(other.key(client.message)))
        // y = 2 belongs to no point of the curve.
        assertThrows(IllegalArgumentException::class.java) { client.key(ByteArray(32).also { it[0] = 2 }) }
    }

    @Test
    fun `the phone receives the key of the app`() {
        val (port, received) = phone { AdbPairing.exchange(it, "123456", AdbIdentity.create(), Spake2.Role.SERVER) }
        AdbPairing.pair(port, "123456", identity)
        assertEquals(identity.adbPublicKey, received.get())
        val (key, name) = received.get().split(' ')
        assertEquals("AndroidTimeMachine", name)
        assertEquals(524, Base64.getDecoder().decode(key).size)
        // The key kept on the phone is still the same one.
        assertEquals(identity.adbPublicKey, AdbIdentity.decode(identity.encoded).adbPublicKey)
    }

    @Test
    fun `a wrong code is recognized`() {
        val (port, received) = phone { runCatching { AdbPairing.exchange(it, "654321", AdbIdentity.create(), Spake2.Role.SERVER) } }
        assertThrows(WrongCodeException::class.java) { AdbPairing.pair(port, "123456", identity) }
        assertTrue(received.get().isFailure)
    }

    /** The debugging service of a phone, as far as one command. */
    private class Adbd(socket: Socket) {
        private var input = DataInputStream(socket.getInputStream())
        private var output = socket.getOutputStream()

        init {
            assertEquals("CNXN", read().first)
            write("STLS", 0x01000000, 0)
            assertEquals("STLS", read().first)
            val secured = AdbIdentity.create().secure(socket, asClient = false)
            input = DataInputStream(secured.inputStream)
            output = secured.outputStream
            write("CNXN", 0x01000001, 4096, "device::")
        }

        fun read(): Triple<String, Int, ByteArray> {
            val header = ByteBuffer.wrap(ByteArray(24).also(input::readFully)).order(ByteOrder.LITTLE_ENDIAN)
            return Triple(String(header.array(), 0, 4), header.getInt(4), ByteArray(header.getInt(12)).also(input::readFully))
        }

        fun write(command: String, first: Int, second: Int, text: String = "") {
            val code = ByteBuffer.wrap(command.toByteArray()).order(ByteOrder.LITTLE_ENDIAN).int
            val packet = ByteBuffer.allocate(24 + text.length).order(ByteOrder.LITTLE_ENDIAN)
            packet.putInt(code).putInt(first).putInt(second).putInt(text.length).putInt(0).putInt(code.inv()).put(text.toByteArray())
            output.write(packet.array())
        }
    }

    @Test
    fun `a command receives its input in blocks and answers`() {
        val content = ByteArray(10_000) { it.toByte() }
        val (port, received) = phone { socket ->
            val adbd = Adbd(socket)
            val (_, stream, command) = adbd.read()
            adbd.write("OKAY", 7, stream)
            var bytes = ByteArray(0)
            while (bytes.size < content.size) {
                val (kind, _, block) = adbd.read()
                assertEquals("WRTE", kind)
                assertTrue(block.size <= 4096)
                bytes += block
                adbd.write("OKAY", 7, stream)
            }
            adbd.write("WRTE", 7, stream, "Success\n")
            assertEquals("OKAY", adbd.read().first)
            adbd.write("CLSE", 7, stream)
            String(command) to bytes
        }
        AdbConnection.open(port, identity).use { assertEquals("Success", it.run("cat", ByteArrayInputStream(content))) }
        assertEquals("exec:cat\u0000", received.get().first)
        assertArrayEquals(content, received.get().second)
    }

    @Test
    fun `a phone that does not know the key closes the connection`() {
        val (port, _) = phone { socket ->
            val input = DataInputStream(socket.getInputStream())
            input.readFully(ByteArray(24 + 7))
            val stls = ByteBuffer.wrap("STLS".toByteArray()).order(ByteOrder.LITTLE_ENDIAN).int
            socket.getOutputStream().write(
                ByteBuffer.allocate(24).order(ByteOrder.LITTLE_ENDIAN).putInt(stls).putInt(0x01000000).putInt(0).putInt(0).putInt(0).putInt(stls.inv()).array(),
            )
            input.readFully(ByteArray(24))
            AdbIdentity.create().secure(socket, asClient = false).close()
        }
        assertThrows(NotPairedException::class.java) { AdbConnection.open(port, identity) }
    }

    @Test
    fun `answers of the package manager`() {
        assertEquals(InstallResult.Installed, SilentInstaller.result("Success"))
        val older = SilentInstaller.result("Failure [INSTALL_FAILED_VERSION_DOWNGRADE: Downgrade detected]") as InstallResult.Failed
        assertTrue(older.reason.startsWith("è già installata una versione più recente (Failure"))
        assertEquals(InstallResult.Failed("rifiutata da Android"), SilentInstaller.result(""))
    }
}
