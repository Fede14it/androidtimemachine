# Guida per chi sviluppa

Vale per persone e assistenti automatici. Leggi prima [ROADMAP.md](ROADMAP.md) per lo stato effettivo.

## Struttura

| Cartella | Contenuto |
| --- | --- |
| `backend/atm/api` | API: `companion.py` per il telefono, il resto per la dashboard |
| `backend/atm/engine` | Snapshot restic e lettura dei contenuti |
| `backend/atm/worker` | Coda durevole in PostgreSQL, operazioni e pianificazione |
| `frontend/src` | Dashboard React; una pagina per file in `pages/` |
| `android/app` | App companion in Kotlin e Compose |
| `virtualization` | Servizio dei telefoni virtuali, emulatore e recupero di un backup |
| `scripts` | Client di riferimento del protocollo, copia e ricostruzione del server |
| `tests/e2e` | Prove con telefono virtuale e server reale |
| `docs` | Documentazione in italiano |

Il worker è lo stesso pacchetto del backend avviato con `python -m atm.worker`: non ha una cartella separata.

## Comandi

```sh
docker compose -f docker-compose.dev.yml up -d        # PostgreSQL e Valkey per lo sviluppo
cd backend  && uv sync && uv run pytest -n 4          # serve anche restic >= 0.20 nel PATH
cd backend  && uv run ruff check . && uv run ruff format --check . && uv run mypy atm
cd frontend && npm ci && npm run lint && npm test && npm run build
cd android  && ./gradlew testDebugUnitTest lintDebug assembleDebug
```

Le prove con l'emulatore richiedono KVM; la sequenza esatta è in `.github/workflows/ci.yml`.

## Regole

- Documentazione e interfaccia in italiano; codice, nomi e commenti in inglese.
- `README.en.md` è la versione inglese del README: si aggiornano insieme.
- Niente successi simulati: se una cosa non è possibile, l'interfaccia lo dice e spiega perché.
- Una funzione è «fatta» nella roadmap solo dopo una prova eseguita, indicata in `docs/TESTING.md`.
- I test usano PostgreSQL, Valkey e restic veri.
- Il telefono non deve poter eliminare backup. Un ripristino non sovrascrive senza consenso.
- Lo schema cambia solo con una migrazione Alembic (`uv run alembic revision --autogenerate -m "..."`).
- Il terzo numero di versione lo sceglie il flusso di release; i primi due sono in `android/version` e `backend/version`
  ([docs/RELEASES.md](docs/RELEASES.md)).
- Le dipendenze devono essere compatibili con AGPL-3.0. Nell'app Android niente librerie proprietarie.
- Nessun dato personale, indirizzo reale o segreto nel repository.

## Punti delicati

- **Snapshot senza ritrasmettere i dati** (`engine/snapshot.py`): i file invariati sono segnaposto vuoti con la
  stessa dimensione e data del backup precedente, così restic riusa il contenuto che ha già. I conteggi di
  restic devono coincidere con quelli attesi; altrimenti lo snapshot viene scartato e il backup fallisce.
- **Versioni dei file** (`FileVersion`): una riga vale per l'intervallo `first_seq..last_seq`; `NULL` significa
  «presente nell'ultimo backup».
- **Letture con restic** (`engine/restic.py`): `dump` gira con `--quiet`; senza, l'avviso di attesa di un lock
  finisce dentro il contenuto letto.
- **Un solo processo API**: i blocchi di un file sono messi in fila con lock in memoria (`api/companion.py`).
- **Formati condivisi** tra app e server: `docs/BACKUP_FORMAT.md`. Cambiarli richiede di aggiornare entrambi.
