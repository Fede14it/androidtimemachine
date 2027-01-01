package org.androidtimemachine.companion.ui

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.provider.Settings
import android.text.format.DateUtils
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.FileProvider
import androidx.core.graphics.drawable.toBitmap
import androidx.core.net.toUri
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions
import java.io.File
import org.androidtimemachine.companion.CompanionApp
import org.androidtimemachine.companion.R
import org.androidtimemachine.companion.adb.PairingCode
import org.androidtimemachine.companion.adb.Wireless
import org.androidtimemachine.companion.backup.Category
import org.androidtimemachine.companion.backup.hasAllFilesAccess
import org.androidtimemachine.companion.backup.isBatteryUnrestricted
import org.androidtimemachine.companion.backup.isGranted
import org.androidtimemachine.companion.data.Run
import org.androidtimemachine.companion.net.Policy
import org.androidtimemachine.companion.restore.PlayStore
import org.androidtimemachine.companion.restore.RestoreTarget
import org.androidtimemachine.companion.restore.StoreApp

class MainActivity : ComponentActivity() {
    override fun onStart() {
        super.onStart()
        (application as CompanionApp).onScreen = true
    }

    override fun onStop() {
        (application as CompanionApp).onScreen = false
        super.onStop()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            MaterialTheme(if (isSystemInDarkTheme()) Dark else Light) {
                Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) { MainScreen() }
            }
        }
    }
}

private val Dark = darkColorScheme(
    primary = Color(0xFF9DB2FF), secondary = Color(0xFFC4A6FF), background = Color(0xFF0B0F1C),
    surface = Color(0xFF131829), surfaceContainerHighest = Color(0xFF1C2238),
)
private val Light = lightColorScheme(primary = Color(0xFF3B63F3), secondary = Color(0xFF7C3AED))

@Composable
fun MainScreen(model: MainViewModel = viewModel()) {
    val state by model.state.collectAsStateWithLifecycle()
    // Permissions are granted outside the app, so they are read again at every return.
    var visits by remember { mutableIntStateOf(0) }
    LifecycleResumeEffect(Unit) {
        visits++
        model.refresh()
        onPauseOrDispose { }
    }
    Column(
        Modifier.safeDrawingPadding().verticalScroll(rememberScrollState()).padding(20.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        Text(stringResource(R.string.app_name), style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.SemiBold)
        if (state.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        state.error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        when (state.stage) {
            Stage.UNPAIRED -> Pairing(state.busy, model::pair, model::pair)
            Stage.PENDING -> Section(stringResource(R.string.pending_title)) {
                Text(stringResource(R.string.pending_help))
                Button(onClick = model::refresh, enabled = !state.busy) { Text(stringResource(R.string.pending_check)) }
                Unpair(model::unpair)
            }
            Stage.REVOKED -> Section(stringResource(R.string.revoked_title)) {
                Text(stringResource(R.string.revoked_help))
                Button(onClick = model::unpair) { Text(stringResource(R.string.pair_connect)) }
            }
            Stage.READY -> Ready(model, state, visits)
        }
    }
}

@Composable
private fun Section(title: String, content: @Composable ColumnScope.() -> Unit) {
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text(title, style = MaterialTheme.typography.titleMedium)
            content()
        }
    }
}

@Composable
private fun Hint(text: String) =
    Text(text, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)

@Composable
private fun Pairing(busy: Boolean, onScan: (String) -> Unit, onManual: (String, String) -> Unit) {
    var server by rememberSaveable { mutableStateOf("https://") }
    var token by rememberSaveable { mutableStateOf("") }
    val prompt = stringResource(R.string.pair_scan_prompt)
    val scanner = rememberLauncherForActivityResult(ScanContract()) { result -> result.contents?.let(onScan) }
    Section(stringResource(R.string.pair_title)) {
        Text(stringResource(R.string.pair_help))
        Button(
            onClick = {
                scanner.launch(
                    ScanOptions().setDesiredBarcodeFormats(ScanOptions.QR_CODE).setPrompt(prompt).setBeepEnabled(false).setOrientationLocked(false),
                )
            },
            enabled = !busy,
        ) { Text(stringResource(R.string.pair_scan)) }
    }
    Section(stringResource(R.string.pair_manual)) {
        OutlinedTextField(server, { server = it }, Modifier.fillMaxWidth(), label = { Text(stringResource(R.string.pair_server)) }, singleLine = true)
        OutlinedTextField(token, { token = it }, Modifier.fillMaxWidth(), label = { Text(stringResource(R.string.pair_token)) }, singleLine = true)
        OutlinedButton(onClick = { onManual(server, token) }, enabled = !busy && token.isNotBlank()) { Text(stringResource(R.string.pair_connect)) }
    }
}

