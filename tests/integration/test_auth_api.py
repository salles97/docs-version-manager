import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated

import pytest
from fastapi import Depends
from httpx import ASGITransport, AsyncClient
from pwdlib import PasswordHash
from sqlalchemy import delete, select

from doc_version_manager.auth.dependencies import (
    get_current_identity,
    require_condominium_access,
)
from doc_version_manager.auth.models import ServiceCredential, User
from doc_version_manager.auth.schemas import Identity
from doc_version_manager.auth.service import hash_api_key
from doc_version_manager.condominiums.models import (
    AccessGrant,
    Condominium,
    PrincipalType,
)
from doc_version_manager.database import SessionFactory
from doc_version_manager.errors import AppError
from doc_version_manager.main import create_app

password_hash = PasswordHash.recommended()


@pytest.fixture(autouse=True)
async def clean_auth_data() -> AsyncIterator[None]:
    async with SessionFactory() as session:
        await session.execute(delete(AccessGrant))
        await session.execute(delete(ServiceCredential))
        await session.execute(delete(User))
        await session.execute(delete(Condominium))
        await session.commit()
    yield


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    app = create_app()

    async def identity_endpoint(
        identity: Annotated[Identity, Depends(get_current_identity)],
    ) -> dict[str, str]:
        return {
            "id": str(identity.id),
            "kind": identity.kind.value,
            "label": identity.label,
        }

    app.get("/test/identity")(identity_endpoint)
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as test_client:
        yield test_client


async def create_user(
    *,
    email: str = "user@example.com",
    password: str = "correct-password",
    is_admin: bool = False,
    status: str = "ACTIVE",
) -> User:
    user = User(
        email=email,
        password_hash=password_hash.hash(password),
        is_admin=is_admin,
        status=status,
        created_at=datetime.now(UTC),
    )
    async with SessionFactory() as session:
        session.add(user)
        await session.commit()
        await session.refresh(user)
    return user


async def test_login_returns_bearer_token_for_valid_password(
    client: AsyncClient,
) -> None:
    await create_user()

    response = await client.post(
        "/auth/token",
        json={"email": "user@example.com", "password": "correct-password"},
    )

    assert response.status_code == 200
    assert response.json()["token_type"] == "bearer"
    assert response.json()["expires_in"] == 3600
    assert response.json()["access_token"].count(".") == 2


async def test_login_rejects_invalid_password(client: AsyncClient) -> None:
    await create_user()

    response = await client.post(
        "/auth/token",
        json={"email": "user@example.com", "password": "wrong-password"},
    )

    assert response.status_code == 401
    assert response.json() == {
        "error": {
            "code": "invalid_credentials",
            "message": "Credenciais inválidas",
        }
    }


