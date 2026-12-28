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
- Telefoni virtuali dalla dashboard: recupero di un backup in un Android isolato, schermo nel browser, snapshot.
- Telefoni virtuali: rotazione, scambio di file, riavvio, aggiornamento ai file dell'ultimo backup, spegnimento per
  inattività, notifica di avvio e riepilogo nella dashboard.
- Backup a tappe: un telefono con centinaia di gigabyte non richiede più il doppio dello spazio sul server.
- Telefoni virtuali: scelta delle cartelle da copiare.
- Confronto dei contatti tra due backup, con esportazione di quelli eliminati.
- Reinstallazione delle app di un backup, con la conferma di Android, e importazione degli SMS sul telefono.
- Reinstallazione delle app dal Play Store, una scheda alla volta, a scelta rispetto agli APK del backup.

### Modificato

- L'app invia fino a quattro file insieme e legge i successivi nel frattempo: con molti file piccoli
  il primo backup dura molto meno.
- Il backup avviato a mano rispetta «solo Wi-Fi», e le interruzioni di Android non esauriscono i tentativi.

### Corretto

- La pagina Timeline non si apriva con le versioni recenti di Chrome.
- Un file letto mentre il server riordina i backup non risulta più danneggiato per errore.
- App: tutti i permessi sono visibili e si possono concedere in ogni momento, anche dopo un rifiuto.
- Dispositivi: un permesso che i contenuti scelti non richiedono è indicato come «Non serve» e non più come mancante.
- Telefoni virtuali: dopo il ritorno a uno snapshot, se Android non risponde il collegamento viene ristabilito.
