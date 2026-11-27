from collections.abc import AsyncGenerator

from sqlalchemy import MetaData
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import settings

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Shared declarative base for all CareerPilot ORM models."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def build_async_engine(database_url: str | None = None) -> AsyncEngine:
    """Create an async SQLAlchemy engine safe for Supabase transaction pooling."""
    url = database_url or settings.sqlalchemy_database_url
    connect_args: dict[str, object] = {}
    if url.startswith("postgresql+psycopg"):
        # Disable server-side prepared statements for PgBouncer transaction mode compatibility.
        connect_args["prepare_threshold"] = None

    return create_async_engine(
        url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
        connect_args=connect_args,
    )


engine = build_async_engine()
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Yield an async database session per request."""
    async with AsyncSessionLocal() as session:
        yield session
