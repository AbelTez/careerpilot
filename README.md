# CareerPilot

An AI career co-pilot for candidates applying to remote jobs from emerging
markets. It finds roles the candidate is actually eligible for, explains why
each one fits, drafts a tailored CV and cover letter using only facts from
their verified profile, and stops for human approval before anything is sent.

It is built around four rules that the code enforces rather than merely
documents:

- **A person approves every application.** The API refuses to mark anything
  submitted without an approval, and editing a document invalidates the
  approval it was granted under.
- **Documents contain only verified facts.** Generated text is checked against
  the profile, claim by claim; anything unsupported is flagged rather than
  quietly shipped.
- **"Unknown" is never treated as a pass.** A posting that does not state its
  work-authorisation requirement is sent for review, not assumed to be open.
- **The apply assistant never presses Submit.** It fills the tedious parts of a
  form in a visible browser, refuses demographic questions outright, and hands
  control back at the CAPTCHA.

> **Status: working demo, not production software.** It runs end to end on a
> laptop and is built to a written plan, week by week. It has not been
> deployed, load-tested or security-audited. Read it as a reference
> implementation, not something to point at real users today.

## What is in here

| | |
|---|---|
| **Discovery** | Greenhouse, Lever, Himalayas and a seed source, de-duplicated, with stale and expired postings retired automatically |
| **Eligibility** | Deterministic rules over work authorisation, seniority and location, applied before any model runs |
| **Matching** | Eight weighted factors summing to 100, with pgvector similarity and a written explanation per match |
| **Documents** | Tailored CV and cover letter, rendered to PDF, with a three-stage fact check |
| **Approval** | Web and Telegram, with a document hash so an edit revokes the approval |
| **Apply assistant** | Playwright, visible browser, platform-aware field mapping captured from live Greenhouse and Lever forms |
| **Automation** | n8n workflows for a daily digest and an HMAC-signed pipeline log |

## How it fits together

```
Next.js 15 (App Router)  ──►  FastAPI  ──►  Postgres + pgvector  (Supabase)
                                 │
                                 ├──►  Redis + arq workers, separate scheduler
                                 ├──►  Ollama (local LLMs, no per-token cost)
                                 ├──►  Playwright (supervised apply assistant)
                                 └──►  n8n, over HMAC-signed webhooks
```

Supabase provides Postgres, auth and storage. Every table has row-level
security. The API connects as the owner role and bypasses RLS, so the policies
are defence in depth for anything reaching the database with a user's JWT.

## Prerequisites

