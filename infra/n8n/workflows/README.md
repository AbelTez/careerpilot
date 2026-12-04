# n8n workflows

Export every workflow here as JSON and commit it (doc 15). The canvas is not
the source of truth: a committed export is what survives a container wipe and
what a reviewer can read.

```
n8n UI → workflow → ... menu → Download  →  save into this directory
```

## The contract

CareerPilot sends n8n **signed** events. Each request carries:

| header | meaning |
|---|---|
| `X-CareerPilot-Event` | one of the five event names below |
| `X-CareerPilot-Signature` | `sha256=<hmac>` of the raw body, keyed with `N8N_WEBHOOK_HMAC_SECRET` |

Events: `discovery.completed`, `discovery.failed`, `application.approved`,
`application.submitted`, `outcome.recorded`.

**Verify the signature in a Code node before doing anything else.** The body
is signed exactly as received, with sorted keys and no spaces:

```javascript
const crypto = require('crypto');
const raw = JSON.stringify($json, Object.keys($json).sort(), 0); // see note below
const expected = 'sha256=' + crypto
  .createHmac('sha256', $env.N8N_WEBHOOK_HMAC_SECRET)
  .update($('Webhook').first().binary ? raw : raw)
  .digest('hex');
if (expected !== $('Webhook').first().headers['x-careerpilot-signature']) {
  throw new Error('bad signature');
}
return $input.all();
```

> Configure the Webhook node with **Raw Body** enabled and hash the raw string,
> not a re-serialised object. Re-serialising can reorder keys and change the
> bytes, which changes the digest.

n8n calls back with `Authorization: Bearer <N8N_API_TOKEN>`:

| endpoint | use |
|---|---|
| `GET /api/v1/integrations/health` | branch on liveness |
| `GET /api/v1/integrations/digest?hours=24` | the daily email |
| `GET /api/v1/integrations/pipeline` | the Sheets log |
| `POST /api/v1/integrations/notifications` | record that an email went out |

Those four are everything n8n can reach. It cannot approve an application,
change its status, or start the apply assistant — the routes do not exist, and
a test asserts they never appear.

## Credentials

Store the SMTP and Google Sheets credentials in **n8n's credential store**,
never inline in a node (doc 15). The HMAC secret and API token belong in n8n's
environment, taken from the project `.env`.
