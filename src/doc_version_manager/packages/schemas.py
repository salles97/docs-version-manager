from pydantic import BaseModel, ConfigDict, Field


class PackageRead(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    code: str = Field(alias="codigo")


class FileRead(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    name: str = Field(alias="nome")
    path: str = Field(alias="caminho")
    size: int = Field(alias="tamanho")


class PublishedFile(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    package: str = Field(alias="pacote")
    filename: str = Field(alias="arquivo")
    version: str = Field(alias="versao")
    commit_sha: str = Field(alias="commitSha")
    path: str = Field(alias="caminho")


class VersionRead(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    version: str = Field(alias="versao")
    commit_sha: str = Field(alias="commitSha")
    tag: str
