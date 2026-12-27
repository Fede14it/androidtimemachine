package org.androidtimemachine.companion

import java.time.ZonedDateTime
import org.androidtimemachine.companion.backup.BackupEngine
import org.androidtimemachine.companion.backup.CalendarEvent
import org.androidtimemachine.companion.backup.Ics
import org.androidtimemachine.companion.backup.Schedule
import org.androidtimemachine.companion.net.HeartbeatResponse
import org.androidtimemachine.companion.net.Policy
import org.androidtimemachine.companion.net.ServerClient
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class FormatsTest {
    private val event = CalendarEvent(
        uid = "1", calendar = "Casa", title = "Cena, da Anna; ore 20", location = null, description = "riga 1\nriga 2",
        startMs = 1_767_294_000_000, endMs = 1_767_297_600_000, duration = null, allDay = false,
        timeZone = "Europe/Rome", recurrence = null,
    )

    @Test
    fun `single events are in UTC and special characters are escaped`() {
        val ics = Ics.write(listOf(event))
        assertTrue(ics, "DTSTART:20260101T190000Z\r\nDTEND:20260101T200000Z\r\n" in ics)
        assertTrue(ics, "SUMMARY:Cena\\, da Anna\\; ore 20\r\n" in ics)
        assertTrue(ics, "DESCRIPTION:riga 1\\nriga 2\r\n" in ics)
    }

    @Test
    fun `recurring events keep their time zone and duration`() {
        val ics = Ics.write(listOf(event.copy(endMs = null, duration = "PT1H", recurrence = "FREQ=WEEKLY")))
        assertTrue(ics, "DTSTART;TZID=Europe/Rome:20260101T200000\r\nDURATION:PT1H\r\nRRULE:FREQ=WEEKLY\r\n" in ics)
    }

    @Test
    fun `all day events have a date only`() {
        assertTrue("DTSTART;VALUE=DATE:20260101\r\n" in Ics.write(listOf(event.copy(allDay = true, startMs = 1_767_225_600_000))))
    }

    @Test
    fun `long lines are folded without breaking characters`() {
        val title = "è🎉".repeat(60)
        val lines = Ics.write(listOf(event.copy(title = title))).split("\r\n")
        assertTrue(lines.all { it.toByteArray().size <= 75 })
        assertTrue("SUMMARY:$title" in lines.joinToString("\n").replace("\n ", ""))
    }

    @Test
    fun `paths follow the rules of the server`() {
        assertTrue(BackupEngine.isValidPath("storage/DCIM/è bella 🎉.jpg"))
        for (path in listOf("storage//a", "storage/../a", "storage/a\nb", "storage/${"x".repeat(256)}", "storage/\uD800")) {
            assertFalse(path, BackupEngine.isValidPath(path))
        }
    }

    @Test
    fun `the first run waits for the preferred hour`() {
        val now = ZonedDateTime.parse("2026-01-01T23:30:00+01:00[Europe/Rome]")
        assertEquals(150, Schedule.initialDelay(Policy(preferredHour = 2), now).toMinutes())
        assertEquals(0, Schedule.initialDelay(Policy(preferredHour = 2, intervalHours = 6), now).toMinutes())
        assertEquals(0, Schedule.initialDelay(Policy(preferredHour = null), now).toMinutes())
    }

    @Test
    fun `unknown fields of a newer server are ignored`() {
        val answer = ServerClient.json.decodeFromString<HeartbeatResponse>(
            """{"policy":{"interval_hours":12,"max_file_mb":null,"future":1},"restores":["a"],"other":{}}""",
        )
        assertEquals(12, answer.policy.intervalHours)
        assertEquals(listOf("a"), answer.restores)
    }
}
