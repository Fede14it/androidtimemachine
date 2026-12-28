# Proxmox VE

Il progetto non modifica Proxmox: queste sono le macchine consigliate, da creare a mano.

## Server

Una **VM** Debian o Ubuntu Server, non un container LXC: Docker in LXC richiede impostazioni che riducono
l'isolamento.

| Risorsa | Valore iniziale |
| --- | --- |
| CPU | 2 o 4 core, tipo `host` |
| RAM | 4 GB |
| Disco | 80 GB, di cui 40 per l'area di lavoro; i repository a parte |
| Rete | La LAN da cui il telefono o il reverse proxy lo raggiungono |

I repository possono stare sul NAS: vedi [TRUENAS](TRUENAS.md). Inserisci la VM nei normali backup di Proxmox, ma
non contare solo su quelli: vedi [DISASTER_RECOVERY](DISASTER_RECOVERY.md).

## Android virtuale (facoltativo)

Una **seconda VM**, separata dal server, perché esegue applicazioni non fidate. L'emulatore ha bisogno di KVM dentro
la VM, cioè della virtualizzazione annidata.

Sull'host Proxmox con CPU AMD:

```sh
cat /sys/module/kvm_amd/parameters/nested     # deve rispondere 1
```

Se risponde `0`, si attiva con `options kvm-amd nested=1` in `/etc/modprobe.d/kvm-amd.conf`; ha effetto dopo il
riavvio dell'host. È una modifica all'host: valutala prima. Con CPU Intel il modulo è `kvm_intel`.

Per la VM: CPU di tipo `host`, 4 core, 8 GB di RAM, 60 GB di disco. Dentro la VM `/dev/kvm` deve esistere. Limita con
il firewall di Proxmox l'uscita della VM: le serve solo l'indirizzo del server e, se vuoi installare
aggiornamenti, Internet.
