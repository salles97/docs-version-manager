from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from doc_version_manager.condominiums.models import PrincipalType


class CreateCondominiumRequest(BaseModel):
    name: str = Field(alias="nome", min_length=1, max_length=255)


class CondominiumResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: UUID
    name: str = Field(alias="nome")
    github_owner: str | None = Field(alias="githubOwner")
    github_repository: str | None = Field(alias="githubRepository")
    status: str


class CreateAccessGrantRequest(BaseModel):
    principal_type: PrincipalType = Field(alias="principalType")
    principal_id: UUID = Field(alias="principalId")


class AccessGrantResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: UUID
    principal_type: PrincipalType = Field(alias="principalType")
    principal_id: UUID = Field(alias="principalId")
    condominium_id: UUID = Field(alias="condominiumId")
