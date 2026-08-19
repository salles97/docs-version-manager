import hashlib
from datetime import UTC, datetime
from pathlib import PurePath
from uuid import UUID

from fastapi import UploadFile
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from doc_version_manager.auth.dependencies import require_condominium_access
from doc_version_manager.auth.schemas import Identity
from doc_version_manager.condominiums.models import Condominium
from doc_version_manager.config import get_settings
from doc_version_manager.documents.models import (
    Document,
    DocumentVersion,
    Package,
    VersionStatus,
)
from doc_version_manager.documents.schemas import VersionRead
from doc_version_manager.errors import AppError
from doc_version_manager.github.errors import (
    GitHubConfigurationError,
    GitHubConflictError,
    GitHubNotFoundError,
    GitHubRequestRejectedError,
    GitHubUncertainError,
)
from doc_version_manager.github.protocol import GitHubGateway

UPLOAD_CHUNK_BYTES = 64 * 1024
CONFIRMED_GITHUB_ERRORS = (
    GitHubConfigurationError,
    GitHubConflictError,
    GitHubNotFoundError,
    GitHubRequestRejectedError,
)


def _version_read(version: DocumentVersion, *, created: bool) -> VersionRead:
    result = VersionRead.model_validate(version)
    result.created = created
    return result


async def _read_upload(upload: UploadFile, expected_extension: str) -> bytes:
    filename = upload.filename or ""
    extension = PurePath(filename).suffix.lower().lstrip(".")
    if extension != expected_extension:
        raise AppError(422, "validation_error", "Extensão do arquivo não confere")

    max_upload_bytes = get_settings().max_upload_bytes
    part_length = upload.headers.get("content-length")
    if part_length is not None:
        try:
            if int(part_length) > max_upload_bytes:
                raise AppError(422, "validation_error", "Arquivo excede o limite")
        except ValueError:
            raise AppError(
                422,
                "validation_error",
                "Content-Length inválido",
            ) from None

    chunks: list[bytes] = []
    size = 0
    while chunk := await upload.read(UPLOAD_CHUNK_BYTES):
        size += len(chunk)
        if size > max_upload_bytes:
            raise AppError(422, "validation_error", "Arquivo excede o limite")
        chunks.append(chunk)
    if size == 0:
        raise AppError(422, "validation_error", "Arquivo vazio")
    return b"".join(chunks)


async def _load_context(
    document_id: UUID,
    identity: Identity,
    session: AsyncSession,
) -> tuple[Document, Package, Condominium]:
    row = (
        await session.execute(
            select(Document, Package, Condominium)
            .join(Package, Package.id == Document.package_id)
            .join(Condominium, Condominium.id == Document.condominium_id)
            .where(Document.id == document_id)
        )
    ).one_or_none()
    if row is None:
        raise AppError(404, "not_found", "Documento não encontrado")
    document, package, condominium = row._tuple()
    await require_condominium_access(document.condominium_id, identity, session)
    if (
        condominium.status != "ACTIVE"
        or condominium.github_owner is None
        or condominium.github_repository is None
    ):
        raise AppError(409, "conflict", "Condomínio não está ativo")
    return document, package, condominium


async def get_version_context(
    document_id: UUID,
    number: int,
    identity: Identity,
    session: AsyncSession,
) -> tuple[Document, Condominium, DocumentVersion]:
    document, _package, condominium = await _load_context(
        document_id,
        identity,
        session,
    )
    version = await session.scalar(
        select(DocumentVersion).where(
            DocumentVersion.document_id == document_id,
            DocumentVersion.number == number,
        )
    )
    if version is None:
        raise AppError(404, "not_found", "Versão não encontrada")
    return document, condominium, version


async def list_versions(
    document_id: UUID,
    identity: Identity,
    session: AsyncSession,
    *,
    limit: int,
    cursor: int | None,
) -> list[DocumentVersion]:
    await _load_context(document_id, identity, session)
    statement = select(DocumentVersion).where(
        DocumentVersion.document_id == document_id
    )
    if cursor is not None:
        statement = statement.where(DocumentVersion.number < cursor)
    versions = await session.scalars(
        statement.order_by(DocumentVersion.number.desc()).limit(limit)
    )
    return list(versions)


def require_available(version: DocumentVersion) -> str:
    if version.status is not VersionStatus.AVAILABLE or version.commit_sha is None:
        raise AppError(409, "conflict", "Versão não está disponível")
    return version.commit_sha