@Composable
private fun Ready(model: MainViewModel, state: UiState, visits: Int) {
    val progress by model.progress.collectAsStateWithLifecycle()
    val runs by model.runs.collectAsStateWithLifecycle()
    val context = LocalContext.current

    state.update?.let { release ->
        Section(stringResource(R.string.update_title)) {
            Text(stringResource(R.string.update_help, release.versionName))
            state.updateError?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            if (state.updating) LinearProgressIndicator(Modifier.fillMaxWidth())
            Button(onClick = { model.updateNow(release) }, enabled = progress == null && !state.updating) { Text(stringResource(R.string.update_now)) }
        }
    }
    for (id in state.restores) {
        Section(stringResource(R.string.restore_title)) {
            Text(stringResource(R.string.restore_help))
            Button(onClick = { model.startRestore(id) }, enabled = progress == null && context.hasAllFilesAccess()) {
                Text(stringResource(R.string.restore_start))
            }
            if (!context.hasAllFilesAccess()) Hint(stringResource(R.string.reason_no_file_access))
        }
    }
    if (state.apps.isNotEmpty()) RestoredApps(model, state, visits, enabled = progress == null)
    if (state.apps.isNotEmpty() && Wireless.supported) SilentInstall(model, state.apps.size, visits, enabled = progress == null && state.installing == null)
    if (state.wirelessUsed && progress == null && model.wireless.isOn() != false) {
        Section(stringResource(R.string.wireless_still_on_title)) {
            Text(stringResource(R.string.wireless_still_on))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = { model.leaveWireless(turnOff = true) }) { Text(stringResource(R.string.wireless_turn_off)) }
                TextButton(onClick = { model.leaveWireless(turnOff = false) }) { Text(stringResource(R.string.wireless_leave_on)) }
            }
        }
    }
    if (state.storeApps.isNotEmpty()) StoreApps(model, state.storeApps)
    for (chats in state.chats) Chats(chats, onDone = { model.chatsReopened(chats.name) })
    if (state.messages.isNotEmpty()) RestoredSms(model, state.messages, enabled = progress == null)
    state.smsAppToChoose?.let { name ->
        Section(stringResource(R.string.sms_give_back_title)) {
            Text(stringResource(R.string.sms_choose_again, name))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = { context.startActivity(Intent(Settings.ACTION_MANAGE_DEFAULT_APPS_SETTINGS)) }) { Text(stringResource(R.string.sms_open_settings)) }
                TextButton(onClick = model::keepSmsApp) { Text(stringResource(R.string.sms_keep)) }
            }
        }
    }
    Section(stringResource(R.string.work_running).takeIf { progress != null } ?: lastBackup(runs)) {
        val text = progress
        if (text != null) {
            LinearProgressIndicator(Modifier.fillMaxWidth())
            Text(text)
            OutlinedButton(onClick = model::cancelWork) { Text(stringResource(R.string.cancel)) }
        } else {
            Button(onClick = model::backupNow, modifier = Modifier.fillMaxWidth()) { Text(stringResource(R.string.backup_now)) }
            when {
                state.policy?.enabled == false -> Hint(stringResource(R.string.backup_disabled))
                state.nextRun != null -> Hint(stringResource(R.string.backup_next, moment(state.nextRun.toEpochMilli())))
            }
        }
        val contacts = remember(runs) { File(Environment.getExternalStorageDirectory(), RestoreTarget.CONTACTS).takeIf { it.exists() } }
        if (contacts != null) TextButton(onClick = { importContacts(context, contacts) }) { Text(stringResource(R.string.import_contacts)) }
    }
    Permissions(state.policy ?: Policy(), visits)
    Folders(state.folders, model::setFolders)
    Section(stringResource(R.string.contents_title)) {
        Hint(stringResource(R.string.contents_help))
        for (key in state.policy?.categories.orEmpty()) {
            val category = Category.of(key) ?: continue
            Column {
                Text(category.label)
                Hint(category.recovery)
            }
        }
    }
    if (runs.isNotEmpty()) {
        Section(stringResource(R.string.history_title)) {
            for (run in runs.take(8)) {
                Column {
                    Hint(moment(run.finishedAt))
                    Text(run.message, color = if (run.success) Color.Unspecified else MaterialTheme.colorScheme.error)
                }
            }
        }
    }
    Unpair(model::unpair)
}

