package org.androidtimemachine.companion.backup

import android.content.Context
import android.content.pm.ApplicationInfo
import android.content.pm.PackageInfo
import android.content.pm.PackageManager
import android.database.Cursor
import android.graphics.Bitmap
import android.graphics.Canvas
import android.net.Uri
import android.provider.CalendarContract
import android.provider.CallLog
import android.provider.ContactsContract
import android.provider.Telephony
import android.util.Base64
import android.util.Base64OutputStream
import androidx.core.content.pm.PackageInfoCompat
import java.io.ByteArrayOutputStream
import java.io.File
import java.util.zip.ZipFile
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** Writes data that lives in content providers to files, using only the public Android interfaces. */
class Exporters(private val context: Context, private val folder: File) {
    private val resolver = context.contentResolver

    /** Exported file and its path in the snapshot. */
    data class Export(val file: File, val path: String)

    fun export(category: Category): List<Export> = when (category) {
        Category.CONTACTS -> contacts()
        Category.CALENDAR -> calendar()
        Category.MESSAGES -> messages()
        Category.CALL_LOG -> calls()
        Category.APP_INVENTORY -> inventory()
        else -> emptyList()
    }

    private fun target(path: String) = Export(File(folder, path).apply { parentFile?.mkdirs() }, path)

    private fun <T> query(uri: Uri, columns: Array<String>, order: String? = null, where: String? = null, read: (Cursor) -> T): List<T> =
        resolver.query(uri, columns, where, null, order)?.use { cursor ->
            buildList { while (cursor.moveToNext()) add(read(cursor)) }
        }.orEmpty()

    private fun contacts(): List<Export> {
        val keys = query(
            ContactsContract.Contacts.CONTENT_URI,
            arrayOf(ContactsContract.Contacts.LOOKUP_KEY),
            ContactsContract.Contacts.LOOKUP_KEY,
        ) { it.getString(0) }
        val export = target("data/contacts/contacts.vcf")
        export.file.outputStream().use { output ->
            // One at a time: a single damaged contact must not lose all the others.
            for (key in keys) {
                val uri = Uri.withAppendedPath(ContactsContract.Contacts.CONTENT_VCARD_URI, Uri.encode(key))
                runCatching { resolver.openInputStream(uri)?.use { it.readBytes() } }.getOrNull()?.let(output::write)
            }
        }
        return listOf(export)
    }

    private fun calendar(): List<Export> {
        val columns = arrayOf(
            CalendarContract.Events._ID, CalendarContract.Events.UID_2445, CalendarContract.Events.CALENDAR_DISPLAY_NAME,
            CalendarContract.Events.TITLE, CalendarContract.Events.EVENT_LOCATION, CalendarContract.Events.DESCRIPTION,
            CalendarContract.Events.DTSTART, CalendarContract.Events.DTEND, CalendarContract.Events.DURATION,
            CalendarContract.Events.ALL_DAY, CalendarContract.Events.EVENT_TIMEZONE, CalendarContract.Events.RRULE,
        )
        val events = query(CalendarContract.Events.CONTENT_URI, columns, CalendarContract.Events._ID, "deleted = 0") { row ->
            CalendarEvent(
                uid = row.getString(1) ?: "event-${row.getLong(0)}@android-time-machine",
                calendar = row.getString(2).orEmpty(),
                title = row.getString(3).orEmpty(),
                location = row.getString(4),
                description = row.getString(5),
                startMs = row.getLong(6),
                endMs = if (row.isNull(7)) null else row.getLong(7),
                duration = row.getString(8),
                allDay = row.getInt(9) != 0,
                timeZone = row.getString(10),
                recurrence = row.getString(11),
            )
        }
        val export = target("data/calendar/calendar.ics")
        export.file.writeText(Ics.write(events))
        return listOf(export)
    }

    private fun json(value: String?) = value?.let(::JsonPrimitive) ?: JsonNull

    private fun contactName(number: String?): String? {
        if (number.isNullOrEmpty() || !context.isGranted(Category.CONTACTS.permissions)) return null
        val uri = Uri.withAppendedPath(ContactsContract.PhoneLookup.CONTENT_FILTER_URI, Uri.encode(number))
        return query(uri, arrayOf(ContactsContract.PhoneLookup.DISPLAY_NAME)) { it.getString(0) }.firstOrNull()
    }

