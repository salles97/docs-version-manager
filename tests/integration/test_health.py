import pytest
from httpx import ASGITransport, AsyncClient

from doc_version_manager.github.dependencies import get_github
from doc_version_manager.main import create_app
from tests.fakes import FakeGitHub


@pytest.fixture
def app():
    github = FakeGitHub()
    application = create_app()
    application.dependency_overrides[get_github] = lambda: github
    return application


async def test_health_returns_ok(app) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_ready_returns_ready_when_github_repo_exists(app) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.get("/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


async def test_ready_is_unavailable_when_github_repo_missing() -> None:
    github = FakeGitHub()
    github.unavailable = True
    application = create_app()
    application.dependency_overrides[get_github] = lambda: github
    async with AsyncClient(
        transport=ASGITransport(app=application),
        base_url="http://test",
    ) as client:
        response = await client.get("/ready")
    assert response.status_code == 404


async def test_unexpected_error_returns_500_without_internals() -> None:
    application = create_app()

    def boom() -> FakeGitHub:
        raise RuntimeError("secret internals")

    application.dependency_overrides[get_github] = boom
    async with AsyncClient(
        transport=ASGITransport(app=application, raise_app_exceptions=False),
        base_url="http://test",
    ) as client:
        response = await client.get("/ready")
    assert response.status_code == 500
    assert response.json() == {
        "error": {"code": "internal_error", "message": "Internal error"}
    }
    assert "secret internals" not in response.text
