# App Android

Richiede Android 10 o successivo. Non usa root, servizi Google né librerie proprietarie.

## Installazione

1. Scarica l'APK: per ora è l'allegato `companion-debug` dell'ultima esecuzione della CI, oppure si compila con
   `cd android && ./gradlew assembleDebug`.
2. Aprilo sul telefono e consenti l'installazione da quella fonte, oppure usa `adb install app-debug.apk`.
3. Se Play Protect o la verifica degli sviluppatori bloccano il file, l'installazione con `adb` resta possibile.

La versione di debug è firmata con una chiave diversa a ogni compilazione: per aggiornarla va prima disinstallata.

## Associazione

Nella dashboard: **Dispositivi → Associa telefono**. Inquadra il codice, che vale 10 minuti e una sola volta, poi
approva il telefono nella stessa pagina. Se la fotocamera non è disponibile, indirizzo e codice si inseriscono a mano.

## Permessi

L'app elenca tutti i permessi e segnala quelli che non servono ai contenuti scelti nella pagina **Pianificazioni** della
dashboard. Ognuno si può concedere in qualsiasi momento. Se dopo un rifiuto Android non mostra più la richiesta, il
pulsante apre le impostazioni dell'app; da lì si possono anche togliere i permessi già concessi.

| Permesso | Perché |
| --- | --- |
| Accesso a tutti i file | Foto, video, documenti e gli altri file; necessario anche per ripristinarli |
| Nessuna restrizione della batteria | Backup lunghi a schermo spento |
| Contatti, Calendario | Esportazione in VCF e ICS |
| SMS, Registro chiamate | Consultazione dalla dashboard |
| Installazione di app sconosciute | Solo per reinstallare le app di un backup |
| App predefinita per i messaggi | Solo durante l'importazione degli SMS |
| Posizione, anche in background | Solo se limiti i backup a certe reti: Android la richiede per leggere il nome del Wi-Fi |

Per SMS e chiamate Android può non mostrare la richiesta. In quel caso: **Impostazioni → Applicazioni → Android
Time Machine → ⋮ → Consenti impostazioni con restrizioni**, poi riprova.

Nella pagina **Dispositivi** i permessi che i contenuti scelti non richiedono sono indicati con **Non serve**.

Un permesso mancante non blocca il backup: la categoria viene esclusa e la dashboard ne mostra il motivo.

### Samsung

One UI può sospendere le app poco usate. In **Impostazioni → Batteria → Limiti di utilizzo in background** aggiungi
l'app a quelle mai sospese.

## Quando partono i backup

L'ora preferita è un desiderio. Android raggruppa i lavori e li rinvia con lo schermo spento, e il backup parte solo quando
sono vere tutte le condizioni scelte: rete, ricarica, batteria. La dashboard mostra la data dell'ultimo backup e avvisa
se manca da troppo tempo.

## Primo backup di un telefono molto pieno

- Oltre i 32 GB di dati nuovi (`ATM_CHECKPOINT_BYTES`) il backup procede a tappe: il server archivia ciò che ha ricevuto,
  poi l'app continua. Ogni tappa è già consultabile e compare come «Tappa intermedia».
- Il tempo dipende soprattutto dal Wi-Fi: 100 GB richiedono circa 45 minuti a 40 MB/s e un'ora e mezza a 20 MB/s, più
  la lettura dei file e l'archiviazione. Migliaia di file piccoli sono più lenti di pochi file grandi.
- Per il primo backup premi **Esegui backup ora** con il Wi-Fi attivo: da Android 14 è un trasferimento chiesto da te, che
  continua a schermo spento e può durare fino a 12 ore di seguito. Se non bastano, Android lo riprende più tardi.
- I backup automatici restano nel limite di 6 ore al giorno di Android 15. Se serve di più, proseguono a intervalli brevi.
- «Interrompi» nell'elenco delle app attive di Android chiude l'app e annulla il backup in corso: riprende da dov'era con
  **Esegui backup ora**.
- Un'interruzione non fa perdere ciò che è arrivato. Anche il backup avviato a mano rispetta la scelta «solo Wi-Fi».
- Tieni il telefono in carica e togli all'app le limitazioni della batteria: One UI può sospendere le app poco usate.

## Ripristino sul telefono

1. Nella dashboard scegli backup, file e cosa fare se un file esiste già: conservare entrambi, saltare o sovrascrivere.
2. Apri l'app e conferma con **Ripristina**.
3. L'esito compare nell'app e nella pagina Ripristino.

I file tornano nella posizione originale. Quelli delle cartelle aggiunte e le esportazioni vanno in
`Documenti/AndroidTimeMachine`. Se ci sono i contatti compare **Importa i contatti ripristinati**, che apre l'app
Contatti: controlla che non vengano creati doppioni.

### App

Le app scelte nella dashboard (pagina **Applicazioni** o **Ripristino**) compaiono in **App da reinstallare**. La prima
volta Android chiede di autorizzare l'installazione da questa fonte, poi chiede conferma per ogni app.

