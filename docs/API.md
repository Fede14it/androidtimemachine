# API

Lo schema OpenAPI completo è in `/api/openapi.json` e si consulta alla pagina `/api-docs.html`, se
`ATM_DOCS_ENABLED=true`. Qui c'è ciò che lo schema non spiega.

## Dashboard: `/api/v1`

`POST /auth/login` restituisce un token di 15 minuti da inviare come `Authorization: Bearer`, e un cookie `HttpOnly`
con cui `POST /auth/refresh` lo rinnova. Le richieste che usano il cookie devono avere l'intestazione
`X-Requested-With`.

| Area | Percorsi |
| --- | --- |
| Accesso | `/auth/...` |
| Telefoni, associazione, condivisioni, manutenzione | `/devices/...` |
| Backup, protezione, confronto | `/backups/...` |
| File, ricerca, galleria, versioni, download | `/backups/{id}/files`, `/files/{id}/...` |
| Contatti, messaggi, chiamate, app, chat esportate, copie cifrate di WhatsApp | `/backups/{id}/contacts` e simili |
| Ripristini | `/restores/...` |
| Stato, lavori, notifiche, utenti, registro | `/overview`, `/storage`, `/jobs`, `/notifications`, `/users`, `/audit` |
| Eventi in tempo reale | WebSocket `/ws` |

Per scaricare un file si chiede un link temporaneo con `POST /files/{id}/ticket` o `POST /backups/{id}/zip-ticket`.

## Telefono: `/api/device/v1`

| Passo | Richiesta | Note |
| --- | --- | --- |
| Associazione | `POST /enroll` | Codice monouso; il telefono resta in attesa di approvazione |
| Rinnovo | `POST /token` | Ogni token di rinnovo viene sostituito |
| Stato | `POST /heartbeat` | Risponde con impostazioni, ripristini in attesa e versione dell'app disponibile (`app_release`, o `null`) |
| Aggiornamento | `GET /api/v1/app/android-time-machine.apk` | Senza autenticazione; hash e dimensione sono in `app_release` |
| Inizio | `POST /backups` | Categorie incluse ed escluse, con il motivo |
| Annuncio | `POST /backups/{id}/entries` | Al massimo 2000 file; risponde con i soli contenuti mancanti |
| Invio | `PUT /backups/{id}/content/{sha256}?offset=N` | Un blocco, con `X-Chunk-SHA256` |
| Fine | `POST /backups/{id}/commit` | Numero di file ed errori di lettura |
| Ripristino | `GET /restores/{id}`, `.../files/{file}`, `POST .../report`, `POST .../items` | Solo per il telefono di destinazione. `items` aggiorna l'esito di app e SMS confermati dopo. `play_apps` elenca le app da prendere dal Play Store, chieste con `play/<pacchetto>` tra i percorsi |

Regole per chi scrive un altro client:

- Ogni file del telefono va annunciato a ogni backup: ciò che manca risulta eliminato.
- `409` durante l'invio indica che il punto di ripresa è cambiato: ripetere l'annuncio del file.
- `422` indica che il contenuto non corrisponde all'hash: il file è cambiato durante la lettura.
- Un file illeggibile dopo l'annuncio va indicato in `errors` alla chiusura e non contato in `file_count`.
- Non esiste alcuna operazione per eliminare backup.

`scripts/atm_agent.py` è un client completo in circa 200 righe, utile anche per i test.
