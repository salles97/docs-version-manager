from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class CreatePackageRequest(BaseModel):
    code: str = Field(alias="codigo", min_length=1, max_length=100)
    description: str = Field(alias="descricao", default="", max_length=500)


class PackageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: UUID
    condominium_id: UUID = Field(alias="condominiumId")
    code: str = Field(alias="codigo")
    description: str = Field(alias="descricao")


class CreateDocumentRequest(BaseModel):
    code: str = Field(alias="codigo", min_length=1, max_length=100)
    name: str = Field(alias="nome", min_length=1, max_length=255)
    extension: str = Field(alias="extensao", min_length=1, max_length=20)


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: UUID
    package_id: UUID = Field(alias="packageId")
    code: str = Field(alias="codigo")
    name: str = Field(alias="nome")
    extension: str = Field(alias="extensao")
    git_path: str = Field(alias="gitPath")