/** Applications received from a backup. Android's own installer asks the person about each one. */
@Composable
private fun RestoredApps(model: MainViewModel, state: UiState, visits: Int, enabled: Boolean) {
    val context = LocalContext.current
    val allowed = remember(visits) { context.packageManager.canRequestPackageInstalls() }
    val idle = enabled && state.installing == null
    Section(stringResource(R.string.apps_title)) {
        Text(stringResource(R.string.apps_help))
        if (!allowed) {
            Hint(stringResource(R.string.apps_allow_help))
            Button(onClick = { context.open(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES) }) { Text(stringResource(R.string.apps_allow)) }
        } else if (state.apps.size > 1) {
            Button(onClick = { model.install(state.apps) }, enabled = idle) { Text(stringResource(R.string.apps_install_all, state.apps.size)) }
        }
        state.installing?.let {
            LinearProgressIndicator(Modifier.fillMaxWidth())
            Text(stringResource(R.string.apps_installing, it))
        }
        for (app in state.apps) {
            Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(12.dp), Alignment.CenterVertically) {
                val icon = remember(app) { app.icon?.toBitmap(96, 96)?.asImageBitmap() }
                if (icon != null) Image(icon, contentDescription = null, Modifier.size(36.dp))
                Column(Modifier.weight(1f)) {
                    Text(app.label)
                    app.error?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error) }
                    Row {
                        TextButton(onClick = { model.install(listOf(app)) }, enabled = idle && allowed) { Text(stringResource(R.string.apps_install)) }
                        TextButton(onClick = { model.discard(app) }, enabled = idle) { Text(stringResource(R.string.apps_discard)) }
                    }
                }
            }
        }
    }
}