- Tornano senza accessi, chat e impostazioni.
- Un'app già presente nella stessa versione o in una più recente non viene scaricata né toccata.
- Android può rifiutarne una: architettura diversa, app troppo vecchia per quel telefono, firma diversa da quella
  installata. Il motivo compare nell'app e nella dashboard.
- Fino alla conferma i pacchetti restano nella memoria privata dell'app. **Scarta** li elimina.

### Installare le app senza conferme

Da Android 11 l'app può installare gli APK del backup tutti di seguito, senza un tocco per ognuno, tramite il **debug
wireless** del telefono. Non serve un computer. La prima volta:

1. Collega il telefono al Wi-Fi e attiva le **Opzioni sviluppatore**: nelle informazioni sul software tocca sette volte
   **Numero build**.
2. In **Installarle senza conferme** tocca **Associa**: l'app apre le Opzioni sviluppatore. Accendi **Debug wireless**,
   entraci e scegli di associare un dispositivo con un codice.
3. Lascia il codice sullo schermo, abbassa le notifiche e scrivilo in quella dell'app.
4. Torna nell'app e tocca **Installa senza conferme**. Puoi fare altro mentre lavora: l'esito compare tra le ultime
   operazioni e nella dashboard.

Le volte successive basta riaccendere il debug wireless, che si spegne al riavvio o cambiando rete. Android dimentica
un'associazione non usata per 7 giorni: in quel caso l'app chiede di ripeterla.

- Finché il debug wireless è acceso, l'app associata ha gli stessi poteri di un computer collegato con `adb`. Android
  Time Machine li usa solo per installare le app chieste dalla dashboard e per spegnere il debug. Alla fine propone
  **Spegni**; per togliere l'associazione apri Debug wireless e rimuovi **AndroidTimeMachine** dai dispositivi associati.
- Anche così le app tornano senza accessi, chat e impostazioni, e un'app già presente con un'altra firma o in una versione
  più recente non viene toccata.
- Su Samsung **Blocco automatico** può impedire le installazioni da fonti diverse da Play Store e Galaxy Store: se
  compare un blocco, disattivalo per il tempo necessario. Questa strada non è ancora stata provata su un Galaxy.

### App dal Play Store

Nella pagina **Applicazioni** si sceglie da dove reinstallare: **APK del backup** oppure **Play Store**, per tutte le app
insieme o una per una nella colonna **Reinstalla da**. Un'app con una sola possibilità usa quella: gli APK se non era
stata installata dal Play Store, il Play Store se il backup contiene solo l'elenco delle app.

Sul telefono compaiono in **App dal Play Store**. **Apri la prossima** mostra la scheda dell'app: tocca **Installa** e
torna indietro per passare alla successiva, senza aspettare la fine. L'app companion riconosce da sola quelle arrivate.

- Google non offre alle app un modo per installarne altre dal Play Store senza un tocco per ciascuna: vedi
  [FEASIBILITY.md](FEASIBILITY.md).
- Arriva la versione più recente, non quella del backup, adatta al telefono. Le app a pagamento richiedono l'account
  Google con cui sono state comprate.
- Un'app già presente, in qualunque versione, non viene toccata.
- Se un'app non è più nel Play Store tocca **Non c'è**, poi nella dashboard scegli gli APK del backup, se ci sono.
- Anche dal Play Store le app tornano senza accessi, chat e impostazioni, salvo ciò che recuperano da sole.

### SMS

Android permette di scrivere SMS solo all'app predefinita per i messaggi. Con **Importa** l'app chiede di diventarlo,
importa, rilegge i messaggi per controllare che ci siano e lascia subito il posto all'app del telefono. Se prima ne usavi
un'altra, l'app ti ricorda di sceglierla di nuovo.

- I messaggi già presenti vengono riconosciuti: ripetere l'importazione non crea doppioni.
- Gli MMS e le bozze restano consultabili nel backup. I messaggi mai partiti tornano come «non inviati», così non partono ora.
- Tra i permessi dell'app compare anche l'invio di SMS: Android 15 lo pretende da un'app per i messaggi. Android Time
  Machine non invia SMS.
- Durante l'importazione gli SMS in arrivo vengono salvati e notificati. Un MMS in arrivo andrebbe perso: l'app avvisa.

## Applicazioni di terze parti

- **WhatsApp**: *Esporta chat* e salva il file in Download o Documenti. La dashboard mostra le chat esportate.
- **Smart Switch**, **Signal** e altre app con una propria esportazione: aggiungi la loro cartella con **Aggiungi cartella**.

## APK firmato

La chiave di firma non sta nel repository. Per creare un APK di rilascio:

```sh
keytool -genkeypair -keystore ~/atm.jks -alias atm -keyalg RSA -keysize 4096 -validity 10000
export ATM_KEYSTORE=~/atm.jks ATM_KEYSTORE_PASSWORD=... ATM_KEY_ALIAS=atm ATM_KEY_PASSWORD=...
cd android && ./gradlew assembleRelease
```

Conserva la chiave: senza, un aggiornamento richiede di disinstallare l'app.
