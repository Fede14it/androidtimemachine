# Infrastruttura

Esempi da copiare e adattare. Nessuno viene applicato da solo.

| File | Uso |
| --- | --- |
| `systemd/atm-copy.service`, `atm-copy.timer` | Copia esterna settimanale con `scripts/backup-system.sh` |
| `prometheus/atm.yml` | Raccolta delle metriche, da un Prometheus nella rete dei container |

Per il reverse proxy vedi [INSTALLATION](../docs/INSTALLATION.md#3-reverse-proxy).
