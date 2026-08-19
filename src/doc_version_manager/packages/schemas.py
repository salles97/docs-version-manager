from pydantic import BaseModel, ConfigDict, Field


class PublishedFile(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    package: str = Field(alias="pacote")
    filename: str = Field(alias="arquivo")
    version: str = Field(alias="versao")
    commit_sha: str = Field(alias="commitSha")
    path: str = Field(alias="caminho")
