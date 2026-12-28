# Architettura

## Componenti

```mermaid
flowchart LR
  phone["App Android"] -->|HTTPS| proxy["Reverse proxy"]
  browser["Browser"] -->|HTTPS| proxy
  proxy --> web["web: nginx e dashboard"]
  web -->|/api| api["api: FastAPI"]
  api --> db[("PostgreSQL")]
  api --> valkey[("Valkey")]
  api -->|contenuti in arrivo| work["Area di lavoro"]
  worker["worker: restic"] --> db
  worker --> valkey
  worker --> work
  worker -->|snapshot cifrati| repo[("Repository restic")]
  api -->|lettura| repo
  recovery["Android virtuale, su VM separata"] -.->|API| proxy
```

| Componente | Compito | Se si ferma |
| --- | --- | --- |
| `web` | Dashboard statica e inoltro delle API, unica porta esposta | Nulla è raggiungibile |
| `api` | Autenticazione, ricezione dei file, consultazione | Il telefono riprova e riprende |
| `worker` | Snapshot, verifiche, retention, notifiche, pianificazione | I lavori restano in coda nel database |
| `db` | Stato, indice dei file, coda dei lavori, registro | Il sistema si ferma senza perdere dati |
| `valkey` | Eventi in tempo reale, limiti ai tentativi, link temporanei | Si perde solo stato temporaneo |

La coda è in PostgreSQL e non in Valkey: un lavoro viene registrato nella stessa transazione che lo richiede e
sopravvive a qualsiasi riavvio. Lo stesso telefono ha al massimo un lavoro alla volta.

## Un backup

```mermaid
sequenceDiagram
  participant T as Telefono
  participant A as API
  participant W as Worker
  participant R as restic
  T->>A: apre il backup e dichiara le categorie
  loop ogni 200 file
    T->>A: percorso, hash SHA-256, dimensione, data
    A-->>T: solo gli hash che mancano, con il punto di ripresa
    T->>A: blocchi con il proprio hash
  end
  T->>A: chiusura con numero di file ed errori
  A->>W: lavoro in coda
  W->>R: snapshot completo
  R-->>W: conteggi dei file nuovi, modificati e invariati
  W->>R: controllo e rilettura a campione
  W->>A: backup pubblicato
```

Un backup diventa visibile solo alla fine. Se qualcosa non torna, lo snapshot viene scartato e l'ultima versione
buona resta quella di prima.

### Snapshot completi, invio incrementale

Ogni snapshot restic contiene l'intero telefono e si legge anche senza questo progetto, ma il telefono invia solo ciò che
è nuovo e il server non ne tiene una copia in chiaro. Per i file invariati il worker crea un segnaposto vuoto con
la stessa dimensione e la stessa data registrate nello snapshot precedente: restic riconosce il file come
invariato e ne riusa il contenuto senza aprirlo.

Questa scorciatoia è sicura solo se restic è d'accordo su quali file siano invariati. Per questo i suoi conteggi
devono coincidere esattamente con quelli attesi. In caso contrario lo snapshot viene eliminato e il backup
risulta non riuscito.

### Molti dati nuovi: le tappe

Finché non è archiviato, un contenuto occupa l'area di lavoro in chiaro. Con un primo backup di centinaia di gigabyte
servirebbe il doppio dello spazio. Per questo il server indica al telefono quanto può inviare prima di fermarsi:
`ATM_CHECKPOINT_BYTES`, o meno se il disco è quasi pieno. Il telefono chiude allora un backup parziale, attende che sia
archiviato e ricomincia: i file già archiviati costano solo il loro annuncio.

In un backup parziale il server aggiunge i file del backup precedente che il telefono non ha ancora dichiarato, così
nessuno risulta eliminato per errore, e toglie quelli dichiarati ma non ancora arrivati.

## Database

```mermaid
erDiagram
  users ||--o{ devices : possiede
  users ||--o{ refresh_sessions : apre
  users ||--o{ notification_channels : configura
  devices ||--|| repositories : "un repository"
  devices ||--o{ backups : contiene
  devices ||--o{ file_versions : contiene
  devices ||--o{ device_shares : "condiviso in lettura"
  devices ||--o{ jobs : genera
  backups ||--o{ pending_entries : "durante l'invio"
  backups ||--o{ restore_requests : origine
  file_versions {
    bigint id
    text path
    char sha256
    bigint size
    int first_seq "primo backup che la contiene"
    int last_seq "ultimo; vuoto se attuale"
  }
  backups {
    int seq "numero progressivo per dispositivo"
    text snapshot_id "snapshot restic"
    text status
    text integrity
  }
```

Una versione di un file occupa una sola riga, valida per un intervallo di backup. Mille backup di centomila file
quasi sempre uguali occupano circa centomila righe, non cento milioni. Lo stato del telefono in una certa data è
una singola interrogazione su `first_seq` e `last_seq`.

Lo schema completo è in `backend/atm/models.py`; ogni cambiamento passa da una migrazione in
`backend/alembic/versions`.

## Lettura e ripristino

Per leggere un file il server lo estrae dal repository in una cache temporanea, ne ricalcola l'hash e solo allora
lo invia. Le estrazioni sono raggruppate, così una pagina della galleria richiede un solo avvio di restic.

Il ripristino sul telefono parte dalla dashboard ma va confermato sul telefono. L'app controlla lo spazio, scarica
ogni file accanto alla destinazione, ne verifica l'hash e lo mette al suo posto solo alla fine.

## Android virtuale

Il servizio in `virtualization/orchestrator.py` gira su una macchina virtuale separata, perché esegue applicazioni di
cui il server non deve fidarsi. Il server gli chiede di creare un telefono e gli consegna un token che legge un solo
backup; il video e i comandi passano dal server, che controlla a chi appartiene il telefono. Il database conserva solo
il proprietario e la scadenza: lo stato lo conosce il servizio, che elimina i telefoni scaduti anche a server spento.
Vedi [VIRTUAL_RECOVERY](VIRTUAL_RECOVERY.md).

## Scelte e conseguenze

- **Un repository per telefono**: chiavi separate ed eliminazione completa di un dispositivo; in cambio, due
  telefoni con le stesse foto non condividono lo spazio.
- **Un solo processo API**: semplifica la ricezione a blocchi. Basta per una famiglia o un piccolo ufficio, non è
  pensato per migliaia di telefoni.
- **App senza restic**: vedi [FEASIBILITY](FEASIBILITY.md#motore-di-backup).
