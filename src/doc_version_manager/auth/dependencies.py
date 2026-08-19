from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from doc_version_manager.auth.models import ServiceCredential, User
from doc_version_manager.auth.schemas import Identity
from doc_version_manager.auth.service import hash_api_key
from doc_version_manager.condominiums.models import AccessGrant, PrincipalType
from doc_version_manager.config import Settings, get_settings
from doc_version_manager.database import get_session
from doc_version_manager.errors import AppError

bearer_scheme = HTTPBearer(
    auto_error=False,
    scheme_name="BearerAuth",
    description="Cole o access_token retornado por POST /auth/token (sem o prefixo Bearer).",
)
api_key_header = APIKeyHeader(
    name="X-Api-Key",
    auto_error=False,
    scheme_name="ApiKeyAuth",
    description="Chave de credencial de serviço ativa.",
)


async def get_current_identity(
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    bearer: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(bearer_scheme),
    ] = None,
    api_key: Annotated[str | None, Depends(api_key_header)] = None,
) -> Identity:
    if bearer is not None and api_key is not None:
        raise AppError(401, "ambiguous_credentials", "Credenciais ambíguas")
    if bearer is not None:
        return await _authenticate_user(bearer.credentials, session, settings)
    if api_key is not None:
        return await _authenticate_service(api_key, session)
    raise AppError(401, "invalid_credentials", "Credenciais inválidas")


async def _authenticate_user(
    token: str,
    session: AsyncSession,
    settings: Settings,
) -> Identity:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=["HS256"],
        )
        if payload.get("kind") != PrincipalType.USER.value:
            raise ValueError
        user_id = UUID(payload["sub"])
    except (jwt.PyJWTError, KeyError, TypeError, ValueError):
        raise AppError(
            401,
            "invalid_credentials",
            "Credenciais inválidas",
        ) from None

    user = await session.scalar(select(User).where(User.id == user_id))
    if user is None or user.status != "ACTIVE":
        raise AppError(401, "invalid_credentials", "Credenciais inválidas")
    return Identity(user.id, PrincipalType.USER, user.email)


async def _authenticate_service(
    api_key: str,
    session: AsyncSession,
) -> Identity:
    credential = await session.scalar(
        select(ServiceCredential).where(
            ServiceCredential.api_key_hash == hash_api_key(api_key)
        )
    )
    if credential is None or credential.status != "ACTIVE":
        raise AppError(401, "invalid_credentials", "Credenciais inválidas")
    return Identity(
        credential.id,
        PrincipalType.SERVICE,
        credential.name,
    )


async def require_condominium_access(
    condominium_id: UUID,
    identity: Identity,
    session: AsyncSession,
) -> Identity:
    grant = await session.scalar(
        select(AccessGrant.id).where(
            AccessGrant.condominium_id == condominium_id,
            AccessGrant.principal_type == identity.kind,
            AccessGrant.principal_id == identity.id,
        )
    )
    if grant is None:
        raise AppError(403, "forbidden", "Acesso negado")
    return identity
