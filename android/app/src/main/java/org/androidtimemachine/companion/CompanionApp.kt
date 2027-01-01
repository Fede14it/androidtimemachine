package org.androidtimemachine.companion

import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager
import java.io.File
import org.androidtimemachine.companion.data.CompanionDatabase
import org.androidtimemachine.companion.data.Preferences
import org.androidtimemachine.companion.net.ServerClient
import org.androidtimemachine.companion.restore.Staging

class CompanionApp : Application() {
    val preferences by lazy { Preferences(this) }
    val database by lazy { CompanionDatabase.open(this) }
    val server by lazy { ServerClient(preferences) }
    val staging by lazy { Staging(File(noBackupFilesDir, "restore")) }

    /** Whether the person has the app in front of them. */
    @Volatile
    var onScreen = false

    override fun onCreate() {
        super.onCreate()
        getSystemService(NotificationManager::class.java).createNotificationChannels(
            listOf(
                NotificationChannel(CHANNEL_WORK, getString(R.string.channel_backup), NotificationManager.IMPORTANCE_LOW),
                NotificationChannel(CHANNEL_ALERTS, getString(R.string.channel_alerts), NotificationManager.IMPORTANCE_DEFAULT),
                // Shown over the dialog with the code, so that it can be written there.
                NotificationChannel(CHANNEL_PAIRING, getString(R.string.channel_pairing), NotificationManager.IMPORTANCE_HIGH),
            ),
        )
    }

    companion object {
        const val CHANNEL_WORK = "work"
        const val CHANNEL_ALERTS = "alerts"
        const val CHANNEL_PAIRING = "pairing"
    }
}
