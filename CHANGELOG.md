# Changelog

Il formato segue [Keep a Changelog](https://keepachangelog.com/it-IT/1.1.0/) e il progetto usa il
[versionamento semantico](https://semver.org/lang/it/).

## [Non rilasciato]

### Aggiunto

- Server con backup incrementali e versionati su restic, API, dashboard web e notifiche.
- App Android companion.
- Script per la copia e la ricostruzione del server.
- Pagina interattiva delle API, esportazione delle password dei repository, esempi per systemd e Prometheus.
- Documentazione completa in italiano.
- README in inglese e immagini della dashboard con dati dimostrativi.
- Telefoni virtuali dalla dashboard: recupero di un backup in un Android isolato, schermo nel browser, snapshot.
- Telefoni virtuali: rotazione, scambio di file, riavvio, aggiornamento ai file dell'ultimo backup, spegnimento per
  inattività, notifica di avvio e riepilogo nella dashboard.
- Backup a tappe: un telefono con centinaia di gigabyte non richiede più il doppio dello spazio sul server.
- Telefoni virtuali: scelta delle cartelle da copiare.
- Confronto dei contatti tra due backup, con esportazione di quelli eliminati.
- Reinstallazione delle app di un backup, con la conferma di Android, e importazione degli SMS sul telefono.
- Reinstallazione degli APK senza una conferma per app, tramite il debug wireless del telefono e senza computer.
- Associazione al debug wireless con un codice QR mostrato dalla dashboard, o con lo schermo diviso.
- Versioni pubblicate da sole dopo ogni modifica: immagini Docker del server e APK firmato, con numeri separati e solo
  per la parte cambiata.
- L'app si aggiorna da sola dal proprio server quando nessuno la usa; la dashboard offre l'APK per la prima installazione.
- Reinstallazione delle app dal Play Store, una scheda alla volta, a scelta rispetto agli APK del backup.

### Modificato

- Le immagini Docker si chiamano `ghcr.io/fede14it/androidtimemachine-backend` e `-frontend`, anche se compilate in locale.
- Da Android 14 il backup avviato a mano può durare fino a 12 ore di seguito invece di 6 al giorno.
- L'app invia fino a quattro file insieme e legge i successivi nel frattempo: con molti file piccoli
  il primo backup dura molto meno.
- Il backup avviato a mano rispetta «solo Wi-Fi», e le interruzioni di Android non esauriscono i tentativi.
- Pianificazioni: le regole su quanti backup conservare sono scritte per esteso, con l'effetto dei periodi senza backup.

### Corretto

- Il backup non si interrompe più quando scade l'accesso dell'app o la rete manca per pochi secondi.
- La pagina Timeline non si apriva con le versioni recenti di Chrome.
- Un file letto mentre il server riordina i backup non risulta più danneggiato per errore.
- App: le Impostazioni di Android si aprono come app separata e la notifica per il codice del debug wireless non chiude
  più la finestra che lo mostra.
- App: tutti i permessi sono visibili e si possono concedere in ogni momento, anche dopo un rifiuto.
- Dispositivi: un permesso che i contenuti scelti non richiedono è indicato come «Non serve» e non più come mancante.
- Telefoni virtuali: dopo il ritorno a uno snapshot, se Android non risponde il collegamento viene ristabilito.
- Telefoni virtuali: due rotazioni chieste una dopo l'altra vengono eseguite entrambe; Android poteva perdere la seconda.