/** The other way to install the same applications: once wireless debugging is paired, Android asks nothing. */
@SuppressLint("InlinedApi")
@Composable
private fun SilentInstall(model: MainViewModel, count: Int, visits: Int, enabled: Boolean) {
    val context = LocalContext.current
    val app = context.applicationContext as CompanionApp
    val changes by remember { model.wireless.changes() }.collectAsStateWithLifecycle(0L)
    val developer = remember(visits, changes) { model.wireless.developerOptions() }
    val on = remember(visits, changes) { model.wireless.isOn() }
    val message by PairingCode.message.collectAsStateWithLifecycle()
    val paired = remember(visits, enabled, message) { app.preferences.adbPaired }
    var code by rememberSaveable { mutableStateOf("") }
    var refused by remember { mutableStateOf(false) }
    val pair = {
        refused = !NotificationManagerCompat.from(context).areNotificationsEnabled()
        PairingCode.ask(context)
        if (!refused) context.openWirelessDebugging()
    }
    val permission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { pair() }
    Section(stringResource(R.string.wireless_title)) {
        Text(stringResource(R.string.wireless_help))
        message?.let { Text(it, color = MaterialTheme.colorScheme.primary) }
        when {
            !developer -> {
                Text(stringResource(R.string.wireless_developer))
                Button(onClick = { context.openSettings(Intent(Settings.ACTION_DEVICE_INFO_SETTINGS)) }) { Text(stringResource(R.string.wireless_open_info)) }
            }
            !paired -> {
                Text(stringResource(R.string.wireless_qr_help))
                Button(onClick = model::offerPairing, enabled = enabled) { Text(stringResource(R.string.wireless_qr)) }
                TextButton(onClick = context::openWirelessDebugging) { Text(stringResource(R.string.wireless_open_settings)) }
                Text(stringResource(R.string.wireless_steps))
                OutlinedButton(onClick = { if (Build.VERSION.SDK_INT >= 33) permission.launch(Manifest.permission.POST_NOTIFICATIONS) else pair() }, enabled = enabled) {
                    Text(stringResource(R.string.wireless_pair))
                }
                if (refused) Text(stringResource(R.string.wireless_needs_notifications), color = MaterialTheme.colorScheme.error)
                Text(stringResource(R.string.wireless_split_help))
                OutlinedTextField(
                    code, { code = it.filter(Char::isDigit).take(6) }, Modifier.fillMaxWidth(), singleLine = true,
                    label = { Text(stringResource(R.string.wireless_code_title)) }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                )
                OutlinedButton(onClick = { PairingCode.submit(context, code); code = "" }, enabled = enabled && code.length == 6) {
                    Text(stringResource(R.string.wireless_code_send))
                }
            }
            on == false -> {
                Text(stringResource(R.string.wireless_turn_on))
                Button(onClick = context::openWirelessDebugging) { Text(stringResource(R.string.wireless_open_settings)) }
            }
            else -> Button(onClick = model::installSilently, enabled = enabled) { Text(stringResource(R.string.wireless_install, count)) }
        }
    }
}

/** The page has no address of its own: this opens the one that contains it, at the right line where Android allows it. */
private fun Context.openWirelessDebugging() {
    val line = "toggle_adb_wireless"
    val intent = Intent(Settings.ACTION_APPLICATION_DEVELOPMENT_SETTINGS)
        .putExtra(":settings:fragment_args_key", line)
        .putExtra(":settings:show_fragment_args", Bundle().apply { putString(":settings:fragment_args_key", line) })
    openSettings(intent)
}

/** As an app of its own among the recent ones: opened inside this one, it would take its place there. */
private fun Context.openSettings(intent: Intent) =
    startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))

/** Applications to take from the Play Store, one page after the other: the store installs them in the meantime. */
@Composable
private fun StoreApps(model: MainViewModel, apps: List<StoreApp>) {
    val context = LocalContext.current
    var opened by rememberSaveable { mutableStateOf(emptyList<String>()) }
    // The sheet of the store asks to be started for a result, but the result says nothing about the installation.
    val store = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { model.refresh() }
    val available = remember(apps) { PlayStore.open(context, apps.first().name) != null }
    val open = { app: StoreApp ->
        PlayStore.open(context, app.name)?.let {
            store.launch(it)
            opened = opened - app.name + app.name
        }
    }
    Section(stringResource(R.string.store_title)) {
        Text(stringResource(if (available) R.string.store_help else R.string.store_missing))
        val next = apps.firstOrNull { it.name !in opened }
        if (available && next != null) Button(onClick = { open(next) }) { Text(stringResource(R.string.store_next, next.label)) }
        for (app in apps) {
            Column(Modifier.fillMaxWidth()) {
                Text(app.label)
                if (app.name in opened) Hint(stringResource(R.string.store_opened))
                Row {
                    TextButton(onClick = { open(app) }, enabled = available) { Text(stringResource(R.string.store_open)) }
                    TextButton(onClick = { model.unavailable(app) }) { Text(stringResource(R.string.store_unavailable)) }
                    TextButton(onClick = { model.discard(app) }) { Text(stringResource(R.string.apps_discard)) }
                }
            }
        }
    }
}

