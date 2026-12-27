# Emergenze e ricostruzione

## Cosa serve per ricostruire tutto

1. La copia creata da `scripts/backup-system.sh`: repository e database.
2. Il file `.env` originale, soprattutto `ATM_MASTER_KEY`, conservato **altrove**.

Senza il secondo la prima non si legge.

## Creare la copia

```sh
scripts/backup-system.sh /mnt/usb/atm        # disco o cartella: serve rsync
scripts/backup-system.sh gdrive:atm          # qualsiasi servizio configurato in rclone
```

Durante la copia la creazione degli snapshot è sospesa, ma i telefoni possono continuare a inviare. I repository sono già
cifrati; il database contiene in chiaro nomi di file e hash delle password: per un servizio cloud usa un remote
`crypt` di rclone.

Esempio settimanale in cron:

```text
0 5 * * 0  cd /opt/androidtimemachine && scripts/backup-system.sh /mnt/usb/atm
```

Con una destinazione rclone ciò che la retention elimina resta in `removed/`, da svuotare a mano. Con una cartella
locale la copia è uno specchio: la cronologia della copia va affidata a snapshot del file system.

## Ricostruire il server

```sh
git clone https://github.com/Fede14it/androidtimemachine.git && cd androidtimemachine
cp /posto/sicuro/.env .env
scripts/restore-system.sh /mnt/usb/atm
```

Lo script si ferma se trova già dei dati. Per una copia rclone, scaricala prima in una cartella. Alla fine premi **Controlla**
nella pagina Storage per ogni telefono: rilegge tutti i dati. I telefoni continuano senza essere associati di nuovo, se l'indirizzo non cambia.

Prova questa procedura almeno una volta l'anno, su un'altra macchina e con un altro indirizzo.

## Altri casi

| Problema | Cosa fare |
| --- | --- |
| Database perso, repository integri | Se hai esportato le password, i backup si leggono con restic: vedi [BACKUP_FORMAT](BACKUP_FORMAT.md) |
| Un controllo segnala danni | Non eseguire pulizie. Verifica disco e NAS, poi recupera i file di quel repository dalla copia |
| Backup recenti vuoti o sospetti | Proteggi subito l'ultimo backup buono, revoca il telefono, poi indaga |
| `ATM_MASTER_KEY` persa, server ancora attivo | Esporta subito le password: `docker compose exec worker python -m atm.export_keys` |
| Telefono perso | Revocalo dalla dashboard; associa quello nuovo e chiedi un ripristino dal vecchio dispositivo |
