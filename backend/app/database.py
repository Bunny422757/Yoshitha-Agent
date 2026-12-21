import asyncio
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import Settings

SCHEMA_REVISION = "0001_foundation"


def selector_loop_factory() -> asyncio.AbstractEventLoop:
    return asyncio.SelectorEventLoop()


def create_database(settings: Settings):
    engine = create_async_engine(
        settings.database_url.get_secret_value(), pool_pre_ping=True, pool_timeout=3,
        hide_parameters=True, connect_args={"connect_timeout": 3},
    )
    return engine, async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def set_tenant(session: AsyncSession, organization_id: UUID) -> None:
    await session.execute(
        text("SELECT set_config('app.organization_id', :organization_id, true)"),
        {"organization_id": str(organization_id)},
    )
