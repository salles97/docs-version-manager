from typing import Annotated

from fastapi import Depends, FastAPI

from doc_version_manager.config import Settings, get_settings
from doc_version_manager.errors import register_error_handlers
from doc_version_manager.github.dependencies import get_github
from doc_version_manager.github.protocol import GitHubGateway
from doc_version_manager.packages.router import router as packages_router


def create_app() -> FastAPI:
    app = FastAPI(title="doc-version-manager", version="0.1.0")
    register_error_handlers(app)
    app.include_router(packages_router)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready")
    async def ready(
        settings: Annotated[Settings, Depends(get_settings)],
        github: Annotated[GitHubGateway, Depends(get_github)],
    ) -> dict[str, str]:
        await github.get_repository(
            f"{settings.github_org}/{settings.github_repository}"
        )
        return {"status": "ready"}

    return app


app = create_app()
