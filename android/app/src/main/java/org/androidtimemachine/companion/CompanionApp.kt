package org.androidtimemachine.companion

import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager
import org.androidtimemachine.companion.data.CompanionDatabase
import org.androidtimemachine.companion.data.Preferences
import org.androidtimemachine.companion.net.ServerClient

class CompanionApp : Application() {
    val preferences by lazy { Preferences(this) }
    val database by lazy { CompanionDatabase.open(this) }
    val server by lazy { ServerClient(preferences) }

    override fun onCreate() {
        super.onCreate()
        getSystemService(NotificationManager::class.java).createNotificationChannels(
            listOf(
                NotificationChannel(CHANNEL_WORK, getString(R.string.channel_backup), NotificationManager.IMPORTANCE_LOW),
                NotificationChannel(CHANNEL_ALERTS, getString(R.string.channel_alerts), NotificationManager.IMPORTANCE_DEFAULT),
            ),
        )
    }

    companion object {
        const val CHANNEL_WORK = "work"
        const val CHANNEL_ALERTS = "alerts"
    }
}
