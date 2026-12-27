package org.androidtimemachine.companion.backup

import java.time.Instant
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter

data class CalendarEvent(
    val uid: String,
    val calendar: String,
    val title: String,
    val location: String?,
    val description: String?,
    val startMs: Long,
    val endMs: Long?,
    val duration: String?,
    val allDay: Boolean,
    val timeZone: String?,
    val recurrence: String?,
)

/** iCalendar (RFC 5545) writer. */
object Ics {
    private val utc = DateTimeFormatter.ofPattern("yyyyMMdd'T'HHmmss'Z'").withZone(ZoneOffset.UTC)
    private val local = DateTimeFormatter.ofPattern("yyyyMMdd'T'HHmmss")
    private val day = DateTimeFormatter.ofPattern("yyyyMMdd").withZone(ZoneOffset.UTC)

    fun write(events: List<CalendarEvent>): String = buildString {
        line("BEGIN:VCALENDAR")
        line("VERSION:2.0")
        line("PRODID:-//Android Time Machine//Companion//IT")
        for (event in events) {
            line("BEGIN:VEVENT")
            line("UID:${escape(event.uid)}")
            line("DTSTAMP:${utc.format(Instant.ofEpochMilli(event.startMs))}")
            line("DTSTART${time(event, event.startMs)}")
            // Android gives recurring events a duration, and the others an end.
            when {
                event.endMs != null -> line("DTEND${time(event, event.endMs)}")
                !event.duration.isNullOrEmpty() -> line("DURATION:${event.duration}")
            }
            event.recurrence?.takeIf { it.isNotEmpty() }?.let { line("RRULE:$it") }
            line("SUMMARY:${escape(event.title)}")
            event.location?.takeIf { it.isNotEmpty() }?.let { line("LOCATION:${escape(it)}") }
            event.description?.takeIf { it.isNotEmpty() }?.let { line("DESCRIPTION:${escape(it)}") }
            line("CATEGORIES:${escape(event.calendar)}")
            line("END:VEVENT")
        }
        line("END:VCALENDAR")
    }

    private fun time(event: CalendarEvent, ms: Long): String {
        val instant = Instant.ofEpochMilli(ms)
        if (event.allDay) return ";VALUE=DATE:${day.format(instant)}"
        // A recurring event must keep its zone, or it would shift by an hour with daylight saving time.
        val zone = event.timeZone?.takeIf { !event.recurrence.isNullOrEmpty() }?.let { runCatching { ZoneId.of(it) }.getOrNull() }
        return if (zone == null) ":${utc.format(instant)}" else ";TZID=${zone.id}:${local.format(instant.atZone(zone))}"
    }

    private fun escape(text: String) =
        text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "").replace("\n", "\\n")

    /** Lines are folded at 75 bytes, never inside a character. */
    private fun StringBuilder.line(text: String) {
        var width = 0
        var index = 0
        while (index < text.length) {
            val codePoint = text.codePointAt(index)
            val piece = String(Character.toChars(codePoint))
            val bytes = piece.toByteArray().size
            if (width + bytes > 75) {
                append("\r\n ")
                width = 1
            }
            append(piece)
            width += bytes
            index += piece.length
        }
        append("\r\n")
    }
}
