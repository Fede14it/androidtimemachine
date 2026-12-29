# Android Time Machine

Backup incrementali e versionati dei telefoni Android su un server tuo, con cronologia completa, recupero dei
singoli file e una dashboard web in italiano. Funziona senza root e senza servizi cloud.

> Progetto in sviluppo. [ROADMAP.md](ROADMAP.md) distingue ciò che è stato verificato da ciò che manca.

## Cosa fa

- **App Android** che invia foto, video, documenti, contatti, calendari, SMS, registro chiamate, elenco delle
  applicazioni e APK. Trasferisce solo i contenuti nuovi e riprende da dove si era interrotta.
- **Server** che conserva ogni versione in un repository [restic](https://restic.net) cifrato per ogni
  telefono, la verifica prima di mostrarla e applica le regole di conservazione.
- **Dashboard** per sfogliare ogni backup come se fosse il telefono di quel giorno: file, galleria, contatti,
  messaggi, chiamate, applicazioni e differenze tra due date.
- **Ripristino** di singoli file nel browser oppure sul telefono, con verifica di ogni file e senza
  sovrascrivere nulla senza consenso.
- **Android virtuale** (sperimentale): la dashboard apre un backup in un Android pulito e isolato, da usare nel browser.

## Cosa non può fare

Senza root nessun programma può copiare i dati privati delle altre applicazioni: salvataggi dei giochi, accessi e
password. Android lo impedisce di proposito. Per questi dati servono le funzioni di backup delle applicazioni stesse.
Di WhatsApp si salva la copia cifrata delle chat che l'app lascia nella memoria condivisa: la riapre solo WhatsApp. [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md) elenca ogni categoria.

## Avvio rapido

Servono Docker con Compose e un indirizzo HTTPS raggiungibile dal telefono.

```sh
scripts/init-env.sh          # crea .env con i segreti e mostra la password iniziale
nano .env                    # imposta ATM_PUBLIC_URL e ATM_DATA_PATH
mkdir -p data work && sudo chown 10001:10001 data work
docker compose up -d --build --wait
```

Salva una copia di `ATM_MASTER_KEY` fuori dal server: senza quella chiave i backup sono illeggibili.
Poi apri la dashboard, tocca **Dispositivi → Associa telefono** e inquadra il codice con l'app.

## Documentazione

| Argomento | Documento |
| --- | --- |
| Fattibilità e scelte tecniche | [FEASIBILITY](docs/FEASIBILITY.md), [COMPATIBILITY](docs/COMPATIBILITY.md) |
| Come è fatto | [ARCHITECTURE](docs/ARCHITECTURE.md), [API](docs/API.md), [BACKUP_FORMAT](docs/BACKUP_FORMAT.md) |
| Installazione | [INSTALLATION](docs/INSTALLATION.md), [PROXMOX](docs/PROXMOX.md), [TRUENAS](docs/TRUENAS.md), [AUTHENTIK](docs/AUTHENTIK.md) |
| Telefono | [ANDROID](docs/ANDROID.md), [VIRTUAL_RECOVERY](docs/VIRTUAL_RECOVERY.md) |
| Sicurezza ed emergenze | [SECURITY](docs/SECURITY.md), [DISASTER_RECOVERY](docs/DISASTER_RECOVERY.md), [TROUBLESHOOTING](docs/TROUBLESHOOTING.md) |
| Verifiche eseguite | [TESTING](docs/TESTING.md) |

Per contribuire: [CONTRIBUTING.md](CONTRIBUTING.md) e [AGENTS.md](AGENTS.md).

## Licenza

[GNU Affero General Public License v3.0](LICENSE) o successiva. Android è un marchio di Google LLC; il progetto
non è affiliato a Google né a Samsung.
