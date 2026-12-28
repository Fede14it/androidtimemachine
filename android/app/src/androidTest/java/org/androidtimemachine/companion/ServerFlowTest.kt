package org.androidtimemachine.companion

import android.content.ContentValues
import android.content.Intent
import android.os.Build
import android.provider.CalendarContract
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.work.WorkInfo
import androidx.work.WorkManager
import java.util.TimeZone
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.androidtimemachine.companion.backup.BackupJobService
import org.androidtimemachine.companion.backup.Schedule
import org.androidtimemachine.companion.backup.deviceInfo
import org.androidtimemachine.companion.net.EnrollRequest
import org.androidtimemachine.companion.restore.RestoreWorker
import org.androidtimemachine.companion.ui.MainActivity
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeNotNull
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

/** The phone's side of tests/e2e/companion.py, which starts these steps one at a time with a real server. */
@RunWith(AndroidJUnit4::class)
class ServerFlowTest {
    private val arguments = InstrumentationRegistry.getArguments()
    private val app = InstrumentationRegistry.getInstrumentation().targetContext.applicationContext as CompanionApp

    @Before
    fun onlyWithServer() = assumeNotNull(arguments.getString("server"))

    @Test
    fun pair() = runBlocking {
        val token = arguments.getString("token")!!
        app.server.enroll(arguments.getString("server")!!, EnrollRequest(token, app.preferences.installationId, "Emulatore", app.deviceInfo()))
        assertEquals("pending", app.server.call { auth -> status(auth) }.status)
    }

    @Test
    fun addCalendarEvent() {
        val resolver = InstrumentationRegistry.getInstrumentation().targetContext.contentResolver
        val calendars = CalendarContract.Calendars.CONTENT_URI.buildUpon()
            .appendQueryParameter(CalendarContract.CALLER_IS_SYNCADAPTER, "true")
            .appendQueryParameter(CalendarContract.Calendars.ACCOUNT_NAME, "prova")
            .appendQueryParameter(CalendarContract.Calendars.ACCOUNT_TYPE, CalendarContract.ACCOUNT_TYPE_LOCAL).build()
        val calendar = resolver.insert(calendars, ContentValues().apply {
            put(CalendarContract.Calendars.ACCOUNT_NAME, "prova")
            put(CalendarContract.Calendars.ACCOUNT_TYPE, CalendarContract.ACCOUNT_TYPE_LOCAL)
            put(CalendarContract.Calendars.NAME, "prova")
            put(CalendarContract.Calendars.CALENDAR_DISPLAY_NAME, "Prova")
            put(CalendarContract.Calendars.CALENDAR_ACCESS_LEVEL, CalendarContract.Calendars.CAL_ACCESS_OWNER)
            put(CalendarContract.Calendars.OWNER_ACCOUNT, "prova")
        })!!
        val event = resolver.insert(CalendarContract.Events.CONTENT_URI, ContentValues().apply {
            put(CalendarContract.Events.CALENDAR_ID, calendar.lastPathSegment!!.toLong())
            put(CalendarContract.Events.TITLE, "Dentista")
            put(CalendarContract.Events.DTSTART, 1_767_294_000_000)
            put(CalendarContract.Events.DTEND, 1_767_297_600_000)
            put(CalendarContract.Events.EVENT_TIMEZONE, TimeZone.getDefault().id)
        })
        assertNotNull(event)
    }

    @Test
    fun backup() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            Schedule.runNow(app)!!.result.get()
            return waitFor(Schedule.MANUAL)
        }
        // Android accepts this kind of job only while the app is on the screen, which takes a moment to open.
        app.startActivity(Intent(app, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        val accepted = (1..120).any { BackupJobService.start(app, wifiOnly = false) || false.also { Thread.sleep(1000) } }
        assertTrue("Android refused the job", accepted)
        runBlocking {
            val waiting = app.getString(R.string.progress_waiting)
            var running = false
            val end = withTimeout(300_000) {
                BackupJobService.progress.first {
                    val stopped = running && it == waiting
                    running = it != waiting
                    it == null || stopped
                }
            }
            assertNull("interrupted", end)
            val last = app.database.runs().recent().first().firstOrNull()
            assertEquals(last?.message, true, last?.success)
        }
    }

    @Test
    fun restore() {
        val pending = runBlocking { Schedule.synchronize(app).restores }
        assertTrue("a restore is waiting", pending.isNotEmpty())
        RestoreWorker.start(app, pending.first()).result.get()
        waitFor(RestoreWorker.WORK)
    }

    private fun waitFor(work: String) = runBlocking {
        val state = withTimeout(300_000) {
            WorkManager.getInstance(app).getWorkInfosForUniqueWorkFlow(work).first { list ->
                list.isNotEmpty() && list.all { it.state.isFinished || it.runAttemptCount > 0 && it.state == WorkInfo.State.ENQUEUED }
            }.last().state
        }
        val last = app.database.runs().recent().first().firstOrNull()
        assertEquals(last?.message, WorkInfo.State.SUCCEEDED, state)
        assertEquals(last?.message, true, last?.success)
    }
}
