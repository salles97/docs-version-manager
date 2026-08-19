from typing import Annotated

from fastapi import APIRouter, Depends, Form, UploadFile, status

from doc_version_manager.auth.api_key import require_api_key_header
from doc_version_manager.config import Settings, get_settings
from doc_version_manager.github.dependencies import get_github
from doc_version_manager.github.protocol import GitHubGateway
from doc_version_manager.packages.schemas import FileRead, PackageRead, PublishedFile
from doc_version_manager.packages.service import list_files, list_packages, publish_file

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
