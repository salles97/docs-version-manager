from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient
from pwdlib import PasswordHash
from sqlalchemy import delete, select, update

from doc_version_manager.auth.models import User
from doc_version_manager.condominiums.models import AccessGrant, Condominium
from doc_version_manager.condominiums.service import get_github_gateway
from doc_version_manager.database import SessionFactory
from doc_version_manager.documents.models import (
    Document,
    DocumentVersion,
    Package,
    VersionStatus,
)
from doc_version_manager.github.models import CommitResult, Repository
from doc_version_manager.main import create_app


class StreamingGitHubGateway:
    def __init__(self) -> None:
        self.last_stream_ref: str | None = None

    async def create_private_repository(self, name: str) -> Repository:
        return Repository(name=name, full_name=f"example-org/{name}")

    async def put_file(
        self,
        repository: str,
        path: str,
        content: bytes,
        message: str,
    ) -> CommitResult:
        return CommitResult(commit_sha="a" * 40, content_sha="content-1")

    async def get_file(self, repository: str, path: str, ref: str) -> bytes:
        return b"ISO-10303-21;"

    async def stream_file(
        self,
        repository: str,
        path: str,
        ref: str,
    ) -> AsyncIterator[bytes]:
        self.last_stream_ref = ref
        yield b"ISO-"
        yield b"10303-21;"

    async def find_commit_by_idempotency(
        self,
        repository: str,
        key: str,
    ) -> str | None:
        return None


@pytest.fixture(autouse=True)
async def clean_download_data() -> AsyncIterator[None]:
    await _clean_data()
    yield
    await _clean_data()


async def _clean_data() -> None:
    async with SessionFactory() as session:
        await session.execute(update(Document).values(current_version_id=None))
        await session.execute(delete(DocumentVersion))
        await session.execute(delete(Document))
        await session.execute(delete(Package))
        await session.execute(delete(AccessGrant))
        await session.execute(delete(User))
        await session.execute(delete(Condominium))
        await session.commit()


@pytest.fixture
async def download_api() -> AsyncIterator[
    tuple[AsyncClient, str, Document, StreamingGitHubGateway]
]:
    gateway = StreamingGitHubGateway()
    app = create_app()
    app.dependency_overrides[get_github_gateway] = lambda: gateway
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        user = User(
            email="admin@example.com",
            password_hash=PasswordHash.recommended().hash("password"),
            is_admin=True,
            status="ACTIVE",
            created_at=datetime.now(UTC),
        )
        async with SessionFactory() as session:
            session.add(user)
            await session.commit()
        login = await client.post(
            "/auth/token",
            json={"email": "admin@example.com", "password": "password"},
        )
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        condominium = await client.post(
            "/condominios",
            headers=headers,
            json={"nome": "Residencial"},
        )
        package = await client.post(
            f"/condominios/{condominium.json()['id']}/pacotes",
            headers=headers,
            json={"codigo": "PACOTE-001", "descricao": "Modelo"},
        )
        created_document = await client.post(
            f"/pacotes/{package.json()['id']}/documentos",
            headers=headers,
            json={
                "codigo": "MODELO",
                "nome": "Modelo",
                "extensao": "ifc",
            },
        )
        async with SessionFactory() as session:
            document = await session.get(Document, created_document.json()["id"])
            assert document is not None
        yield client, token, document, gateway


async def test_download_streams_selected_commit(
    download_api: tuple[AsyncClient, str, Document, StreamingGitHubGateway],
) -> None:
    client, token, document, github = download_api
    created = await client.post(
        f"/documentos/{document.id}/versoes",
        headers={"Authorization": f"Bearer {token}"},
        files={"file": ("model.ifc", b"ISO-10303-21;", "application/octet-stream")},
        data={"sourceRevision": "7", "idempotencyKey": "request-123"},
    )

    response = await client.get(
        f"/documentos/{document.id}/versoes/1/download",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert created.status_code == 201
    assert response.status_code == 200
    assert response.content == b"ISO-10303-21;"
    assert github.last_stream_ref == created.json()["commitSha"]
    assert "attachment" in response.headers["content-disposition"]
    assert response.headers["x-content-sha256"] == created.json()["contentSha256"]


async def test_failed_version_cannot_be_downloaded(
    download_api: tuple[AsyncClient, str, Document, StreamingGitHubGateway],
) -> None:
    client, token, document, github = download_api
    created = await client.post(
        f"/documentos/{document.id}/versoes",
        headers={"Authorization": f"Bearer {token}"},
        files={"file": ("model.ifc", b"ISO-10303-21;", "application/octet-stream")},
        data={"sourceRevision": "7", "idempotencyKey": "request-123"},
    )
    assert created.status_code == 201
    async with SessionFactory() as session:
        version = await session.scalar(
            select(DocumentVersion).where(DocumentVersion.document_id == document.id)
        )
        assert version is not None
        version.status = VersionStatus.FAILED
        version.commit_sha = None
        await session.commit()

    response = await client.get(
        f"/documentos/{document.id}/versoes/1/download",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 409
    assert github.last_stream_ref is None
