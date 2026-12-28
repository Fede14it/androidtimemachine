# Matrice di compatibilità

Legenda: **Senza root** = funziona con l'app e le normali autorizzazioni · **Permesso speciale** = va concesso a
mano nelle impostazioni · **Dipende dall'app** = decide l'applicazione che possiede i dati · **Root** = impossibile
senza root · **Impossibile** = non recuperabile in nessun caso · **Sperimentale** = funziona con limiti importanti.

## Dati del telefono

| Dato | Requisito | Cosa si recupera |
| --- | --- | --- |
| Foto, video, musica, documenti, download, screenshot, registrazioni | Permesso speciale: accesso a tutti i file | File identici, con data originale |
| Cartelle su scheda SD o di altri fornitori | Senza root: scelta della cartella | File identici |
| Contatti | Senza root | VCF completo; sul telefono si importano con l'app Contatti |
| Calendari | Senza root | Eventi in ICS; gli inviti restano legati all'account |
| SMS e MMS | Permesso speciale (impostazioni con restrizioni) | Consultazione ed esportazione; gli SMS si reimportano, gli MMS no; non i messaggi RCS |
| Registro chiamate | Permesso speciale (impostazioni con restrizioni) | Consultazione ed esportazione |
| Elenco applicazioni | Senza root | Nome, versione, icona, architetture |
| APK e APK divisi | Senza root | Reinstallazione con conferma per ogni app, senza dati |
| APK senza una conferma per app | Permesso speciale | Debug wireless del telefono, da Android 11; da associare una volta. Non provato sui Galaxy |
| App dal Play Store | Senza root | Un tocco per ogni app nel Play Store; versione più recente, senza dati |
| File multimediali di WhatsApp | Permesso speciale: accesso a tutti i file | File identici |
| Chat di WhatsApp, tutte | Permesso speciale: accesso a tutti i file | La copia cifrata creata da WhatsApp, da riaprire in WhatsApp con lo stesso numero; WhatsApp non lo garantisce, vedi [ANDROID](ANDROID.md#chat-di-whatsapp) |
| Chat di WhatsApp, una alla volta | Dipende dall'app: «Esporta chat» | Testo consultabile nella dashboard |
| Telegram | Dipende dall'app | Solo i file salvati in memoria; le chat sono sul server di Telegram |
| Dati privati delle altre app | Root | Nulla senza root |
| Password, passkey, accessi | Impossibile | Vanno reinseriti o gestiti con un password manager |
| Chiavi di Android Keystore | Impossibile | Legate all'hardware |
| Cartella sicura di Samsung | Impossibile | Isolata da Knox |
| Impostazioni di sistema | Root | Nulla senza root |
| Contenuti con DRM | Impossibile | Da riscaricare |

## Tecnologie esaminate

| Tecnologia | Classe | Ruolo nel progetto |
| --- | --- | --- |
| Backup Manager (`bmgr`) | Permesso speciale | Strumento di prova per sviluppatori: non esporta dati |
| Auto Backup | Dipende dall'app | Complementare, non accessibile ad altre app |
| Restore Credentials | Dipende dall'app | Complementare |
| Android Keystore | Senza root | Protegge le credenziali dell'app companion |
| Smart Switch | Dipende dall'app | Le sue copie si possono archiviare come cartella aggiunta |
| ADB | Permesso speciale | Installazione delle app, anche dal telefono stesso, e prove; `adb backup` non è utilizzabile in generale |
| Shizuku | Permesso speciale | Privilegi di ADB: non dà accesso ai dati privati delle app. Non usato |
| Seedvault | Impossibile su One UI | Deve essere incluso nel sistema operativo |
| Neo Backup | Root | Non applicabile al telefono di riferimento |
| restic | Senza root | Motore scelto, sul server |
| Kopia | Senza root | Alternativa valida, non usata |
| Android Emulator | Sperimentale | Scelto per l'Android virtuale |
| Cuttlefish | Sperimentale | Alternativa da valutare |
| Waydroid | Sperimentale | Non adatto a un server senza desktop |
| ReDroid | Sperimentale | Scartato: container privilegiato |
| scrcpy | Senza root | Il suo componente server mostra il telefono virtuale nella dashboard |
| API di Proxmox VE | Senza root | Prevista per creare VM dedicate, non implementata |
| API di TrueNAS | Senza root | JSON-RPC su WebSocket; la vecchia REST è rimossa dalla 27. Non implementata |
| Snapshot e clone ZFS | Senza root | Snapshot consigliati come protezione aggiuntiva; vedi [TRUENAS](TRUENAS.md) |

## Versioni di Android

L'app richiede Android 10 (API 29) o successivo. Le prove automatiche usano Android 15 (API 35), e l'app è stata provata
su un Galaxy M51 con Android 12; vedi [TESTING](TESTING.md). Non è ancora stata provata sul Galaxy S26 Ultra.
