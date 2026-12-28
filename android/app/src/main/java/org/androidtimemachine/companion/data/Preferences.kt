package org.androidtimemachine.companion.data

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import androidx.core.content.edit
import java.security.KeyStore
import java.util.UUID
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** Settings of this installation. The refresh token is encrypted with a key held by Android Keystore. */
class Preferences(context: Context) {
    private val store = context.getSharedPreferences("companion", Context.MODE_PRIVATE)

    /** Random, so that it identifies this installation without exposing anything about the phone. */
    val installationId: String
        get() = store.getString(INSTALLATION, null)
            ?: UUID.randomUUID().toString().also { store.edit(commit = true) { putString(INSTALLATION, it) } }

    val serverUrl: String? get() = store.getString(SERVER, null)

    var refreshToken: String?
        get() = store.getString(TOKEN, null)?.let { runCatching { decrypt(it) }.getOrNull() }
        // Written synchronously: the server has already invalidated the token that this one replaces.
        set(value) = store.edit(commit = true) { if (value == null) remove(TOKEN) else putString(TOKEN, encrypt(value)) }

    var policyJson: String?
        get() = store.getString(POLICY, null)
        set(value) = store.edit { putString(POLICY, value) }

    /** Folders chosen with the Storage Access Framework, as tree URIs. */
    var folders: Set<String>
        get() = store.getStringSet(FOLDERS, null)?.toSet().orEmpty()
        set(value) = store.edit { putStringSet(FOLDERS, value) }

    /** Default app for messages before an import took its place. */
    var previousSmsApp: String?
        get() = store.getString(SMS_APP, null)
        set(value) = store.edit(commit = true) { putString(SMS_APP, value) }

    /** Attempts in a row of the backup asked for by the person that did not finish. */
    var failedAttempts: Int
        get() = store.getInt(FAILED_ATTEMPTS, 0)
        set(value) = store.edit { putInt(FAILED_ATTEMPTS, value) }

    fun pair(serverUrl: String, refreshToken: String) {
        store.edit(commit = true) { putString(SERVER, serverUrl) }
        this.refreshToken = refreshToken
    }

    fun unpair() = store.edit(commit = true) {
        remove(SERVER)
        remove(TOKEN)
        remove(POLICY)
    }

    private fun key(): SecretKey {
        val keystore = KeyStore.getInstance(KEYSTORE).apply { load(null) }
        (keystore.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        val spec = KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .build()
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, KEYSTORE).run {
            init(spec)
            generateKey()
        }
    }

    private fun encrypt(value: String): String {
        val cipher = Cipher.getInstance(TRANSFORMATION).apply { init(Cipher.ENCRYPT_MODE, key()) }
        return Base64.encodeToString(cipher.iv + cipher.doFinal(value.toByteArray()), Base64.NO_WRAP)
    }

    private fun decrypt(value: String): String {
        val raw = Base64.decode(value, Base64.NO_WRAP)
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, raw, 0, IV_BYTES))
        return String(cipher.doFinal(raw, IV_BYTES, raw.size - IV_BYTES))
    }

    private companion object {
        const val INSTALLATION = "installation_id"
        const val SERVER = "server_url"
        const val TOKEN = "refresh_token"
        const val POLICY = "policy"
        const val FOLDERS = "folders"
        const val SMS_APP = "previous_sms_app"
        const val FAILED_ATTEMPTS = "failed_attempts"
        const val KEYSTORE = "AndroidKeyStore"
        const val ALIAS = "atm-credentials"
        const val TRANSFORMATION = "AES/GCM/NoPadding"
        const val IV_BYTES = 12
    }
}
