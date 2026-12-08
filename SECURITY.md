# Security

## Reporting a vulnerability

Please report security issues privately rather than opening a public issue.

Use GitHub's [private vulnerability
reporting](https://github.com/AbelTez/careerpilot/security/advisories/new),
or email **abeltezare12@gmail.com** with "CareerPilot security" in the subject.

Include what you found, how to reproduce it, and what an attacker could do
with it. I will acknowledge within a few days. This is a personal project
without a bounty programme, but credit is given gladly.

## Scope

This is a demo that runs on a laptop. It has not been deployed, load-tested or
audited, and it is not intended to handle real candidate data yet. Reports are
still welcome — the point is to fix the design before anyone relies on it.

Most interesting: anything that lets one user read another's data, bypasses
the approval gate, gets a one-time code accepted that should not be, or
persuades the apply assistant to submit a form or answer a question it is
supposed to refuse.

## What the project already assumes

- **Every table has row-level security.** The API connects as the owner role
  and bypasses it; the policies protect anything reaching the database with a
  user's JWT. `apps/api/tests/test_rls.py` asserts the isolation.
- **Tokens are verified against Supabase's JWKS** using ES256. There is no
  shared signing secret to leak.
- **One-time codes** are generated with `secrets`, stored only as a peppered
  digest, compared in constant time, expire in ten minutes and allow five
  attempts. Wrong, expired and exhausted codes answer identically, so the
  response reveals nothing about which addresses have a live code.
- **Outbound webhooks are signed** with HMAC-SHA256 over a byte-stable
  canonical payload, and the receiver verifies before acting.
- **The n8n integration endpoints are scoped.** Four routes, one of which
  writes. n8n cannot approve an application, change its status or start the
  apply assistant, and a test asserts those routes do not appear.
- **Untrusted job text is never treated as instructions** when it reaches a
  model.

## Known limitations

Honest about what is not solved:

- There is **no password reset flow** yet. A forgotten password currently
  needs an administrator.
- **Deleting a Supabase auth user does not cascade** into the application
  tables, so profile rows outlive the account. A real deletion request needs
  manual cleanup today.
- **A mistyped email domain still returns success.** Mail servers commonly
  accept a message and bounce it later, so the account is created and the code
  simply never arrives. The account stays unconfirmed and cannot sign in.
- **Secrets live in `.env`.** There is no secret manager, and anyone with the
  file has everything.

## Running it safely

- Never commit `.env`. It is gitignored along with `.env.*`; keep it that way.
- `SUPABASE_SERVICE_ROLE_KEY` bypasses row-level security. It belongs on the
  server only — never in a browser bundle or a `NEXT_PUBLIC_` variable.
- Change `TELEGRAM_WEBHOOK_SECRET` and `N8N_WEBHOOK_HMAC_SECRET` from their
  committed development defaults before exposing anything publicly.
- Binding the API to `0.0.0.0`, which the n8n container needs, also exposes it
  to your local network. Fine on a trusted network, not on a shared one.
