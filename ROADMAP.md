# Roadmap

«Verificato» significa che esiste una prova eseguita, descritta in [docs/TESTING.md](docs/TESTING.md).

## Fase 0: fattibilità

- [x] Verifica delle tecnologie sulle fonti ufficiali
- [x] Prototipo del motore: snapshot restic completi senza copia in chiaro del telefono
- [ ] Prototipo di Android virtuale: scritto, da eseguire in CI
- [ ] Documenti di fattibilità, compatibilità, architettura e sicurezza

## Fase 1: backup e consultazione

- [x] Backend, database con migrazioni, autenticazione locale con sessioni revocabili
- [x] Registrazione dei telefoni con codice monouso, approvazione e revoca
- [x] Invio a blocchi con ripresa, deduplicazione, cronologia, eliminazioni e rinomine
- [x] Retention, protezione, controllo di integrità, notifiche
- [x] Dashboard web
- [x] Copia e ricostruzione completa del server
- [ ] App Android: scritta, da compilare e provare su emulatore
- [ ] Prova dell'app su un telefono Samsung reale

## Fase 2: ripristino e integrazioni

- [x] Ripristino richiesto dalla dashboard (provato con il client di riferimento)
- [x] Accesso OIDC (provato con un provider simulato, non ancora con un'istanza Authentik)
- [ ] Ripristino dall'app Android: scritto, da provare
- [ ] Importazione degli SMS sul telefono (richiede che l'app diventi temporaneamente quella predefinita)
- [ ] Snapshot ZFS tramite l'API di TrueNAS

## Fase 3: Android virtuale dalla dashboard

- [ ] Servizio separato che crea, avvia ed elimina gli ambienti
- [ ] Schermo nel browser e scadenza automatica
- [ ] Creazione di VM tramite l'API di Proxmox VE

## Fase 4: rifinitura

- [ ] APK firmato per la distribuzione e aggiornamenti
- [ ] Traduzione inglese completa
- [ ] Dati privati delle app per telefoni con root (facoltativo, separato)
