# CareerPilot

AI career co-pilot that finds eligible remote jobs, explains why each fits, prepares grounded tailored CVs from verified experience, and enforces human-in-the-loop approval before applying.

## Quickstart

1. Copy `.env.example` to `.env` and fill in your Supabase / Telegram credentials (or use the `local-db` profile for local Postgres + pgvector).
2. Start the core stack:
   ```bash
   docker compose --profile core up --build
   ```
   *(Add `--profile local-db` if running Postgres locally, or `--profile full` for n8n, Ollama, Prometheus, Grafana, LaTeX, and Nginx.)*
3. Endpoints:
   - Web app: http://localhost:3000
   - API docs: http://localhost:8000/docs
   - Health check: http://localhost:8000/health

> Inside Compose, services reach each other by service name (`api`, `redis`, `postgres`), not `localhost`. The Compose file overrides `API_BASE_URL` and `REDIS_URL` accordingly, so `.env` can keep host-friendly values for tooling you run directly on your machine.

## Database migrations

```bash
cd apps/api
alembic upgrade head     # apply
alembic check            # fail if the models and migrations have drifted
```

`alembic check` is a CI gate. It matters because the HNSW vector indexes and the
RLS policies are created with raw SQL: anything not also declared in the ORM
models gets proposed for deletion the next time someone runs
`alembic revision --autogenerate`.

## Tests

```bash
# Backend
cd apps/api
pytest                   # unit tests only; integration tests skip without a database
ruff check . && mypy app tests

# Frontend
cd apps/web
pnpm test && pnpm lint && pnpm typecheck
```

The backend integration tests (first-login provisioning, row-level security)
need a real PostgreSQL with pgvector, because the schema uses `vector`
columns, HNSW indexes, arrays, JSONB and RLS. They skip automatically when no
test database is reachable. To run them:

```bash
docker run -d --name careerpilot-test-db \
  -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres \
  -e POSTGRES_DB=careerpilot_test -p 55432:5432 pgvector/pgvector:pg16

cd apps/api
TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:55432/careerpilot_test pytest
```

The fixture drops and rebuilds the schema from the migrations on every session,
so point `TEST_DATABASE_URL` at a throwaway database only.

## Row-level security

Every table has RLS enabled. The API connects as the owner role and so bypasses
RLS; the policies are defence in depth for anything that talks to Supabase
directly with a user's JWT. Supabase provides `auth.uid()` and the
`authenticated` role; migration `0002` creates equivalents when they are absent
so local and CI databases enforce the same rules, and `apps/api/tests/test_rls.py`
asserts the isolation from the `authenticated` role.

## Apply assistant

The supervised assistant (doc 14) fills an employer's form in a **visible**
browser and stops before Submit. It runs on the host, not in Docker, because a
person has to watch it:

```bash
cd apps/api
.venv/bin/pip install playwright
.venv/bin/playwright install chromium
```

Rehearse against the committed mock form at http://localhost:3000/demo/mock-ats
— it includes a question the assistant cannot answer and a human check, so a
run always reaches the pause-and-handover moment.

It refuses to start unless the application is approved, the documents still
match that approval, and the host is in `APPLY_ASSIST_ALLOWED_HOSTS`. It never
clicks Submit, and never ticks the human check.
