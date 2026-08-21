from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, UploadFile, status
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
    tags=["packages"],
    dependencies=[Depends(require_api_key_header)],
)


@router.get(
    "/packages",
    response_model=list[PackageRead],
    response_model_by_alias=True,
)
async def get_packages(
    settings: Annotated[Settings, Depends(get_settings)],
    github: Annotated[GitHubGateway, Depends(get_github)],
) -> list[PackageRead]:
    return await list_packages(github, settings)


@router.get(
    "/packages/{code}/files",
    response_model=list[FileRead],
    response_model_by_alias=True,
)
async def get_package_files(
    code: str,
    settings: Annotated[Settings, Depends(get_settings)],
    github: Annotated[GitHubGateway, Depends(get_github)],
) -> list[FileRead]:
    return await list_files(github, settings, code)


@router.post(
    "/packages/{code}/files",
    response_model=PublishedFile,
    response_model_by_alias=True,
    status_code=status.HTTP_201_CREATED,
)
async def publish(
    code: str,
    file: Annotated[UploadFile, File()],
    authorName: Annotated[str, Form()],
    authorEmail: Annotated[str, Form()],
    settings: Annotated[Settings, Depends(get_settings)],
    github: Annotated[GitHubGateway, Depends(get_github)],
) -> PublishedFile:
    return await publish_file(
        github,
        settings,
        code,
        file,
        authorName,
        authorEmail,
    )


@router.get(
    "/packages/{code}/files/{name}/versions",
    response_model=list[VersionRead],
    response_model_by_alias=True,
)
async def get_versions(
    code: str,
    name: str,
    settings: Annotated[Settings, Depends(get_settings)],
    github: Annotated[GitHubGateway, Depends(get_github)],
) -> list[VersionRead]:
    return await list_versions(github, settings, code, name)


@router.get(
    "/packages/{code}/files/{name}/versions/{version}",
    response_model=VersionRead,
    response_model_by_alias=True,
)
async def get_version(
    code: str,
    name: str,
    version: str,
    settings: Annotated[Settings, Depends(get_settings)],
    github: Annotated[GitHubGateway, Depends(get_github)],
) -> VersionRead:
    return await get_file_version(github, settings, code, name, version)


@router.get("/packages/{code}/files/{name}/versions/{version}/download")
async def download_version(
    code: str,
    name: str,
    version: str,
    settings: Annotated[Settings, Depends(get_settings)],
    github: Annotated[GitHubGateway, Depends(get_github)],
) -> StreamingResponse:
    filename, stream = await stream_file_version(
        github, settings, code, name, version
    )
    return StreamingResponse(
        stream,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
