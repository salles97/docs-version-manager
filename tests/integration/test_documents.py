from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient
from pwdlib import PasswordHash
from sqlalchemy import delete, func, select

from doc_version_manager.auth.models import User
from doc_version_manager.condominiums.models import AccessGrant, Condominium
from doc_version_manager.condominiums.service import get_github_gateway
from doc_version_manager.database import SessionFactory
from doc_version_manager.documents.models import Document, Package
from doc_version_manager.github.models import Repository
from doc_version_manager.main import create_app

password_hash = PasswordHash.recommended()


class FakeGitHubGateway:
    async def create_private_repository(self, name: str) -> Repository:
        return Repository(name=name, full_name=f"example-org/{name}")


@pytest.fixture(autouse=True)
async def clean_data() -> AsyncIterator[None]:
    async with SessionFactory() as session:
        await session.execute(delete(Document))
        await session.execute(delete(Package))
        await session.execute(delete(AccessGrant))
        await session.execute(delete(User))
        await session.execute(delete(Condominium))
        await session.commit()
    yield


@pytest.fixture
async def authorized_api() -> AsyncIterator[tuple[AsyncClient, str, str]]:
    app = create_app()
    app.dependency_overrides[get_github_gateway] = FakeGitHubGateway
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
        token = login.json()["access_token"]
        condominium = await client.post(
            "/condominios",
            headers={"Authorization": f"Bearer {token}"},
            json={"nome": "Residencial"},
        )
        yield client, token, condominium.json()["id"]


async def test_create_and_list_packages(
    authorized_api: tuple[AsyncClient, str, str],
) -> None:
    client, token, condominium_id = authorized_api
    headers = {"Authorization": f"Bearer {token}"}

    created = await client.post(
        f"/condominios/{condominium_id}/pacotes",
        headers=headers,
        json={"codigo": "PACOTE-001", "descricao": "Modelo arquitetônico"},
    )
    listed = await client.get(
        f"/condominios/{condominium_id}/pacotes",
        headers=headers,
    )

    assert created.status_code == 201
    assert created.json()["codigo"] == "PACOTE-001"
    assert listed.status_code == 200
    assert listed.json() == [created.json()]


async def test_duplicate_package_code_returns_conflict(
    authorized_api: tuple[AsyncClient, str, str],
) -> None:
    client, token, condominium_id = authorized_api
    headers = {"Authorization": f"Bearer {token}"}
    payload = {"codigo": "PACOTE-001", "descricao": "Modelo"}

    first = await client.post(
        f"/condominios/{condominium_id}/pacotes",
        headers=headers,
        json=payload,
    )
    duplicate = await client.post(
        f"/condominios/{condominium_id}/pacotes",
        headers=headers,
        json=payload,
    )

    assert first.status_code == 201
    assert duplicate.status_code == 409


async def test_invalid_package_code_is_rejected_before_persistence(
    authorized_api: tuple[AsyncClient, str, str],
) -> None:
    client, token, condominium_id = authorized_api

    response = await client.post(
        f"/condominios/{condominium_id}/pacotes",
        headers={"Authorization": f"Bearer {token}"},
        json={"codigo": "../segredo", "descricao": "Inválido"},
    )

    assert response.status_code == 422
    async with SessionFactory() as session:
        count = await session.scalar(select(func.count()).select_from(Package))
    assert count == 0


async def test_missing_condominium_access_is_forbidden(
    authorized_api: tuple[AsyncClient, str, str],
) -> None:
    client, token, _ = authorized_api
    other = Condominium(
        name="Outro",
        github_owner="example-org",
        github_repository="outro",
        status="ACTIVE",
        created_at=datetime.now(UTC),
    )
    async with SessionFactory() as session:
        session.add(other)
        await session.commit()
        await session.refresh(other)

    response = await client.post(
        f"/condominios/{other.id}/pacotes",
        headers={"Authorization": f"Bearer {token}"},
        json={"codigo": "PACOTE-001", "descricao": "Modelo"},
    )

    assert response.status_code == 403


