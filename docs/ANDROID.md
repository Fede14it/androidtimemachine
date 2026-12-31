# App Android

Richiede Android 10 o successivo. Non usa root, servizi Google né librerie proprietarie.

## Installazione

1. Nella dashboard apri **Dispositivi → Associa telefono**: se il server ha una versione pubblicata, mostra il link per
   scaricarla e l'indirizzo da aprire sul telefono. In alternativa usa l'APK della release `app-v…` su GitHub.
2. Aprilo sul telefono e consenti l'installazione da quella fonte, oppure usa `adb install`.
3. Se Play Protect o la verifica degli sviluppatori bloccano il file, l'installazione con `adb` resta possibile.

Le versioni successive arrivano dal server e si installano da sole: vedi [RELEASES](RELEASES.md).

L'allegato `companion-debug` della CI è una versione di prova, firmata con una chiave diversa a ogni compilazione: per
aggiornarla va prima disinstallata.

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
| Installazione di app sconosciute | Per reinstallare le app di un backup; su Android 10 e 11 anche per aggiornare questa |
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
2. Associa l'app in uno di questi modi, dalla sezione **Installarle senza conferme**.
3. Torna nell'app e tocca **Installa senza conferme**. Puoi fare altro mentre lavora: l'esito compare tra le ultime
   operazioni e nella dashboard.

| Modo | Come |
| --- | --- |
| Codice QR, con un altro schermo | Tocca **Associa con codice QR** e apri la pagina **Ripristino** della dashboard sul computer, su un tablet o su un altro telefono: mostra il codice per 5 minuti. Sul telefono apri **Debug wireless**, scegli di associare un dispositivo con codice QR e inquadralo |
| Codice nella notifica | Tocca **Associa con il codice**, accendi **Debug wireless**, entraci e scegli di associare un dispositivo con un codice. Scrivilo nella notifica dell'app, che compare da sola |
| Codice nell'app, con lo schermo diviso | Se la finestra del codice si chiude appena apri le notifiche, affianca Impostazioni e questa app con lo schermo diviso e scrivi il codice nell'app. Tienilo a mente, perché la tastiera può coprirlo |

Android dimentica il codice se la sua finestra si chiude: non cambiare app e non aprire quelle recenti.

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

## Chat di WhatsApp

WhatsApp salva da sé, di solito di notte, una copia cifrata di tutte le chat in
`Android/media/com.whatsapp/WhatsApp/Databases`, con impostazioni e adesivi in `Backups`. La categoria **Contenuti
WhatsApp** comprende entrambe, anche per WhatsApp Business. La dashboard ne mostra data e dimensione in **Messaggi → Chat
WhatsApp**, ma non può leggerla.

Prima di cambiare telefono: in WhatsApp **Impostazioni → Chat → Backup delle chat → Esegui backup**, poi **Esegui backup
ora** nella nostra app. Controlla nella dashboard che la copia sia più recente dell'ultimo messaggio: quelli successivi non
tornano. Tieni in WhatsApp anche il suo backup su Google.

Per riavere le chat:

1. Sul telefono di destinazione WhatsApp non deve essere già in uso. Cerca la copia solo alla prima configurazione, e
   disinstallarlo cancella sia le chat sia la copia.
2. Nella dashboard **Messaggi → Chat WhatsApp → Ripristina sul telefono**, poi **Ripristina** nell'app. Per foto e video
   delle chat scegli anche la cartella `Android`.
3. Installa WhatsApp, verifica lo stesso numero e concedi l'accesso a contatti, foto e file. Il telefono precedente viene
   scollegato.
4. Se propone un backup di Google salta quel passaggio, poi tocca **Ripristina** quando propone la copia sul telefono. Se
   cerca solo su Google, attiva la modalità aereo dopo la verifica del numero e riattiva la rete quando trova la copia.

- Provato su un Galaxy M51 con Android 12: le chat sono tornate. Vedi [TESTING](TESTING.md).
- WhatsApp [garantisce](https://faq.whatsapp.com/481135090640375/) solo il backup su cloud e **Trasferisci chat** tra due
  telefoni. Il recupero dalla copia locale è descritto da
  [chi ci è riuscito](https://discuss.grapheneos.org/d/21387-how-to-back-up-whatsapp-chat-without-google-account), ma può
  smettere di funzionare. Se hai ancora il vecchio telefono preferisci **Trasferisci chat**.
- I file di una copia tornano insieme e con i loro nomi. Se sul telefono ce n'è una diversa, viene spostata intera in
  `Databases (precedente)`; con «Lascia quello sul telefono» non viene toccata.
- Se in WhatsApp hai attivato il backup crittografato end-to-end con la **chiave di 64 cifre**, conservala: con quella il
  file `crypt15` si può decifrare anche senza WhatsApp, per esempio con
  [wa-crypt-tools](https://github.com/ElDavoo/wa-crypt-tools). Una password o una passkey non bastano. Android Time
  Machine non chiede e non conserva questa chiave.
- Per leggere una chat nella dashboard usa **Esporta chat** in WhatsApp e salva il file in Download o Documenti.

## Applicazioni di terze parti

- **Smart Switch**, **Signal** e altre app con una propria esportazione: aggiungi la loro cartella con **Aggiungi cartella**.

## APK firmato

La chiave di firma non sta nel repository. Come crearla e come vengono pubblicate le versioni: [RELEASES](RELEASES.md).
Per firmare un APK compilato da te:

```sh
cd android && ./gradlew assembleRelease && cd ..
export ATM_KEYSTORE=~/chiave-atm/atm.jks ATM_KEYSTORE_PASSWORD=...
scripts/sign-app.sh android/app/build/outputs/apk/release/app-release-unsigned.apk app.apk
```
