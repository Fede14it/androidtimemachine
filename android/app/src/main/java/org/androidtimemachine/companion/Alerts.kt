package org.androidtimemachine.companion

import android.app.PendingIntent
import android.content.Context
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import org.androidtimemachine.companion.backup.LongWorker

/** Something the person should know now; it opens the app, or [open]. Silent when notifications are not allowed. */
fun Context.alert(id: Int, title: String, text: String, open: PendingIntent = LongWorker.openApp(this)) {
    val notification = NotificationCompat.Builder(this, CompanionApp.CHANNEL_ALERTS)
        .setSmallIcon(R.drawable.ic_notification)
        .setContentTitle(title)
        .setContentText(text)
        .setStyle(NotificationCompat.BigTextStyle().bigText(text))
        .setContentIntent(open)
        .setAutoCancel(true)
        .build()
    try {
        NotificationManagerCompat.from(this).notify(id, notification)
    } catch (_: SecurityException) {
        // Not allowed: the app shows the same things when it is opened.
    }
}
