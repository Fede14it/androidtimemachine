package org.androidtimemachine.companion.ui

import android.app.Application
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.graphics.drawable.Drawable
import android.os.Build
import android.os.Environment
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import androidx.work.WorkInfo
import androidx.work.WorkManager
import androidx.work.await
import java.time.Instant
import java.io.IOException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.androidtimemachine.companion.BuildConfig
import org.androidtimemachine.companion.CompanionApp
import org.androidtimemachine.companion.R
import org.androidtimemachine.companion.adb.PairingCode as WirelessCode
import org.androidtimemachine.companion.adb.Wireless
import org.androidtimemachine.companion.backup.BackupJobService
import org.androidtimemachine.companion.backup.LongWorker
import org.androidtimemachine.companion.backup.Schedule
import org.androidtimemachine.companion.backup.deviceInfo
import org.androidtimemachine.companion.data.Run
import org.androidtimemachine.companion.net.AppRelease
import org.androidtimemachine.companion.net.EnrollRequest
import org.androidtimemachine.companion.net.NotAuthorizedException
import org.androidtimemachine.companion.net.PairingCode
import org.androidtimemachine.companion.net.Policy
import org.androidtimemachine.companion.net.RestoreItems
import org.androidtimemachine.companion.net.RestoredMessages
import org.androidtimemachine.companion.net.ServerClient
import org.androidtimemachine.companion.restore.AppInstaller
import org.androidtimemachine.companion.restore.Confirmations
import org.androidtimemachine.companion.restore.InstallResult
import org.androidtimemachine.companion.restore.RestoreWorker
import org.androidtimemachine.companion.restore.SilentInstallWorker
import org.androidtimemachine.companion.restore.StagedApp
import org.androidtimemachine.companion.restore.StoreApp
import org.androidtimemachine.companion.restore.WhatsAppChats
import org.androidtimemachine.companion.sms.MessageImportWorker
import org.androidtimemachine.companion.sms.TemporarySmsApp
import org.androidtimemachine.companion.update.UpdateWorker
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
    val apps: List<PendingApp> = emptyList(),
    /** Applications to install from the Play Store. */
    val storeApps: List<StoreApp> = emptyList(),
    /** Restores with messages to import. */
    val messages: List<String> = emptyList(),
    val chats: List<RestoredChats> = emptyList(),
    /** Name of the application being installed. */
    val installing: String? = null,
    /** The person's own app for messages, when it has to be chosen again. */
    val smsAppToChoose: String? = null,
    /** A newer version of this app, on the server. */
    val update: AppRelease? = null,
    val updating: Boolean = false,
    val updateError: String? = null,
    /** Wireless debugging was used here and may still be on. */
    val wirelessUsed: Boolean = false,
)

/** Chats of WhatsApp put back on the phone, to open there. `present` is false once something removed the copy. */
data class RestoredChats(val name: String, val label: String, val installed: Boolean, val present: Boolean)

class PendingApp(val staged: StagedApp, val label: String, val icon: Drawable?, val error: String?)

class MainViewModel(application: Application) : AndroidViewModel(application) {
    private val app = application as CompanionApp
    private val work = WorkManager.getInstance(app)

    private val confirmations = Confirmations(app)
    private val installer = AppInstaller(app)
    private val installErrors = mutableMapOf<StagedApp, String>()
    val wireless = Wireless(app)
    private var askingForSms = false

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
    val progress: StateFlow<String?> = combine(workProgress(), jobProgress()) { work, job -> job ?: work }
        .stateIn(viewModelScope, SharingStarted.WhileSubscribed(5000), null)

