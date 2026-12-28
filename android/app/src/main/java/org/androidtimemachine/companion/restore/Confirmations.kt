package org.androidtimemachine.companion.restore

import java.io.IOException
import org.androidtimemachine.companion.CompanionApp
import org.androidtimemachine.companion.net.NotAuthorizedException
import org.androidtimemachine.companion.net.RestoreItems
import org.androidtimemachine.companion.net.RestoredApp
import retrofit2.HttpException

/** Follows what waits for the person after a restore, and tells the server how it ended. */
class Confirmations(private val app: CompanionApp) {
    private val staging = app.staging
    private val installer = AppInstaller(app)

    /** Applications still to install. One that is there by now, however it got there, needs nothing else. */
    fun apps(): List<StagedApp> = staging.apps().filter { staged ->
        val present = (installer.installedVersion(staged.name) ?: -1) >= staged.version
        if (present) finish(staged, "installed")
        !present
    }

    suspend fun install(staged: StagedApp): InstallResult {
        val result = installer.install(staged)
        when (result) {
            InstallResult.Installed -> finish(staged, "installed")
            // It stays: the person may free some space or remove the other version, and try again.
            is InstallResult.Failed -> record(staged, "failed", result.reason)
            InstallResult.Declined -> Unit
        }
        return result
    }

    fun discard(staged: StagedApp) = finish(staged, "discarded")

    private fun finish(staged: StagedApp, state: String) {
        record(staged, state)
        staging.removeApp(staged)
    }

    private fun record(staged: StagedApp, state: String, detail: String = "") =
        staging.record(staged.restoreId, RestoreItems(apps = listOf(RestoredApp(staged.name, state, detail.take(1000)))))

    /** Outcomes that cannot be sent now are sent the next time. */
    suspend fun send() {
        for ((restoreId, items) in staging.unsent()) {
            try {
                app.server.call { auth ->
                    val answer = restoreItems(auth, restoreId, items)
                    if (!answer.isSuccessful) throw HttpException(answer)
                }
            } catch (error: HttpException) {
                // Other refusals mean that the server no longer has this restore.
                if (error.code() !in listOf(404, 409)) return
            } catch (_: NotAuthorizedException) {
                return
            } catch (_: IOException) {
                return
            }
            staging.sent(restoreId, items)
        }
    }
}
