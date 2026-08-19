from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import StreamingResponse
from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from doc_version_manager.auth.dependencies import (
    get_current_identity,
    require_condominium_access,
)
from doc_version_manager.auth.schemas import Identity
from doc_version_manager.condominiums.models import Condominium
from doc_version_manager.condominiums.service import get_github_gateway
from doc_version_manager.config import Settings, get_settings
from doc_version_manager.database import get_session
from doc_version_manager.documents.models import Document, Package
from doc_version_manager.documents.naming import build_git_path, validate_code
from doc_version_manager.documents.schemas import (
    CreateDocumentRequest,
    CreatePackageRequest,
    DocumentResponse,
    PackageResponse,
    VersionRead,
)
from doc_version_manager.documents.service import (
    get_version_context,
    list_versions,
    publish_version,
    require_available,
    restore_version,
)
from doc_version_manager.errors import AppError
from doc_version_manager.github.protocol import GitHubGateway

router = APIRouter(tags=["documentos"])


async def _accessible_package(
    package_id: UUID,
    identity: Identity,
    session: AsyncSession,
) -> Package:
    package = await session.get(Package, package_id)
    if package is None:
        raise AppError(404, "not_found", "Pacote não encontrado")
    await require_condominium_access(package.condominium_id, identity, session)
    return package


