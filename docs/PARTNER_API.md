# API partner: i social collegati da una persona

Permette a un'altra nostra applicazione di sapere quali social ha collegato una
persona su AGI Post. Solo da server a server: la chiave non deve mai arrivare in
un browser o in un'app.

## Richiesta

`POST https://agipostapp.mamify.ai/api/v1/partner/social-accounts`

- `X-API-Key: <chiave>`
- `Content-Type: application/json`
- corpo: `{"email": "..."}` oppure `{"mamify_id": "..."}`, o entrambi

`mamify_id` è il `sub` di "Accedi con Mamify". È il modo più sicuro, perché non
cambia quando la persona cambia email; se è noto conviene mandarlo insieme
all'email, che copre chi non è ancora entrato in AGI Post con Mamify.

## Risposta 200

```json
{
  "found": true,
  "mamify_linked": true,
  "total": 1,
  "accounts": [
    {
      "id": "b1f0...",
      "platform": "instagram",
      "name": "Anna Verdi",
      "username": "annaverdi",
      "avatar_url": "https://...",
      "profile_url": null,
      "connected_at": "2026-10-01T09:30:00Z"
    }
  ]
}
```

- Persona sconosciuta: `found: false` e `accounts: []`, sempre con 200. Vale anche per indirizzi mai confermati e account sospesi.
- Ci sono solo i canali collegati in questo momento: niente scollegati, rimossi o doppioni.
- `platform`: `facebook`, `instagram`, `linkedin`, `pinterest`, `tiktok`, `twitter` (X), `youtube`; altri valori possono aggiungersi.
- `username`, `avatar_url` e `profile_url` possono essere `null`. Gli avatar arrivano dai social e possono scadere.

## Errori

`401` chiave mancante o errata · `422` email non valida o nessun identificativo · `429` oltre 120 richieste al minuto per chiave (`Retry-After`) · `503` riprovare più tardi.

## Chiavi

In `.env` ci sono solo le impronte: `PARTNER_API_KEYS=nome:sha256,nome2:sha256`.
Una chiave per applicazione. Per crearne una: `openssl rand -hex 32`, poi
`printf %s "<chiave>" | sha256sum`. Per revocarla si toglie la voce e si ricrea
il container `api`.
