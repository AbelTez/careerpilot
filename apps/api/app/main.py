from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from prometheus_fastapi_instrumentator import Instrumentator

from app.applications.router import router as applications_router
from app.auth.router import router as auth_router
from app.core.config import settings
from app.core.errors import register_exception_handlers
from app.discovery.router import router as discovery_router
from app.integrations.router import router as integrations_router
from app.intelligence.router import router as matches_router
from app.notifications.router import router as notifications_router
from app.observability.sentry import init_sentry
from app.profiles.router import router as profiles_router


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    init_sentry("careerpilot-api")

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        docs_url="/docs",
        redoc_url="/redoc",
    )

    register_exception_handlers(app)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    Instrumentator().instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)

    api_v1 = APIRouter(prefix="/api/v1")
    api_v1.include_router(auth_router)
    api_v1.include_router(profiles_router)
    api_v1.include_router(discovery_router)
    api_v1.include_router(matches_router)
    api_v1.include_router(applications_router)
    api_v1.include_router(notifications_router)
    api_v1.include_router(integrations_router)
    app.include_router(api_v1)

    @app.get("/health", tags=["system"])
    async def health() -> dict[str, str | bool]:
        return {
            "status": "ok",
            "service": "careerpilot-api",
            "demo_mode": settings.demo_mode,
        }

    return app


app = create_app()
