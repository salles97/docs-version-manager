from collections.abc import AsyncIterator
from typing import Protocol

from doc_version_manager.github.models import CommitResult, Repository


class GitHubGateway(Protocol):
    async def create_private_repository(self, name: str) -> Repository:
        raise NotImplementedError

    async def put_file(
        self,
        repository: str,
        path: str,
        content: bytes,
        message: str,
    ) -> CommitResult:
        raise NotImplementedError

    async def get_file(self, repository: str, path: str, ref: str) -> bytes:
        raise NotImplementedError

    def stream_file(
        self,
        repository: str,
        path: str,
        ref: str,
    ) -> AsyncIterator[bytes]:
        raise NotImplementedError

    async def find_commit_by_idempotency(
        self,
        repository: str,
        key: str,
    ) -> str | None:
        raise NotImplementedError
