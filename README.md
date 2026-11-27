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
