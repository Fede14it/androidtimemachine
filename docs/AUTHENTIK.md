# Authentik e altri provider OIDC

Funziona con qualsiasi provider OpenID Connect. Il flusso è stato provato con un provider simulato, non ancora con
un'istanza reale di Authentik.

## In Authentik

1. **Applications → Providers → Create → OAuth2/OpenID**
   - Client type: *Confidential*
   - Redirect URI, corrispondenza esatta: `https://atm.example.lan/api/v1/auth/oidc/callback`
   - Signing Key: un certificato RSA
   - Scopes: `openid`, `profile`, `email` (il profilo predefinito include i gruppi)
2. **Applications → Create** e collega il provider.
3. Crea i gruppi `atm-admins`, `atm-readonly` e, se vuoi limitare gli accessi, uno per gli utenti ammessi.
4. Richiedi il secondo fattore nel flusso di autenticazione.

## In `.env`

```sh
ATM_OIDC_ISSUER=https://auth.example.lan/application/o/android-time-machine/
ATM_OIDC_CLIENT_ID=...
ATM_OIDC_CLIENT_SECRET=...
ATM_OIDC_ADMIN_GROUP=atm-admins
ATM_OIDC_READONLY_GROUP=atm-readonly
ATM_OIDC_ALLOWED_GROUP=atm-users
```

`ATM_OIDC_ISSUER` deve coincidere con il campo `issuer` di
`<issuer>.well-known/openid-configuration`, barra finale compresa. Riavvia con `docker compose up -d`.

## Comportamento

- Il ruolo segue i gruppi a ogni accesso: chi esce da `atm-admins` perde i privilegi all'accesso successivo.
- Un utente OIDC non viene mai unito a un utente locale con lo stesso nome o la stessa e-mail, perché chi controlla il
  provider potrebbe altrimenti impossessarsi di un account.
- Quando tutto funziona si può impostare `ATM_LOCAL_LOGIN_ENABLED=false`. Per rientrare senza Authentik basta rimetterlo a
  `true` e riavviare.
- L'app Android non usa OIDC: è autorizzata dal codice QR.

Non mettere un *forward auth* davanti all'intero sito: bloccherebbe `/api/device/`, usato dal telefono.
