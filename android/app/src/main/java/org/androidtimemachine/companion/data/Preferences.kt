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

    /** Key that the phone's wireless debugging knows after the pairing: whoever has it can act as `adb shell`. */
    var adbKey: ByteArray?
        get() = store.getString(ADB_KEY, null)?.let { runCatching { Base64.decode(decrypt(it), Base64.NO_WRAP) }.getOrNull() }
        set(value) = store.edit(commit = true) {
            if (value == null) remove(ADB_KEY) else putString(ADB_KEY, encrypt(Base64.encodeToString(value, Base64.NO_WRAP)))
        }

    var adbPaired: Boolean
        get() = store.getBoolean(ADB_PAIRED, false)
        set(value) = store.edit(commit = true) { putBoolean(ADB_PAIRED, value) }

    /** Wireless debugging served an installation, and the person has not said yet whether to leave it on. */
    var wirelessUsed: Boolean
        get() = store.getBoolean(WIRELESS_USED, false)
        set(value) = store.edit { putBoolean(WIRELESS_USED, value) }

    /** Packages of WhatsApp whose chats were restored and still have to be opened there. */
    var restoredChats: Set<String>
        get() = store.getStringSet(CHATS, null)?.toSet().orEmpty()
        set(value) = store.edit(commit = true) { putStringSet(CHATS, value) }

    /** Attempts in a row of the backup asked for by the person that did not finish. */
    var failedAttempts: Int
        get() = store.getInt(FAILED_ATTEMPTS, 0)
        set(value) = store.edit { putInt(FAILED_ATTEMPTS, value) }

    /** Until then the app does not try to update itself: Android asked the person, or refused. */
    var updateHeldUntil: Long
        get() = store.getLong(UPDATE_HELD, 0)
        set(value) = store.edit(commit = true) { putLong(UPDATE_HELD, value) }

    var updateError: String?
        get() = store.getString(UPDATE_ERROR, null)
        set(value) = store.edit(commit = true) { putString(UPDATE_ERROR, value) }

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
        const val ADB_KEY = "adb_key"
        const val ADB_PAIRED = "adb_paired"
        const val WIRELESS_USED = "wireless_used"
        const val CHATS = "restored_chats"
        const val FAILED_ATTEMPTS = "failed_attempts"
        const val UPDATE_HELD = "update_held_until"
        const val UPDATE_ERROR = "update_error"
        const val KEYSTORE = "AndroidKeyStore"
        const val ALIAS = "atm-credentials"
        const val TRANSFORMATION = "AES/GCM/NoPadding"
        const val IV_BYTES = 12
    }
}