    private fun jobProgress(): Flow<String?> {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.UPSIDE_DOWN_CAKE) return flowOf(null)
        BackupJobService.restoreProgress(app)
        return BackupJobService.progress
    }

    private fun workProgress(): Flow<String?> = work.getWorkInfosFlow(
        androidx.work.WorkQuery.fromUniqueWorkNames(Schedule.MANUAL, Schedule.PERIODIC, RestoreWorker.WORK, SilentInstallWorker.WORK, MessageImportWorker.WORK),
    ).map { infos ->
        infos.firstOrNull { it.state == WorkInfo.State.RUNNING }?.let { it.progress.getString(LongWorker.PROGRESS).orEmpty() }
            ?: app.getString(R.string.progress_waiting)
                .takeIf { infos.any { it.state == WorkInfo.State.ENQUEUED && Schedule.MANUAL in it.tags } }
    }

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

    /** The store installs in the background, also after the person came back here. */
    private val installations = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            val name = intent.data?.schemeSpecificPart
            if (name in WhatsAppChats.packages || mutableState.value.storeApps.any { it.name == name }) settle()
        }
    }

    init {
        val added = IntentFilter(Intent.ACTION_PACKAGE_ADDED).apply { addDataScheme("package") }
        ContextCompat.registerReceiver(app, installations, added, ContextCompat.RECEIVER_NOT_EXPORTED)
        // A restore or an import that ends leaves something else to show.
        viewModelScope.launch { runs.collect { settle() } }
        viewModelScope.launch {
            // An update that waits for the app to be closed is not running.
            work.getWorkInfosForUniqueWorkFlow(UpdateWorker.WORK).collect { infos ->
                mutableState.update { state ->
                    state.copy(updating = infos.any { it.state == WorkInfo.State.RUNNING }, updateError = app.preferences.updateError)
                }
            }
        }
        viewModelScope.launch { progress.map { it == null }.distinctUntilChanged().collect { settle() } }
    }

    fun updateNow(release: AppRelease) = UpdateWorker.start(app, release)

    override fun onCleared() = app.unregisterReceiver(installations)

    /** Applies a change to what waits for the person, shows it and tells the server. */
    private fun settle(change: () -> Unit = {}) {
        viewModelScope.launch {
            withContext(Dispatchers.IO) { change() }
            showConfirmations()
            confirmations.send()
        }
    }

    fun refresh() {
        // Read first: once this is false, an import that was accepted is already registered.
        val asking = askingForSms
        viewModelScope.launch {
            // An import interrupted before it started must not keep the place of the person's own app.
            val importing = work.getWorkInfosForUniqueWorkFlow(MessageImportWorker.WORK).first().any { !it.state.isFinished }
            if (!importing && !asking && !askingForSms && TemporarySmsApp.isDefault(app)) TemporarySmsApp.release(app)
            showConfirmations()
        }
        if (!app.server.isPaired) return
        launch {
            val approved = app.server.call { auth -> status(auth) }.status == "approved"
            if (!approved) {
                mutableState.update { it.copy(stage = Stage.PENDING) }
                return@launch
            }
            showConfirmations()
            confirmations.send()
            val answer = Schedule.synchronize(app)
            mutableState.update {
                it.copy(
                    stage = Stage.READY, policy = answer.policy, restores = answer.restores, nextRun = Schedule.nextRun(app),
                    update = answer.appRelease?.takeIf { release -> release.versionCode > BuildConfig.VERSION_CODE },
                )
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

    private suspend fun showConfirmations() {
        val pending = withContext(Dispatchers.IO) {
            confirmations.apps().map { staged ->
                val (label, icon) = installer.describe(staged)
                PendingApp(staged, label, icon, installErrors[staged])
            }
        }
        val storeApps = withContext(Dispatchers.IO) { confirmations.storeApps() }
        val messages = app.staging.messages()
        val chats = withContext(Dispatchers.IO) {
            app.preferences.restoredChats.sorted().map { name ->
                RestoredChats(
                    name, WhatsAppChats.label(name), installer.installedVersion(name) != null,
                    WhatsAppChats.isPresent(Environment.getExternalStorageDirectory(), name),
                )
            }
        }
        if (pending.isEmpty() && storeApps.isEmpty() && messages.isEmpty() && chats.isEmpty()) NotificationManagerCompat.from(app).cancel(RestoreWorker.ALERT_CONFIRM)
        mutableState.update {
            it.copy(
                apps = pending, storeApps = storeApps, messages = messages, chats = chats,
                smsAppToChoose = TemporarySmsApp.appToChooseAgain(app), wirelessUsed = app.preferences.wirelessUsed,
            )
        }
    }

    /** One after the other: Android shows one question at a time, and a no stops the rest. */
    fun install(apps: List<PendingApp>) {
        if (mutableState.value.installing != null) return
        viewModelScope.launch {
            try {
                for (pending in apps) {
                    mutableState.update { it.copy(installing = pending.label) }
                    installErrors -= pending.staged
                    val result = confirmations.install(pending.staged)
                    if (result is InstallResult.Failed) installErrors[pending.staged] = result.reason
                    showConfirmations()
                    if (result == InstallResult.Declined) break
                }
            } finally {
                mutableState.update { it.copy(installing = null) }
            }
            confirmations.send()
        }
    }

    fun installSilently() {
        WirelessCode.clearMessage()
        SilentInstallWorker.start(app)
    }

    /** The dashboard shows a QR code, for the settings of this phone. */
    fun offerPairing() = launch { WirelessCode.offer(app) }

    fun leaveWireless(turnOff: Boolean) {
        app.preferences.wirelessUsed = false
        mutableState.update { it.copy(wirelessUsed = false) }
        if (turnOff) viewModelScope.launch { wireless.turnOff() }
    }

    fun discard(pending: PendingApp) = settle { confirmations.discard(pending.staged) }

    fun discard(storeApp: StoreApp) = settle { confirmations.discard(storeApp) }

    fun unavailable(storeApp: StoreApp) = settle { confirmations.unavailable(storeApp) }

    /** Android's question about the default app for messages, or null if it cannot be asked. */
    fun askForSms(): Intent? {
        val question = TemporarySmsApp.request(app)
        if (question == null) fail(R.string.sms_unavailable) else askingForSms = true
        return question
    }

    fun smsAnswered(restoreId: String?) {
        if (restoreId != null && TemporarySmsApp.isDefault(app)) {
            viewModelScope.launch {
                // Until the import is registered, the return to the app must not give the place back.
                try {
                    MessageImportWorker.start(app, restoreId).await()
                } finally {
                    askingForSms = false
                }
            }
        } else {
            askingForSms = false
            fail(R.string.sms_refused)
            viewModelScope.launch { TemporarySmsApp.release(app) }
        }
    }

    fun discardMessages(restoreId: String) {
        viewModelScope.launch {
            withContext(Dispatchers.IO) {
                app.staging.record(restoreId, RestoreItems(messages = RestoredMessages("discarded")))
                app.staging.messages(restoreId)?.delete()
            }
            showConfirmations()
            confirmations.send()
        }
    }

    fun chatsReopened(name: String) = settle { app.preferences.restoredChats -= name }

    fun keepSmsApp() {
        app.preferences.previousSmsApp = null
        mutableState.update { it.copy(smsAppToChoose = null) }
    }

    fun cancelWork() {
        work.cancelUniqueWork(MessageImportWorker.WORK)
        Schedule.cancelNow(app)
        work.cancelUniqueWork(RestoreWorker.WORK)
        work.cancelUniqueWork(SilentInstallWorker.WORK)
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
