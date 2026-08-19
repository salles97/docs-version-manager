from httpx import ASGITransport, AsyncClient

from doc_version_manager.config import get_settings
from doc_version_manager.github.dependencies import get_github
from doc_version_manager.main import create_app
from tests.fakes import FakeGitHub


def _app(github: FakeGitHub | None = None) -> tuple[object, FakeGitHub]:
    get_settings.cache_clear()
    fake = github or FakeGitHub()
    application = create_app()
    application.dependency_overrides[get_github] = lambda: fake
    return application, fake


async def test_publish_creates_v1_then_v2_with_author() -> None:
    application, github = _app()
    files = {"arquivo": ("modelo.ifc", b"ifc-one", "application/octet-stream")}
    data = {"authorName": "Ada", "authorEmail": "ada@example.com"}
    headers = {"X-Api-Key": "test-key"}
    async with AsyncClient(
        transport=ASGITransport(app=application),
        base_url="http://test",
    ) as client:
        first = await client.post(
            "/pacotes/pac-001/arquivos", files=files, data=data, headers=headers
        )
        second = await client.post(
            "/pacotes/pac-001/arquivos",
            files={"arquivo": ("modelo.ifc", b"ifc-two", "application/octet-stream")},
            data=data,
            headers=headers,
        )

    assert first.status_code == 201
    assert first.json()["versao"] == "v1"
    assert first.json()["pacote"] == "PAC-001"
    assert second.json()["versao"] == "v2"
    assert "PAC-001/modelo.ifc/v1" in github.tags
    assert "PAC-001/modelo.ifc/v2" in github.tags


async def test_publish_without_api_key_is_unauthorized() -> None:
    application, _ = _app()
    async with AsyncClient(
        transport=ASGITransport(app=application),
        base_url="http://test",
    ) as client:
        response = await client.post(
            "/pacotes/PAC-001/arquivos",
            files={"arquivo": ("modelo.ifc", b"x", "application/octet-stream")},
            data={"authorName": "Ada", "authorEmail": "ada@example.com"},
        )
    assert response.status_code == 401


async def test_publish_retries_taken_tag_without_extra_commit() -> None:
    github = FakeGitHub()
    github.fail_create_tag_once = 1
    application, github = _app(github)
    async with AsyncClient(
        transport=ASGITransport(app=application),
        base_url="http://test",
    ) as client:
        response = await client.post(
            "/pacotes/PAC-001/arquivos",
            files={"arquivo": ("modelo.ifc", b"ifc-one", "application/octet-stream")},
            data={"authorName": "Ada", "authorEmail": "ada@example.com"},
            headers={"X-Api-Key": "test-key"},
        )

    assert response.status_code == 201
    assert response.json()["versao"] == "v2"
    assert github.commits == 1
    assert github.tags["PAC-001/modelo.ifc/v1"] == "other-sha"
    assert github.tags["PAC-001/modelo.ifc/v2"] == "commit-1"


async def test_publish_retries_put_file_conflict_and_succeeds() -> None:
    github = FakeGitHub()
    github.fail_put_with_conflict = 1
    application, github = _app(github)
    async with AsyncClient(
        transport=ASGITransport(app=application),
        base_url="http://test",
    ) as client:
        response = await client.post(
            "/pacotes/PAC-001/arquivos",
            files={"arquivo": ("modelo.ifc", b"ifc-one", "application/octet-stream")},
            data={"authorName": "Ada", "authorEmail": "ada@example.com"},
            headers={"X-Api-Key": "test-key"},
        )

    assert response.status_code == 201
    assert response.json()["versao"] == "v1"
    assert github.commits == 1
    assert github.tags == {"PAC-001/modelo.ifc/v1": "commit-1"}


async def test_publish_rejects_disallowed_extension() -> None:
    application, _ = _app()
    async with AsyncClient(
        transport=ASGITransport(app=application),
        base_url="http://test",
    ) as client:
        response = await client.post(
            "/pacotes/PAC-001/arquivos",
            files={"arquivo": ("malware.exe", b"x", "application/octet-stream")},
            data={"authorName": "Ada", "authorEmail": "ada@example.com"},
            headers={"X-Api-Key": "test-key"},
        )
    assert response.status_code == 422
