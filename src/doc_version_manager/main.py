from typing import Annotated

from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from doc_version_manager.auth.router import router as auth_router
from doc_version_manager.condominiums.router import router as condominiums_router
from doc_version_manager.database import get_session
from doc_version_manager.documents.router import router as documents_router
from doc_version_manager.errors import register_error_handlers


def create_app() -> FastAPI:
    app = FastAPI(title="doc-version-manager", version="0.1.0")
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
