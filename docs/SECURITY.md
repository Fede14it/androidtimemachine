# Sicurezza

Per segnalare una vulnerabilità vedi [SECURITY.md](../SECURITY.md) nella cartella principale.

## Cosa si protegge

Foto, documenti, messaggi e contatti di una persona: il server che li conserva è un bersaglio più ricco del
telefono stesso. Obiettivi, in ordine: non perdere i backup, non rivelarli, non permettere a un telefono
compromesso di distruggerli.

## Modello delle minacce

| Minaccia | Contromisura | Rischio che resta |
| --- | --- | --- |
| Telefono rubato o infetto cancella la cronologia | Il protocollo del telefono non ha alcuna operazione di eliminazione; può solo aggiungere backup | Può inviare backup vuoti: le versioni precedenti restano secondo la retention, e si possono proteggere |
| Un'altra app sostituisce un APK prima della reinstallazione | Pacchetti verificati con SHA-256 e tenuti nella memoria privata; Android chiede conferma e controlla la firma | Un telefono già compromesso |
| Il server offre ai telefoni un'app modificata | Android accetta solo la firma dell'app installata; la chiave sta nei segreti di GitHub e viene usata in un job separato dalla compilazione | Chi può modificare `main` o i flussi di GitHub può far pubblicare codice a suo nome; alla prima installazione la firma non viene confrontata con nulla |
| Telefono compromesso legge i dati di altri | Il token vale per un solo dispositivo; chiave Keystore, revoca immediata dalla dashboard | Può leggere i ripristini chiesti per quel telefono |
| Qualcuno registra un telefono estraneo | Codice monouso valido 10 minuti, più approvazione manuale | Nessuno senza accesso alla dashboard |
| Furto dei dischi o del NAS | Repository cifrati (AES-256 di restic) | L'area di lavoro e il database contengono dati in chiaro: usare un disco cifrato |
| Intercettazione in rete | HTTPS obbligatorio nell'app; certificati di sistema o installati dall'utente | Chi controlla una CA installata sul telefono |
| Furto della password | Argon2id, limite ai tentativi, sessioni elencate e revocabili, avviso per gli accessi degli amministratori | Attivare la verifica in due passaggi tramite OIDC |
| Furto di un token di sessione | Accesso di 15 minuti; token di rinnovo sostituito a ogni uso: se due persone lo usano, una delle due viene esclusa | Chi viene escluso deve accorgersene e revocare le sessioni |
| Pagina web malevola (CSRF, XSS) | Cookie `HttpOnly` e `SameSite=Strict`, intestazione obbligatoria, CSP senza script in linea; HTML e SVG dei backup sempre scaricati, mai mostrati | |
| Percorsi o file costruiti ad arte | Percorsi validati, restic avviato senza shell, limiti alle immagini | Difetti nelle librerie che leggono le immagini |
| Amministratore curioso | L'interfaccia non mostra i contenuti degli altri utenti | Chi ha accesso al server e a `ATM_MASTER_KEY` può leggere tutto |
| Server compromesso o ransomware | Copia esterna, snapshot ZFS in sola lettura, `ATM_MASTER_KEY` altrove | Senza copia esterna si perde tutto |
| Dati corrotti sul disco | Controllo settimanale, rilettura a campione dopo ogni backup, hash verificato a ogni lettura | Serve una seconda copia per ripararli |
| Codice QR per il debug wireless visto da altri | Password casuale, visibile solo al proprietario del telefono, conservata 5 minuti in Valkey e mai nel database, tolta appena serve | Chi la legge in quei minuti e sta sulla stessa rete può associarsi al posto dell'app, se il telefono ha inquadrato il codice. Chi controlla il server la conosce |
| Chiave del debug wireless rubata dall'app | Creata sul telefono e cifrata con Android Keystore; inutile a debug spento, che l'app propone di spegnere alla fine; nei comandi non entra nulla che arrivi dal backup | Con il debug acceso, chi controlla l'app ha i poteri di `adb` |
| Applicazione malevola in Android virtuale | Macchina separata, spazio di rete per ogni telefono con ADB irraggiungibile da fuori, token che legge un solo backup e non entra nel telefono | |

## Limiti dichiarati

- **La cifratura non è end-to-end.** Il server vede i contenuti mentre li riceve e quando li mostra: è ciò che
  permette di sfogliare foto e messaggi dal browser. Il server deve essere tuo e fidato.
- Il progetto non aggira Android Keystore, Samsung Knox, Play Integrity o DRM e non cerca credenziali o token
  delle altre applicazioni.
- Un telefono con cui si associa un server dà a quel server l'accesso ai propri dati: associare solo server propri.

## Segreti

| Variabile | A cosa serve | Se si perde | Se viene rubata |
| --- | --- | --- | --- |
| `ATM_MASTER_KEY` | Cifra le password dei repository e i canali di notifica | Backup illeggibili | Con database e repository si legge tutto |
| `ATM_SECRET_KEY` | Firma le sessioni | Nuovo accesso per tutti | Sessioni falsificabili: cambiarla |
| `POSTGRES_PASSWORD` | Database interno | Reimpostabile | Utile solo dentro la rete dei container |

## Pubblicare su Internet

Non è necessario: una VPN come WireGuard o Tailscale basta e riduce molto i rischi. Se si pubblica comunque:
solo la porta 443 del reverse proxy, OIDC con secondo fattore, `ATM_LOCAL_LOGIN_ENABLED=false`, `ATM_DOCS_ENABLED=false`.
Mai pubblicare ADB, la console dell'emulatore, PostgreSQL, Valkey, il servizio dei telefoni virtuali (8090) o le API di Proxmox e TrueNAS.

## Protezione dei container

Utente senza privilegi, file system in sola lettura, nessuna capability, `no-new-privileges`. Database e Valkey
stanno su una rete interna senza uscita. Nessun container è privilegiato o vede il socket di Docker.
