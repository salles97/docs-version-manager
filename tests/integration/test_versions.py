from httpx import ASGITransport, AsyncClient

from doc_version_manager.config import get_settings
from doc_version_manager.github.dependencies import get_github
from doc_version_manager.main import create_app
from tests.fakes import FakeGitHub


async def test_list_and_download_historical_version() -> None:
    get_settings.cache_clear()
    github = FakeGitHub()
    application = create_app()
    application.dependency_overrides[get_github] = lambda: github
    headers = {"X-Api-Key": "test-key"}
    data = {"authorName": "Ada", "authorEmail": "ada@example.com"}
    async with AsyncClient(
        transport=ASGITransport(app=application),
        base_url="http://test",
    ) as client:
        await client.post(
            "/pacotes/PAC-001/arquivos",
            files={"arquivo": ("modelo.ifc", b"one", "application/octet-stream")},
            data=data,
            headers=headers,
        )
        await client.post(
            "/pacotes/PAC-001/arquivos",
            files={"arquivo": ("modelo.ifc", b"two", "application/octet-stream")},
            data=data,
            headers=headers,
        )
        versions = (
            await client.get(
                "/pacotes/PAC-001/arquivos/modelo.ifc/versoes", headers=headers
            )
        ).json()
        assert [item["versao"] for item in versions] == ["v2", "v1"]
        meta = await client.get(
            "/pacotes/PAC-001/arquivos/modelo.ifc/versoes/v1", headers=headers
        )
        assert meta.json()["commitSha"] == versions[1]["commitSha"]
        download = await client.get(
            "/pacotes/PAC-001/arquivos/modelo.ifc/versoes/v1/download",
            headers=headers,
        )
        missing = await client.get(
            "/pacotes/PAC-001/arquivos/modelo.ifc/versoes/v9", headers=headers
        )
    assert download.content == b"one"
    assert "modelo.ifc" in download.headers["content-disposition"]
    assert missing.status_code == 404


async def test_download_returns_404_when_tag_exists_but_file_missing() -> None:
    get_settings.cache_clear()
    github = FakeGitHub()
    github.tags["PAC-001/modelo.ifc/v1"] = "commit-missing-file"
    application = create_app()
    application.dependency_overrides[get_github] = lambda: github
    async with AsyncClient(
        transport=ASGITransport(app=application),
        base_url="http://test",
    ) as client:
        response = await client.get(
            "/pacotes/PAC-001/arquivos/modelo.ifc/versoes/v1/download",
            headers={"X-Api-Key": "test-key"},
        )
    assert response.status_code == 404
    body = response.json()
    assert "error" in body
    assert body["error"]["code"]
    assert body["error"]["message"]


async def test_invalid_version_format_is_unprocessable() -> None:
    get_settings.cache_clear()
    application = create_app()
    application.dependency_overrides[get_github] = lambda: FakeGitHub()
    async with AsyncClient(
        transport=ASGITransport(app=application),
        base_url="http://test",
    ) as client:
        response = await client.get(
            "/pacotes/PAC-001/arquivos/modelo.ifc/versoes/latest",
            headers={"X-Api-Key": "test-key"},
        )
    assert response.status_code == 422
