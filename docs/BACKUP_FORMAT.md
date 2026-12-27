# Formato dei backup

Ogni telefono ha un repository [restic](https://restic.readthedocs.io/en/stable/100_references.html) standard in
`ATM_DATA_PATH/repositories/<id>`. Ogni backup pubblicato è uno snapshot che contiene l'intero albero.

## Contenuto di uno snapshot

```text
storage/...                       memoria condivisa, con i percorsi del telefono
external/<cartella>/...           cartelle aggiunte a mano
data/contacts/contacts.vcf        rubrica, vCard
data/calendar/calendar.ics        eventi, iCalendar
data/messages/messages.json       SMS e MMS
data/messages/attachments/...     allegati MMS
data/calls/calls.json             registro chiamate
data/apps/inventory.json          applicazioni installate
apks/<pacchetto>/<versione>/...   APK di base e divisi
.atm/manifest.json                descrizione del backup
.atm/files.jsonl                  un file per riga: percorso, categoria, hash, dimensione, data
```

Nel manifesto `partial` vale `true` per una tappa intermedia di un backup grande: contiene i file arrivati fino a quel
momento e, per il resto, quelli del backup precedente.

I file in `.atm` rendono lo snapshot autosufficiente: l'indice nel database si può confrontare con essi.

## Esportazioni JSON

Campi usati dal server; quelli con `?` possono mancare. Le date sono millisecondi dal 1970 in UTC.

```text
messages.json   {"messages": [{kind: "sms"|"mms", thread_id, address, contact_name?, date_ms,
                               type: "inbox"|"sent"|"draft"|"outbox", body, attachments?}]}
calls.json      {"calls": [{number, name, date_ms, duration_s,
                            type: "incoming"|"outgoing"|"missed"|"rejected"|"blocked"|"other"}]}
inventory.json  {"apps": [{package, label, version_name, version_code, system, size_bytes,
                           native_abis: [...], icon_png_base64?}]}
```

## Leggere un backup senza il server

Servono la cartella del repository e la sua password. La password è casuale e salvata nel database, cifrata con
`ATM_MASTER_KEY`. Finché il server funziona si può esportare e conservare:

```sh
docker compose exec worker python -m atm.export_keys   # telefono, cartella, password
```

Poi, su qualsiasi computer con restic:

```sh
restic -r /percorso/repositories/<id> snapshots
restic -r /percorso/repositories/<id> restore latest --target ./telefono
```

## Regole dei percorsi

Percorsi relativi in UTF-8 con `/`, al massimo 4000 byte e 255 per nome, senza `.`, `..` né caratteri di controllo.
Il server rifiuta tutto il resto, perché un percorso malevolo non possa uscire dall'area di lavoro.
