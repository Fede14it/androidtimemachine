# Android virtuale

Dalla dashboard si può aprire un backup in un Android virtuale e usarlo nel browser. **Non è una copia del
telefono**: è un Android pulito in cui viene ricreata la parte recuperabile, con un rapporto di ciò che manca.

| Contenuto | Risultato |
| --- | --- |
| File, foto, video | Copiati nelle posizioni originali e confrontati tramite SHA-256 |
| Contatti | Nome, telefoni ed e-mail nella rubrica |
| Registro chiamate | Ricreato |
| SMS | Ricreati. Gli MMS restano nel backup |
| Applicazioni | Reinstallate **senza dati**, se l'architettura è compatibile |
| Account, password, impostazioni, dati privati | Non presenti nel backup |

## Due usi

- **Recupero storico**: per rivedere una data passata. Senza rete, si elimina da solo alla scadenza.
- **Telefono di emergenza**: resta finché non lo elimini e conserva ciò che fai al suo interno. Può usare Internet;
  gli account vanno aggiunti a mano, come su un telefono nuovo. «Aggiorna i file» vi copia i file dell'ultimo backup:
  quelli con lo stesso percorso vengono sostituiti, mentre applicazioni, account e contatti restano come sono.

Gli snapshot salvano lo stato del telefono virtuale acceso, fino a cinque, e permettono di tornarci. Non toccano il
backup.

Dallo schermo si usano tocco, tastiera, tasti di Android e rotazione. «Scambia file» invia e scarica file, fino a
512 MB ciascuno, attraverso la cartella Download del telefono virtuale; un nome già presente non viene sovrascritto.
Un telefono acceso che nessuno guarda si spegne da solo dopo due ore e conserva i suoi dati.

## Come funziona

`virtualization/orchestrator.py` gira su una macchina separata con KVM e risponde solo al server, con un token
condiviso. Il browser parla sempre e solo con il server: video H.264 in una direzione, tocchi e tasti nell'altra.

- Ogni telefono vive in un proprio spazio di rete. Le porte di ADB e dell'emulatore, che non hanno autenticazione,
  non sono raggiungibili nemmeno dalla macchina che lo ospita.
- «Senza rete» significa che in quello spazio esiste solo l'interfaccia locale: non è un'impostazione di Android che
  un'applicazione possa cambiare.
- Per riempire il telefono il server consegna un token che legge il contenuto di quel solo backup e scade in 12 ore.
- Ogni utente vede e comanda solo i telefoni che ha creato.
- Lo schermo usa il componente server di [scrcpy](https://github.com/Genymobile/scrcpy) (Apache-2.0), scaricato al
  primo avvio in una versione fissa di cui si controlla l'hash.

## Installazione

Serve una VM con KVM annidato, 4 core, 8 GB di RAM e 60 GB di disco: vedi [PROXMOX](PROXMOX.md). Con Debian 13:

```sh
sudo apt install git python3-venv default-jre-headless unzip curl iproute2 util-linux passt
sudo useradd --create-home --groups kvm atm
sudo git clone https://github.com/OWNER/androidtimemachine /opt/androidtimemachine
cd /opt/androidtimemachine/virtualization
sudo python3 -m venv .venv && sudo .venv/bin/pip install -r requirements.txt
```

Come utente `atm`, scarica i [command line tools](https://developer.android.com/studio#command-line-tools-only) di
Android e mettili in `~/Android/Sdk/cmdline-tools/latest`. Il resto dell'SDK lo installa il servizio, che al
primo avvio accetta le licenze di Google per tuo conto: leggile prima.

Crea `/etc/atm-virtual.env`, leggibile solo da root:

| Variabile | Significato |
| --- | --- |
| `ATM_SERVER` | Indirizzo del server dei backup, raggiungibile da questa macchina |
| `ATM_VIRTUAL_TOKEN` | Segreto condiviso: `openssl rand -hex 32` |
| `ATM_VIRTUAL_BIND` | Indirizzo sulla rete interna; se manca, `127.0.0.1` |
| `ATM_VIRTUAL_PORT` | Predefinita 8090 |
| `ANDROID_HOME` | `/home/atm/Android/Sdk` |
| `ATM_VIRTUAL_DATA` | Dove tenere i telefoni; predefinita `~/atm-virtual` |
| `ATM_VIRTUAL_MAX_RUNNING` | Telefoni accesi insieme; predefinito 1 |
| `ATM_VIRTUAL_MEMORY_MB`, `ATM_VIRTUAL_CORES` | Per ogni telefono; predefiniti 3072 e 2 |
| `ATM_VIRTUAL_IDLE_MINUTES` | Minuti senza nessuno davanti allo schermo prima dello spegnimento; predefinito 120, 0 lo disattiva |

```sh
sudo cp ../infrastructure/systemd/atm-virtual.service /etc/systemd/system/
sudo systemctl enable --now atm-virtual
journalctl -fu atm-virtual        # il primo avvio scarica circa 2 GB, poi scrive "ready"
```

Sul server, in `.env`, imposta `ATM_VIRTUAL_URL=http://INDIRIZZO:8090` e lo stesso `ATM_VIRTUAL_TOKEN`, poi
`docker compose up -d`.

La connessione tra le due macchine non è cifrata: usa una rete interna dedicata e permetti la porta 8090 solo al
server. Non pubblicarla mai attraverso il reverse proxy.

Ubuntu 24.04 vieta ai normali utenti di creare spazi di rete. Su una macchina usata solo per questo si può permettere
con `kernel.apparmor_restrict_unprivileged_userns=0` in `/etc/sysctl.d/`; Debian non ha questo limite.

## Uso senza dashboard

`virtualization/emulator.sh` e `virtualization/recover.py` fanno lo stesso lavoro da riga di comando:

```sh
export ANDROID_HOME=~/Android/Sdk
virtualization/emulator.sh start recupero
ATM_PASSWORD=... virtualization/recover.py --server https://atm.example.lan --user mario --report rapporto.json
virtualization/emulator.sh stop
```

In questo caso il telefono non è isolato: usa la rete della macchina e le porte di ADB ascoltano su `127.0.0.1`.
Lo script si rifiuta di lavorare su un telefono vero.

## Limiti

- Lo schermo richiede HTTPS e un browser con WebCodecs (Chrome, Edge, Safari o Firefox recenti). Non c'è audio.
- Durante la copia i file occupano fino a tre volte il loro spazio sulla macchina. Se non basta, la creazione viene
  rifiutata. Alla creazione si scelgono le cartelle: con un telefono molto pieno conviene lasciare fuori foto e video,
  che restano consultabili nel backup.
- Un'applicazione con solo codice ARM può funzionare grazie alla traduzione delle immagini Google, ma non è garantito.
- App bancarie, giochi con protezioni e contenuti con DRM possono rifiutarsi di partire: il progetto non aggira questi
  controlli.
- Un telefono con Internet può raggiungere anche la rete locale della sua macchina: limitala con il firewall.
