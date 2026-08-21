from pydantic import BaseModel, ConfigDict, Field


class PackageRead(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    code: str


class FileRead(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    name: str
    path: str
    size: int


class PublishedFile(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    package: str
    filename: str
    version: str
    commit_sha: str = Field(alias="commitSha")
    path: str


class VersionRead(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    version: str
    commit_sha: str = Field(alias="commitSha")
    tag: str
