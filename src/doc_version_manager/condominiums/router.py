from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from doc_version_manager.auth.dependencies import get_current_identity
from doc_version_manager.auth.schemas import Identity
from doc_version_manager.condominiums.models import AccessGrant, Condominium
from doc_version_manager.condominiums.schemas import (
    AccessGrantResponse,
    CondominiumResponse,
    CreateAccessGrantRequest,
    CreateCondominiumRequest,
)
from doc_version_manager.condominiums.service import (
    create_access_grant,
    create_condominium,
    get_github_gateway,
    list_condominiums,
)
from doc_version_manager.database import get_session
from doc_version_manager.github.protocol import GitHubGateway

router = APIRouter(prefix="/condominios", tags=["condominios"])


@router.post(
    "",
    response_model=CondominiumResponse,
    response_model_by_alias=True,
    status_code=status.HTTP_201_CREATED,
)
async def post_condominium(
    body: CreateCondominiumRequest,
    identity: Annotated[Identity, Depends(get_current_identity)],
    session: Annotated[AsyncSession, Depends(get_session)],
    gateway: Annotated[GitHubGateway, Depends(get_github_gateway)],
) -> Condominium:
    return await create_condominium(body.name, identity, session, gateway)


@router.get(
    "",
    response_model=list[CondominiumResponse],
    response_model_by_alias=True,
)
async def get_condominiums(
    identity: Annotated[Identity, Depends(get_current_identity)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[Condominium]:
    return await list_condominiums(identity, session)


@router.post(
    "/{condominium_id}/acessos",
    response_model=AccessGrantResponse,
    response_model_by_alias=True,
    status_code=status.HTTP_201_CREATED,
)
async def post_access_grant(
    condominium_id: UUID,
    body: CreateAccessGrantRequest,
    identity: Annotated[Identity, Depends(get_current_identity)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> AccessGrant:
    return await create_access_grant(
        condominium_id,
        body.principal_type,
        body.principal_id,
        identity,
        session,
    )
