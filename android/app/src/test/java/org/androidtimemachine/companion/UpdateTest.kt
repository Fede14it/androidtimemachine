package org.androidtimemachine.companion

import android.content.pm.ApplicationInfo
import android.content.pm.PackageInfo
import org.androidtimemachine.companion.net.AppRelease
import org.androidtimemachine.companion.net.HeartbeatResponse
import org.androidtimemachine.companion.net.ServerClient
import org.androidtimemachine.companion.update.SelfUpdate
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class UpdateTest {
    private val release = AppRelease(versionCode = 1_002_003, versionName = "1.2.3", size = 10, sha256 = "00")

    private fun found(name: String = "app", debuggable: Boolean = false) = PackageInfo().apply {
        packageName = name
        applicationInfo = ApplicationInfo().apply { if (debuggable) flags = ApplicationInfo.FLAG_DEBUGGABLE }
    }

    @Test
    fun `a published version does not take the place of a test one`() {
        assertEquals(R.string.update_invalid, SelfUpdate.problem("app", false, found("altro"), release))
        // The classes of Android have no version here: 0 is what they answer.
        val same = release.copy(versionCode = 0)
        assertEquals(R.string.update_invalid, SelfUpdate.problem("app", false, found(), release))
        assertNull(SelfUpdate.problem("app", false, found(), same))
        assertNull(SelfUpdate.problem("app", true, found(debuggable = true), same))
        assertEquals(R.string.update_other_kind, SelfUpdate.problem("app", true, found(), same))
        assertEquals(R.string.update_other_kind, SelfUpdate.problem("app", false, found(debuggable = true), same))
    }

    @Test
    fun `servers without releases are understood`() {
        val answer = """{"policy": {}, "restores": []}"""
        assertNull(ServerClient.json.decodeFromString<HeartbeatResponse>(answer).appRelease)
        val offered = """{"policy": {}, "restores": [], "app_release": {"version_code": 1002003, "version_name": "1.2.3", "size": 10, "sha256": "00"}}"""
        assertEquals(release, ServerClient.json.decodeFromString<HeartbeatResponse>(offered).appRelease)
    }
}
