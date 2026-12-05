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

## The workflows in this directory

| file | what it does |
|---|---|
| `01-daily-digest-email.json` | 07:00 Addis Ababa cron → `GET /integrations/digest?hours=24` → one item per user → HTML body → SMTP send → `POST /integrations/notifications` |
| `02-signed-events-router.json` | one webhook for every event: verify HMAC → switch on the event name → Sheets append, Telegram alert, or anonymised celebration |

Import them with **Workflows → Import from File**, or from inside the
container:

```
docker compose --profile full exec n8n n8n import:workflow --input=/workflows/01-daily-digest-email.json
```

### One webhook, not one per event

Doc 15 lists a separate webhook workflow per event, but `emit()` posts every
event to the single `N8N_WEBHOOK_URL` and distinguishes them with the
`X-CareerPilot-Event` header. Separate paths would need separate URLs, so the
router verifies the signature once and switches on that header instead. The
split in doc 15 is the intent; this is the shape that matches the API.

### `/webhook/` and not `/webhook-test/`

`N8N_WEBHOOK_URL` must end `/webhook/careerpilot-events`. The `/webhook-test/`
form only accepts a request while the editor is open and listening for a test
event, so events are dropped silently the rest of the time. Use the test path
only while debugging a workflow interactively.

### Placeholders to fill in after importing

| placeholder | where | value |
|---|---|---|
| `REPLACE_WITH_SPREADSHEET_ID` | Append pipeline row | the sheet ID from its URL, between `/d/` and `/edit` |
| `REPLACE_WITH_TELEGRAM_CHAT_ID` | both Telegram nodes | your chat ID (message the bot, then read `/getUpdates`) |
| `REPLACE_ME` credential ids | every credentialled node | pick the saved credential from the dropdown |

Credential ids never survive an export, so reselecting them after an import is
expected rather than a sign of a broken file. Rather than clicking through the
dropdowns, run:

```
python3 infra/n8n/apply_workflows.py [--activate]
```

It reads the real credential ids out of the running n8n, substitutes them plus
`N8N_SPREADSHEET_ID` and `TELEGRAM_CHAT_ID` from `.env`, and imports the
result -- updating a workflow of the same name in place instead of creating a
duplicate. It prints whatever is still a placeholder. The committed exports
stay portable, which is why the placeholders live in them rather than one
machine's ids.

### Still to build

Doc 15's workflow 4, the weekly partner report, needs a cohort summary
endpoint. No such route exists yet -- the institution view is Week 7 -- so it
is deliberately absent rather than faked against `/pipeline`.

### Two n8n settings these workflows depend on

Both are set on the n8n service in `docker-compose.yml`, and both fail in ways
that do not mention the setting:

| setting | without it |
|---|---|
| `NODE_FUNCTION_ALLOW_BUILTIN=crypto` | the verifier dies with `Module 'crypto' is disallowed`; the task runner sandbox blocks every builtin until it is named |
| `N8N_BLOCK_ENV_ACCESS_IN_NODE=false` | every `$env` read fails with `access to env vars denied`, so the HMAC secret and API token are unreachable |

### A workflow can report success having done nothing

`n8n execute` reports `status: success` when a Code node returns zero items,
because nothing downstream failed -- it simply never ran. Check the per-node
`executionStatus` rather than the overall status when verifying.

That is how the first digest run passed while sending no mail: n8n's HTTP
Request node splits a top-level JSON array into one item per element, so
`$input.first().json` was a single user rather than the list, the array check
failed, and the node emitted nothing.
