from pydantic import BaseModel


class GitHubEntry(BaseModel):
    name: str
    path: str
    type: str
    size: int = 0


class GitHubTag(BaseModel):
    name: str
    commit_sha: str


class CommitResult(BaseModel):
    commit_sha: str
    content_sha: str
