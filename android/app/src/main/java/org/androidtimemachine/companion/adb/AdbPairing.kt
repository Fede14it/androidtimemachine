package org.androidtimemachine.companion.adb

import java.io.DataInputStream
import java.io.IOException
import java.io.OutputStream
import java.net.InetSocketAddress
import java.net.Socket
import java.nio.ByteBuffer
import java.security.GeneralSecurityException
import javax.crypto.Cipher
import javax.crypto.Mac
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec
import org.conscrypt.Conscrypt

class WrongCodeException : IOException("wrong pairing code")

/**
 * Pairing with a code, as `adb pair` does it (pairing_connection.cpp and pairing_auth.cpp in Android).
 *
 * Over TLS the two sides run SPAKE2 on the code and on a value that only the ends of this TLS connection know. With
 * the resulting key they send each other their public keys. A wrong code shows when the answer cannot be decrypted.
 */
object AdbPairing {
    private const val VERSION: Byte = 1
    private const val SPAKE2_MESSAGE: Byte = 0
    private const val PEER_INFO: Byte = 1
    private const val RSA_PUBLIC_KEY: Byte = 0
    private const val PEER_INFO_BYTES = 8192
    private const val TIMEOUT_MS = 15_000

    // Their final zero is part of these names in Android too.
    private val CLIENT = "adb pair client\u0000".toByteArray()
    private val SERVER = "adb pair server\u0000".toByteArray()

    fun pair(port: Int, code: String, identity: AdbIdentity) = Socket().use { socket ->
        socket.connect(InetSocketAddress("127.0.0.1", port), TIMEOUT_MS)
        socket.soTimeout = TIMEOUT_MS
        exchange(socket, code, identity, Spake2.Role.CLIENT)
        Unit
    }

    /** Returns what the other side says of itself. The role of the server is there for the tests. */
    internal fun exchange(socket: Socket, code: String, identity: AdbIdentity, role: Spake2.Role): String {
        val client = role == Spake2.Role.CLIENT
        val secured = identity.secure(socket, asClient = client)
        val binding = Conscrypt.exportKeyingMaterial(secured, "adb-label\u0000", null, 64)
        val (mine, theirs) = if (client) CLIENT to SERVER else SERVER to CLIENT
        val spake = Spake2(role, mine, theirs, code.toByteArray() + binding)
        val input = DataInputStream(secured.inputStream)
        val output = secured.outputStream

        send(output, SPAKE2_MESSAGE, spake.message)
        val key = try {
            aesKey(spake.key(receive(input, SPAKE2_MESSAGE)))
        } catch (error: IllegalArgumentException) {
            throw IOException("invalid pairing message", error)
        }
        val info = byteArrayOf(RSA_PUBLIC_KEY) + identity.adbPublicKey.toByteArray()
        send(output, PEER_INFO, cipher(Cipher.ENCRYPT_MODE, key).doFinal(info.copyOf(PEER_INFO_BYTES)))
        val answer = try {
            receive(input, PEER_INFO)
        } catch (error: IOException) {
            // The phone hangs up as soon as it cannot decrypt our key.
            throw WrongCodeException().initCause(error)
        }
        val plain = try {
            cipher(Cipher.DECRYPT_MODE, key).doFinal(answer)
        } catch (error: GeneralSecurityException) {
            throw WrongCodeException().initCause(error)
        }
        return String(plain, 1, plain.size - 1).substringBefore('\u0000')
    }

    private fun send(output: OutputStream, type: Byte, payload: ByteArray) {
        output.write(ByteBuffer.allocate(6 + payload.size).put(VERSION).put(type).putInt(payload.size).put(payload).array())
        output.flush()
    }

    private fun receive(input: DataInputStream, expected: Byte): ByteArray {
        val (version, type) = input.readByte() to input.readByte()
        val size = input.readInt()
        if (version != VERSION || type != expected || size !in 1..2 * PEER_INFO_BYTES) throw IOException("unexpected pairing message")
        return ByteArray(size).also(input::readFully)
    }

    /** HKDF-SHA256 without salt, for a key as long as half of the hash. */
    private fun aesKey(material: ByteArray): ByteArray {
        fun hmac(key: ByteArray, data: ByteArray) = Mac.getInstance("HmacSHA256").run {
            init(SecretKeySpec(key, "HmacSHA256"))
            doFinal(data)
        }
        return hmac(hmac(ByteArray(32), material), "adb pairing_auth aes-128-gcm key".toByteArray() + 1).copyOf(16)
    }

    /** Each side sends one message with this key, so the counter that makes the nonce stays at zero. */
    private fun cipher(mode: Int, key: ByteArray): Cipher = Cipher.getInstance("AES/GCM/NoPadding").apply {
        init(mode, SecretKeySpec(key, "AES"), GCMParameterSpec(128, ByteArray(12)))
    }
}
