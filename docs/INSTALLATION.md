# Installazione

## Requisiti

- Linux x86-64 con Docker Engine e Compose v2; 2 CPU e 4 GB di RAM bastano per pochi telefoni.
- Spazio per i repository: circa quanto i dati del telefono, più le versioni modificate.
- Un disco locale veloce per l'area di lavoro, con almeno 40 GB liberi. I backup più grandi arrivano a tappe di 32 GB
  (`ATM_CHECKPOINT_BYTES`), o più piccole se lo spazio è poco. Un singolo file deve comunque entrarci per intero.
- Un nome HTTPS raggiungibile dal telefono. L'app rifiuta HTTP.

## 1. Configurazione

```sh
git clone https://github.com/Fede14it/androidtimemachine.git
cd androidtimemachine
scripts/init-env.sh
```

Lo script crea `.env` con segreti casuali e mostra la password iniziale di `admin`. Modifica poi:

| Variabile | Valore |
| --- | --- |
| `ATM_PUBLIC_URL` | L'indirizzo HTTPS usato da browser e telefono: finisce nel codice QR |
| `ATM_DATA_PATH` | Repository cifrati, anche su NFS |
| `ATM_WORK_PATH` | Area di lavoro in chiaro, su disco locale |
| `ATM_UID`, `ATM_GID` | Utente che può scrivere nelle due cartelle |
| `ATM_BIND` | Indirizzo LAN del server, se il reverse proxy è su un'altra macchina |
| `ATM_TRUSTED_PROXY` | Indirizzo del reverse proxy |

**Salva `ATM_MASTER_KEY` fuori dal server, subito.** Senza quella chiave i backup non si leggono.

## 2. Avvio

```sh
mkdir -p data work && sudo chown 10001:10001 data work
docker compose up -d --build --wait
docker compose ps
```

Le migrazioni del database vengono applicate da sole a ogni avvio.

## 3. Reverse proxy

Serve HTTPS con un certificato accettato dal telefono. Requisiti: WebSocket attivi, corpo delle richieste di almeno
17 MB, nessun limite breve ai tempi di risposta.

**Nginx Proxy Manager**: crea un *Proxy Host* verso `http://<server>:8080`, attiva *Websockets Support*, *Force SSL* e
in *Advanced* inserisci:

```nginx
client_max_body_size 32m;
proxy_request_buffering off;
proxy_read_timeout 1h;
```

**Caddy**: `atm.example.lan { reverse_proxy <server>:8080 }`

Con una CA privata installa il certificato della CA sul telefono da Impostazioni → Sicurezza → Certificati.

## 4. Primo accesso

1. Entra come `admin` e cambia la password in Impostazioni.
2. Crea un utente per ogni persona: anche l'amministratore vede solo i propri telefoni.
3. Associa il telefono seguendo [ANDROID](ANDROID.md).
4. Imposta la copia esterna seguendo [DISASTER_RECOVERY](DISASTER_RECOVERY.md).

## Aggiornamento

```sh
scripts/backup-system.sh /percorso/della/copia
git pull && docker compose up -d --build --wait
```

Oppure con le immagini già pronte, senza compilare: vedi [RELEASES](RELEASES.md), che spiega anche come l'app si aggiorna
da sola e perché con il repository privato serve un token.

## Password dimenticata

```sh
docker compose exec api python -m atm.bootstrap admin
```

## Monitoraggio

Con `ATM_METRICS_TOKEN` impostato, l'API espone metriche Prometheus su `/metrics`, sulla rete interna dei container.
Un container Prometheus nella stessa rete può leggerle con l'intestazione `Authorization: Bearer <token>`.
