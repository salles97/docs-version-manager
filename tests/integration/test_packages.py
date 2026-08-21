from httpx import ASGITransport, AsyncClient

from doc_version_manager.config import get_settings
from doc_version_manager.github.dependencies import get_github
from doc_version_manager.main import create_app
from tests.fakes import FakeGitHub


async def test_list_packages_and_files_after_publish() -> None:
    get_settings.cache_clear()
    github = FakeGitHub()
    application = create_app()
    application.dependency_overrides[get_github] = lambda: github
    headers = {"X-Api-Key": "test-key"}
    async with AsyncClient(
        transport=ASGITransport(app=application),
        base_url="http://test",
    ) as client:
        await client.post(
            "/packages/PAC-001/files",
            files={"file": ("modelo.ifc", b"hello", "application/octet-stream")},
            data={"authorName": "Ada", "authorEmail": "ada@example.com"},
            headers=headers,
        )
        packages = await client.get("/packages", headers=headers)
        files = await client.get("/packages/PAC-001/files", headers=headers)
        missing = await client.get("/packages/NOPE/files", headers=headers)
    assert packages.json() == [{"code": "PAC-001"}]
    assert files.json()[0]["name"] == "modelo.ifc"
    assert missing.status_code == 404


async def test_list_packages_requires_api_key() -> None:
    get_settings.cache_clear()
    application = create_app()
    application.dependency_overrides[get_github] = lambda: FakeGitHub()
    async with AsyncClient(
        transport=ASGITransport(app=application),
        base_url="http://test",
    ) as client:
        response = await client.get("/packages")
    assert response.status_code == 401


async def test_non_ascii_api_key_returns_401_json() -> None:
    get_settings.cache_clear()
    application = create_app()
    application.dependency_overrides[get_github] = lambda: FakeGitHub()
    async with AsyncClient(
        transport=ASGITransport(app=application),
        base_url="http://test",
    ) as client:
        response = await client.get(
            "/packages",
            headers={"X-Api-Key": "chave-não-ascii".encode("latin-1")},
        )
    assert response.status_code == 401
    assert response.json() == {
        "error": {"code": "unauthorized", "message": "Not authenticated"}
    }
