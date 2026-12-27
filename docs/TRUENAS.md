# TrueNAS SCALE

Il progetto non accede a TrueNAS e non crea né elimina dataset: questi passi si fanno dall'interfaccia di TrueNAS.

## Dataset e NFS

1. Crea un dataset dedicato, per esempio `tank/android-time-machine`. La compressione può restare attiva; la
   deduplicazione ZFS non serve, perché la fa già restic.
2. Assegna la proprietà all'utente `10001:10001`, oppure all'utente che userai come `ATM_UID` e `ATM_GID`.
3. Crea una condivisione NFS per il solo indirizzo della VM del server. Non usare *Maproot* su root.
4. Sulla VM:

```text
# /etc/fstab
nas.example.lan:/mnt/tank/android-time-machine /mnt/atm nfs4 rw,hard,noatime,_netdev 0 0
```

5. In `.env`: `ATM_DATA_PATH=/mnt/atm`. Lascia `ATM_WORK_PATH` su un disco locale.

Se il NAS non è montato, Docker scriverebbe nella cartella vuota sottostante. Per evitarlo crea il punto di
montaggio di proprietà di root e non scrivibile: `sudo chown root:root /mnt/atm && sudo chmod 555 /mnt/atm`, prima
di montare. In quel caso il server segnala l'errore invece di riempire il disco locale.

## Snapshot ZFS

Sono la difesa migliore contro cancellazioni e ransomware, perché dalla VM non si possono eliminare. Crea in
*Data Protection* uno snapshot periodico giornaliero con conservazione di almeno 30 giorni.

Per tornare indietro **non usare il rollback**, che distrugge gli snapshot successivi. Clona lo snapshot in un nuovo
dataset e copia ciò che serve:

```sh
zfs clone tank/android-time-machine@auto-2026-01-01 tank/atm-recovery
```

La retention restic libera spazio solo quando anche gli snapshot ZFS che contengono i vecchi dati scadono.

## API

L'integrazione con l'API di TrueNAS è nella [roadmap](../ROADMAP.md) e non è implementata. Userà JSON-RPC su
WebSocket, perché l'API REST è deprecata dalla versione 25.04 e rimossa dalla 27.
