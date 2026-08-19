from typing import Annotated

from fastapi import APIRouter, Depends, Form, UploadFile, status
from fastapi.responses import StreamingResponse

from doc_version_manager.auth.api_key import require_api_key_header
from doc_version_manager.config import Settings, get_settings
from doc_version_manager.github.dependencies import get_github
from doc_version_manager.github.protocol import GitHubGateway
from doc_version_manager.packages.schemas import (
    FileRead,
    PackageRead,
    PublishedFile,
    VersionRead,
)
from doc_version_manager.packages.service import (
    get_file_version,
    list_files,
    list_packages,
    list_versions,
    publish_file,
    stream_file_version,
)

router = APIRouter(
    tags=["pacotes"],
    dependencies=[Depends(require_api_key_header)],
)


@router.get(
    "/pacotes",
    response_model=list[PackageRead],
    response_model_by_alias=True,
)
async def get_packages(
    settings: Annotated[Settings, Depends(get_settings)],
    github: Annotated[GitHubGateway, Depends(get_github)],
) -> list[PackageRead]:
    return await list_packages(github, settings)


@router.get(
    "/pacotes/{codigo}/arquivos",
    response_model=list[FileRead],
    response_model_by_alias=True,
)
async def get_package_files(
    codigo: str,
    settings: Annotated[Settings, Depends(get_settings)],
    github: Annotated[GitHubGateway, Depends(get_github)],
) -> list[FileRead]:
    return await list_files(github, settings, codigo)


@router.post(
    "/pacotes/{codigo}/arquivos",
    response_model=PublishedFile,
    response_model_by_alias=True,
    status_code=status.HTTP_201_CREATED,
)
async def publish(
    codigo: str,
    arquivo: UploadFile,
    authorName: Annotated[str, Form()],
    authorEmail: Annotated[str, Form()],
    settings: Annotated[Settings, Depends(get_settings)],
    github: Annotated[GitHubGateway, Depends(get_github)],
) -> PublishedFile:
    return await publish_file(
        github,
        settings,
        codigo,
        arquivo,
        authorName,
        authorEmail,
    )


@router.get(
    "/pacotes/{codigo}/arquivos/{nome}/versoes",
    response_model=list[VersionRead],
    response_model_by_alias=True,
)
async def get_versions(
    codigo: str,
    nome: str,
    settings: Annotated[Settings, Depends(get_settings)],
    github: Annotated[GitHubGateway, Depends(get_github)],
) -> list[VersionRead]:
    return await list_versions(github, settings, codigo, nome)


@router.get(
    "/pacotes/{codigo}/arquivos/{nome}/versoes/{versao}",
    response_model=VersionRead,
    response_model_by_alias=True,
)
async def get_version(
    codigo: str,
    nome: str,
    versao: str,
    settings: Annotated[Settings, Depends(get_settings)],
    github: Annotated[GitHubGateway, Depends(get_github)],
) -> VersionRead:
    return await get_file_version(github, settings, codigo, nome, versao)


@router.get("/pacotes/{codigo}/arquivos/{nome}/versoes/{versao}/download")
async def download_version(
    codigo: str,
    nome: str,
    versao: str,
    settings: Annotated[Settings, Depends(get_settings)],
    github: Annotated[GitHubGateway, Depends(get_github)],
) -> StreamingResponse:
    filename, stream = await stream_file_version(github, settings, codigo, nome, versao)
    return StreamingResponse(
        stream,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
