# Release e aggiornamenti

App e server hanno numeri di versione separati. A ogni modifica unita in `main`, quando la CI è verde, il flusso
`Release` controlla che cosa è cambiato dall'ultima versione pubblicata e avvia solo i job che servono.

| Cambia | Viene pubblicato | Non viene toccato |
| --- | --- | --- |
| `backend/` o `frontend/` | Immagini Docker con un nuovo numero del server, release `server-v…` | L'app |
| `android/` | APK firmato con un nuovo numero dell'app, release `app-v…` | Le immagini del server |
| Entrambi | Entrambi, in job separati: se uno fallisce l'altro prosegue | |
| Solo documentazione, script o test | Niente | |

## Numeri di versione

Il terzo numero aumenta da solo. I primi due si scelgono a mano in `android/version` e `backend/version`: con `0.2` la
versione successiva è `0.2.0`, poi `0.2.1`. Un numero più basso di quello già pubblicato viene rifiutato.

`scripts/next-version.sh app` e `scripts/next-version.sh server` mostrano che cosa verrebbe pubblicato; servono i tag
aggiornati (`git fetch --tags`).

## Chiave di firma

Android accetta un aggiornamento solo se ha la stessa firma dell'app installata. La chiave si crea una volta e non sta
nel repository. Finché manca, il flusso pubblica solo il server e lo segnala con un avviso.

```sh
scripts/create-signing-key.sh ~/chiave-atm
gh secret set ANDROID_KEYSTORE --body "$(base64 < ~/chiave-atm/atm.jks | tr -d '\n')"
gh secret set ANDROID_KEYSTORE_PASSWORD < ~/chiave-atm/password.txt
```

**Conserva una copia della cartella fuori dal computer e da GitHub**, per esempio in un gestore di password: i segreti di
GitHub non si possono rileggere. Senza la chiave ogni telefono dovrebbe disinstallare l'app e associarsi di nuovo.

Poi ripeti l'ultima esecuzione di `Release` dalla pagina **Actions**, oppure aspetta la prossima modifica.

### Passare da un'app firmata con un'altra chiave

Un telefono con una versione di prova rifiuterebbe l'APK pubblicato. Indicando la vecchia chiave, lo script scrive anche
`key-lineage`, che certifica il passaggio: l'APK si installa sopra la versione di prova, che conserva associazione e
impostazioni.

```sh
scripts/create-signing-key.sh ~/chiave-atm vecchia.keystore PASSWORD
gh secret set ANDROID_KEY_LINEAGE --body "$(base64 < ~/chiave-atm/key-lineage | tr -d '\n')"
```

Il primo passaggio si fa a mano, aprendo l'APK sul telefono. La versione pubblicata accetta solo server **HTTPS**: se il
telefono usa un indirizzo `http://`, cambialo prima.

## Aggiornare il server

Le immagini sono `ghcr.io/fede14it/androidtimemachine-backend` e `-frontend`, per Linux x86-64, con i tag `1.2.3`, `1.2` e
`latest`. In `.env`, `ATM_VERSION` ne sceglie una; senza, vale `latest`.

```sh
scripts/backup-system.sh /percorso/della/copia
git pull && docker compose pull && docker compose up -d --no-build --wait
```

Alla prima pubblicazione GitHub può creare le immagini private anche se il repository è pubblico. Si rendono pubbliche una
volta sola, e per sempre, dalla pagina di ognuna: **Package settings → Change visibility**. Un repository privato richiede
invece `docker login ghcr.io`, con un token classico che abbia solo il permesso `read:packages`.

`docker compose up -d --build` compila invece dai sorgenti.

## Aggiornare l'app

1. Ogni ora il server cerca l'ultima release dell'app su GitHub e la scarica. Con un repository privato serve
   `ATM_GITHUB_TOKEN`: un token a grana fine limitato a questo repository, con il solo permesso **Contents: read**. Con
   `ATM_GITHUB_REPOSITORY` vuoto il server non contatta GitHub.
2. I telefoni la ricevono dal server al contatto successivo, al massimo ogni ora: non contattano mai GitHub.
3. L'app scarica il pacchetto, ne verifica l'hash e si aggiorna quando nessuno la sta usando e non sono in corso backup o
   ripristini. Associazione e impostazioni restano.

Da Android 12 non serve alcuna conferma, purché nell'app sia concesso il permesso **Installazione di app**. Senza, e
sempre su Android 10 e 11, una notifica chiede di toccare **Aggiorna**, al massimo una volta al giorno. Il pulsante **Aggiorna ora** nell'app non aspetta.

Una versione di prova (`debug`) non viene sostituita da una pubblicata, né il contrario.