/** WhatsApp looks for the copy of its chats only while it is set up, so the person has to follow an order. */
@Composable
private fun Chats(chats: RestoredChats, onDone: () -> Unit) {
    val context = LocalContext.current
    Section(stringResource(R.string.chats_title, chats.label)) {
        if (!chats.present) {
            Text(stringResource(R.string.chats_missing, chats.label))
        } else {
            Text(stringResource(if (chats.installed) R.string.chats_installed else R.string.chats_install, chats.label))
            Text(stringResource(R.string.chats_steps))
            Hint(stringResource(R.string.chats_not_found))
            val open = if (chats.installed) context.packageManager.getLaunchIntentForPackage(chats.name) else PlayStore.open(context, chats.name)
            if (open != null) {
                Button(onClick = { context.startActivity(open) }) {
                    Text(stringResource(if (chats.installed) R.string.chats_open else R.string.chats_store, chats.label))
                }
            }
        }
        TextButton(onClick = onDone) { Text(stringResource(R.string.chats_done)) }
    }
}

@Composable
private fun RestoredSms(model: MainViewModel, restores: List<String>, enabled: Boolean) {
    var chosen by rememberSaveable { mutableStateOf<String?>(null) }
    val question = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { model.smsAnswered(chosen) }
    Section(stringResource(R.string.sms_title)) {
        Text(stringResource(R.string.sms_help))
        for (restoreId in restores) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(
                    onClick = {
                        chosen = restoreId
                        model.askForSms()?.let(question::launch)
                    },
                    enabled = enabled,
                ) { Text(stringResource(R.string.sms_import)) }
                TextButton(onClick = { model.discardMessages(restoreId) }, enabled = enabled) { Text(stringResource(R.string.apps_discard)) }
            }
        }
        Hint(stringResource(R.string.permission_restricted_help))
    }
}

@Composable
private fun lastBackup(runs: List<Run>): String {
    val last = runs.firstOrNull { it.kind == "backup" && it.success } ?: return stringResource(R.string.backup_never)
    return stringResource(R.string.backup_last, moment(last.finishedAt))
}

@Composable
private fun moment(ms: Long): String = DateUtils.formatDateTime(
    LocalContext.current, ms, DateUtils.FORMAT_SHOW_DATE or DateUtils.FORMAT_SHOW_TIME or DateUtils.FORMAT_ABBREV_MONTH,
)

@Composable
private fun Unpair(onConfirm: () -> Unit) {
    var asking by remember { mutableStateOf(false) }
    if (!asking) {
        TextButton(onClick = { asking = true }) { Text(stringResource(R.string.unpair)) }
    } else {
        Section(stringResource(R.string.unpair)) {
            Text(stringResource(R.string.unpair_help))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = onConfirm) { Text(stringResource(R.string.unpair)) }
                OutlinedButton(onClick = { asking = false }) { Text(stringResource(R.string.cancel)) }
            }
        }
    }
}

// --- permissions -------------------------------------------------------------------------------------

private class PermissionRow(
    val label: Int, val granted: Boolean, val needed: Boolean = true, val blocked: Boolean = false, val request: () -> Unit,
)

