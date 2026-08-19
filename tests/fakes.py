from collections.abc import AsyncIterator

from doc_version_manager.github.errors import GitHubConflictError, GitHubNotFoundError
from doc_version_manager.github.models import CommitResult, GitHubEntry, GitHubTag


class FakeGitHub:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.file_sha: dict[str, str] = {}
        self.tags: dict[str, str] = {}
        self.contents_by_commit: dict[tuple[str, str], bytes] = {}
        self.commits = 0
        self.fail_put_with_conflict = 0
        self.fail_create_tag_once = 0
        self.unavailable = False

    async def get_repository(self, repository: str) -> None:
        if self.unavailable:
            raise GitHubNotFoundError()

    async def list_directory(self, repository: str, path: str) -> list[GitHubEntry]:
        prefix = f"{path}/" if path else ""
        if path and not any(
            stored == path or stored.startswith(prefix) for stored in self.files
        ):
            return []
        names: dict[str, GitHubEntry] = {}
        for stored, content in self.files.items():
            relative = stored[len(prefix) :] if prefix else stored
            if prefix and not stored.startswith(prefix):
                continue
            head = relative.split("/", 1)[0]
            if "/" in relative:
                names[head] = GitHubEntry(
                    name=head, path=f"{prefix}{head}".rstrip("/"), type="dir"
                )
            else:
                names[head] = GitHubEntry(
                    name=head,
                    path=stored,
                    type="file",
                    size=len(content),
                )
        return list(names.values())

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
        if self.fail_put_with_conflict > 0:
            self.fail_put_with_conflict -= 1
            raise GitHubConflictError()
        self.commits += 1
        sha = f"commit-{self.commits}"
        self.files[path] = content
        self.file_sha[path] = f"blob-{self.commits}"
        self.contents_by_commit[(path, sha)] = content
        return CommitResult(commit_sha=sha, content_sha=self.file_sha[path])

    async def create_tag(self, repository: str, tag: str, commit_sha: str) -> None:
        from doc_version_manager.github.errors import GitHubRequestRejectedError

        if self.fail_create_tag_once > 0:
            self.fail_create_tag_once -= 1
            if tag not in self.tags:
                self.tags[tag] = "other-sha"
            raise GitHubRequestRejectedError()
        if tag in self.tags and self.tags[tag] != commit_sha:
            raise GitHubRequestRejectedError()
        self.tags[tag] = commit_sha

    async def list_matching_tags(
        self,
        repository: str,
        prefix: str,
    ) -> list[GitHubTag]:
        return [
            GitHubTag(name=name, commit_sha=sha)
            for name, sha in sorted(self.tags.items())
            if name.startswith(prefix)
        ]

    async def get_file(self, repository: str, path: str, ref: str) -> bytes:
        sha = self.tags.get(ref, ref)
        content = self.contents_by_commit.get((path, sha))
        if content is None:
            raise GitHubNotFoundError()
        return content

    async def stream_file(
        self,
        repository: str,
        path: str,
        ref: str,
    ) -> AsyncIterator[bytes]:
        content = await self.get_file(repository, path, ref)

        async def iterator() -> AsyncIterator[bytes]:
            yield content

        return iterator()
