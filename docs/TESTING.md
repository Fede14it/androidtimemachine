# Prove eseguite

Aggiornato al 28 dicembre 2026. Le prove automatiche si ripetono a ogni modifica (`.github/workflows/ci.yml`).

## Quali prove partono nella CI

Come per le [release](RELEASES.md), partono solo i job di ciò che è cambiato. Li sceglie `scripts/changed-parts.sh`.

| Cambia | Job |
| --- | --- |
| `backend/` | `backend`, `phone` |
| `frontend/` | `frontend`, `phone` |
| `android/` | `android`, `phone` |
| `virtualization/` | `backend`, `phone` |
| `tests/e2e/`, `docker-compose.yml`, `.env.example`, `scripts/init-env.sh` | `phone` |
| `scripts/atm_agent.py` | `backend` |
| Solo i test di `backend/` o i test unitari di `android/` | Il loro job, senza `phone` |
| La CI stessa (`ci.yml`, `changed-parts.sh`) | Tutti |
| Solo documentazione o altri script | Nessuno |

`phone` prova app e server insieme, quindi serve quando cambia uno dei due; se l'app non è cambiata, `android` la compila
soltanto, senza ripeterne i test. Una pull request si confronta con `main`; `main` con l'ultimo commit che ha superato la
CI, così una modifica la cui prova è fallita o è stata annullata viene riprovata. Nel dubbio parte tutto, e anche
avviando la CI a mano.

## Scenari di accettazione

«Client di riferimento» è `scripts/atm_agent.py`, che usa lo stesso protocollo dell'app. «App» è l'APK vero su un
telefono Android 15 virtuale, contro il server avviato con Docker Compose.

| # | Scenario | Client di riferimento | App |
| --- | --- | --- | --- |
| 1 | Registrazione di uno smartphone | Superato | Superato |
| 2 | Backup iniziale | Superato | Superato |
| 3 | Modifica di un file | Superato | Superato |
| 4 | Secondo backup incrementale | Superato | Superato |
| 5 | Recupero della versione precedente | Superato | Superato |
| 6 | Recupero di un file cancellato | Superato | Superato |
| 7 | Ripresa di un invio interrotto | Superato | Superato: rete tolta durante l'invio, ripreso da solo quando torna |
| 8 | Rilevamento di un backup corrotto | Superato: un repository danneggiato di proposito | Non riguarda l'app |
| 9 | Ripristino su un secondo dispositivo | Superato | Ripristino sullo stesso telefono superato; su un secondo telefono non provato |
| 10 | Android virtuale con dati recuperati | | Superato dalla dashboard: 17 file identici, contatti, messaggi, chiamate e 4 app reinstallate senza dati |
| 11 | Consultazione senza il telefono | Superato, anche nel browser | Non riguarda l'app |
| 12 | Ricostruzione del server da una copia | Superato a mano: 4 backup e 130 file con hash identici | Non riguarda l'app |

In tutti i casi i file ripristinati sono stati confrontati con gli originali tramite SHA-256.

## Altre prove

