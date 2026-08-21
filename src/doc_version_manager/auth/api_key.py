import secrets
from typing import Annotated

from fastapi import Depends
from fastapi.security import APIKeyHeader

from doc_version_manager.config import Settings, get_settings
from doc_version_manager.errors import AppError

api_key_header = APIKeyHeader(
    name="X-Api-Key",
    auto_error=False,
    scheme_name="ApiKeyAuth",
)


def require_api_key(provided: str | None, settings: Settings) -> None:
    expected = settings.api_key.get_secret_value()
    if (
        not expected
        or not provided
        or not secrets.compare_digest(
            provided.encode("utf-8"),
            expected.encode("utf-8"),
        )
    ):
        raise AppError(401, "unauthorized", "Not authenticated")


async def require_api_key_header(
    settings: Annotated[Settings, Depends(get_settings)],
    api_key: Annotated[str | None, Depends(api_key_header)] = None,
) -> None:
    require_api_key(api_key, settings)
