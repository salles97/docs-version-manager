import re
import unicodedata
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import Depends
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from doc_version_manager.auth.models import ServiceCredential, User
from doc_version_manager.auth.schemas import Identity
from doc_version_manager.condominiums.models import (
    AccessGrant,
    Condominium,
    PrincipalType,
)
from doc_version_manager.config import Settings, get_settings
from doc_version_manager.errors import AppError
from doc_version_manager.github.client import GitHubClient
from doc_version_manager.github.errors import (
    GitHubConfigurationError,
    GitHubConflictError,
    GitHubNotFoundError,
    GitHubRequestRejectedError,
)
from doc_version_manager.github.protocol import GitHubGateway


def get_github_gateway(
    settings: Annotated[Settings, Depends(get_settings)],
) -> GitHubGateway:
    return GitHubClient(settings)


def repository_slug(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")
    if not slug:
        raise AppError(422, "validation_error", "Dados inválidos")
    return slug[:100].rstrip("-")


async def require_admin(identity: Identity, session: AsyncSession) -> User:
    if identity.kind is not PrincipalType.USER:
        raise AppError(403, "forbidden", "Acesso negado")
    user = await session.scalar(select(User).where(User.id == identity.id))
    if user is None or user.status != "ACTIVE" or not user.is_admin:
        raise AppError(403, "forbidden", "Acesso negado")
    return user


async def _mark_condominium_failed(
    condominium_id: UUID,
    reason: str,
    session: AsyncSession,
) -> None:
    condominium = await session.get(Condominium, condominium_id)
    if condominium is None:
        raise AppError(409, "conflict", "Condomínio não pôde ser atualizado")
    condominium.status = "FAILED"
    condominium.failure_reason = reason
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise AppError(
            409,
            "conflict",
            "Condomínio não pôde ser atualizado",
        ) from None


async def create_condominium(
    name: str,
    identity: Identity,
    session: AsyncSession,
    gateway: GitHubGateway,
) -> Condominium:
    await require_admin(identity, session)
    slug = repository_slug(name)
    duplicate = await session.scalar(
        select(Condominium.id).where(
            or_(
                Condominium.name == name,
                Condominium.github_repository == slug,
            )
        )
    )
    if duplicate is not None:
        raise AppError(409, "conflict", "Condomínio já existe")

    condominium = Condominium(
        name=name,
        github_owner=None,
        github_repository=slug,
        status="PENDING",
        failure_reason=None,
        created_at=datetime.now(UTC),
    )
    session.add(condominium)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise AppError(409, "conflict", "Condomínio já existe") from None
    condominium_id = condominium.id

    try:
        repository = await gateway.create_private_repository(slug)
    except (
        GitHubConfigurationError,
        GitHubConflictError,
        GitHubNotFoundError,
        GitHubRequestRejectedError,
    ) as exc:
        await _mark_condominium_failed(condominium_id, exc.message, session)
        raise

    owner, separator, repository_name = repository.full_name.partition("/")
    if not separator or not owner or not repository_name:
        await _mark_condominium_failed(
            condominium_id,
            "Resposta inválida do GitHub",
            session,
        )
        raise AppError(502, "upstream_error", "Falha no serviço externo")

    condominium.github_owner = owner
    condominium.github_repository = repository.name
    condominium.status = "ACTIVE"
    session.add(
        AccessGrant(
            principal_type=identity.kind,
            principal_id=identity.id,
            condominium_id=condominium.id,
        )
    )
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        await _mark_condominium_failed(
            condominium_id,
            "Conflito ao ativar condomínio",
            session,
        )
        raise AppError(409, "conflict", "Condomínio já existe") from None
    await session.refresh(condominium)
    return condominium


async def list_condominiums(
    identity: Identity,
    session: AsyncSession,
) -> list[Condominium]:
    result = await session.scalars(
        select(Condominium)
        .join(
            AccessGrant,
            AccessGrant.condominium_id == Condominium.id,
        )
        .where(
            AccessGrant.principal_type == identity.kind,
            AccessGrant.principal_id == identity.id,
        )
        .order_by(Condominium.name)
    )
    return list(result)


async def create_access_grant(
    condominium_id: UUID,
    principal_type: PrincipalType,
    principal_id: UUID,
    identity: Identity,
    session: AsyncSession,
) -> AccessGrant:
    await require_admin(identity, session)
    condominium = await session.get(Condominium, condominium_id)
    if condominium is None:
        raise AppError(404, "not_found", "Condomínio não encontrado")

    principal_model = (
        User if principal_type is PrincipalType.USER else ServiceCredential
    )
    principal = await session.get(principal_model, principal_id)
    if principal is None:
        raise AppError(404, "not_found", "Principal não encontrado")

    existing = await session.scalar(
        select(AccessGrant.id).where(
            AccessGrant.condominium_id == condominium_id,
            AccessGrant.principal_type == principal_type,
            AccessGrant.principal_id == principal_id,
        )
    )
    if existing is not None:
        raise AppError(409, "conflict", "Acesso já concedido")

    grant = AccessGrant(
        condominium_id=condominium_id,
        principal_type=principal_type,
        principal_id=principal_id,
    )
    session.add(grant)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise AppError(409, "conflict", "Acesso já concedido") from None
    await session.refresh(grant)
    return grant
