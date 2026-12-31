# Roadmap

Stato effettivo. **Fatto** significa che esiste una prova eseguita, elencata in [docs/TESTING.md](docs/TESTING.md).
**Scritto** significa che il codice c'è ma manca una prova. Il resto è da fare.

## Fase 0: ricerca e progettazione

| Attività | Stato |
| --- | --- |
| Fattibilità, matrice di compatibilità, architettura, schema, API, modello delle minacce | Fatto |
| Scelta del motore e prova degli snapshot senza copia in chiaro | Fatto |
| Prototipo di Android virtuale con dati recuperati | Fatto da riga di comando |

## Fase 1: MVP

| Attività | Stato |
| --- | --- |
| Backend, database, autenticazione, dashboard | Fatto |
| Registrazione, approvazione e revoca dei telefoni | Fatto |
| Invio a blocchi, backup incrementali, versioni, consultazione, recupero dei file | Fatto |
| App Android: associazione, backup, ripresa, ripristino | Fatto su Android 15 virtuale e su un Galaxy M51 con Android 12 |
| App Android su un Galaxy reale | Da fare: serve il telefono |

## Fase 2: funzionalità avanzate

| Attività | Stato |
| --- | --- |
| Deduplicazione, retention per dispositivo, protezione, pulizia, controllo periodico | Fatto |
| Galleria, contatti, SMS, chiamate, inventario delle app, chat WhatsApp esportate | Fatto |
| Copia cifrata delle chat di WhatsApp: backup, ripristino e guida | Fatto; chat riaperte in WhatsApp su un telefono vero |
| Confronto tra backup | Fatto |
| Backup a tappe per i telefoni molto pieni | Fatto: 25.646 file e 22 GB da un Galaxy M51 in 87 minuti |
| Invio di più file insieme | Fatto sul server; app compilata, da provare su un telefono |
| Notifiche nella dashboard | Fatto |
| Notifiche via webhook (Home Assistant, n8n) ed e-mail | Fatto con server locali di prova |
| Notifiche via Telegram | Scritto, da provare con un bot |
| Reinstallazione degli APK sul telefono con conferma di Android | Fatto su un Android 12 virtuale; da provare su un telefono reale e con APK divisi |
| Reinstallazione degli APK senza conferme, con il debug wireless | Fatto su Android 14, anche con APK divisi, e 15 virtuali; da provare su un telefono reale |
| Reinstallazione delle app dal Play Store, un tocco per app | Fatto e provato con il Play Store vero su un Galaxy M51, Android 12 |
| Importazione degli SMS sul telefono | Fatto su un Android 12 virtuale; da provare su un telefono reale |
| Confronto dei contatti tra versioni | Fatto |

## Fase 3: Android virtuale dalla dashboard

| Attività | Stato |
| --- | --- |
| Servizio separato che crea, avvia, ferma ed elimina gli ambienti | Fatto |
| Schermo nel browser con tastiera, mouse e tocco | Fatto |
| Recupero storico senza rete, con scadenza automatica | Fatto |
| Telefono di emergenza persistente | Fatto |
| Snapshot dello stato virtuale | Fatto |
| Rotazione dello schermo, invio e scaricamento di file | Fatto |
| Aggiornamento del telefono di emergenza con un backup più recente | Fatto |
| Scelta delle cartelle da copiare | Scritto, da provare con Android |
| Spegnimento per inattività, notifiche e riepilogo nella dashboard | Scritto, prova in corso |

## Fase 4: produzione

| Attività | Stato |
| --- | --- |
| Copia esterna e ricostruzione del server | Fatto con una cartella; scritto per rclone |
| OIDC | Fatto con un provider simulato; da provare con Authentik |
| Metriche Prometheus | Fatto |
| Snapshot ZFS dall'interfaccia, tramite l'API di TrueNAS | Da fare: per ora si configurano in TrueNAS |
| APK firmato e immagini Docker pubblicati da GitHub | Scritto; firma provata in locale, serve la chiave del proprietario |
| Aggiornamento automatico dell'app | Scritto; prova su Android virtuale nella CI, da provare su un telefono |
| Traduzione inglese completa | Da fare: la struttura c'è |
