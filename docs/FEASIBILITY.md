# Studio di fattibilità

Verifica svolta a dicembre 2026 sulle fonti indicate in fondo. Telefono di riferimento: Galaxy S26 Ultra senza
root.

## Conclusione

Il progetto è realizzabile, con un limite netto: **senza root si salva tutto ciò che appartiene alla persona,
ma non i dati privati delle applicazioni**. Android isola ogni applicazione dalle altre e nessun permesso
ordinario supera quell'isolamento. Di conseguenza un «telefono virtuale» creato da un backup contiene file,
contatti, messaggi e applicazioni reinstallate, ma le applicazioni si aprono come appena installate.

| Obiettivo | Esito |
| --- | --- |
| Backup automatici, incrementali e versionati dei file | Realizzabile, implementato |
| Cronologia navigabile e recupero di singoli file | Realizzabile, implementato |
| Contatti, calendari, SMS, chiamate, elenco delle app, APK | Realizzabile con permessi concessi a mano |
| Orario esatto dei backup | Non garantibile: decide Android (Doze, WorkManager) |
| Dati privati di altre app senza root | Non realizzabile |
| Copia avviabile e identica del telefono | Non realizzabile |
| Android virtuale con la parte recuperabile | Realizzabile, vedi [VIRTUAL_RECOVERY](VIRTUAL_RECOVERY.md) |

## Perché non si può fare di più senza root

- **`adb backup`** non è una soluzione universale: da Android 12 i dati delle applicazioni che puntano ad
  Android 12 o successivi sono esclusi, e ogni applicazione può rifiutare la copia.
- **Auto Backup di Google** conserva solo l'ultima copia, fino a 25 MB per applicazione, in uno spazio Drive
  che né l'utente né altre applicazioni possono leggere. Resta utile accanto a questo progetto, non al suo
  posto.
- **Restore Credentials** ripristina gli accessi solo per l'applicazione che ha creato la chiave.
- **Android Keystore** lega le chiavi all'hardware: non si esportano nemmeno con root.
- **Smart Switch** copia più cose perché è un'applicazione di sistema di Samsung, ma il suo formato non è
  documentato e non offre cronologia. Le sue copie possono essere archiviate come semplici file.
- **Root sul Galaxy S26 Ultra** non è uno scenario realistico: da One UI 8 Samsung ha rimosso lo sblocco del
  bootloader. Comprometterebbe inoltre Knox e le applicazioni bancarie.

## Motore di backup

Richiesti: deduplicazione, cifratura, verifica, lettura di singoli file, formato aperto.

| | restic | Kopia |
| --- | --- | --- |
| Cifratura e deduplicazione | Sì | Sì |
| Verifica dei dati | `check`, anche a campione | `verify`, più correzione d'errore |
| Snapshot da file già noti | `--parent` con dimensione e data | Simile |
| Formato documentato e stabile | Sì, con implementazioni indipendenti | Sì, una sola implementazione |
| Server con utenti e interfaccia | No | Sì, ma non serve: la fornisce questo progetto |

Scelto **restic**, perché i backup restano leggibili anche senza questo progetto, con un programma diffuso.

Il telefono non esegue restic: su Android 10 e successivi un'applicazione non può eseguire programmi scaricati e
l'accesso ai file passa da interfacce diverse. L'app invia solo i contenuti nuovi e il server compone lo
snapshot. La prova iniziale ha confermato che restic può riusare i dati dello snapshot precedente senza
rileggerli, quindi il server **non conserva una copia in chiaro del telefono**.

## Android virtuale

| Soluzione | A favore | Contro |
| --- | --- | --- |
| **Android Emulator** | Immagini ufficiali, KVM, traduzione ARM nelle immagini Google da Android 11, nessun privilegio oltre a `/dev/kvm` | Licenza per sviluppo e prova, non per offrire un servizio commerciale |
| Cuttlefish | AOSP, schermo WebRTC incluso | Installazione più complessa, niente traduzione ARM garantita |
| ReDroid | Leggero, in container | Container privilegiato e moduli del kernel condivisi con l'host |
| Waydroid | Buone prestazioni | Richiede una sessione Wayland, pensato per il desktop |

Scelto **Android Emulator** in una macchina virtuale dedicata. ReDroid è scartato come predefinito perché un
container privilegiato con dati personali e applicazioni non fidate non offre un isolamento adeguato.

Limiti comuni a tutte: le applicazioni con solo codice ARM possono non funzionare, quelle che usano Play
Integrity o DRM possono rifiutarsi di partire, e il progetto non tenta di aggirare questi controlli.

