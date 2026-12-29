package org.androidtimemachine.companion.backup

import android.Manifest

/** What can be backed up. Keys are shared with the server; `recovery` says how much comes back. */
enum class Category(
    val key: String,
    val label: String,
    val recovery: String,
    /** Folders relative to the shared storage. */
    val folders: List<String> = emptyList(),
    val permissions: List<String> = emptyList(),
) {
    DCIM("dcim", "Foto e video (DCIM)", "completo", listOf("DCIM")),
    PICTURES("pictures", "Immagini", "completo", listOf("Pictures")),
    SCREENSHOTS("screenshots", "Screenshot", "completo", listOf("DCIM/Screenshots", "Pictures/Screenshots")),
    MOVIES("movies", "Video", "completo", listOf("Movies")),
    MUSIC("music", "Musica", "completo", listOf("Music")),
    DOCUMENTS("documents", "Documenti", "completo", listOf("Documents")),
    DOWNLOAD("download", "Download", "completo", listOf("Download")),
    RECORDINGS(
        "recordings", "Registrazioni audio", "completo",
        listOf("Recordings", "Music/Recordings", "Voice Recorder"),
    ),
    WHATSAPP(
        "whatsapp", "Contenuti WhatsApp", "file multimediali e copia cifrata delle chat, da riaprire con WhatsApp",
        listOf("Android/media/com.whatsapp/WhatsApp", "Android/media/com.whatsapp.w4b/WhatsApp Business", "WhatsApp"),
    ),
    TELEGRAM(
        "telegram", "Contenuti Telegram", "solo i file salvati nella memoria condivisa",
        listOf("Android/media/org.telegram.messenger", "Pictures/Telegram", "Movies/Telegram", "Download/Telegram", "Telegram"),
    ),
    CUSTOM("custom", "Cartelle aggiunte", "completo"),
    CONTACTS("contacts", "Contatti", "completo, in formato VCF", permissions = listOf(Manifest.permission.READ_CONTACTS)),
    CALENDAR("calendar", "Calendari", "eventi, in formato ICS", permissions = listOf(Manifest.permission.READ_CALENDAR)),
    MESSAGES("messages", "SMS e MMS", "SMS reimportabili; MMS solo da consultare", permissions = listOf(Manifest.permission.READ_SMS)),
    CALL_LOG("call_log", "Registro chiamate", "consultazione dal browser", permissions = listOf(Manifest.permission.READ_CALL_LOG)),
    APP_INVENTORY("app_inventory", "Elenco applicazioni", "nomi e versioni, senza dati privati"),
    APKS("apks", "Pacchetti APK", "reinstallazione con conferma, senza dati privati"),
    ;

    companion object {
        fun of(key: String): Category? = entries.find { it.key == key }
    }
}
