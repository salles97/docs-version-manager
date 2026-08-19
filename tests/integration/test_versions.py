import asyncio
import hashlib
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from pwdlib import PasswordHash
from sqlalchemy import delete, select, update

from doc_version_manager.auth.models import User
from doc_version_manager.condominiums.models import AccessGrant, Condominium
from doc_version_manager.condominiums.service import get_github_gateway
from doc_version_manager.config import Settings, get_settings
from doc_version_manager.database import SessionFactory
from doc_version_manager.documents.models import (
    Document,
    DocumentVersion,
    Package,
    VersionStatus,
)
from doc_version_manager.github.errors import (
    GitHubRequestRejectedError,
    GitHubUncertainError,
)
from doc_version_manager.github.models import CommitResult, Repository
from doc_version_manager.main import create_app

password_hash = PasswordHash.recommended()


class FakeGitHubGateway:
    def __init__(self) -> None:
        self.put_file_calls: list[tuple[str, str, bytes, str]] = []
        self.error: Exception | None = None
        self.active_puts = 0
        self.max_active_puts = 0

    async def create_private_repository(self, name: str) -> Repository:
        return Repository(name=name, full_name=f"example-org/{name}")

    async def put_file(
        self,
        repository: str,
        path: str,
        content: bytes,
        message: str,
    ) -> CommitResult:
        self.put_file_calls.append((repository, path, content, message))
        self.active_puts += 1
        self.max_active_puts = max(self.max_active_puts, self.active_puts)
        try:
            if self.error is not None:
                raise self.error
            await asyncio.sleep(0.01)
            number = len(self.put_file_calls)
            return CommitResult(
                commit_sha=f"{number:040x}",
                content_sha=f"content-{number}",
            )
        finally:
            self.active_puts -= 1

    async def find_commit_by_idempotency(
        self,
        repository: str,
        key: str,
    ) -> str | None:
        return None


