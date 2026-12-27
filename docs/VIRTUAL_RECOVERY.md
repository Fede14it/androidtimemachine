# Android virtuale

**Stato: prototipo da riga di comando.** La dashboard non può ancora avviare ambienti virtuali e lo dichiara.

`virtualization/recover.py` prende un backup e ne ricrea la parte recuperabile dentro un emulatore Android pulito,
poi scrive un rapporto con ciò che è riuscito e ciò che manca. **Non è una copia del telefono.**

| Contenuto | Risultato |
| --- | --- |
| File, foto, video | Copiati nelle posizioni originali |
| Contatti | Nome, telefoni ed e-mail nella rubrica |
| Registro chiamate | Ricreato |
| SMS | Ricreati; servono i privilegi di root dell'emulatore. Gli MMS restano nel backup |
| Applicazioni | Reinstallate **senza dati**, se l'architettura è compatibile |
| Account, password, impostazioni, dati privati | Non presenti nel backup |

## Uso

Su una macchina separata dal server, con KVM e Android SDK (vedi [PROXMOX](PROXMOX.md)):

```sh
export ANDROID_HOME=~/Android/Sdk
virtualization/emulator.sh start recupero
export ATM_PASSWORD=...
virtualization/recover.py --server https://atm.example.lan --user mario \
    --report rapporto.json
virtualization/emulator.sh stop
```

Usa il backup più recente; con `--backup <id>` se ne sceglie un altro, l'id è il valore `backup=` nell'indirizzo di Esplora file. Ogni avvio cancella i dati dell'emulatore precedente. Lo script si
rifiuta di lavorare su un telefono vero.

Per vedere lo schermo da un altro computer usa `scrcpy` attraverso un tunnel SSH. **Non esporre le porte di ADB e
dell'emulatore** (5554, 5555, 5037): non hanno autenticazione.

## Limiti

- Un'applicazione con solo codice ARM può funzionare grazie alla traduzione delle immagini Google, ma non è garantito.
- App bancarie, giochi con protezioni e contenuti con DRM possono rifiutarsi di partire: il progetto non aggira questi controlli.
- Le applicazioni installate dal telefono potrebbero contattare i propri server. Isola la rete della VM se non lo vuoi.

## Prossimo passo

Un servizio su VM dedicata che, su richiesta autenticata del server, crei un ambiente temporaneo, ne mostri lo schermo nel
browser e lo elimini alla scadenza. Le API di gestione resteranno su una rete interna.
