# Roadmap

Stato effettivo. **Fatto** significa che esiste una prova eseguita, elencata in [docs/TESTING.md](docs/TESTING.md).
**Scritto** significa che il codice c'è ma manca una prova. Il resto è da fare.

## Fase 0: ricerca e progettazione

| Attività | Stato |
| --- | --- |
| Fattibilità, matrice di compatibilità, architettura, schema, API, modello delle minacce | Fatto |
| Scelta del motore e prova degli snapshot senza copia in chiaro | Fatto |
| Prototipo di Android virtuale con dati recuperati | Scritto, prova in corso |

## Fase 1: MVP

| Attività | Stato |
| --- | --- |
| Backend, database, autenticazione, dashboard | Fatto |
| Registrazione, approvazione e revoca dei telefoni | Fatto |
| Invio a blocchi, backup incrementali, versioni, consultazione, recupero dei file | Fatto |
| App Android: compilazione, associazione, backup, ripristino | Compilazione fatta; prova su telefono virtuale in corso |
| App Android su un Galaxy reale | Da fare: serve il telefono |

## Fase 2: funzionalità avanzate

| Attività | Stato |
| --- | --- |
| Deduplicazione, retention per dispositivo, protezione, pulizia, controllo periodico | Fatto |
| Galleria, contatti, SMS, chiamate, inventario delle app, chat WhatsApp esportate | Fatto |
| Confronto tra backup | Fatto |
| Notifiche nella dashboard | Fatto |
| Notifiche via webhook (Home Assistant, n8n) ed e-mail | Fatto con server locali di prova |
| Notifiche via Telegram | Scritto, da provare con un bot |
| Reinstallazione degli APK sul telefono con conferma di Android | Da fare: oggi gli APK tornano come file |
| Importazione degli SMS sul telefono | Da fare: l'app dovrebbe diventare quella predefinita |
| Confronto dei contatti tra versioni | Da fare |

## Fase 3: Android virtuale dalla dashboard

| Attività | Stato |
| --- | --- |
| Servizio separato che crea, avvia, ferma ed elimina gli ambienti | Da fare |
| Schermo nel browser con tastiera, mouse e tocco | Da fare |
| Recupero storico senza rete, con scadenza automatica | Da fare |
| Telefono di emergenza persistente | Da fare |
| Snapshot dello stato virtuale | Da fare |

## Fase 4: produzione

| Attività | Stato |
| --- | --- |
| Copia esterna e ricostruzione del server | Fatto con una cartella; scritto per rclone |
| OIDC | Fatto con un provider simulato; da provare con Authentik |
| Metriche Prometheus | Fatto |
| Snapshot ZFS dall'interfaccia, tramite l'API di TrueNAS | Da fare: per ora si configurano in TrueNAS |
| APK firmato e aggiornamenti dell'app | Da fare: serve la chiave del proprietario |
| Traduzione inglese completa | Da fare: la struttura c'è |