| Area | Cosa è stato provato |
| --- | --- |
| Backend | Test con PostgreSQL, Valkey e restic reali: isolamento tra utenti, ruoli, sessioni, limiti ai tentativi, percorsi malevoli, retention, OIDC con provider simulato, webhook, SMTP e metriche con server locali |
| Dashboard | Tutte le 17 pagine aperte in Chromium, tema scuro e chiaro, larghezza da telefono, associazione completa, aggiornamento in tempo reale |
| Contatti | Confronto tra due versioni: aggiunti, modificati, eliminati, rinominati, numeri scritti in modo diverso; nel browser, con esportazione di un contatto eliminato |
| Permessi dell'app | Su un Android 12 virtuale: tutti elencati, concessione, due rifiuti con passaggio alle impostazioni e ritorno, stato aggiornato sul server. Non provati: telefoni reali |
| Reinstallazione di app | Su un Android 12 virtuale: pacchetto scaricato, verificato e installato dopo la conferma di Android; esito nella dashboard. Non provati: APK divisi, telefoni reali |
| App senza conferme | Su un Android 14 virtuale, dal telefono stesso: associazione al debug wireless con il codice scritto nella notifica, poi due app installate senza alcuna domanda, una delle quali con APK divisi. Un'app rovinata non ferma le altre e il motivo arriva al server; il debug si spegne dall'app. Su un Android 15 virtuale, in automatico: associazione, un'app installata, debug spento. Lo scambio di chiavi è stato provato anche con `adb pair` di Google. Non provati: telefoni reali, Blocco automatico di Samsung, profilo di lavoro |
| App dal Play Store | Su un Android 12 virtuale, con un'app di prova al posto del Play Store: scheda aperta con i parametri previsti, app riconosciute dopo l'installazione, app già presenti, «Non c'è» e telefono senza Play Store; esito nella dashboard. Scelta tra APK e Play Store, per tutte le app e per una sola, provata nel browser con dati simulati. Con il Play Store vero, su un Galaxy M51 con Android 12: un'app reinstallata e segnata nella dashboard. Non provati: più app di seguito dal Play Store vero, altri modelli e versioni di Android |
| Importazione di SMS | Su un Android 12 virtuale: 1.004 messaggi importati, bozza e MMS lasciati nel backup, letti e non letti conservati, app dei messaggi tornata da sola quella di prima; una seconda importazione non crea doppioni. Su un Android 15 virtuale: 7 messaggi importati, 2 lasciati nel backup, ruolo restituito. Non provati: SMS in arrivo durante l'importazione, telefoni reali |
| Chat di WhatsApp | Su un Android 12 virtuale: copia di `Databases` e `Backups` con file di prova, ripristino con gli stessi nomi, copia diversa già presente messa da parte, file letti e modificati da un'app di prova installata dopo al posto di WhatsApp; guida nell'app, anche dopo la disinstallazione. Riapertura nel vero WhatsApp: vedi la prova su un telefono vero. Non provati: WhatsApp Business, il passaggio a un altro telefono, il backup crittografato end-to-end |
| Telefoni virtuali | Android 15 in emulatore, usato da Chrome: video, tocco e tasto Home; nessun accesso a Internet senza rete; porte di ADB chiuse all'esterno; snapshot salvato, ripreso ed eliminato; dati conservati dopo lo spegnimento; testo dalla tastiera, rotazione, scambio di file, riavvio, telefono di emergenza con Internet e aggiornato all'ultimo backup. Scadenza provata senza emulatore |
| Docker Compose | Avvio da zero, controlli di salute, copia e ricostruzione |
| Copia esterna | Cartella locale. Lo script rifiuta di sovrascrivere un'installazione esistente |
| App | Test unitari di formati, cartelle, esclusioni, percorsi e pianificazione; lint di Android |
| App, backup avviato a mano da Android 14 | Android 15 virtuale: backup in 3 tappe, ripresa da sola dopo l'interruzione di Android, annullamento, server spento per 10 secondi durante l'invio e accesso scaduto senza interruzioni. La durata oltre le 6 ore non è provata |
| Quantità di dati | Client di riferimento con 4 invii insieme: 64.015 file e 24 GB in 7 tappe da 3 GB, con un video da 6 GB. Area di lavoro al massimo di 8,2 GB: una tappa più il file più grande |

## Prova su un telefono vero

Galaxy M51 senza root con Android 12, server con Docker Desktop su Windows, 28 dicembre 2026. Il collegamento passava
dal debug wireless (`adb reverse`), quindi le velocità non valgono per un collegamento diretto. L'app inviava ancora un
file alla volta, tranne nell'ultima prova.

| Prova | Risultato |
| --- | --- |
| Primo backup di tutti i file accessibili | 25.646 file, 22 GB, 87 minuti, nessun errore; 10 file a caso identici agli originali |
| Backup a tappe | 3 tappe intermedie da circa 6,5 GB e quella finale completa |
| Velocità | 4,2 MB/s in media; 4-14 MB/s con foto e video, circa 11 file al secondo con i file piccoli |
| Secondo backup senza modifiche | 0 byte inviati, 2 minuti, quasi tutti per la lettura sul telefono |
| Ripristino di un file modificato | La versione precedente torna accanto a quella nuova, che resta intatta |
| Chat di WhatsApp (2.26.49, copia `crypt14`) | Copia arrivata sul server con SHA-256 identici; WhatsApp disinstallato, file ripristinati, WhatsApp reinstallato con lo stesso numero: ha proposto la copia locale e le chat sono tornate. Provato con la versione precedente dell'app, senza la guida |
| Batteria | Dal 99% all'89%, senza caricatore |
| Backup con quattro file alla volta | 745 file nuovi, quasi tutti APK, su 26.391: 15,2 GB in 66 minuti, 3,8 MB/s in media, nessun file illeggibile; un'interruzione, ripresa da sola |

Con Docker Desktop il disco virtuale è cresciuto di circa 11 GB e non si è ristretto dopo lo svuotamento dell'area di
lavoro.

## Prove che richiedono altro hardware o accessi

| Prova | Cosa serve |
| --- | --- |
| App su Galaxy S26 Ultra: permessi con restrizioni, sospensione di One UI, versione di One UI letta | Il telefono |
| Primo backup di centinaia di gigabyte, oltre le 6 ore | Il telefono |
| Lettura del codice QR con la fotocamera | Un telefono |
| Partenza dei backup automatici durante la notte, con Doze reale | Il telefono, per alcuni giorni |
| Accesso con Authentik e passaggio da Nginx Proxy Manager | Quelle installazioni |
| Repository su NFS di TrueNAS e snapshot ZFS | Il NAS |
| Copia su Google Drive tramite rclone | Un account configurato |
| Notifiche Telegram | Un bot |
| Applicazioni di terze parti nell'Android virtuale | Un backup di un telefono reale |