async def test_create_and_list_documents_with_stable_git_path(
    authorized_api: tuple[AsyncClient, str, str],
) -> None:
    client, token, condominium_id = authorized_api
    headers = {"Authorization": f"Bearer {token}"}
    package = await client.post(
        f"/condominios/{condominium_id}/pacotes",
        headers=headers,
        json={"codigo": "Pacote 001", "descricao": "Modelo"},
    )

    created = await client.post(
        f"/pacotes/{package.json()['id']}/documentos",
        headers=headers,
        json={"codigo": "Modelo Geral", "nome": "Modelo geral", "extensao": "IFC"},
    )
    listed = await client.get(
        f"/pacotes/{package.json()['id']}/documentos",
        headers=headers,
    )

    assert created.status_code == 201
    assert created.json()["gitPath"] == "PACOTE-001--MODELO-GERAL.ifc"
    assert created.json()["extensao"] == "ifc"
    assert listed.json() == [created.json()]


async def test_disallowed_document_extension_is_rejected(
    authorized_api: tuple[AsyncClient, str, str],
) -> None:
    client, token, condominium_id = authorized_api
    headers = {"Authorization": f"Bearer {token}"}
    package = await client.post(
        f"/condominios/{condominium_id}/pacotes",
        headers=headers,
        json={"codigo": "PACOTE-001", "descricao": "Modelo"},
    )

    response = await client.post(
        f"/pacotes/{package.json()['id']}/documentos",
        headers=headers,
        json={"codigo": "MODELO", "nome": "Modelo", "extensao": "exe"},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


async def test_duplicate_document_code_returns_conflict(
    authorized_api: tuple[AsyncClient, str, str],
) -> None:
    client, token, condominium_id = authorized_api
    headers = {"Authorization": f"Bearer {token}"}
    package = await client.post(
        f"/condominios/{condominium_id}/pacotes",
        headers=headers,
        json={"codigo": "PACOTE-001", "descricao": "Modelo"},
    )
    endpoint = f"/pacotes/{package.json()['id']}/documentos"
    payload = {
        "codigo": "MODELO",
        "nome": "Modelo",
        "extensao": "ifc",
    }

    first = await client.post(endpoint, headers=headers, json=payload)
    duplicate = await client.post(endpoint, headers=headers, json=payload)

    assert first.status_code == 201
    assert duplicate.status_code == 409


async def test_same_git_path_in_different_condominiums_is_allowed(
    authorized_api: tuple[AsyncClient, str, str],
) -> None:
    client, token, first_condominium_id = authorized_api
    headers = {"Authorization": f"Bearer {token}"}
    second_condominium = await client.post(
        "/condominios",
        headers=headers,
        json={"nome": "Residencial Dois"},
    )
    assert second_condominium.status_code == 201

    document_responses = []
    for condominium_id in (
        first_condominium_id,
        second_condominium.json()["id"],
    ):
        package = await client.post(
            f"/condominios/{condominium_id}/pacotes",
            headers=headers,
            json={"codigo": "PACOTE-001", "descricao": "Modelo"},
        )
        document_responses.append(
            await client.post(
                f"/pacotes/{package.json()['id']}/documentos",
                headers=headers,
                json={
                    "codigo": "MODELO",
                    "nome": "Modelo",
                    "extensao": "ifc",
                },
            )
        )

    assert [response.status_code for response in document_responses] == [201, 201]
    assert {
        response.json()["gitPath"] for response in document_responses
    } == {"PACOTE-001--MODELO.ifc"}


async def test_duplicate_git_path_in_same_condominium_returns_conflict(
    authorized_api: tuple[AsyncClient, str, str],
) -> None:
    client, token, condominium_id = authorized_api
    headers = {"Authorization": f"Bearer {token}"}
    packages = [
        await client.post(
            f"/condominios/{condominium_id}/pacotes",
            headers=headers,
            json={"codigo": code, "descricao": "Modelo"},
        )
        for code in ("Pacote 001", "PACOTE-001")
    ]

    responses = [
        await client.post(
            f"/pacotes/{package.json()['id']}/documentos",
            headers=headers,
            json={"codigo": "MODELO", "nome": "Modelo", "extensao": "ifc"},
        )
        for package in packages
    ]

    assert responses[0].status_code == 201
    assert responses[1].status_code == 409
