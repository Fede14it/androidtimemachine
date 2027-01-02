# Android Time Machine

**Italiano** · [English](README.en.md)

[![CI](https://github.com/Fede14it/androidtimemachine/actions/workflows/ci.yml/badge.svg?branch=main&event=push)](https://github.com/Fede14it/androidtimemachine/actions/workflows/ci.yml?query=branch%3Amain)
[![Ultima versione del server](https://img.shields.io/github/v/release/Fede14it/androidtimemachine?filter=server-v*&label=server)](https://github.com/Fede14it/androidtimemachine/releases)
[![Ultima versione dell'app](https://img.shields.io/github/v/release/Fede14it/androidtimemachine?filter=app-v*&label=app)](https://github.com/Fede14it/androidtimemachine/releases/latest/download/android-time-machine.apk)
[![Licenza AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-blue)](LICENSE)

Backup incrementali e versionati dei telefoni Android su un server tuo, con cronologia completa, recupero dei
singoli file e una dashboard web in italiano. Funziona senza root e senza servizi cloud.

> **English summary.** Incremental, versioned backups of your Android phones on your own server: no root, no cloud.
> Browse any past backup as if it were the phone of that day, compare two dates and restore single files. The app, the
> dashboard and the detailed documentation are in Italian for now. Start from [README.en.md](README.en.md).

![Dall'associazione del telefono al confronto tra due backup](docs/images/demo.gif)

| Dashboard | Galleria di un backup | Differenze tra due date |
| --- | --- | --- |
| [![Dashboard](docs/images/dashboard.png)](docs/images/dashboard.png) | [![Galleria di un backup](docs/images/gallery.png)](docs/images/gallery.png) | [![Differenze tra due date](docs/images/compare.png)](docs/images/compare.png) |

Le immagini mostrano un telefono dimostrativo con dati inventati.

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
Sul telefono scarica e installa [l'ultimo APK](https://github.com/Fede14it/androidtimemachine/releases/latest/download/android-time-machine.apk), firmato.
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
