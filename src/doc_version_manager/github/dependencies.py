from typing import Annotated

from fastapi import Depends

from doc_version_manager.config import Settings, get_settings
from doc_version_manager.github.client import GitHubClient
from doc_version_manager.github.protocol import GitHubGateway


def get_github(
    settings: Annotated[Settings, Depends(get_settings)],
) -> GitHubGateway:
    return GitHubClient(settings)
