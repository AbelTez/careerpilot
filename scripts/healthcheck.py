#!/usr/bin/env python3
"""CareerPilot environment health check.

Verifies every external dependency the build plan relies on, and says which
week first needs each one, so a WARN on something from week 6 is not confused
with a blocker. Never prints secret values -- only their shape and whether the
service accepted them.

Run from anywhere:
    apps/api/.venv/bin/python scripts/healthcheck.py
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "apps" / "api"))

OK, WARN, FAIL = "ok", "warn", "fail"
ICON = {OK: "PASS", WARN: "WARN", FAIL: "FAIL"}

results: list[tuple[str, str, str, str]] = []


def record(status: str, area: str, detail: str, needed: str = "now") -> None:
    results.append((status, area, detail, needed))


def load_env() -> dict[str, str]:
    env_path = REPO / ".env"
    if not env_path.is_file():
        record(FAIL, ".env", f"missing at {env_path}")
        return {}
    values: dict[str, str] = {}
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        eq = line.find("=")
        if eq < 1:
            continue
        key = line[:eq].strip()
        if not re.fullmatch(r"[A-Z0-9_]+", key):
            continue
        val = line[eq + 1 :].strip()
        if val.startswith(("'", '"')) and val.endswith(("'", '"')) and len(val) > 1:
            val = val[1:-1]
        else:
            hashpos = val.find(" #")
            if hashpos != -1:
                val = val[:hashpos].strip()
        values[key] = val
    record(OK, ".env", f"{len(values)} variables loaded")
    return values


def key_shape(value: str) -> str:
    if not value:
        return "empty"
    if value.startswith("eyJ"):
        return "legacy JWT"
    if value.startswith("sb_secret_"):
        return "sb_secret_*"
    if value.startswith("sb_publishable_"):
        return "sb_publishable_*"
    return f"opaque ({len(value)} chars)"


# Variables the plan needs, and the week that first needs them.
REQUIRED = [
    ("SUPABASE_URL", "now"),
    ("NEXT_PUBLIC_SUPABASE_URL", "now"),
    ("NEXT_PUBLIC_SUPABASE_ANON_KEY", "now"),
    ("SUPABASE_SERVICE_ROLE_KEY", "week 4 (Storage)"),
    ("DATABASE_URL", "now"),
    ("REDIS_URL", "week 2 (queues)"),
    ("LLM_PROVIDER", "now"),
    ("LLM_MODEL_FAST", "now"),
    ("LLM_MODEL_SMART", "now"),
    ("EMBEDDING_MODEL", "now"),
    ("OLLAMA_BASE_URL", "now"),
    ("APP_BASE_URL", "now"),
    ("API_BASE_URL", "now"),
    ("NEXT_PUBLIC_API_BASE_URL", "now"),
    ("TELEGRAM_BOT_TOKEN", "week 4 (approvals)"),
    ("TELEGRAM_WEBHOOK_SECRET", "week 4"),
    ("N8N_API_TOKEN", "week 6"),
    ("N8N_WEBHOOK_HMAC_SECRET", "week 6"),
    ("TEST_DATABASE_URL", "now (tests)"),
]

OPTIONAL = [
    ("SUPABASE_JWT_SECRET", "only for legacy HS256 projects; empty is correct here"),
    ("LLM_API_KEY", "only for the optional free API tier"),
    ("SENTRY_DSN", "optional error tracking"),
    ("NEXT_PUBLIC_SENTRY_DSN", "optional browser error tracking"),
]


def check_vars(env: dict[str, str]) -> None:
    for name, needed in REQUIRED:
        if env.get(name):
            record(OK, name, key_shape(env[name]) if "KEY" in name or "TOKEN" in name or "SECRET" in name else "set", needed)
        else:
            record(FAIL if needed == "now" or needed.startswith("now") else WARN, name, "not set", needed)
    for name, note in OPTIONAL:
        record(OK if True else OK, name, (key_shape(env[name]) if env.get(name) else "empty") + f" -- {note}", "optional")


async def check_supabase(env: dict[str, str]) -> None:
    import httpx

    url = env.get("NEXT_PUBLIC_SUPABASE_URL") or env.get("SUPABASE_URL")
    anon = env.get("NEXT_PUBLIC_SUPABASE_ANON_KEY") or env.get("SUPABASE_ANON_KEY")
    secret = env.get("SUPABASE_SERVICE_ROLE_KEY")
    if not url:
        record(FAIL, "supabase", "no project URL")
        return

    async with httpx.AsyncClient(timeout=20) as c:
        try:
            r = await c.get(f"{url}/auth/v1/.well-known/jwks.json")
            keys = r.json().get("keys", [])
            algs = sorted({k.get("alg", "?") for k in keys})
            if keys:
                record(OK, "supabase jwks", f"{len(keys)} key(s), alg {', '.join(algs)}")
            else:
                record(
                    WARN,
                    "supabase jwks",
                    "no keys -> project signs HS256, so SUPABASE_JWT_SECRET is required",
                )
        except Exception as exc:  # noqa: BLE001
            record(FAIL, "supabase jwks", f"unreachable: {exc}")

        if anon:
            try:
                r = await c.get(f"{url}/auth/v1/settings", headers={"apikey": anon})
                if r.status_code == 200:
                    d = r.json()
                    enabled = sorted(k for k, v in d.get("external", {}).items() if v)
                    record(OK, "supabase anon key", "accepted")
                    record(OK, "auth providers", ", ".join(enabled) or "none")
                    if not d.get("mailer_autoconfirm"):
                        record(
                            WARN,
                            "email confirmations",
                            "on -> built-in SMTP is ~2/hour; prefer password sign-in for demos",
                            "optional",
                        )
                else:
                    record(FAIL, "supabase anon key", f"rejected (HTTP {r.status_code})")
            except Exception as exc:  # noqa: BLE001
                record(FAIL, "supabase anon key", f"error: {exc}")

        if secret:
            try:
                r = await c.get(
                    f"{url}/auth/v1/admin/users?per_page=1",
                    headers={"apikey": secret, "Authorization": f"Bearer {secret}"},
                )
                record(
                    OK if r.status_code == 200 else FAIL,
                    "supabase service key",
                    "accepted (admin API)" if r.status_code == 200 else f"rejected (HTTP {r.status_code})",
                    "week 4 (Storage)",
                )
            except Exception as exc:  # noqa: BLE001
                record(FAIL, "supabase service key", f"error: {exc}")


async def check_database(env: dict[str, str]) -> None:
    from sqlalchemy import text

    from app.core.db import build_async_engine

    url = env.get("DATABASE_URL")
    if not url:
        return
    normalised = url
    for prefix in ("postgres://", "postgresql://"):
        if normalised.startswith(prefix):
            normalised = "postgresql+psycopg://" + normalised[len(prefix) :]
            break
    engine = build_async_engine(normalised)
    try:
        async with engine.connect() as conn:
            version = (await conn.execute(text("select version()"))).scalar() or ""
            record(OK, "database", version.split(" on ")[0])
            ext = (
                await conn.execute(text("select extversion from pg_extension where extname='vector'"))
            ).scalar()
            record(OK if ext else FAIL, "pgvector", f"v{ext}" if ext else "extension missing")
            tables = (
                await conn.execute(
                    text(
                        "select count(*) from information_schema.tables "
                        "where table_schema='public' and table_type='BASE TABLE'"
                    )
                )
            ).scalar()
            record(OK if (tables or 0) >= 23 else WARN, "tables", f"{tables} in public")
            rev = (await conn.execute(text("select version_num from alembic_version"))).scalar()
            record(OK if rev else FAIL, "migrations", f"at {rev}" if rev else "alembic_version empty")
            pols = (
                await conn.execute(text("select count(*) from pg_policies where schemaname='public'"))
            ).scalar()
            record(OK if (pols or 0) > 0 else WARN, "rls policies", f"{pols} policies")
            hnsw = (
                await conn.execute(
                    text("select count(*) from pg_indexes where schemaname='public' and indexdef ilike '%hnsw%'")
                )
            ).scalar()
            record(OK if (hnsw or 0) >= 3 else WARN, "vector indexes", f"{hnsw} HNSW indexes")
    except Exception as exc:  # noqa: BLE001
        record(FAIL, "database", f"{type(exc).__name__}: {str(exc)[:110]}")
    finally:
        await engine.dispose()


async def check_redis(env: dict[str, str]) -> None:
    url = env.get("REDIS_URL", "")
    if not url:
        return
    # .env holds the container hostname; from the host, try localhost too.
    candidates = [url]
    if "//redis:" in url:
        candidates.append(url.replace("//redis:", "//localhost:"))
    try:
        from redis.asyncio import from_url
    except ImportError:
        record(WARN, "redis", "redis package not installed", "week 2 (queues)")
        return
    for candidate in candidates:
        try:
            client = from_url(candidate, socket_connect_timeout=3)
            await client.ping()
            await client.aclose()
            record(OK, "redis", f"reachable at {candidate.rsplit('@', 1)[-1]}", "week 2 (queues)")
            return
        except Exception:  # noqa: BLE001
            continue
    record(WARN, "redis", "not reachable (start it before week 2)", "week 2 (queues)")


async def check_ollama(env: dict[str, str]) -> None:
    import httpx

    base = env.get("OLLAMA_BASE_URL", "http://localhost:11434")
    candidates = [base]
    if "//ollama:" in base:
        candidates.append(base.replace("//ollama:", "//localhost:"))
    wanted = {
        env.get("LLM_MODEL_FAST", ""),
        env.get("LLM_MODEL_SMART", ""),
        env.get("EMBEDDING_MODEL", ""),
    } - {""}

    async with httpx.AsyncClient(timeout=10) as c:
        for candidate in candidates:
            try:
                r = await c.get(f"{candidate.rstrip('/')}/api/tags")
                r.raise_for_status()
                have = {m["name"] for m in r.json().get("models", [])}
                # Ollama reports "name:tag"; match a bare name against ":latest".
                normalised = have | {n.split(":")[0] for n in have}
                record(OK, "ollama", f"reachable, {len(have)} model(s)")
                for model in sorted(wanted):
                    present = model in have or model in normalised or f"{model}:latest" in have
                    record(
                        OK if present else FAIL,
                        f"model {model}",
                        "pulled" if present else "MISSING -> ollama pull " + model,
                    )
                return
            except Exception:  # noqa: BLE001
                continue
    record(FAIL, "ollama", f"not reachable at {base}")


async def check_services(env: dict[str, str]) -> None:
    import httpx

    targets = [
        ("api", f"{env.get('API_BASE_URL', 'http://localhost:8000')}/health", "now"),
        ("web", f"{env.get('APP_BASE_URL', 'http://localhost:3000')}/login", "now"),
    ]
    async with httpx.AsyncClient(timeout=8, follow_redirects=False) as c:
        for name, url, needed in targets:
            try:
                r = await c.get(url)
                record(
                    OK if r.status_code < 400 else WARN,
                    f"{name} server",
                    f"HTTP {r.status_code} at {url}",
                    needed,
                )
            except Exception:
                record(WARN, f"{name} server", f"not running ({url})", needed)


async def main() -> int:
    env = load_env()
    if not env:
        print_report()
        return 1
    check_vars(env)
    await check_supabase(env)
    await check_database(env)
    await check_redis(env)
    await check_ollama(env)
    await check_services(env)
    return print_report()


def print_report() -> int:
    width = max((len(a) for _, a, _, _ in results), default=10) + 2
    print("\nCareerPilot health check")
    print("=" * (width + 58))
    for status, area, detail, needed in results:
        suffix = "" if needed in ("now", "optional") else f"   [needed: {needed}]"
        print(f"  {ICON[status]:<5} {area:<{width}} {detail}{suffix}")
    fails = [r for r in results if r[0] == FAIL]
    warns = [r for r in results if r[0] == WARN]
    print("=" * (width + 58))
    print(f"  {len(results) - len(fails) - len(warns)} ok, {len(warns)} warnings, {len(fails)} failures")
    if fails:
        print("\n  Blocking:")
        for _, area, detail, needed in fails:
            print(f"    - {area}: {detail}" + ("" if needed in ("now", "optional") else f" (needed {needed})"))
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
