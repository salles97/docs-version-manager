import hashlib
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient
from pwdlib import PasswordHash
from sqlalchemy import delete, update

from doc_version_manager.auth.models import User
from doc_version_manager.condominiums.models import AccessGrant, Condominium
from doc_version_manager.condominiums.service import get_github_gateway
from doc_version_manager.database import SessionFactory
from doc_version_manager.documents.models import Document, DocumentVersion, Package
from doc_version_manager.github.models import CommitResult, Repository
from doc_version_manager.main import create_app


class FakeGitHubGateway:
    def __init__(self) -> None:
        self.private_repositories: list[str] = []
        self.commits: list[tuple[str, str, bytes, str]] = []
        self.contents: dict[str, bytes] = {}

    async def create_private_repository(self, name: str) -> Repository:
        self.private_repositories.append(name)
        return Repository(name=name, full_name=f"example-org/{name}")

    async def put_file(
        self,
        repository: str,
        path: str,
        content: bytes,
        message: str,
    ) -> CommitResult:
        self.commits.append((repository, path, content, message))
        commit_sha = f"{len(self.commits):040x}"
        self.contents[commit_sha] = content
        return CommitResult(
            commit_sha=commit_sha,
            content_sha=f"content-{len(self.commits)}",
        )

    async def get_file(self, repository: str, path: str, ref: str) -> bytes:
        return self.contents[ref]

    async def stream_file(
        self,
        repository: str,
        path: str,
        ref: str,
    ) -> AsyncIterator[bytes]:
        yield self.contents[ref]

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


async def test_document_lifecycle_from_login_to_idempotent_restore() -> None:
    github = FakeGitHubGateway()
    app = create_app()
    app.dependency_overrides[get_github_gateway] = lambda: github

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        async with SessionFactory() as session:
            session.add(
                User(
                    email="admin@example.com",
                    password_hash=PasswordHash.recommended().hash("password"),
                    is_admin=True,
                    status="ACTIVE",
                    created_at=datetime.now(UTC),
                )
            )
            await session.commit()

        login = await client.post(
            "/auth/token",
            json={"email": "admin@example.com", "password": "password"},
        )
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        condominium = await client.post(
            "/condominios",
            headers=headers,
            json={"nome": "Residencial Aurora"},
        )
        assert condominium.status_code == 201
        assert github.private_repositories == ["residencial-aurora"]
        condominium_id = condominium.json()["id"]

        package = await client.post(
            f"/condominios/{condominium_id}/pacotes",
            headers=headers,
            json={"codigo": "PACOTE-001", "descricao": "Projeto executivo"},
        )
        assert package.status_code == 201

        document = await client.post(
            f"/pacotes/{package.json()['id']}/documentos",
            headers=headers,
            json={"codigo": "MODELO", "nome": "Modelo BIM", "extensao": "ifc"},
        )
        assert document.status_code == 201
        document_id = document.json()["id"]

        version_one_content = b"ISO-10303-21;VERSION-1"
        version_two_content = b"ISO-10303-21;VERSION-2"
        for number, content in enumerate(
            (version_one_content, version_two_content),
            start=1,
        ):
            published = await client.post(
                f"/documentos/{document_id}/versoes",
                headers=headers,
                files={
                    "file": (
                        "modelo.ifc",
                        content,
                        "application/octet-stream",
                    )
                },
                data={
                    "sourceRevision": str(number),
                    "idempotencyKey": f"publish-{number}",
                },
            )
            assert published.status_code == 201
            assert published.json()["numero"] == number

        versions = await client.get(
            f"/documentos/{document_id}/versoes",
            headers=headers,
        )
        assert versions.status_code == 200
        assert [item["numero"] for item in versions.json()] == [2, 1]

        downloaded = await client.get(
            f"/documentos/{document_id}/versoes/1/download",
            headers=headers,
        )
        expected_hash = hashlib.sha256(version_one_content).hexdigest()
        assert downloaded.status_code == 200
        assert hashlib.sha256(downloaded.content).hexdigest() == expected_hash
        assert downloaded.headers["x-content-sha256"] == expected_hash

        restore_headers = {
            **headers,
            "Idempotency-Key": "restore-version-1",
        }
        restored = await client.post(
            f"/documentos/{document_id}/versoes/1/restaurar",
            headers=restore_headers,
        )
        assert restored.status_code == 201
        assert restored.json()["numero"] == 3

        current_versions = await client.get(
            f"/documentos/{document_id}/versoes",
            headers=headers,
        )
        assert [item["numero"] for item in current_versions.json()] == [3, 2, 1]

        repeated = await client.post(
            f"/documentos/{document_id}/versoes/1/restaurar",
            headers=restore_headers,
        )
        assert repeated.status_code == 200
        assert repeated.json()["id"] == restored.json()["id"]
        assert len(github.commits) == 3