async def test_inactive_user_cannot_log_in(client: AsyncClient) -> None:
    await create_user(status="INACTIVE")

    response = await client.post(
        "/auth/token",
        json={"email": "user@example.com", "password": "correct-password"},
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


async def test_login_always_performs_one_argon2_verification(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await create_user(email="inactive@example.com", status="INACTIVE")
    observed_hashes: list[str] = []
    real_verify = PasswordHash.verify

    def observe_verify(
        self: PasswordHash,
        password: str | bytes,
        encoded: str | bytes,
    ) -> bool:
        observed_hashes.append(str(encoded))
        return real_verify(self, password, encoded)

    monkeypatch.setattr(PasswordHash, "verify", observe_verify)

    missing = await client.post(
        "/auth/token",
        json={"email": "missing@example.com", "password": "password"},
    )
    inactive = await client.post(
        "/auth/token",
        json={"email": "inactive@example.com", "password": "password"},
    )

    assert missing.status_code == inactive.status_code == 401
    assert missing.json() == inactive.json()
    assert len(observed_hashes) == 2
    assert observed_hashes[0] == observed_hashes[1]


async def test_service_api_key_resolves_service_identity(
    client: AsyncClient,
) -> None:
    service = ServiceCredential(
        name="service-a",
        api_key_hash=hash_api_key("service-secret"),
        status="ACTIVE",
        created_at=datetime.now(UTC),
    )
    async with SessionFactory() as session:
        session.add(service)
        await session.commit()
        await session.refresh(service)

    response = await client.get(
        "/test/identity",
        headers={"X-API-Key": "service-secret"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "id": str(service.id),
        "kind": "SERVICE",
        "label": "service-a",
    }


async def test_invalid_api_key_returns_401(client: AsyncClient) -> None:
    response = await client.get(
        "/test/identity",
        headers={"X-API-Key": "invalid-secret"},
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


async def test_invalid_bearer_returns_401(client: AsyncClient) -> None:
    response = await client.get(
        "/test/identity",
        headers={"Authorization": "Bearer invalid-token"},
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


async def test_inactive_service_credential_returns_401(
    client: AsyncClient,
) -> None:
    async with SessionFactory() as session:
        session.add(
            ServiceCredential(
                name="inactive-service",
                api_key_hash=hash_api_key("inactive-secret"),
                status="INACTIVE",
                created_at=datetime.now(UTC),
            )
        )
        await session.commit()

    response = await client.get(
        "/test/identity",
        headers={"X-API-Key": "inactive-secret"},
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


async def test_bearer_and_api_key_together_are_ambiguous(
    client: AsyncClient,
) -> None:
    response = await client.get(
        "/test/identity",
        headers={
            "Authorization": "Bearer invalid-token",
            "X-API-Key": "invalid-secret",
        },
    )

    assert response.status_code == 401
    assert response.json() == {
        "error": {
            "code": "ambiguous_credentials",
            "message": "Credenciais ambíguas",
        }
    }


async def test_admin_can_create_user_without_storing_plaintext(
    client: AsyncClient,
) -> None:
    await create_user(
        email="admin@example.com",
        password="admin-password",
        is_admin=True,
    )
    login = await client.post(
        "/auth/token",
        json={"email": "admin@example.com", "password": "admin-password"},
    )

    response = await client.post(
        "/auth/users",
        headers={"Authorization": f"Bearer {login.json()['access_token']}"},
        json={"email": "created@example.com", "password": "initial-password"},
    )

    assert response.status_code == 201
    async with SessionFactory() as session:
        created = await session.scalar(
            select(User).where(User.email == "created@example.com")
        )
    assert created is not None
    assert created.password_hash != "initial-password"
    assert password_hash.verify("initial-password", created.password_hash)


async def test_non_admin_cannot_create_user(client: AsyncClient) -> None:
    await create_user()
    login = await client.post(
        "/auth/token",
        json={"email": "user@example.com", "password": "correct-password"},
    )

    response = await client.post(
        "/auth/users",
        headers={"Authorization": f"Bearer {login.json()['access_token']}"},
        json={"email": "created@example.com", "password": "initial-password"},
    )

    assert response.status_code == 403
    assert response.json() == {
        "error": {"code": "forbidden", "message": "Acesso negado"}
    }


async def test_duplicate_user_returns_conflict(client: AsyncClient) -> None:
    await create_user(
        email="admin@example.com",
        password="admin-password",
        is_admin=True,
    )
    await create_user(email="duplicate@example.com")
    login = await client.post(
        "/auth/token",
        json={"email": "admin@example.com", "password": "admin-password"},
    )

    response = await client.post(
        "/auth/users",
        headers={"Authorization": f"Bearer {login.json()['access_token']}"},
        json={"email": "duplicate@example.com", "password": "initial-password"},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "conflict"


async def test_missing_access_grant_returns_forbidden() -> None:
    user = await create_user()
    condominium = Condominium(
        name="Condominium",
        github_owner="owner",
        github_repository="repository",
        status="ACTIVE",
        created_at=datetime.now(UTC),
    )
    async with SessionFactory() as session:
        session.add(condominium)
        await session.commit()
        await session.refresh(condominium)
        identity = Identity(user.id, PrincipalType.USER, user.email)

        with pytest.raises(AppError) as caught:
            await require_condominium_access(condominium.id, identity, session)

    assert caught.value.status_code == 403
    assert caught.value.code == "forbidden"


async def test_existing_access_grant_returns_identity() -> None:
    user = await create_user()
    condominium = Condominium(
        name="Condominium",
        github_owner="owner",
        github_repository="repository",
        status="ACTIVE",
        created_at=datetime.now(UTC),
    )
    async with SessionFactory() as session:
        session.add(condominium)
        await session.flush()
        session.add(
            AccessGrant(
                principal_type=PrincipalType.USER,
                principal_id=user.id,
                condominium_id=condominium.id,
            )
        )
        await session.commit()
        identity = Identity(user.id, PrincipalType.USER, user.email)

        result = await require_condominium_access(
            condominium.id,
            identity,
            session,
        )

    assert result == identity


async def test_validation_errors_use_stable_envelope(
    client: AsyncClient,
) -> None:
    response = await client.post("/auth/token", json={})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


async def run_bootstrap(*arguments: str) -> tuple[int, str]:
    process = await asyncio.to_thread(
        subprocess.run,
        [
            sys.executable,
            "-m",
            "doc_version_manager.auth.bootstrap",
            *arguments,
        ],
        env=os.environ.copy(),
        capture_output=True,
        text=True,
        check=False,
    )
    return process.returncode, process.stdout + process.stderr


async def test_bootstrap_creates_admin_and_rejects_duplicate() -> None:
    first_code, first_output = await run_bootstrap(
        "create-admin",
        "--email",
        "bootstrap-admin@example.com",
        "--password",
        "bootstrap-password",
    )
    duplicate_code, duplicate_output = await run_bootstrap(
        "create-admin",
        "--email",
        "bootstrap-admin@example.com",
        "--password",
        "another-password",
    )

    assert first_code == 0
    assert duplicate_code != 0
    assert "bootstrap-password" not in first_output
    assert "another-password" not in duplicate_output
    async with SessionFactory() as session:
        admin = await session.scalar(
            select(User).where(
                User.email == "bootstrap-admin@example.com"
            )
        )
    assert admin is not None
    assert admin.is_admin is True
    assert password_hash.verify("bootstrap-password", admin.password_hash)


async def test_bootstrap_creates_distinct_services_without_printing_keys() -> None:
    code_a, output_a = await run_bootstrap(
        "create-service",
        "--name",
        "service-a",
        "--api-key",
        "service-a-secret",
    )
    code_b, output_b = await run_bootstrap(
        "create-service",
        "--name",
        "service-b",
        "--api-key",
        "service-b-secret",
    )
    duplicate_code, duplicate_output = await run_bootstrap(
        "create-service",
        "--name",
        "service-a",
        "--api-key",
        "third-secret",
    )

    assert code_a == code_b == 0
    assert duplicate_code != 0
    assert "service-a-secret" not in output_a
    assert "service-b-secret" not in output_b
    assert "third-secret" not in duplicate_output
    async with SessionFactory() as session:
        services = (
            await session.scalars(
                select(ServiceCredential).order_by(ServiceCredential.name)
            )
        ).all()
    assert [service.name for service in services] == [
        "service-a",
        "service-b",
    ]
    assert [service.api_key_hash for service in services] == [
        hash_api_key("service-a-secret"),
        hash_api_key("service-b-secret"),
    ]