    private fun box(type: Int) = when (type) {
        Telephony.Sms.MESSAGE_TYPE_INBOX -> "inbox"
        Telephony.Sms.MESSAGE_TYPE_SENT -> "sent"
        Telephony.Sms.MESSAGE_TYPE_DRAFT -> "draft"
        else -> "outbox"
    }

    private fun messages(): List<Export> {
        val names = HashMap<String?, String?>()
        val sms = query(
            Telephony.Sms.CONTENT_URI,
            arrayOf(Telephony.Sms._ID, Telephony.Sms.THREAD_ID, Telephony.Sms.ADDRESS, Telephony.Sms.DATE, Telephony.Sms.TYPE, Telephony.Sms.BODY, Telephony.Sms.READ),
            Telephony.Sms._ID,
        ) { row ->
            val address = row.getString(2)
            buildJsonObject {
                put("kind", "sms")
                put("id", row.getLong(0))
                put("thread_id", row.getLong(1))
                put("address", json(address))
                put("contact_name", json(names.getOrPut(address) { contactName(address) }))
                put("date_ms", row.getLong(3))
                put("type", box(row.getInt(4)))
                put("body", json(row.getString(5)))
                put("read", row.getInt(6) != 0)
            }
        }
        val attachments = mutableListOf<Export>()
        val mms = query(
            Telephony.Mms.CONTENT_URI,
            arrayOf(Telephony.Mms._ID, Telephony.Mms.THREAD_ID, Telephony.Mms.DATE, Telephony.Mms.MESSAGE_BOX),
            Telephony.Mms._ID,
        ) { row -> mms(row.getLong(0), row.getLong(1), row.getLong(2) * 1000, row.getInt(3), names, attachments) }
        val export = target("data/messages/messages.json")
        export.file.writeText(JsonObject(mapOf("messages" to JsonArray(sms + mms))).toString())
        return attachments + export
    }

    private fun mms(
        id: Long, threadId: Long, dateMs: Long, box: Int, names: MutableMap<String?, String?>, attachments: MutableList<Export>,
    ): JsonObject {
        val incoming = box == Telephony.Mms.MESSAGE_BOX_INBOX
        // 137 is the sender and 151 the recipient, as defined by the MMS standard.
        val address = query(
            Uri.parse("content://mms/$id/addr"), arrayOf("address"), where = "type = ${if (incoming) 137 else 151}",
        ) { it.getString(0) }.firstOrNull()
        val text = StringBuilder()
        val files = mutableListOf<JsonPrimitive>()
        query(Uri.parse("content://mms/$id/part"), arrayOf("_id", "ct", "text")) { part ->
            val type = part.getString(1).orEmpty()
            when {
                type == "text/plain" -> text.append(part.getString(2).orEmpty())
                type == "application/smil" -> Unit
                else -> {
                    val extension = type.substringAfter('/', "bin").filter(Char::isLetterOrDigit).ifEmpty { "bin" }
                    val export = target("data/messages/attachments/${part.getLong(0)}.$extension")
                    val copied = runCatching {
                        resolver.openInputStream(Uri.parse("content://mms/part/${part.getLong(0)}"))!!.use { input ->
                            export.file.outputStream().use(input::copyTo)
                        }
                    }
                    if (copied.isSuccess) {
                        attachments += export
                        files += JsonPrimitive(export.path)
                    }
                }
            }
        }
        return buildJsonObject {
            put("kind", "mms")
            put("id", id)
            put("thread_id", threadId)
            put("address", json(address))
            put("contact_name", json(names.getOrPut(address) { contactName(address) }))
            put("date_ms", dateMs)
            put("type", box(box))
            put("body", text.toString())
            put("attachments", JsonArray(files))
        }
    }