@pytest.fixture(autouse=True)
async def clean_data() -> AsyncIterator[None]:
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
async def version_api() -> AsyncIterator[
    tuple[AsyncClient, str, Document, FakeGitHubGateway]
]:
    gateway = FakeGitHubGateway()
    app = create_app()
    app.dependency_overrides[get_github_gateway] = lambda: gateway
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        user = User(
            email="admin@example.com",
            password_hash=password_hash.hash("password"),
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
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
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
        yield client, login.json()["access_token"], document, gateway


def upload_request(
    token: str,
    *,
    key: str = "request-123",
    content: bytes = b"ISO-10303-21;",
    filename: str = "model.ifc",
) -> dict[str, object]:
    return {
        "headers": {"Authorization": f"Bearer {token}"},
        "files": {
            "file": (
                filename,
                content,
                "application/octet-stream",
            )
        },
        "data": {"sourceRevision": "7", "idempotencyKey": key},
    }


async def test_repeated_idempotency_key_returns_same_version(
    version_api: tuple[AsyncClient, str, Document, FakeGitHubGateway],
) -> None:
    client, token, document, github = version_api

    first = await client.post(
        f"/documentos/{document.id}/versoes",
        **upload_request(token),
    )
    second = await client.post(
        f"/documentos/{document.id}/versoes",
        **upload_request(token),
    )

    assert first.status_code == 201
    assert second.status_code == 200
    assert first.json()["id"] == second.json()["id"]
    assert len(github.put_file_calls) == 1


async def test_publishes_available_version_with_hash_and_commit_trailer(
    version_api: tuple[AsyncClient, str, Document, FakeGitHubGateway],
) -> None:
    client, token, document, github = version_api
    content = b"ISO-10303-21;"

    response = await client.post(
        f"/documentos/{document.id}/versoes",
        **upload_request(token, content=content),
    )

    assert response.status_code == 201
    assert response.json()["status"] == "AVAILABLE"
    assert response.json()["numero"] == 1
    assert response.json()["contentSha256"] == hashlib.sha256(content).hexdigest()
    repository, path, uploaded, message = github.put_file_calls[0]
    assert repository == "example-org/residencial"
    assert path == "PACOTE-001--MODELO.ifc"
    assert uploaded == content
    assert message == (
        "Publica PACOTE-001--MODELO.ifc\n\n"
        f"Condominio: {document.condominium_id}\n"
        "Pacote: PACOTE-001\n"
        f"Documento: {document.id}\n"
        "Source-Revision: 7\n"
        "Idempotency-Key: request-123"
    )
    async with SessionFactory() as session:
        persisted_document = await session.get(Document, document.id)
        assert persisted_document is not None
        assert persisted_document.current_version_id == UUID(response.json()["id"])


@pytest.mark.parametrize(
    ("content", "filename"),
    [
        (b"", "model.ifc"),
        (b"content", "model.pdf"),
    ],
)
async def test_rejects_empty_or_wrong_extension_upload(
    version_api: tuple[AsyncClient, str, Document, FakeGitHubGateway],
    content: bytes,
    filename: str,
) -> None:
    client, token, document, github = version_api

    response = await client.post(
        f"/documentos/{document.id}/versoes",
        **upload_request(token, content=content, filename=filename),
    )

    assert response.status_code == 422
    assert github.put_file_calls == []


async def test_rejects_upload_above_maximum_size(
    version_api: tuple[AsyncClient, str, Document, FakeGitHubGateway],
) -> None:
    client, token, document, github = version_api
    app = client._transport.app  # type: ignore[attr-defined]
    app.dependency_overrides[get_settings] = lambda: Settings(max_upload_bytes=4)

    response = await client.post(
        f"/documentos/{document.id}/versoes",
        **upload_request(token, content=b"12345"),
    )

    assert response.status_code == 422
    assert github.put_file_calls == []


async def test_confirmed_github_failure_marks_version_failed(
    version_api: tuple[AsyncClient, str, Document, FakeGitHubGateway],
) -> None:
    client, token, document, github = version_api
    github.error = GitHubRequestRejectedError()

    response = await client.post(
        f"/documentos/{document.id}/versoes",
        **upload_request(token),
    )

    assert response.status_code == 502
    async with SessionFactory() as session:
        version = await session.scalar(
            select(DocumentVersion).where(
                DocumentVersion.document_id == document.id
            )
        )
    assert version is not None
    assert version.status is VersionStatus.FAILED
    assert version.failure_reason == "GitHub rejeitou a operação"


async def test_uncertain_github_failure_keeps_version_pending(
    version_api: tuple[AsyncClient, str, Document, FakeGitHubGateway],
) -> None:
    client, token, document, github = version_api
    github.error = GitHubUncertainError()

    response = await client.post(
        f"/documentos/{document.id}/versoes",
        **upload_request(token),
    )

    assert response.status_code == 503
    async with SessionFactory() as session:
        version = await session.scalar(
            select(DocumentVersion).where(
                DocumentVersion.document_id == document.id
            )
        )
    assert version is not None
    assert version.status is VersionStatus.PENDING
    assert version.failure_reason is None


async def test_concurrent_uploads_receive_sequential_version_numbers(
    version_api: tuple[AsyncClient, str, Document, FakeGitHubGateway],
) -> None:
    client, token, document, github = version_api

    responses = await asyncio.gather(
        client.post(
            f"/documentos/{document.id}/versoes",
            **upload_request(token, key="request-1", content=b"first"),
        ),
        client.post(
            f"/documentos/{document.id}/versoes",
            **upload_request(token, key="request-2", content=b"second"),
        ),
    )

    assert [response.status_code for response in responses] == [201, 201]
    assert sorted(response.json()["numero"] for response in responses) == [1, 2]
    assert len(github.put_file_calls) == 2
    assert github.max_active_puts == 1
