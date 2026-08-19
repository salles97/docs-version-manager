from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends, Header
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from doc_version_manager.auth.models import ServiceCredential, User
from doc_version_manager.auth.schemas import Identity
from doc_version_manager.auth.service import hash_api_key
from doc_version_manager.condominiums.models import AccessGrant, PrincipalType
from doc_version_manager.config import Settings, get_settings
from doc_version_manager.database import get_session
from doc_version_manager.errors import AppError


async def get_current_identity(
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    authorization: Annotated[str | None, Header()] = None,
    x_api_key: Annotated[str | None, Header()] = None,
) -> Identity:
    if authorization is not None and x_api_key is not None:
        raise AppError(401, "ambiguous_credentials", "Credenciais ambíguas")
    if authorization is not None:
        return await _authenticate_user(authorization, session, settings)
    if x_api_key is not None:
        return await _authenticate_service(x_api_key, session)
    raise AppError(401, "invalid_credentials", "Credenciais inválidas")


async def _authenticate_user(
    authorization: str,
    session: AsyncSession,
    settings: Settings,
) -> Identity:
    scheme, separator, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not separator or not token:
        raise AppError(401, "invalid_credentials", "Credenciais inválidas")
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
