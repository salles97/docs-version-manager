from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from doc_version_manager.config import get_settings


class Base(DeclarativeBase):
    pass


engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
SessionFactory = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionFactory() as session:
        yield session


from doc_version_manager.auth import models as auth_models  # noqa: F401
from doc_version_manager.condominiums import (  # noqa: F401
    models as condominium_models,
)
from doc_version_manager.documents import models as document_models  # noqa: F401
