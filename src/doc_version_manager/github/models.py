from pydantic import BaseModel


class Repository(BaseModel):
    name: str
    full_name: str


class CommitResult(BaseModel):
    commit_sha: str
    content_sha: str
