import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from typing import Annotated

from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from doc_version_manager.auth.router import router as auth_router
from doc_version_manager.condominiums.router import router as condominiums_router
from doc_version_manager.config import get_settings
from doc_version_manager.database import SessionFactory, get_session
from doc_version_manager.documents.router import router as documents_router
from doc_version_manager.errors import register_error_handlers
from doc_version_manager.github.client import GitHubClient
from doc_version_manager.github.protocol import GitHubGateway
from doc_version_manager.reconciliation.service import reconcile_pending_versions

logger = logging.getLogger(__name__)


async def _reconciliation_loop(
    session_factory: async_sessionmaker[AsyncSession],
    github: GitHubGateway,
    interval: float,
) -> None:
    while True:
        try:
            await reconcile_pending_versions(session_factory, github)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Falha inesperada na reconciliação de versões")
        await asyncio.sleep(interval)


def create_app(
    *,
    reconciliation_session_factory: async_sessionmaker[
        AsyncSession
    ] = SessionFactory,
    reconciliation_github: GitHubGateway | None = None,
    reconciliation_interval: float = 60.0,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        github = reconciliation_github or GitHubClient(get_settings())
        task = asyncio.create_task(
            _reconciliation_loop(
                reconciliation_session_factory,
                github,
                reconciliation_interval,
            )
        )
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    app = FastAPI(
        title="doc-version-manager",
        version="0.1.0",
        lifespan=lifespan,
    )
    register_error_handlers(app)
    app.include_router(auth_router)
    app.include_router(condominiums_router)
    app.include_router(documents_router)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready")
    async def ready(
        session: Annotated[AsyncSession, Depends(get_session)],
    ) -> dict[str, str]:
        await session.execute(text("SELECT 1"))
        return {"status": "ready"}

    return app


app = create_app()