@SuppressLint("InlinedApi")
@Composable
private fun Permissions(policy: Policy, visits: Int) {
    val context = LocalContext.current
    var answers by remember { mutableIntStateOf(0) }
    // After some refusals Android stops asking: from then on only its settings can grant these.
    var blocked by rememberSaveable { mutableStateOf(emptyList<String>()) }
    val dialog = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { answer ->
        val refused = answer.filterValues { !it }.keys
        blocked = blocked - answer.keys + refused.filter { (context as? Activity)?.shouldShowRequestPermissionRationale(it) == false }
        answers++
    }
    val rows = remember(policy, visits, answers) {
        buildList {
            add(PermissionRow(R.string.permission_all_files, context.hasAllFilesAccess()) {
                if (Build.VERSION.SDK_INT >= 30) context.open(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION)
                else dialog.launch(arrayOf(Manifest.permission.WRITE_EXTERNAL_STORAGE))
            })
            add(PermissionRow(R.string.permission_battery, context.isBatteryUnrestricted()) {
                context.open(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS)
            })
            add(PermissionRow(R.string.permission_install, context.packageManager.canRequestPackageInstalls()) {
                context.open(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES)
            })
            fun runtime(label: Int, permissions: List<String>, needed: Boolean = true) {
                val settings = permissions.any { it in blocked }
                add(PermissionRow(label, context.isGranted(permissions), needed, settings) {
                    if (settings) context.open(Settings.ACTION_APPLICATION_DETAILS_SETTINGS) else dialog.launch(permissions.toTypedArray())
                })
            }
            if (Build.VERSION.SDK_INT >= 33) runtime(R.string.permission_notifications, listOf(Manifest.permission.POST_NOTIFICATIONS))
            // Also those that the chosen contents do not need, so that they can be granted beforehand.
            mapOf(
                Category.CONTACTS to R.string.permission_contacts,
                Category.CALENDAR to R.string.permission_calendar,
                Category.MESSAGES to R.string.permission_sms,
                Category.CALL_LOG to R.string.permission_call_log,
            ).forEach { (category, label) -> runtime(label, category.permissions, category.key in policy.categories) }
            if (policy.allowedSsids.isNotEmpty()) {
                // Android wants the foreground permission first, and the background one on its own.
                val fine = listOf(Manifest.permission.ACCESS_COARSE_LOCATION, Manifest.permission.ACCESS_FINE_LOCATION)
                runtime(R.string.permission_location, if (context.isGranted(fine)) listOf(Manifest.permission.ACCESS_BACKGROUND_LOCATION) else fine)
            }
        }
    }
    Section(stringResource(R.string.permissions_title)) {
        for (row in rows) {
            Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(12.dp), Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(stringResource(row.label))
                    if (row.label == R.string.permission_battery) Hint(stringResource(R.string.permission_battery_help))
                    if (row.label == R.string.permission_install) Hint(stringResource(R.string.permission_install_help))
                    if (!row.needed) Hint(stringResource(R.string.permission_not_needed))
                    if (row.blocked && !row.granted) Hint(stringResource(R.string.permission_blocked))
                }
                if (row.granted) Hint(stringResource(R.string.granted))
                else OutlinedButton(onClick = row.request) { Text(stringResource(if (row.blocked) R.string.permission_settings else R.string.grant)) }
            }
        }
        val restricted = listOf(R.string.permission_sms, R.string.permission_call_log)
        if (rows.any { it.label in restricted && !it.granted && (it.needed || it.blocked) }) {
            Hint(stringResource(R.string.permission_restricted_help))
        }
        TextButton(onClick = { context.open(Settings.ACTION_APPLICATION_DETAILS_SETTINGS) }) { Text(stringResource(R.string.app_info)) }
    }
}

private fun Context.open(action: String) {
    try {
        startActivity(Intent(action, "package:$packageName".toUri()))
    } catch (_: ActivityNotFoundException) {
        startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, "package:$packageName".toUri()))
    }
}

@Composable
private fun Folders(folders: Set<String>, onChange: (Set<String>) -> Unit) {
    val resolver = LocalContext.current.contentResolver
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { uri ->
        if (uri != null) {
            resolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
            onChange(folders + uri.toString())
        }
    }
    Section(stringResource(R.string.folders_title)) {
        for (folder in folders) {
            Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(12.dp), Alignment.CenterVertically) {
                Text(Uri.parse(folder).lastPathSegment.orEmpty().substringAfter(':'), Modifier.weight(1f))
                TextButton(onClick = {
                    runCatching { resolver.releasePersistableUriPermission(Uri.parse(folder), Intent.FLAG_GRANT_READ_URI_PERMISSION) }
                    onChange(folders - folder)
                }) { Text(stringResource(R.string.folders_remove)) }
            }
        }
        OutlinedButton(onClick = { picker.launch(null) }) { Text(stringResource(R.string.folders_add)) }
    }
}

/** Hands the file to the phone's own contacts app, which shows what it is about to import. */
private fun importContacts(context: Context, file: File) {
    val uri = FileProvider.getUriForFile(context, "${context.packageName}.files", file)
    val intent = Intent(Intent.ACTION_VIEW).setDataAndType(uri, "text/x-vcard").addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    try {
        context.startActivity(intent)
    } catch (_: ActivityNotFoundException) {
        // The file stays in Documents, where any app can open it.
    }
}
