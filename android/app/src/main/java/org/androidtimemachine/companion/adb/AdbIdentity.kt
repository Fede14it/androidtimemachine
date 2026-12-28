package org.androidtimemachine.companion.adb

import android.annotation.SuppressLint
import java.io.ByteArrayInputStream
import java.math.BigInteger
import java.net.Socket
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.KeyFactory
import java.security.KeyPairGenerator
import java.security.Principal
import java.security.PrivateKey
import java.security.Signature
import java.security.cert.CertificateFactory
import java.security.cert.X509Certificate
import java.security.interfaces.RSAPrivateCrtKey
import java.security.interfaces.RSAPublicKey
import java.security.spec.PKCS8EncodedKeySpec
import java.security.spec.RSAPublicKeySpec
import java.util.Base64
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLEngine
import javax.net.ssl.SSLSocket
import javax.net.ssl.X509ExtendedKeyManager
import javax.net.ssl.X509TrustManager
import org.conscrypt.Conscrypt

/** The key by which the phone's debugging service recognizes this app, as it would recognize a computer. */
class AdbIdentity(private val privateKey: RSAPrivateCrtKey) {
    private val publicKey = KeyFactory.getInstance("RSA")
        .generatePublic(RSAPublicKeySpec(privateKey.modulus, privateKey.publicExponent)) as RSAPublicKey

    val encoded: ByteArray get() = privateKey.encoded

    /** The public key as it is written in adb_keys, followed by the name shown in the list of paired devices. */
    val adbPublicKey: String by lazy {
        val modulus = publicKey.modulus
        val word = BigInteger.ONE.shiftLeft(32)
        val key = ByteBuffer.allocate(524).order(ByteOrder.LITTLE_ENDIAN)
            .putInt(KEY_BITS / 32)
            .putInt((word - modulus.modInverse(word)).toInt())
            .put(toLittleEndian(modulus, KEY_BITS / 8))
            .put(toLittleEndian(BigInteger.ONE.shiftLeft(2 * KEY_BITS).mod(modulus), KEY_BITS / 8))
            .putInt(publicKey.publicExponent.toInt())
        "${Base64.getEncoder().encodeToString(key.array())} $NAME"
    }

    /** Self-signed: adb looks only at the key inside it. */
    private val certificate: X509Certificate by lazy {
        val algorithm = der(0x30, SHA256_WITH_RSA, der(0x05))
        val name = der(0x30, der(0x31, der(0x30, COMMON_NAME, der(0x0c, NAME.toByteArray()))))
        val validity = der(0x30, der(0x17, "700101000000Z".toByteArray()), der(0x18, "99991231235959Z".toByteArray()))
        val body = der(0x30, der(0xa0, der(0x02, byteArrayOf(2))), der(0x02, byteArrayOf(1)), algorithm, name, validity, name, publicKey.encoded)
        val signature = Signature.getInstance("SHA256withRSA").run {
            initSign(privateKey)
            update(body)
            sign()
        }
        val certificate = der(0x30, body, algorithm, der(0x03, byteArrayOf(0), signature))
        CertificateFactory.getInstance("X.509").generateCertificate(ByteArrayInputStream(certificate)) as X509Certificate
    }

    /** Turns an open connection into a TLS one. Conscrypt comes with the app: Android's own hides the key export of pairing. */
    fun secure(socket: Socket, asClient: Boolean = true): SSLSocket {
        val context = SSLContext.getInstance("TLSv1.3", Conscrypt.newProvider())
        context.init(arrayOf(OwnKey()), arrayOf(AnyPeer), null)
        val secured = context.socketFactory.createSocket(socket, "127.0.0.1", socket.port, true) as SSLSocket
        secured.useClientMode = asClient
        if (!asClient) secured.needClientAuth = true
        secured.enabledProtocols = arrayOf("TLSv1.3")
        secured.startHandshake()
        return secured
    }

    private inner class OwnKey : X509ExtendedKeyManager() {
        override fun chooseClientAlias(types: Array<String>?, issuers: Array<Principal>?, socket: Socket?) = NAME
        override fun chooseEngineClientAlias(types: Array<String>?, issuers: Array<Principal>?, engine: SSLEngine?) = NAME
        override fun chooseServerAlias(type: String?, issuers: Array<Principal>?, socket: Socket?) = NAME
        override fun chooseEngineServerAlias(type: String?, issuers: Array<Principal>?, engine: SSLEngine?) = NAME
        override fun getClientAliases(type: String?, issuers: Array<Principal>?) = arrayOf(NAME)
        override fun getServerAliases(type: String?, issuers: Array<Principal>?) = arrayOf(NAME)
        override fun getCertificateChain(alias: String?) = arrayOf(certificate)
        override fun getPrivateKey(alias: String?): PrivateKey = privateKey
    }

    /**
     * adbd presents a certificate made on the spot, which says nothing: adb itself accepts any. While pairing, the
     * code proves who is on the other side. Afterwards the connection never leaves the phone.
     */
    @SuppressLint("CustomX509TrustManager", "TrustAllX509TrustManager")
    private object AnyPeer : X509TrustManager {
        override fun checkClientTrusted(chain: Array<X509Certificate>?, type: String?) = Unit
        override fun checkServerTrusted(chain: Array<X509Certificate>?, type: String?) = Unit
        override fun getAcceptedIssuers() = emptyArray<X509Certificate>()
    }

    companion object {
        const val NAME = "AndroidTimeMachine"
        private const val KEY_BITS = 2048
        private val SHA256_WITH_RSA = byteArrayOf(0x06, 0x09, 0x2a, 0x86.toByte(), 0x48, 0x86.toByte(), 0xf7.toByte(), 0x0d, 0x01, 0x01, 0x0b)
        private val COMMON_NAME = byteArrayOf(0x06, 0x03, 0x55, 0x04, 0x03)

        fun create(): AdbIdentity {
            val pair = KeyPairGenerator.getInstance("RSA").apply { initialize(KEY_BITS) }.generateKeyPair()
            return AdbIdentity(pair.private as RSAPrivateCrtKey)
        }

        fun decode(encoded: ByteArray) =
            AdbIdentity(KeyFactory.getInstance("RSA").generatePrivate(PKCS8EncodedKeySpec(encoded)) as RSAPrivateCrtKey)

        private fun der(tag: Int, vararg parts: ByteArray): ByteArray {
            val size = parts.sumOf { it.size }
            val length = when {
                size < 0x80 -> byteArrayOf(size.toByte())
                size < 0x100 -> byteArrayOf(0x81.toByte(), size.toByte())
                else -> byteArrayOf(0x82.toByte(), (size shr 8).toByte(), size.toByte())
            }
            return parts.fold(byteArrayOf(tag.toByte()) + length) { all, part -> all + part }
        }
    }
}