- **Python 3.12+** and **Node 20+** with **pnpm 12**
- **Docker** and Docker Compose
- **[Ollama](https://ollama.com)** on the host, with `llama3.2:3b`,
  `qwen2.5:7b-instruct` and `nomic-embed-text` pulled
- A **[Supabase](https://supabase.com)** project (free tier is enough)
- Roughly **6 GB of free RAM** while the 7B model is loaded

## Setup

```bash
git clone https://github.com/AbelTez/careerpilot.git
cd careerpilot
cp .env.example .env
```

Fill in `.env`. The values you cannot skip:

| variable | where it comes from |
|---|---|
| `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY` | Supabase → Project Settings → API |
| `SUPABASE_SERVICE_ROLE_KEY` | the same page; **server-side only, never expose it to a browser** |
| `DATABASE_URL` | Supabase → Connection string, or the local `local-db` profile |
| `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | any SMTP server; Gmail needs an [App Password](https://myaccount.google.com/apppasswords) |

`SUPABASE_JWT_SECRET` stays **empty** for projects signing with ES256, which is
the current default — there is no shared secret to copy, and the API verifies
tokens against the project's JWKS. Check yours with:

```bash
curl -s "$SUPABASE_URL/auth/v1/.well-known/jwks.json" | head
```

Then install and migrate:

```bash
cd apps/api && python -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/alembic upgrade head
cd ../web && pnpm install
```

## Running it

```bash
./scripts/dev.sh start     # redis, ollama, n8n, API, worker, scheduler, web
./scripts/dev.sh status
./scripts/dev.sh stop
```

- Web app — http://localhost:3000
- API docs — http://localhost:8000/docs
- Practice application form — http://localhost:3000/demo/mock-ats

Check everything is wired up, including which week of the build each missing
piece belongs to:

```bash
apps/api/.venv/bin/python scripts/healthcheck.py
```

Prefer containers? `docker compose --profile core up --build` runs the API,
worker, scheduler, web and Redis; add `--profile local-db` for Postgres with
pgvector, or `--profile full` for n8n, Ollama, Prometheus, Grafana, LaTeX and
Nginx. Inside Compose, services reach each other by service name (`api`,
`redis`), not `localhost`.

Two things that are easy to miss when running the API on the host:

- Bind it with `--host 0.0.0.0`, or the n8n container cannot reach its callback
  endpoints.
- `scripts/dev.sh` clears `PYTHONPATH`, because a system-wide ROS 2 install on
  `PYTHONPATH` breaks imports in the virtualenv.

## Accounts and email

Registration is email and password, and it does **not** use Supabase's mailer.
The API creates the account unconfirmed, mints a one-time code and sends it
over the SMTP server in `.env`. Supabase remains the user store and still
issues every session, but sends nothing — so the template, the sender and the
send rate are all yours.

Codes are generated with `secrets`, stored only as a peppered digest, compared
in constant time, expire after ten minutes and allow five attempts. Supabase
refuses a password sign-in until the address is confirmed, so an unverified
account cannot get in even if the application code were careless.

## Database migrations

```bash
cd apps/api
alembic upgrade head     # apply
alembic check            # fail if models and migrations have drifted
```

`alembic check` is a CI gate. It matters because the HNSW vector indexes and
the RLS policies are created with raw SQL: anything not also declared in the
ORM models gets proposed for deletion the next time someone runs
`alembic revision --autogenerate`.

## Tests

```bash
# Backend
cd apps/api
pytest                              # integration tests skip without a database
ruff check . && mypy app tests

# Frontend
cd apps/web
pnpm test && pnpm lint && pnpm typecheck
```

Integration tests (first-login provisioning, row-level security) need a real
PostgreSQL with pgvector, because the schema uses `vector` columns, HNSW
indexes, arrays, JSONB and RLS. They skip automatically when no test database
is reachable:

```bash
docker run -d --name careerpilot-test-db \
  -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres \
  -e POSTGRES_DB=careerpilot_test -p 55432:5432 pgvector/pgvector:pg16

cd apps/api
TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:55432/careerpilot_test pytest
```

The fixture drops and rebuilds the schema on every session, so point
`TEST_DATABASE_URL` at a throwaway database only. A test asserts that every
mapped table appears in the fixture's truncate list, so a new table cannot
silently leak rows between tests.

## Row-level security

Every table has RLS enabled. Supabase provides `auth.uid()` and the
`authenticated` role; migration `0002` creates equivalents when they are absent
so local and CI databases enforce the same rules, and
`apps/api/tests/test_rls.py` asserts isolation from the `authenticated` role.

## Apply assistant

The supervised assistant fills an employer's form in a **visible** browser and
stops before Submit. It runs on the host rather than in Docker, because a
person has to watch it:

```bash
cd apps/api
.venv/bin/pip install playwright
.venv/bin/playwright install chromium
```

Rehearse against the committed mock form at
http://localhost:3000/demo/mock-ats — it deliberately includes a question the
assistant cannot answer, a demographic section it must refuse, and a human
check, so a run always reaches the pause-and-handover moment.

It refuses to start unless the application is approved, the documents still
match that approval, and the host is listed in `APPLY_ASSIST_ALLOWED_HOSTS`.

## Project layout

```
apps/api         FastAPI service, arq workers, Alembic migrations
  app/auth         registration, one-time codes, Supabase admin calls
  app/discovery    job sources, normalisation, de-duplication, expiry
  app/intelligence eligibility rules, scoring, matching
  app/documents    generation and the fact check
  app/automation   the supervised apply assistant
  app/integrations signed outbound events and the scoped n8n endpoints
apps/web         Next.js 15 App Router frontend
infra/n8n        committed workflow exports and an import script
scripts          dev.sh (run everything) and healthcheck.py
seed             demo fixtures and the practice application form
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Security issues: please read
[SECURITY.md](SECURITY.md) rather than opening a public issue.

## Licence

[MIT](LICENSE) © Abel Tezare