async def _reserve_version(
    document_id: UUID,
    content: bytes,
    source_revision: str,
    idempotency_key: str,
    identity: Identity,
    session: AsyncSession,
) -> tuple[DocumentVersion, bool]:
    existing = await session.scalar(
        select(DocumentVersion).where(
            DocumentVersion.document_id == document_id,
            DocumentVersion.idempotency_key == idempotency_key,
        )
    )
    if existing is not None:
        return existing, False

    locked_document = await session.scalar(
        select(Document).where(Document.id == document_id).with_for_update()
    )
    if locked_document is None:
        raise AppError(404, "not_found", "Documento não encontrado")

    existing = await session.scalar(
        select(DocumentVersion).where(
            DocumentVersion.document_id == document_id,
            DocumentVersion.idempotency_key == idempotency_key,
        )
    )
    if existing is not None:
        await session.commit()
        return existing, False

    last_number = await session.scalar(
        select(func.max(DocumentVersion.number)).where(
            DocumentVersion.document_id == document_id
        )
    )
    version = DocumentVersion(
        document_id=document_id,
        number=(last_number or 0) + 1,
        status=VersionStatus.PENDING,
        commit_sha=None,
        content_sha256=hashlib.sha256(content).hexdigest(),
        size=len(content),
        source_revision=source_revision,
        idempotency_key=idempotency_key,
        created_by=identity.label,
        created_at=datetime.now(UTC),
        failure_reason=None,
        reconciliation_attempts=0,
    )
    session.add(version)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        existing = await session.scalar(
            select(DocumentVersion).where(
                DocumentVersion.document_id == document_id,
                DocumentVersion.idempotency_key == idempotency_key,
            )
        )
        if existing is not None:
            return existing, False
        raise AppError(409, "conflict", "Versão não pôde ser criada") from None
    return version, True


def _commit_message(
    document: Document,
    package: Package,
    source_revision: str,
    idempotency_key: str,
) -> str:
    return (
        f"Publica {document.git_path}\n\n"
        f"Condominio: {document.condominium_id}\n"
        f"Pacote: {package.code}\n"
        f"Documento: {document.id}\n"
        f"Source-Revision: {source_revision}\n"
        f"Idempotency-Key: {idempotency_key}"
    )


async def publish_version(
    document_id: UUID,
    upload: UploadFile,
    source_revision: str,
    idempotency_key: str,
    identity: Identity,
    session: AsyncSession,
    github: GitHubGateway,
) -> VersionRead:
    document, package, condominium = await _load_context(
        document_id,
        identity,
        session,
    )
    content = await _read_upload(upload, document.extension)
    return await _publish_content(
        document,
        package,
        condominium,
        content,
        source_revision,
        idempotency_key,
        identity,
        session,
        github,
    )


async def _publish_content(
    document: Document,
    package: Package,
    condominium: Condominium,
    content: bytes,
    source_revision: str,
    idempotency_key: str,
    identity: Identity,
    session: AsyncSession,
    github: GitHubGateway,
) -> VersionRead:
    version, created = await _reserve_version(
        document.id,
        content,
        source_revision,
        idempotency_key,
        identity,
        session,
    )
    if not created:
        return _version_read(version, created=False)

    await session.execute(
        text(
            "SELECT pg_advisory_xact_lock("
            "hashtextextended(CAST(:condominium_id AS text), 0))"
        ),
        {"condominium_id": str(document.condominium_id)},
    )
    repository = f"{condominium.github_owner}/{condominium.github_repository}"
    try:
        commit = await github.put_file(
            repository,
            document.git_path,
            content,
            _commit_message(
                document,
                package,
                source_revision,
                idempotency_key,
            ),
        )
    except CONFIRMED_GITHUB_ERRORS as exc:
        version.status = VersionStatus.FAILED
        version.failure_reason = exc.message
        await session.commit()
        raise
    except GitHubUncertainError:
        await session.rollback()
        raise

    version.status = VersionStatus.AVAILABLE
    version.commit_sha = commit.commit_sha
    document.current_version_id = version.id
    await session.commit()
    return _version_read(version, created=True)


async def restore_version(
    document_id: UUID,
    number: int,
    idempotency_key: str,
    identity: Identity,
    session: AsyncSession,
    github: GitHubGateway,
) -> VersionRead:
    document, package, condominium = await _load_context(
        document_id,
        identity,
        session,
    )
    version = await session.scalar(
        select(DocumentVersion).where(
            DocumentVersion.document_id == document_id,
            DocumentVersion.number == number,
        )
    )
    if version is None:
        raise AppError(404, "not_found", "Versão não encontrada")
    commit_sha = require_available(version)
    repository = f"{condominium.github_owner}/{condominium.github_repository}"
    content = await github.get_file(repository, document.git_path, commit_sha)
    return await _publish_content(
        document,
        package,
        condominium,
        content,
        f"restore:{number}",
        idempotency_key,
        identity,
        session,
        github,
    )
