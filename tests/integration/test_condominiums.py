from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient
from pwdlib import PasswordHash
from sqlalchemy import delete, select

from doc_version_manager.auth.models import ServiceCredential, User
from doc_version_manager.auth.service import hash_api_key
from doc_version_manager.condominiums.models import AccessGrant, Condominium
from doc_version_manager.condominiums.service import get_github_gateway
from doc_version_manager.database import SessionFactory
from doc_version_manager.github.errors import (
    GitHubRequestRejectedError,
    GitHubUncertainError,
)
from doc_version_manager.github.models import Repository
from doc_version_manager.main import create_app

password_hash = PasswordHash.recommended()


class FakeGitHubGateway:
    def __init__(self) -> None:
        self.created_names: list[str] = []
        self.error: Exception | None = None
        self.returned_name: str | None = None

    async def create_private_repository(self, name: str) -> Repository:
        self.created_names.append(name)
        if self.error is not None:
            raise self.error
        returned_name = self.returned_name or name
        return Repository(
            name=returned_name,
            full_name=f"example-org/{returned_name}",
        )


@pytest.fixture(autouse=True)
async def clean_data() -> AsyncIterator[None]:
    async with SessionFactory() as session:
        await session.execute(delete(AccessGrant))
        await session.execute(delete(ServiceCredential))
        await session.execute(delete(User))
        await session.execute(delete(Condominium))
        await session.commit()
    yield


@pytest.fixture
async def api() -> AsyncIterator[tuple[AsyncClient, FakeGitHubGateway]]:
    gateway = FakeGitHubGateway()
    app = create_app()
    app.dependency_overrides[get_github_gateway] = lambda: gateway
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        yield client, gateway


async def create_user_and_token(
    client: AsyncClient,
    *,
    email: str,
    is_admin: bool,
) -> tuple[User, str]:
    user = User(
        email=email,
        password_hash=password_hash.hash("password"),
        is_admin=is_admin,
        status="ACTIVE",
        created_at=datetime.now(UTC),
    )
    async with SessionFactory() as session:
        session.add(user)
        await session.commit()
        await session.refresh(user)
    login = await client.post(
        "/auth/token",
        json={"email": email, "password": "password"},
    )
    return user, login.json()["access_token"]


async def test_admin_creates_private_repository_and_receives_access(
    api: tuple[AsyncClient, FakeGitHubGateway],
) -> None:
    client, gateway = api
    admin, token = await create_user_and_token(
        client,
        email="admin@example.com",
        is_admin=True,
    )

    response = await client.post(
        "/condominios",
        headers={"Authorization": f"Bearer {token}"},
        json={"nome": "Edifício São José"},
    )

    assert response.status_code == 201
    assert response.json()["nome"] == "Edifício São José"
    assert response.json()["githubOwner"] == "example-org"
    assert response.json()["githubRepository"] == "edificio-sao-jose"
    assert gateway.created_names == ["edificio-sao-jose"]
    async with SessionFactory() as session:
        grant = await session.scalar(
            select(AccessGrant).where(AccessGrant.principal_id == admin.id)
        )
    assert grant is not None


async def test_non_admin_cannot_create_condominium(
    api: tuple[AsyncClient, FakeGitHubGateway],
) -> None:
    client, gateway = api
    _, token = await create_user_and_token(
        client,
        email="user@example.com",
        is_admin=False,
    )

    response = await client.post(
        "/condominios",
        headers={"Authorization": f"Bearer {token}"},
        json={"nome": "Residencial"},
    )

    assert response.status_code == 403
    assert gateway.created_names == []


async def test_uncertain_github_failure_keeps_pending_condominium(
    api: tuple[AsyncClient, FakeGitHubGateway],
) -> None:
    client, gateway = api
    _, token = await create_user_and_token(
        client,
        email="admin@example.com",
        is_admin=True,
    )
    gateway.error = GitHubUncertainError()

    response = await client.post(
        "/condominios",
        headers={"Authorization": f"Bearer {token}"},
        json={"nome": "Residencial"},
    )

    assert response.status_code == 503
    async with SessionFactory() as session:
        condominium = await session.scalar(
            select(Condominium).where(Condominium.name == "Residencial")
        )
    assert condominium is not None
    assert condominium.status == "PENDING"
    assert condominium.failure_reason is None
    assert condominium.github_repository == "residencial"


async def test_reserved_pending_slug_blocks_equivalent_second_creation(
    api: tuple[AsyncClient, FakeGitHubGateway],
) -> None:
    client, gateway = api
    _, token = await create_user_and_token(
        client,
        email="admin@example.com",
        is_admin=True,
    )
    gateway.error = GitHubUncertainError()
    headers = {"Authorization": f"Bearer {token}"}

    first = await client.post(
        "/condominios",
        headers=headers,
        json={"nome": "Edifício São José"},
    )
    duplicate = await client.post(
        "/condominios",
        headers=headers,
        json={"nome": "Edificio Sao Jose"},
    )

    assert first.status_code == 503
    assert duplicate.status_code == 409
    assert gateway.created_names == ["edificio-sao-jose"]
    async with SessionFactory() as session:
        condominium = await session.scalar(
            select(Condominium).where(Condominium.name == "Edifício São José")
        )
    assert condominium is not None
    assert condominium.status == "PENDING"
    assert condominium.github_repository == "edificio-sao-jose"


