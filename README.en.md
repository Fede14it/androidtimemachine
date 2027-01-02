# Android Time Machine

[Italiano](README.md) · **English**

[![CI](https://github.com/Fede14it/androidtimemachine/actions/workflows/ci.yml/badge.svg?branch=main&event=push)](https://github.com/Fede14it/androidtimemachine/actions/workflows/ci.yml?query=branch%3Amain)
[![Latest server release](https://img.shields.io/github/v/release/Fede14it/androidtimemachine?filter=server-v*&label=server)](https://github.com/Fede14it/androidtimemachine/releases)
[![Latest app release](https://img.shields.io/github/v/release/Fede14it/androidtimemachine?filter=app-v*&label=app)](https://github.com/Fede14it/androidtimemachine/releases/latest/download/android-time-machine.apk)
[![AGPL-3.0 license](https://img.shields.io/badge/license-AGPL--3.0-blue)](LICENSE)

Incremental, versioned backups of your Android phones on your own server, with the full history, recovery of single
files and a web dashboard. It works without root and without cloud services.

![From pairing the phone to comparing two backups](docs/images/demo.en.gif)

| Dashboard | Gallery of a backup | Changes between two dates |
| --- | --- | --- |
| [![Dashboard](docs/images/dashboard.png)](docs/images/dashboard.png) | [![Gallery of a backup](docs/images/gallery.png)](docs/images/gallery.png) | [![Changes between two dates](docs/images/compare.png)](docs/images/compare.png) |

The pictures show a demo phone with made-up data.

> Work in progress. The app, the dashboard and the documents linked below are in Italian for now.
> [ROADMAP.md](ROADMAP.md) separates what has been verified from what is missing.

## What it does

- **Android app** that sends photos, videos, documents, contacts, calendars, SMS, call log, the list of installed apps
  and their APKs. It transfers only new content and resumes where it stopped.
- **Server** that keeps every version in an encrypted [restic](https://restic.net) repository per phone, verifies it
  before showing it and applies the retention rules.
- **Dashboard** to browse every backup as if it were the phone of that day: files, gallery, contacts, messages, calls,
  apps and the differences between two dates.
- **Restore** of single files in the browser or on the phone. Every file is verified and nothing is overwritten without
  consent.
- **Virtual Android** (experimental): the dashboard opens a backup in a clean, isolated Android, used from the browser.

## What it cannot do

Without root no program can copy the private data of other apps: game saves, logins and passwords. Android prevents it
on purpose. For this data use the backup features of the apps themselves. For WhatsApp, the encrypted copy of the chats
that the app leaves in shared storage is saved: only WhatsApp can open it.
[docs/COMPATIBILITY.md](docs/COMPATIBILITY.md) lists every category.

## Quick start

You need Docker with Compose and an HTTPS address that the phone can reach.

```sh
scripts/init-env.sh          # creates .env with the secrets and prints the first password
nano .env                    # set ATM_PUBLIC_URL and ATM_DATA_PATH
mkdir -p data work && sudo chown 10001:10001 data work
docker compose up -d --build --wait
```

Keep a copy of `ATM_MASTER_KEY` outside the server: without that key the backups cannot be read.
On the phone, download and install [the latest APK](https://github.com/Fede14it/androidtimemachine/releases/latest/download/android-time-machine.apk), already signed.
Then open the dashboard, tap **Dispositivi → Associa telefono** (Devices → Pair phone) and scan the code with the app.

## Documentation (in Italian)

| Topic | Document |
| --- | --- |
| Feasibility and technical choices | [FEASIBILITY](docs/FEASIBILITY.md), [COMPATIBILITY](docs/COMPATIBILITY.md) |
| How it is made | [ARCHITECTURE](docs/ARCHITECTURE.md), [API](docs/API.md), [BACKUP_FORMAT](docs/BACKUP_FORMAT.md) |
| Installation | [INSTALLATION](docs/INSTALLATION.md), [PROXMOX](docs/PROXMOX.md), [TRUENAS](docs/TRUENAS.md), [AUTHENTIK](docs/AUTHENTIK.md) |
| Phone | [ANDROID](docs/ANDROID.md), [VIRTUAL_RECOVERY](docs/VIRTUAL_RECOVERY.md) |
| Security and emergencies | [SECURITY](docs/SECURITY.md), [DISASTER_RECOVERY](docs/DISASTER_RECOVERY.md), [TROUBLESHOOTING](docs/TROUBLESHOOTING.md) |
| Tests performed | [TESTING](docs/TESTING.md) |

To contribute: [CONTRIBUTING.md](CONTRIBUTING.md) and [AGENTS.md](AGENTS.md).

## License

[GNU Affero General Public License v3.0](LICENSE) or later. Android is a trademark of Google LLC; the project is not
affiliated with Google or Samsung.
