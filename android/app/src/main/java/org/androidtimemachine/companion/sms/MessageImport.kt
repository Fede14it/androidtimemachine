package org.androidtimemachine.companion.sms

import android.provider.Telephony
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
data class ExportedMessages(val messages: List<ExportedMessage>)

/** A message as written by the backup: see docs/BACKUP_FORMAT.md. */
@Serializable
data class ExportedMessage(
    val kind: String = "sms",
    val address: String? = null,
    @SerialName("date_ms") val dateMs: Long,
    val type: String,
    val body: String? = null,
    val read: Boolean = true,
) {
    /**
     * Type of the row to write. Messages that were never sent become failed ones: as outgoing they could be
     * sent now, years later. Drafts are left out, because Android keeps one for each conversation and a
     * restored one would replace the one on the phone.
     */
    val smsType: Int?
        get() = when (type) {
            "inbox" -> Telephony.Sms.MESSAGE_TYPE_INBOX
            "sent" -> Telephony.Sms.MESSAGE_TYPE_SENT
            "outbox" -> Telephony.Sms.MESSAGE_TYPE_FAILED
            else -> null
        }
}

/** What makes two messages the same one, however the number is written. */
data class MessageKey(val address: String, val dateMs: Long, val type: Int, val body: String) {
    companion object {
        private const val SIGNIFICANT_DIGITS = 9

        fun of(address: String, dateMs: Long, type: Int, body: String?): MessageKey {
            val digits = address.filter(Char::isDigit)
            val isNumber = digits.length >= SIGNIFICANT_DIGITS && address.none(Char::isLetter)
            val unsent = listOf(Telephony.Sms.MESSAGE_TYPE_OUTBOX, Telephony.Sms.MESSAGE_TYPE_QUEUED)
            return MessageKey(
                address = if (isNumber) digits.takeLast(SIGNIFICANT_DIGITS) else address.trim().lowercase(),
                dateMs = dateMs,
                type = if (type in unsent) Telephony.Sms.MESSAGE_TYPE_FAILED else type,
                body = body.orEmpty(),
            )
        }
    }
}

class MessagePlan(val toImport: List<ExportedMessage>, val alreadyPresent: Int, val leftOut: Int) {
    companion object {
        /** Chooses what is missing on the phone. Importing twice, or after an interruption, adds no copies. */
        fun of(exported: List<ExportedMessage>, present: List<MessageKey>): MessagePlan {
            val available = present.groupingBy { it }.eachCount().toMutableMap()
            val toImport = mutableListOf<ExportedMessage>()
            var alreadyPresent = 0
            var leftOut = 0
            for (message in exported) {
                val type = message.smsType
                if (message.kind != "sms" || type == null || message.address.isNullOrBlank()) {
                    leftOut++
                    continue
                }
                val key = MessageKey.of(message.address, message.dateMs, type, message.body)
                val copies = available[key] ?: 0
                if (copies > 0) {
                    available[key] = copies - 1
                    alreadyPresent++
                } else {
                    toImport += message
                }
            }
            return MessagePlan(toImport, alreadyPresent, leftOut)
        }
    }
}
