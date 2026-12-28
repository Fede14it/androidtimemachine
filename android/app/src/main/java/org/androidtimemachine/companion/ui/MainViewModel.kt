package org.androidtimemachine.companion.ui

import android.app.Application
import android.os.Build
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import androidx.work.WorkInfo
import androidx.work.WorkManager
import java.time.Instant
import java.io.IOException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import org.androidtimemachine.companion.BuildConfig
import org.androidtimemachine.companion.CompanionApp
import org.androidtimemachine.companion.R
import org.androidtimemachine.companion.backup.LongWorker
import org.androidtimemachine.companion.backup.Schedule
import org.androidtimemachine.companion.backup.deviceInfo
import org.androidtimemachine.companion.data.Run
import org.androidtimemachine.companion.net.EnrollRequest
import org.androidtimemachine.companion.net.NotAuthorizedException
import org.androidtimemachine.companion.net.PairingCode
import org.androidtimemachine.companion.net.Policy
import org.androidtimemachine.companion.net.ServerClient
import org.androidtimemachine.companion.restore.RestoreWorker
import retrofit2.HttpException

enum class Stage { UNPAIRED, PENDING, READY, REVOKED }

data class UiState(
    val stage: Stage,
    val busy: Boolean = false,
    val error: String? = null,
    val policy: Policy? = null,
    val nextRun: Instant? = null,
    val restores: List<String> = emptyList(),
    val folders: Set<String> = emptySet(),
)

class MainViewModel(application: Application) : AndroidViewModel(application) {
    private val app = application as CompanionApp
    private val work = WorkManager.getInstance(app)

    private val mutableState = MutableStateFlow(
        UiState(
            stage = if (app.server.isPaired) Stage.READY else Stage.UNPAIRED,
            policy = app.preferences.policyJson?.let { runCatching { ServerClient.json.decodeFromString<Policy>(it) }.getOrNull() },
            folders = app.preferences.folders,
        ),
    )
    val state = mutableState.asStateFlow()

    val runs: StateFlow<List<Run>> =
        app.database.runs().recent().stateIn(viewModelScope, SharingStarted.WhileSubscribed(5000), emptyList())

    /** Progress text of the operation that is running or was asked for, or null when there is none. */
    val progress: StateFlow<String?> = work.getWorkInfosFlow(
        androidx.work.WorkQuery.fromUniqueWorkNames(Schedule.MANUAL, Schedule.PERIODIC, RestoreWorker.WORK),
    ).map { infos ->
        infos.firstOrNull { it.state == WorkInfo.State.RUNNING }?.let { it.progress.getString(LongWorker.PROGRESS).orEmpty() }
            ?: app.getString(R.string.progress_waiting)
                .takeIf { infos.any { it.state == WorkInfo.State.ENQUEUED && Schedule.MANUAL in it.tags } }
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5000), null)

    fun pair(qr: String) {
        val code = runCatching { ServerClient.json.decodeFromString<PairingCode>(qr) }.getOrNull()
        if (code == null || code.v != 1) fail(R.string.pair_invalid_qr) else pair(code.url, code.token)
    }

    fun pair(url: String, token: String) {
        val address = url.trim().trimEnd('/')
        if (!address.startsWith("https://") && !(BuildConfig.DEBUG && address.startsWith("http://"))) {
            fail(R.string.pair_needs_https)
            return
        }
        launch(unauthorized = R.string.pair_refused) {
            val request = EnrollRequest(token.trim(), app.preferences.installationId, Build.MODEL, app.deviceInfo())
            app.server.enroll(address, request)
            mutableState.update { it.copy(stage = Stage.PENDING) }
        }
    }

    fun refresh() {
        if (!app.server.isPaired) return
        launch {
            val approved = app.server.call { auth -> status(auth) }.status == "approved"
            if (!approved) {
                mutableState.update { it.copy(stage = Stage.PENDING) }
                return@launch
            }
            val answer = Schedule.synchronize(app)
            mutableState.update {
                it.copy(stage = Stage.READY, policy = answer.policy, restores = answer.restores, nextRun = Schedule.nextRun(app))
            }
        }
    }

    fun backupNow() {
        Schedule.runNow(app, wifiOnly = state.value.policy?.wifiOnly ?: true)
    }

    fun startRestore(id: String) {
        RestoreWorker.start(app, id)
        mutableState.update { it.copy(restores = it.restores - id) }
    }

    fun cancelWork() {
        work.cancelUniqueWork(Schedule.MANUAL)
        work.cancelUniqueWork(RestoreWorker.WORK)
    }

    fun setFolders(folders: Set<String>) {
        app.preferences.folders = folders
        mutableState.update { it.copy(folders = folders) }
    }

    fun unpair() {
        Schedule.cancelAll(app)
        app.server.forget()
        mutableState.value = UiState(Stage.UNPAIRED, folders = app.preferences.folders)
    }

    private fun fail(message: Int) = mutableState.update { it.copy(error = app.getString(message)) }

    private fun launch(unauthorized: Int? = null, block: suspend () -> Unit) {
        viewModelScope.launch {
            mutableState.update { it.copy(busy = true, error = null) }
            try {
                block()
            } catch (error: CancellationException) {
                throw error
            } catch (_: NotAuthorizedException) {
                mutableState.update { it.copy(stage = Stage.REVOKED) }
            } catch (error: HttpException) {
                if (error.code() == 401 && unauthorized != null) fail(unauthorized)
                else mutableState.update { it.copy(error = "HTTP ${error.code()}") }
            } catch (error: IOException) {
                val reason = error.message?.let { ": $it" }.orEmpty()
                mutableState.update { it.copy(error = app.getString(R.string.server_unreachable) + reason) }
            } catch (error: IllegalArgumentException) {
                mutableState.update { it.copy(error = error.message) }
            } finally {
                mutableState.update { it.copy(busy = false) }
            }
        }
    }
}