    private fun calls(): List<Export> {
        val columns = arrayOf(CallLog.Calls.NUMBER, CallLog.Calls.CACHED_NAME, CallLog.Calls.DATE, CallLog.Calls.DURATION, CallLog.Calls.TYPE)
        val calls = query(CallLog.Calls.CONTENT_URI, columns, CallLog.Calls._ID) { row ->
            buildJsonObject {
                put("number", json(row.getString(0)?.takeIf { it.isNotEmpty() }))
                put("name", json(row.getString(1)?.takeIf { it.isNotEmpty() }))
                put("date_ms", row.getLong(2))
                put("duration_s", row.getLong(3))
                put(
                    "type",
                    when (row.getInt(4)) {
                        CallLog.Calls.INCOMING_TYPE, CallLog.Calls.ANSWERED_EXTERNALLY_TYPE -> "incoming"
                        CallLog.Calls.OUTGOING_TYPE -> "outgoing"
                        CallLog.Calls.MISSED_TYPE -> "missed"
                        CallLog.Calls.REJECTED_TYPE -> "rejected"
                        CallLog.Calls.BLOCKED_TYPE -> "blocked"
                        else -> "other"
                    },
                )
            }
        }
        val export = target("data/calls/calls.json")
        export.file.writeText(JsonObject(mapOf("calls" to JsonArray(calls))).toString())
        return listOf(export)
    }

    private fun inventory(): List<Export> {
        val manager = context.packageManager
        val apps = manager.getInstalledPackages(0).sortedBy { it.packageName }.mapNotNull { info ->
            val app = info.applicationInfo ?: return@mapNotNull null
            val files = apkFiles(info)
            buildJsonObject {
                put("package", info.packageName)
                put("label", app.loadLabel(manager).toString())
                put("version_name", json(info.versionName))
                put("version_code", PackageInfoCompat.getLongVersionCode(info))
                put("system", app.isSystem)
                put("installer", json(installer(manager, info.packageName)))
                put("first_install_ms", info.firstInstallTime)
                put("last_update_ms", info.lastUpdateTime)
                put("min_sdk", app.minSdkVersion)
                put("target_sdk", app.targetSdkVersion)
                put("size_bytes", files.sumOf { it.length() })
                put("native_abis", JsonArray(nativeAbis(files).map(::JsonPrimitive)))
                if (!app.isSystem) put("icon_png_base64", json(icon(manager, app)))
            }
        }
        val export = target("data/apps/inventory.json")
        export.file.writeText(JsonObject(mapOf("apps" to JsonArray(apps))).toString())
        return listOf(export)
    }

    private fun installer(manager: PackageManager, name: String): String? = runCatching {
        if (android.os.Build.VERSION.SDK_INT >= 30) {
            manager.getInstallSourceInfo(name).installingPackageName
        } else {
            @Suppress("DEPRECATION")
            manager.getInstallerPackageName(name)
        }
    }.getOrNull()

    /** Architectures of the native code. An application without any runs everywhere. */
    private fun nativeAbis(files: List<File>): List<String> = files.flatMap { file ->
        runCatching {
            ZipFile(file).use { zip ->
                zip.entries().asSequence().map { it.name }.filter { it.startsWith("lib/") }
                    .map { it.split('/')[1] }.toSet()
            }
        }.getOrDefault(emptySet())
    }.distinct().sorted()

    private fun icon(manager: PackageManager, app: ApplicationInfo): String? = runCatching {
        val bitmap = Bitmap.createBitmap(ICON_PIXELS, ICON_PIXELS, Bitmap.Config.ARGB_8888)
        app.loadIcon(manager).run {
            setBounds(0, 0, ICON_PIXELS, ICON_PIXELS)
            draw(Canvas(bitmap))
        }
        val output = ByteArrayOutputStream()
        Base64OutputStream(output, Base64.NO_WRAP).use { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }
        output.toString("US-ASCII")
    }.getOrNull()

    companion object {
        private const val ICON_PIXELS = 64

        private val ApplicationInfo.isSystem
            get() = flags and ApplicationInfo.FLAG_SYSTEM != 0 && flags and ApplicationInfo.FLAG_UPDATED_SYSTEM_APP == 0

        /** Base and split APKs, which Android lets every app read. */
        fun apkFiles(info: PackageInfo): List<File> =
            info.applicationInfo?.let { app -> (listOfNotNull(app.sourceDir) + app.splitSourceDirs.orEmpty()).map(::File) }.orEmpty()

        fun installedApks(context: Context): Sequence<Export> =
            context.packageManager.getInstalledPackages(0).asSequence()
                .filter { it.applicationInfo?.isSystem == false }
                .flatMap { info ->
                    val version = PackageInfoCompat.getLongVersionCode(info)
                    apkFiles(info).filter { it.canRead() }.map { Export(it, "apks/${info.packageName}/$version/${it.name}") }
                }
    }
}
