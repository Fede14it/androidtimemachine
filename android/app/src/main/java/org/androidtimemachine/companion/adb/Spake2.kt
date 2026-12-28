package org.androidtimemachine.companion.adb

import java.math.BigInteger
import java.security.MessageDigest
import java.security.SecureRandom

/**
 * The key exchange of BoringSSL's spake25519.cc, which Android uses to pair with a code: SPAKE2 on edwards25519.
 *
 * BigInteger does not run in constant time. Here that is acceptable: a code is valid once and for the minutes its
 * dialog is open, and both ends of the exchange are on the same phone.
 */
class Spake2(private val role: Role, private val myName: ByteArray, private val theirName: ByteArray, password: ByteArray) {
    enum class Role { CLIENT, SERVER }

    private val passwordHash = sha512(password)
    private val passwordScalar = withoutCofactor(littleEndian(passwordHash).mod(ORDER))
    private val secret = littleEndian(ByteArray(64).also(SecureRandom()::nextBytes)).mod(ORDER).shiftLeft(3)

    /** What to send to the other side. */
    val message: ByteArray = (BASE * secret + mask(role) * passwordScalar).encode()

    /** The shared key, 64 bytes. It is the same on the two sides only if the password was. */
    fun key(theirMessage: ByteArray): ByteArray {
        val other = if (role == Role.CLIENT) Role.SERVER else Role.CLIENT
        val shared = (Point.decode(theirMessage) + (mask(other) * passwordScalar).negated()) * secret
        val transcript = if (role == Role.CLIENT) listOf(myName, theirName, message, theirMessage) else listOf(theirName, myName, theirMessage, message)
        val digest = MessageDigest.getInstance("SHA-512")
        for (part in transcript + listOf(shared.encode(), passwordHash)) {
            digest.update(toLittleEndian(part.size.toBigInteger(), 8))
            digest.update(part)
        }
        return digest.digest()
    }

    /** A point of the curve, in extended coordinates. */
    private class Point(val x: BigInteger, val y: BigInteger, val z: BigInteger, val t: BigInteger) {
        operator fun plus(other: Point): Point {
            val a = ((y - x) * (other.y - other.x)).mod(P)
            val b = ((y + x) * (other.y + other.x)).mod(P)
            val c = (t * other.t * D2).mod(P)
            val d = (z * other.z).shiftLeft(1).mod(P)
            val (e, f, g, h) = listOf(b - a, d - c, d + c, b + a)
            return Point((e * f).mod(P), (g * h).mod(P), (f * g).mod(P), (e * h).mod(P))
        }

        operator fun times(scalar: BigInteger): Point {
            var result = Point(BigInteger.ZERO, BigInteger.ONE, BigInteger.ONE, BigInteger.ZERO)
            for (bit in scalar.bitLength() - 1 downTo 0) {
                result += result
                if (scalar.testBit(bit)) result += this
            }
            return result
        }

        fun negated() = Point((P - x).mod(P), y, z, (P - t).mod(P))

        fun encode(): ByteArray {
            val inverse = z.modInverse(P)
            val bytes = toLittleEndian((y * inverse).mod(P), 32)
            if ((x * inverse).mod(P).testBit(0)) bytes[31] = (bytes[31].toInt() or 0x80).toByte()
            return bytes
        }

        companion object {
            fun decode(bytes: ByteArray): Point {
                require(bytes.size == 32) { "point of ${bytes.size} bytes" }
                val y = littleEndian(bytes).clearBit(255)
                val square = y * y
                // x² = (y² - 1) / (d·y² + 1)
                val ratio = ((square - BigInteger.ONE) * (D * square + BigInteger.ONE).modInverse(P)).mod(P)
                var x = ratio.modPow((P + 3.toBigInteger()).shiftRight(3), P)
                if ((x * x).mod(P) != ratio) x = (x * SQRT_MINUS_ONE).mod(P)
                require((x * x).mod(P) == ratio) { "not a point of the curve" }
                if (x.testBit(0) != (bytes[31] < 0)) x = (P - x).mod(P)
                return Point(x, y.mod(P), BigInteger.ONE, (x * y).mod(P))
            }
        }
    }

    private companion object {
        val P: BigInteger = BigInteger.ONE.shiftLeft(255) - 19.toBigInteger()
        val ORDER: BigInteger = BigInteger.ONE.shiftLeft(252) + BigInteger("27742317777372353535851937790883648493")
        val D: BigInteger = ((-121665).toBigInteger() * 121666.toBigInteger().modInverse(P)).mod(P)
        val D2: BigInteger = D.shiftLeft(1).mod(P)
        val SQRT_MINUS_ONE: BigInteger = 2.toBigInteger().modPow((P - BigInteger.ONE).shiftRight(2), P)

        val BASE = Point.decode(hex("5866666666666666666666666666666666666666666666666666666666666666"))
        // The points M and N of spake25519.cc.
        val CLIENT_MASK = Point.decode(hex("5ada7e4bf6ddd9adb6626d32131c6b5c51a1e347a3478f53cfcf441b88eed12e"))
        val SERVER_MASK = Point.decode(hex("10e3df0ae37d8e7a99b5fe74b44672103dbddcbd06af680d71329a11693bc778"))

        fun mask(role: Role) = if (role == Role.CLIENT) CLIENT_MASK else SERVER_MASK

        /** Adds multiples of the order until the last three bits are zero, as BoringSSL does. */
        fun withoutCofactor(scalar: BigInteger): BigInteger =
            (0..2).fold(scalar) { value, bit -> if (value.testBit(bit)) value + ORDER.shiftLeft(bit) else value }

        fun sha512(data: ByteArray): ByteArray = MessageDigest.getInstance("SHA-512").digest(data)
        fun littleEndian(bytes: ByteArray) = BigInteger(1, bytes.reversedArray())
        fun hex(text: String) = text.chunked(2).map { it.toInt(16).toByte() }.toByteArray()
    }
}

internal fun toLittleEndian(value: BigInteger, size: Int): ByteArray {
    val bytes = value.toByteArray().reversedArray()
    return ByteArray(size) { bytes.getOrElse(it) { 0 } }
}
