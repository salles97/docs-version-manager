import asyncio
import re
from collections.abc import AsyncIterator

from fastapi import UploadFile

from doc_version_manager.config import Settings
from doc_version_manager.errors import AppError
from doc_version_manager.github.errors import (
    GitHubConflictError,
    GitHubRequestRejectedError,
    GitHubUncertainError,
)
from doc_version_manager.github.models import GitHubTag
from doc_version_manager.github.protocol import GitHubGateway
from doc_version_manager.packages.naming import (
    build_git_path,
    build_tag_name,
    next_version_number,
    normalize_package_code,
    parse_version_number,
    tag_prefix,
    validate_author,
    validate_filename,
)
from doc_version_manager.packages.schemas import (
    FileRead,
    PackageRead,
    PublishedFile,
    VersionRead,
)

PUBLISH_LOCK = asyncio.Lock()
UPLOAD_CHUNK_BYTES = 64 * 1024
MAX_PUBLISH_ATTEMPTS = 5


async def _read_upload(upload: UploadFile, max_upload_bytes: int) -> bytes:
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


def _allowed_extensions(settings: Settings) -> set[str]:
    return {
        item.strip().lower()
        for item in settings.allowed_extensions.split(",")
        if item.strip()
    }


async def publish_file(
    github: GitHubGateway,
    settings: Settings,
    package_code: str,
    upload: UploadFile,
    author_name: str,
    author_email: str,
) -> PublishedFile:
    try:
        package = normalize_package_code(package_code)
        filename = validate_filename(upload.filename or "")
        name, email = validate_author(author_name, author_email)
    except ValueError as exc:
        raise AppError(422, "validation_error", str(exc)) from None

    extension = filename.rsplit(".", 1)[-1].lower()
    if extension not in _allowed_extensions(settings):
        raise AppError(422, "validation_error", "Extensão não permitida")

    content = await _read_upload(upload, settings.max_upload_bytes)
    path = build_git_path(package, filename)
    repository = f"{settings.github_org}/{settings.github_repository}"
    last_error: Exception | None = None

    async with PUBLISH_LOCK:
        for _ in range(MAX_PUBLISH_ATTEMPTS):
            tags = await github.list_matching_tags(
                repository,
                tag_prefix(package, filename),
            )
            version = next_version_number([tag.name for tag in tags])
            message = f"Publish {path} v{version}\n\nAuthor: {name} <{email}>"
            try:
                result = await github.put_file(
                    repository,
                    path,
                    content,
                    message,
                    author_name=name,
                    author_email=email,
                )
            except GitHubConflictError as exc:
                last_error = exc
                continue

            for _ in range(MAX_PUBLISH_ATTEMPTS):
                tag = build_tag_name(package, filename, version)
                try:
                    await github.create_tag(repository, tag, result.commit_sha)
                except (GitHubRequestRejectedError, GitHubUncertainError) as exc:
                    last_error = exc
                    existing = await github.list_matching_tags(
                        repository,
                        tag_prefix(package, filename),
                    )
                    matched = next(
                        (
                            item.name
                            for item in existing
                            if item.commit_sha == result.commit_sha
                            and parse_version_number(item.name) is not None
                        ),
                        None,
                    )
                    if matched is not None:
                        version_label = matched.rsplit("/", 1)[-1]
                        return PublishedFile(
                            pacote=package,
                            arquivo=filename,
                            versao=version_label,
                            commitSha=result.commit_sha,
                            caminho=path,
                        )
                    if isinstance(exc, GitHubUncertainError):
                        continue
                    version = next_version_number([item.name for item in existing])
                    continue

                return PublishedFile(
                    pacote=package,
                    arquivo=filename,
                    versao=f"v{version}",
                    commitSha=result.commit_sha,
                    caminho=path,
                )
            break

    if last_error is not None:
        raise last_error
    raise AppError(409, "conflict", "Não foi possível publicar o arquivo")


def _repository(settings: Settings) -> str:
    return f"{settings.github_org}/{settings.github_repository}"


async def list_packages(
    github: GitHubGateway,
    settings: Settings,
) -> list[PackageRead]:
    entries = await github.list_directory(_repository(settings), "")
    directories = sorted(
        (entry for entry in entries if entry.type == "dir"),
        key=lambda entry: entry.name,
    )
    return [PackageRead(codigo=entry.name) for entry in directories]


async def list_files(
    github: GitHubGateway,
    settings: Settings,
    package_code: str,
) -> list[FileRead]:
    try:
        package = normalize_package_code(package_code)
    except ValueError as exc:
        raise AppError(422, "validation_error", str(exc)) from None

    entries = await github.list_directory(_repository(settings), package)
    files = [entry for entry in entries if entry.type == "file"]
    if not files:
        raise AppError(404, "not_found", "Pacote não encontrado")
    return [
        FileRead(nome=entry.name, caminho=entry.path, tamanho=entry.size)
        for entry in files
    ]


VERSION_LABEL = re.compile(r"^v[0-9]+$")


def _package_and_filename(package_code: str, filename: str) -> tuple[str, str]:
    try:
        return normalize_package_code(package_code), validate_filename(filename)
    except ValueError as exc:
        raise AppError(422, "validation_error", str(exc)) from None


def _require_version_label(versao: str) -> str:
    if not VERSION_LABEL.fullmatch(versao):
        raise AppError(422, "validation_error", "Versão inválida")
    return versao


def _version_read(tag: GitHubTag) -> VersionRead:
    return VersionRead(
        versao=tag.name.rsplit("/", 1)[-1],
        commitSha=tag.commit_sha,
        tag=tag.name,
    )


async def list_versions(
    github: GitHubGateway,
    settings: Settings,
    package_code: str,
    filename: str,
) -> list[VersionRead]:
    package, name = _package_and_filename(package_code, filename)
    tags = await github.list_matching_tags(
        _repository(settings),
        tag_prefix(package, name),
    )
    versions = [
        _version_read(tag) for tag in tags if parse_version_number(tag.name) is not None
    ]
    versions.sort(key=lambda item: parse_version_number(item.tag) or 0, reverse=True)
    return versions


async def get_file_version(
    github: GitHubGateway,
    settings: Settings,
    package_code: str,
    filename: str,
    versao: str,
) -> VersionRead:
    package, name = _package_and_filename(package_code, filename)
    label = _require_version_label(versao)
    expected = build_tag_name(package, name, int(label[1:]))
    tags = await github.list_matching_tags(
        _repository(settings),
        tag_prefix(package, name),
    )
    matched = next(
        (
            tag
            for tag in tags
            if tag.name == expected or tag.name.rsplit("/", 1)[-1] == label
        ),
        None,
    )
    if matched is None:
        raise AppError(404, "not_found", "Versão não encontrada")
    return _version_read(matched)


async def stream_file_version(
    github: GitHubGateway,
    settings: Settings,
    package_code: str,
    filename: str,
    versao: str,
) -> tuple[str, AsyncIterator[bytes]]:
    package, name = _package_and_filename(package_code, filename)
    meta = await get_file_version(github, settings, package, name, versao)
    path = build_git_path(package, name)
    body = await github.stream_file(_repository(settings), path, meta.tag)
    return name, body
