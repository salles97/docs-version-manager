from collections.abc import AsyncIterator
from typing import Protocol

from doc_version_manager.github.models import CommitResult, GitHubEntry, GitHubTag


class GitHubGateway(Protocol):
    async def get_repository(self, repository: str) -> None:
        raise NotImplementedError

    async def list_directory(
        self,
        repository: str,
        path: str,
    ) -> list[GitHubEntry]:
        raise NotImplementedError

    async def put_file(
        self,
        repository: str,
        path: str,
        content: bytes,
        message: str,
        *,
        author_name: str,
        author_email: str,
    ) -> CommitResult:
        raise NotImplementedError

    async def create_tag(
        self,
        repository: str,
        tag: str,
        commit_sha: str,
    ) -> None:
        raise NotImplementedError

    async def list_matching_tags(
        self,
        repository: str,
        prefix: str,
    ) -> list[GitHubTag]:
        raise NotImplementedError

    async def get_file(self, repository: str, path: str, ref: str) -> bytes:
        raise NotImplementedError

    async def stream_file(
        self,
        repository: str,
        path: str,
        ref: str,
    ) -> AsyncIterator[bytes]:
        raise NotImplementedError
