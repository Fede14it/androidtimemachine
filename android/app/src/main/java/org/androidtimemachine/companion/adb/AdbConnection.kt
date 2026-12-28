package org.androidtimemachine.companion.adb

import java.io.Closeable
import java.io.DataInputStream
import java.io.EOFException
import java.io.IOException
import java.io.InputStream
import java.net.InetSocketAddress
import java.net.Socket
import java.net.SocketException
import java.nio.ByteBuffer
import java.nio.ByteOrder
import javax.net.ssl.SSLException
import javax.net.ssl.SSLSocket

/** The phone does not know this app's key: never paired, or removed from the list of paired devices. */
class NotPairedException(cause: Throwable? = null) : IOException("not paired", cause)

/** A connection to the debugging service of this same phone, for one command at a time (protocol.txt of adb). */
class AdbConnection private constructor(private val socket: Socket) : Closeable {
    private var input = DataInputStream(socket.getInputStream().buffered())
    private var output = socket.getOutputStream()
    private var maxPayload = 4096
    private var lastStream = 0

    private class Message(val command: Int, val first: Int, val second: Int, val data: ByteArray)

    /** Runs a command as `adb shell` would, sending it [content] if there is any, and returns what it prints. */
    fun run(command: String, content: InputStream? = null, onSent: (Int) -> Unit = {}): String {
        val stream = ++lastStream
        val printed = StringBuilder()
        send(OPEN, stream, 0, "exec:$command\u0000".toByteArray())
        var remote = 0
        val buffer = ByteArray(maxPayload)
        var sending = content
        try {
            while (true) {
                val message = receive()
                if (message.second != stream) continue  // The end of a previous command.
                when (message.command) {
                    // One block at a time: the next goes when the phone has taken the previous.
                    OKAY -> {
                        remote = message.first
                        val count = sending?.read(buffer) ?: -1
                        if (count > 0) {
                            onSent(count)
                            send(WRTE, stream, remote, buffer.copyOf(count))
                        } else {
                            sending = null
                        }
                    }
                    WRTE -> {
                        printed.append(String(message.data))
                        send(OKAY, stream, message.first)
                    }
                    CLSE -> {
                        remote = 0
                        return printed.toString().trim()
                    }
                }
            }
        } finally {
            // Stopped halfway: the phone gives up on the command, and the connection stays usable.
            if (remote != 0) runCatching { send(CLSE, stream, remote) }
        }
    }

    private fun connect(identity: AdbIdentity) {
        send(CNXN, PROTOCOL, MAX_PAYLOAD, "host::\u0000".toByteArray())
        if (receive().command != STLS) throw IOException("the phone did not ask for TLS")
        send(STLS, TLS_PROTOCOL, 0)
        val secured: SSLSocket
        val greeting: Message
        try {
            secured = identity.secure(socket)
            input = DataInputStream(secured.inputStream.buffered())
            output = secured.outputStream
            greeting = receive()
        } catch (error: IOException) {
            // The phone checks the key at the end of the handshake, and an unknown one closes the connection.
            if (error is SSLException || error is EOFException || error is SocketException) throw NotPairedException(error)
            throw error
        }
        if (greeting.command != CNXN) throw IOException("unexpected answer from the phone")
        maxPayload = greeting.second.coerceIn(4096, MAX_PAYLOAD)
        secured.soTimeout = ANSWER_TIMEOUT_MS
        socket.soTimeout = ANSWER_TIMEOUT_MS
    }

    private fun send(command: Int, first: Int, second: Int, data: ByteArray = ByteArray(0)) {
        val packet = ByteBuffer.allocate(HEADER_BYTES + data.size).order(ByteOrder.LITTLE_ENDIAN)
        packet.putInt(command).putInt(first).putInt(second).putInt(data.size)
        // This version of the protocol wants the sum only before the versions are known.
        packet.putInt(if (command == CNXN) data.sumOf { it.toInt() and 0xff } else 0)
        packet.putInt(command.inv()).put(data)
        output.write(packet.array())
        output.flush()
    }

    private fun receive(): Message {
        val header = ByteBuffer.wrap(ByteArray(HEADER_BYTES).also(input::readFully)).order(ByteOrder.LITTLE_ENDIAN)
        val (command, first, second, size) = List(4) { header.int }
        header.int
        if (header.int != command.inv() || size !in 0..MAX_PAYLOAD) throw IOException("unreadable message from the phone")
        return Message(command, first, second, ByteArray(size).also(input::readFully))
    }

    override fun close() = socket.close()

    companion object {
        private const val HEADER_BYTES = 24
        private const val PROTOCOL = 0x01000001
        private const val TLS_PROTOCOL = 0x01000000
        private const val MAX_PAYLOAD = 256 * 1024
        private const val CONNECT_TIMEOUT_MS = 15_000
        // Android verifies and optimizes an application before it answers.
        private const val ANSWER_TIMEOUT_MS = 10 * 60_000

        private val CNXN = command("CNXN")
        private val STLS = command("STLS")
        private val OPEN = command("OPEN")
        private val OKAY = command("OKAY")
        private val WRTE = command("WRTE")
        private val CLSE = command("CLSE")

        private fun command(name: String) = ByteBuffer.wrap(name.toByteArray()).order(ByteOrder.LITTLE_ENDIAN).int

        fun open(port: Int, identity: AdbIdentity): AdbConnection {
            val socket = Socket()
            try {
                socket.connect(InetSocketAddress("127.0.0.1", port), CONNECT_TIMEOUT_MS)
                socket.soTimeout = CONNECT_TIMEOUT_MS
                socket.tcpNoDelay = true
                return AdbConnection(socket).apply { connect(identity) }
            } catch (error: IOException) {
                socket.close()
                throw error
            }
        }
    }
}
