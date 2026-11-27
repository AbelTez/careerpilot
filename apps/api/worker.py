from arq.connections import RedisSettings

from app.core.config import settings
from app.observability.sentry import init_sentry

init_sentry("careerpilot-worker")


async def ping(ctx: dict) -> str:
    """Smoke-test background job."""
    return "pong"


class WorkerSettings:
    """ARQ worker configuration."""

    functions = [ping]
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