## Reinstallare le app dal Play Store

| Strada | Esito |
| --- | --- |
| [Google Play Developer API](https://developers.google.com/android-publisher) | Gestisce solo le app pubblicate da chi la usa: non installa nulla sui telefoni |
| [Installazione remota per aziende](https://developers.google.com/android/work/play/emm-api/distribute) | Installa senza tocchi, ma solo su telefoni gestiti da un'organizzazione, con account Google Play gestiti; le nuove registrazioni all'API Play EMM sono chiuse |
| API interna del Play Store, ricostruita da progetti come [Aurora Store](https://github.com/whyorean/AuroraStore) | Non documentata né autorizzata da Google: può smettere di funzionare in ogni momento, e chiederebbe di affidare a questo progetto l'accesso a un account Google |
| [Scheda di installazione del Play Store](https://developer.android.com/distribute/marketing-tools/inline-installs) | Pubblica e documentata: un tocco su **Installa** per ogni app |

Scelta l'ultima, con la copia nel backup per le app che il Play Store non ha.

## Installare gli APK senza conferme

| Strada | Esito |
| --- | --- |
| Amministratore del dispositivo | Blocca lo schermo e cancella il telefono, ma non installa app |
| [Proprietario del dispositivo](https://developer.android.com/work/dpc/dedicated-devices/cookbook) | Installa senza conferme, ma si imposta solo su un telefono appena azzerato o senza account |
| [Shizuku](https://shizuku.rikka.app/) | Installa senza conferme, ma è un'altra app da installare e avviare a ogni riavvio |
| **[Debug wireless](https://developer.android.com/tools/adb#wireless)** del telefono verso sé stesso | Installa senza conferme da Android 11, senza computer |

Scelta l'ultima, con un client ADB dentro l'app limitato a ciò che serve. Le librerie esistenti sono distribuite solo da
JitPack o non sanno associarsi con il codice; la cifratura TLS viene da [Conscrypt](https://github.com/google/conscrypt)
(Apache-2.0), perché quella di Android non permette alle app di esportare la chiave che l'associazione richiede.

- I dati privati delle app restano irraggiungibili: i poteri di `adb` non bastano a leggerli.
- La [verifica degli sviluppatori](https://developer.android.com/developer-verification/guides/faq) non cambia le
  installazioni con ADB.
- Google [discute se limitare](https://www.androidauthority.com/google-android-on-device-adb-changes-discussion-3691371/)
  l'uso di ADB dal telefono verso sé stesso: se accadesse, resterebbero la conferma di Android e il Play Store.

## Distribuzione dell'app

- L'accesso a tutti i file, agli SMS e al registro chiamate non è compatibile con le regole del Play Store
  per questo tipo di app: si installa come APK.
- Da Android 13 le applicazioni installate da file devono essere sbloccate da «Consenti impostazioni con
  restrizioni» prima di poter ricevere alcuni permessi.
- La verifica degli sviluppatori introdotta da Google è attiva dal 30 settembre 2026 in alcuni paesi e sarà estesa nel
  2027. Resta possibile installare con ADB, con un account a distribuzione limitata o con la procedura avanzata.
- Un servizio in primo piano di tipo `dataSync` può durare al massimo 6 ore al giorno. Il backup avviato a mano usa per
  questo un [trasferimento avviato dall'utente](https://developer.android.com/develop/background-work/background-tasks/uidt),
  disponibile da Android 14; quelli automatici no, perché Android lo accetta solo con l'app aperta. Riprendono sempre da
  dove erano.

## Fonti

- [Auto Backup](https://developer.android.com/identity/data/autobackup),
  [Restore Credentials](https://developer.android.com/identity/sign-in/restore-credentials),
  [cambiamenti di Android 12](https://developer.android.com/about/versions/12/behavior-changes-12)
- [Durata dei servizi in primo piano](https://developer.android.com/develop/background-work/services/fgs/timeout)
- [Impostazioni con restrizioni](https://support.google.com/android/answer/12623953),
  [verifica degli sviluppatori](https://support.google.com/android-developer-console/answer/16561738)
- [Smart Switch](https://www.samsung.com/au/apps/smart-switch/faq/)
- [restic](https://restic.readthedocs.io), [Kopia](https://kopia.io/docs/),
  [ReDroid](https://github.com/remote-android/redroid-doc), [Cuttlefish](https://source.android.com/docs/devices/cuttlefish),
  [Waydroid](https://docs.waydro.id)
