package org.androidtimemachine.companion.sms

import android.app.Activity
import android.app.Service
import android.app.role.RoleManager
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import android.os.IBinder
import android.provider.Telephony
import android.telephony.SubscriptionManager
import android.widget.Toast
import kotlinx.coroutines.delay
import org.androidtimemachine.companion.CompanionApp
import org.androidtimemachine.companion.R
import org.androidtimemachine.companion.alert

/**
 * Android lets only the default app for messages write SMS, so this app takes that place while it imports.
 *
 * The parts that Android asks of such an app are switched off in the manifest and on only for the import.
 * Switching them off again gives the place back at once: Android then chooses the phone's own app.
 */
object TemporarySmsApp {
    private val parts = listOf(
        SmsReceiver::class.java, MmsReceiver::class.java, QuickReplyService::class.java, ComposeActivity::class.java,
    )

    // Not Telephony.Sms.getDefaultSmsPackage: it answers "none" when Android has yet to give the permissions of the role.
    fun isDefault(context: Context) = context.getSystemService(RoleManager::class.java).isRoleHeld(RoleManager.ROLE_SMS)

    private fun switchParts(context: Context, state: Int) {
        for (part in parts) {
            context.packageManager.setComponentEnabledSetting(ComponentName(context, part), state, PackageManager.DONT_KILL_APP)
        }
    }

    /** Android's question to the person, or null on a device without SMS. */
    fun request(app: CompanionApp): Intent? {
        val roles = app.getSystemService(RoleManager::class.java)
        if (!roles.isRoleAvailable(RoleManager.ROLE_SMS)) return null
        val current = Telephony.Sms.getDefaultSmsPackage(app)
        if (current != null && current != app.packageName) app.preferences.previousSmsApp = current
        switchParts(app, PackageManager.COMPONENT_ENABLED_STATE_ENABLED)
        return roles.createRequestRoleIntent(RoleManager.ROLE_SMS)
    }

    /** Gives the place back. Android may stop this app when it takes away the permissions that came with it. */
    suspend fun release(context: Context) {
        val held = isDefault(context)
        switchParts(context, PackageManager.COMPONENT_ENABLED_STATE_DEFAULT)
        if (!held) return
        // For a moment no app has the place: Android gives it to the next one a little later.
        for (attempt in 1..60) {
            if (Telephony.Sms.getDefaultSmsPackage(context) !in listOf(null, context.packageName)) return
            delay(500)
        }
        if (isDefault(context)) context.alert(ALERT_RELEASE, context.getString(R.string.sms_give_back_title), context.getString(R.string.sms_give_back_help))
    }

    /** The app the person used before, if Android chose another one, or none, after the import. */
    fun appToChooseAgain(app: CompanionApp): String? {
        val previous = app.preferences.previousSmsApp ?: return null
        val current = Telephony.Sms.getDefaultSmsPackage(app)
        if (isDefault(app)) return null  // Still importing: the place is given back at the end.
        val label = runCatching { app.packageManager.run { getApplicationInfo(previous, 0).loadLabel(this).toString() } }.getOrNull()
        if (label == null || current == previous) {
            app.preferences.previousSmsApp = null
            return null
        }
        return label
    }

    const val ALERT_RELEASE = 6
    const val ALERT_MMS = 7
    const val ALERT_REPLY = 8
}

/** An SMS that arrives during the import: only the default app receives it, so it has to be saved here. */
class SmsReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Telephony.Sms.Intents.SMS_DELIVER_ACTION) return
        val parts = Telephony.Sms.Intents.getMessagesFromIntent(intent)?.filterNotNull().orEmpty()
        val first = parts.firstOrNull() ?: return
        val body = parts.joinToString("") { it.displayMessageBody.orEmpty() }
        val sender = first.displayOriginatingAddress.orEmpty()
        val row = ContentValues().apply {
            put(Telephony.Sms.ADDRESS, sender)
            put(Telephony.Sms.BODY, body)
            put(Telephony.Sms.DATE, System.currentTimeMillis())
            put(Telephony.Sms.DATE_SENT, first.timestampMillis)
            put(Telephony.Sms.PROTOCOL, first.protocolIdentifier)
            put(Telephony.Sms.SERVICE_CENTER, first.serviceCenterAddress)
            put(Telephony.Sms.READ, 0)
            put(Telephony.Sms.SEEN, 0)
            val subscription = intent.getIntExtra(SubscriptionManager.EXTRA_SUBSCRIPTION_INDEX, SubscriptionManager.INVALID_SUBSCRIPTION_ID)
            if (subscription != SubscriptionManager.INVALID_SUBSCRIPTION_ID) put(Telephony.Sms.SUBSCRIPTION_ID, subscription)
        }
        context.contentResolver.insert(Telephony.Sms.Inbox.CONTENT_URI, row)
        context.alert((sender + first.timestampMillis).hashCode(), context.getString(R.string.sms_received, sender), body)
    }
}

/** Downloading an MMS takes a whole messaging app. The person is told that one was missed. */
class MmsReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Telephony.Sms.Intents.WAP_PUSH_DELIVER_ACTION) return
        context.alert(TemporarySmsApp.ALERT_MMS, context.getString(R.string.mms_missed_title), context.getString(R.string.mms_missed))
    }
}

/** Answers written while declining a call are not sent during the import. */
class QuickReplyService : Service() {
    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        alert(TemporarySmsApp.ALERT_REPLY, getString(R.string.app_name), getString(R.string.sms_not_sent))
        stopSelf(startId)
        return START_NOT_STICKY
    }
}

/** Another app asked to write a message during the import. */
class ComposeActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Toast.makeText(this, R.string.sms_not_sent, Toast.LENGTH_LONG).show()
        finish()
    }
}
