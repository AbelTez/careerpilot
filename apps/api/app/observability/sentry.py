import sentry_sdk

from app.core.config import settings


def init_sentry(service_name: str = "careerpilot-api") -> None:
    """Initialize Sentry SDK when SENTRY_DSN is configured."""
    if not settings.sentry_dsn:
        return

    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.app_env,
        traces_sample_rate=0.1,
    )
    sentry_sdk.set_tag("service", service_name)