@router.post(
    "/condominios/{condominium_id}/pacotes",
    response_model=PackageResponse,
    response_model_by_alias=True,
    status_code=status.HTTP_201_CREATED,
)
async def create_package(
    condominium_id: UUID,
    body: CreatePackageRequest,
    identity: Annotated[Identity, Depends(get_current_identity)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Package:
    if await session.get(Condominium, condominium_id) is None:
        raise AppError(404, "not_found", "Condomínio não encontrado")
    await require_condominium_access(condominium_id, identity, session)
    try:
        validate_code(body.code)
    except ValueError as exc:
        raise AppError(422, "validation_error", str(exc)) from None
    duplicate = await session.scalar(
        select(Package.id).where(
            Package.condominium_id == condominium_id,
            Package.code == body.code,
        )
    )
    if duplicate is not None:
        raise AppError(409, "conflict", "Pacote já existe")

    package = Package(
        condominium_id=condominium_id,
        code=body.code,
        description=body.description,
        created_at=datetime.now(UTC),
    )
    session.add(package)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise AppError(409, "conflict", "Pacote já existe") from None
    await session.refresh(package)
    return package


@router.get(
    "/condominios/{condominium_id}/pacotes",
    response_model=list[PackageResponse],
    response_model_by_alias=True,
)
async def list_packages(
    condominium_id: UUID,
    identity: Annotated[Identity, Depends(get_current_identity)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[Package]:
    if await session.get(Condominium, condominium_id) is None:
        raise AppError(404, "not_found", "Condomínio não encontrado")
    await require_condominium_access(condominium_id, identity, session)
    packages = await session.scalars(
        select(Package)
        .where(Package.condominium_id == condominium_id)
        .order_by(Package.code)
    )
    return list(packages)


@router.post(
    "/pacotes/{package_id}/documentos",
    response_model=DocumentResponse,
    response_model_by_alias=True,
    status_code=status.HTTP_201_CREATED,
)
async def create_document(
    package_id: UUID,
    body: CreateDocumentRequest,
    identity: Annotated[Identity, Depends(get_current_identity)],
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Document:
    package = await _accessible_package(package_id, identity, session)
    extension = body.extension.lower().lstrip(".")
    allowed_extensions = {
        value.strip().lower()
        for value in settings.allowed_extensions.split(",")
        if value.strip()
    }
    if extension not in allowed_extensions:
        raise AppError(422, "validation_error", "Extensão não permitida")
    try:
        git_path = build_git_path(package.code, body.code, extension)
    except ValueError as exc:
        raise AppError(422, "validation_error", str(exc)) from None

    duplicate = await session.scalar(
        select(Document.id).where(
            or_(
                (Document.package_id == package_id) & (Document.code == body.code),
                and_(
                    Document.condominium_id == package.condominium_id,
                    Document.git_path == git_path,
                ),
            )
        )
    )
    if duplicate is not None:
        raise AppError(409, "conflict", "Documento já existe")

    document = Document(
        condominium_id=package.condominium_id,
        package_id=package_id,
        code=body.code,
        name=body.name,
        extension=extension,
        git_path=git_path,
        current_version_id=None,
        created_at=datetime.now(UTC),
    )
    session.add(document)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise AppError(409, "conflict", "Documento já existe") from None
    await session.refresh(document)
    return document


@router.get(
    "/pacotes/{package_id}/documentos",
    response_model=list[DocumentResponse],
    response_model_by_alias=True,
)
async def list_documents(
    package_id: UUID,
    identity: Annotated[Identity, Depends(get_current_identity)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[Document]:
    await _accessible_package(package_id, identity, session)
    documents = await session.scalars(
        select(Document)
        .where(Document.package_id == package_id)
        .order_by(Document.code)
    )
    return list(documents)


@router.post(
    "/documentos/{document_id}/versoes",
    response_model=VersionRead,
    response_model_by_alias=True,
    status_code=status.HTTP_201_CREATED,
)
async def post_version(
    document_id: UUID,
    request: Request,
    response: Response,
    file: Annotated[UploadFile, File()],
    source_revision: Annotated[
        str,
        Form(alias="sourceRevision", min_length=1, max_length=100),
    ],
    idempotency_key: Annotated[
        str,
        Form(alias="idempotencyKey", min_length=1, max_length=100),
    ],
    identity: Annotated[Identity, Depends(get_current_identity)],
    session: Annotated[AsyncSession, Depends(get_session)],
    github: Annotated[GitHubGateway, Depends(get_github_gateway)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> VersionRead:
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > settings.max_upload_bytes:
                raise AppError(422, "validation_error", "Arquivo excede o limite")
        except ValueError:
            raise AppError(
                422,
                "validation_error",
                "Content-Length inválido",
            ) from None

    version = await publish_version(
        document_id,
        file,
        source_revision,
        idempotency_key,
        identity,
        session,
        github,
    )
    if not version.created:
        response.status_code = status.HTTP_200_OK
    return version


@router.get(
    "/documentos/{document_id}/versoes",
    response_model=list[VersionRead],
    response_model_by_alias=True,
)
async def get_versions(
    document_id: UUID,
    identity: Annotated[Identity, Depends(get_current_identity)],
    session: Annotated[AsyncSession, Depends(get_session)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[int | None, Query(ge=1)] = None,
) -> list[VersionRead]:
    versions = await list_versions(
        document_id,
        identity,
        session,
        limit=limit,
        cursor=cursor,
    )
    return [VersionRead.model_validate(version) for version in versions]


@router.get(
    "/documentos/{document_id}/versoes/{number}",
    response_model=VersionRead,
    response_model_by_alias=True,
)
async def get_version(
    document_id: UUID,
    number: int,
    identity: Annotated[Identity, Depends(get_current_identity)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> VersionRead:
    _document, _condominium, version = await get_version_context(
        document_id,
        number,
        identity,
        session,
    )
    return VersionRead.model_validate(version)


@router.get("/documentos/{document_id}/versoes/{number}/download")
async def download_version(
    document_id: UUID,
    number: int,
    identity: Annotated[Identity, Depends(get_current_identity)],
    session: Annotated[AsyncSession, Depends(get_session)],
    github: Annotated[GitHubGateway, Depends(get_github_gateway)],
) -> StreamingResponse:
    document, condominium, version = await get_version_context(
        document_id,
        number,
        identity,
        session,
    )
    commit_sha = require_available(version)
    repository = f"{condominium.github_owner}/{condominium.github_repository}"
    headers = {
        "Content-Disposition": f'attachment; filename="{document.git_path}"',
        "X-Content-SHA256": version.content_sha256,
    }
    body = await github.stream_file(repository, document.git_path, commit_sha)
    return StreamingResponse(
        body,
        media_type="application/octet-stream",
        headers=headers,
    )


@router.post(
    "/documentos/{document_id}/versoes/{number}/restaurar",
    response_model=VersionRead,
    response_model_by_alias=True,
    status_code=status.HTTP_201_CREATED,
)
async def post_restore_version(
    document_id: UUID,
    number: int,
    response: Response,
    idempotency_key: Annotated[
        str,
        Header(alias="Idempotency-Key", min_length=1, max_length=100),
    ],
    identity: Annotated[Identity, Depends(get_current_identity)],
    session: Annotated[AsyncSession, Depends(get_session)],
    github: Annotated[GitHubGateway, Depends(get_github_gateway)],
) -> VersionRead:
    version = await restore_version(
        document_id,
        number,
        idempotency_key,
        identity,
        session,
        github,
    )
    if not version.created:
        response.status_code = status.HTTP_200_OK
    return version
