# Worker

Il worker usa lo stesso codice e la stessa immagine del backend: il sorgente è in
[`backend/atm/worker`](../backend/atm/worker) e si avvia con `python -m atm.worker`.

Un pacchetto separato avrebbe duplicato modelli, motore di backup e configurazione. In Docker Compose resta comunque un
servizio distinto, con le proprie risorse e il proprio ciclo di vita.
