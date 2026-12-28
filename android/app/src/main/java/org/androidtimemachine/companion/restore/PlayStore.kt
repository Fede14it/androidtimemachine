package org.androidtimemachine.companion.restore

import android.content.Context
import android.content.Intent
import androidx.core.net.toUri

/**
 * The Play Store as other apps can use it. Google offers no way to install an application from there without the
 * person: an app can only open its page, or the smaller sheet of "inline installs", where they touch Install.
 */
object PlayStore {
    const val SOURCE = "play"
    private const val PACKAGE = "com.android.vending"

    /** What opens an application in the store, or null on a phone without it. */
    fun open(context: Context, name: String): Intent? = listOf(sheet(context, name), page(name))
        .firstOrNull { it.resolveActivity(context.packageManager) != null }

    /** Opens over this app. The store shows the whole page by itself when it cannot show the sheet. */
    private fun sheet(context: Context, name: String) = Intent(Intent.ACTION_VIEW, "https://play.google.com/d?id=$name".toUri())
        .setPackage(PACKAGE)
        .putExtra("overlay", true)
        .putExtra("callerId", context.packageName)

    private fun page(name: String) =
        Intent(Intent.ACTION_VIEW, "https://play.google.com/store/apps/details?id=$name".toUri()).setPackage(PACKAGE)
}
