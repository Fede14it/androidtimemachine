# Risoluzione dei problemi

| Sintomo | Causa probabile e soluzione |
| --- | --- |
| L'app dice «Server non raggiungibile» | Apri `ATM_PUBLIC_URL` nel browser del telefono. Se segnala il certificato, installa la CA o usa un certificato pubblico |
| «Codice scaduto o già usato» | Genera un codice nuovo: dura 10 minuti |
| L'accesso alla dashboard torna alla pagina di login | Con HTTP semplice serve `ATM_COOKIE_SECURE=false`, solo per prove |
| L'invio si ferma su file grandi con errore 413 | Aumenta `client_max_body_size` nel reverse proxy |
| I permessi SMS e chiamate non si concedono | Consenti impostazioni con restrizioni: vedi [ANDROID](ANDROID.md#permessi) |
| Il backup automatico non parte | Controlla Wi-Fi, ricarica e batteria richiesti, poi la restrizione della batteria. Su Samsung escludi l'app dalla sospensione |
| «Rete Wi-Fi non autorizzata o nome non leggibile» | Concedi la posizione «sempre» e tienila attiva, oppure svuota l'elenco delle reti |
| Backup rifiutato per spazio | Lo spazio libero è sotto `ATM_MIN_FREE_BYTES`: riduci la retention o ingrandisci il disco |
| Backup non riuscito per conteggi diversi | È la protezione descritta in [ARCHITECTURE](ARCHITECTURE.md#snapshot-completi-invio-incrementale). Riprova; se si ripete apri una issue |
| `Permission denied` su `/data` | Proprietario della cartella diverso da `ATM_UID`. Su NFS controlla il mapping degli utenti |
| Lavori fermi in coda | `docker compose ps` e `docker compose logs worker` |
| Lo spazio non diminuisce dopo le eliminazioni | restic libera spazio con la pulizia settimanale; si può avviare dalla pagina Storage |

## Raccogliere informazioni

```sh
docker compose ps
docker compose logs --since 1h api worker
docker compose exec worker restic version
```

Prima di allegarli a una issue togli nomi, indirizzi e percorsi personali.