async def test_confirmed_github_failure_marks_condominium_failed(
    api: tuple[AsyncClient, FakeGitHubGateway],
) -> None:
    client, gateway = api
    _, token = await create_user_and_token(
        client,
        email="admin@example.com",
        is_admin=True,
    )
    gateway.error = GitHubRequestRejectedError()

    response = await client.post(
        "/condominios",
        headers={"Authorization": f"Bearer {token}"},
        json={"nome": "Residencial"},
    )

    assert response.status_code == 502
    async with SessionFactory() as session:
        condominium = await session.scalar(
            select(Condominium).where(Condominium.name == "Residencial")
        )
    assert condominium is not None
    assert condominium.status == "FAILED"
    assert condominium.failure_reason == "GitHub rejeitou a operação"
    assert condominium.github_repository == "residencial"


async def test_duplicate_condominium_returns_conflict_without_second_repository(
    api: tuple[AsyncClient, FakeGitHubGateway],
) -> None:
    client, gateway = api
    _, token = await create_user_and_token(
        client,
        email="admin@example.com",
        is_admin=True,
    )
    headers = {"Authorization": f"Bearer {token}"}

    first = await client.post(
        "/condominios", headers=headers, json={"nome": "Residencial"}
    )
    duplicate = await client.post(
        "/condominios", headers=headers, json={"nome": "Residencial"}
    )

    assert first.status_code == 201
    assert duplicate.status_code == 409
    assert gateway.created_names == ["residencial"]


async def test_repository_conflict_after_github_create_marks_failed(
    api: tuple[AsyncClient, FakeGitHubGateway],
) -> None:
    client, gateway = api
    _, token = await create_user_and_token(
        client,
        email="admin@example.com",
        is_admin=True,
    )
    headers = {"Authorization": f"Bearer {token}"}
    first = await client.post(
        "/condominios",
        headers=headers,
        json={"nome": "Primeiro"},
    )
    assert first.status_code == 201
    gateway.returned_name = "primeiro"

    response = await client.post(
        "/condominios",
        headers=headers,
        json={"nome": "Segundo"},
    )

    assert response.status_code == 409
    assert gateway.created_names == ["primeiro", "segundo"]
    async with SessionFactory() as session:
        condominium = await session.scalar(
            select(Condominium).where(Condominium.name == "Segundo")
        )
    assert condominium is not None
    assert condominium.status == "FAILED"
    assert condominium.failure_reason == "Conflito ao ativar condomínio"


async def test_listing_returns_only_granted_condominiums(
    api: tuple[AsyncClient, FakeGitHubGateway],
) -> None:
    client, _ = api
    _, first_token = await create_user_and_token(
        client,
        email="first@example.com",
        is_admin=True,
    )
    _, second_token = await create_user_and_token(
        client,
        email="second@example.com",
        is_admin=True,
    )
    await client.post(
        "/condominios",
        headers={"Authorization": f"Bearer {first_token}"},
        json={"nome": "Primeiro"},
    )
    await client.post(
        "/condominios",
        headers={"Authorization": f"Bearer {second_token}"},
        json={"nome": "Segundo"},
    )

    response = await client.get(
        "/condominios",
        headers={"Authorization": f"Bearer {first_token}"},
    )

    assert response.status_code == 200
    assert [item["nome"] for item in response.json()] == ["Primeiro"]


async def test_admin_grants_service_access_and_duplicate_conflicts(
    api: tuple[AsyncClient, FakeGitHubGateway],
) -> None:
    client, _ = api
    _, token = await create_user_and_token(
        client,
        email="admin@example.com",
        is_admin=True,
    )
    service = ServiceCredential(
        name="automation",
        api_key_hash=hash_api_key("service-secret"),
        status="ACTIVE",
        created_at=datetime.now(UTC),
    )
    async with SessionFactory() as session:
        session.add(service)
        await session.commit()
        await session.refresh(service)
    headers = {"Authorization": f"Bearer {token}"}
    condominium = await client.post(
        "/condominios", headers=headers, json={"nome": "Residencial"}
    )
    condominium_id = condominium.json()["id"]
    payload = {"principalType": "SERVICE", "principalId": str(service.id)}

    granted = await client.post(
        f"/condominios/{condominium_id}/acessos",
        headers=headers,
        json=payload,
    )
    duplicate = await client.post(
        f"/condominios/{condominium_id}/acessos",
        headers=headers,
        json=payload,
    )

    assert granted.status_code == 201
    assert granted.json()["principalType"] == "SERVICE"
    assert duplicate.status_code == 409


async def test_access_grant_requires_existing_principal(
    api: tuple[AsyncClient, FakeGitHubGateway],
) -> None:
    client, _ = api
    _, token = await create_user_and_token(
        client,
        email="admin@example.com",
        is_admin=True,
    )
    headers = {"Authorization": f"Bearer {token}"}
    condominium = await client.post(
        "/condominios", headers=headers, json={"nome": "Residencial"}
    )

    response = await client.post(
        f"/condominios/{condominium.json()['id']}/acessos",
        headers=headers,
        json={
            "principalType": "USER",
            "principalId": "00000000-0000-0000-0000-000000000001",
        },
    )

    assert response.status_code == 404
