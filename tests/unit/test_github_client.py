from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import httpx
import jwt
import pytest
import respx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from doc_version_manager.config import Settings
from doc_version_manager.github.client import GitHubClient
from doc_version_manager.github.errors import (
    GitHubConfigurationError,
    GitHubConflictError,
    GitHubNotFoundError,
    GitHubRequestRejectedError,
    GitHubUncertainError,
)

TOKEN_URL = "https://api.github.com/app/installations/9/access_tokens"
REPO_URL = "https://api.github.com/repos/acme/docs"


def token_response(token: str = "installation-token") -> httpx.Response:
    expires_at = datetime.now(UTC) + timedelta(hours=1)
    return httpx.Response(
        201,
        json={"token": token, "expires_at": expires_at.isoformat()},
    )


def test_github_error_contracts() -> None:
    assert vars(GitHubConfigurationError()) == {
        "status_code": 502,
        "code": "github_configuration_error",
            "message": "GitHub configuration failed",
    }
    assert vars(GitHubNotFoundError()) == {
        "status_code": 404,
        "code": "github_not_found",
            "message": "Resource not found on GitHub",
    }
    assert vars(GitHubConflictError()) == {
        "status_code": 409,
        "code": "github_conflict",
            "message": "Conflict updating GitHub",
    }
    assert vars(GitHubUncertainError()) == {
        "status_code": 503,
        "code": "github_result_unknown",
            "message": "GitHub operation result is uncertain",
    }
    assert vars(GitHubRequestRejectedError()) == {
        "status_code": 502,
        "code": "github_request_rejected",
            "message": "GitHub rejected the operation",
    }


@respx.mock
async def test_exchanges_app_jwt_and_caches_installation_token() -> None:
    token = respx.post(TOKEN_URL).mock(return_value=token_response())
    get_repo = respx.get(REPO_URL).mock(return_value=httpx.Response(200, json={}))
    client = GitHubClient.for_test(
        organization="acme",
        installation_id="9",
        app_jwt="app-jwt",
    )

    await client.get_repository("acme/docs")
    await client.get_repository("acme/docs")

    assert token.call_count == 1
    token_request = token.calls.last.request
    assert token_request.headers["Authorization"] == "Bearer app-jwt"
    assert token_request.headers["Accept"] == "application/vnd.github+json"
    assert token_request.headers["X-GitHub-Api-Version"] == "2022-11-28"
    assert all(
        call.request.headers["Authorization"] == "Bearer installation-token"
        for call in get_repo.calls
    )


@respx.mock
async def test_does_not_cache_token_without_expiration() -> None:
    token = respx.post(TOKEN_URL).mock(
        side_effect=[
            httpx.Response(201, json={"token": "token-one"}),
            httpx.Response(201, json={"token": "token-two"}),
        ]
    )
    respx.get(REPO_URL).mock(return_value=httpx.Response(200, json={}))
    client = GitHubClient.for_test("acme", "9", "app-jwt")

    await client.get_repository("acme/docs")
    await client.get_repository("acme/docs")

    assert token.call_count == 2


@respx.mock
async def test_builds_ten_minute_rs256_app_jwt() -> None:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    token = respx.post(TOKEN_URL).mock(return_value=token_response())
    respx.get(REPO_URL).mock(return_value=httpx.Response(200, json={}))
    client = GitHubClient(
        Settings(
            github_org="acme",
            github_app_id="123",
            github_installation_id="9",
            github_private_key=private_pem,
        )
    )

    await client.get_repository("acme/docs")

    app_jwt = token.calls.last.request.headers["Authorization"].removeprefix(
        "Bearer "
    )
    payload = jwt.decode(
        app_jwt,
        private_key.public_key(),
        algorithms=["RS256"],
        issuer="123",
    )
    assert payload["exp"] - payload["iat"] == 600


@respx.mock
async def test_put_file_omits_sha_for_new_file() -> None:
    respx.post(TOKEN_URL).mock(return_value=token_response())
    contents_url = "https://api.github.com/repos/acme/repo/contents/docs/a.txt"
    lookup = respx.get(contents_url).mock(return_value=httpx.Response(404))
    put = respx.put(contents_url).mock(
        return_value=httpx.Response(
            201,
            json={
                "commit": {"sha": "commit-new"},
                "content": {"sha": "content-new"},
            },
        )
    )
    client = GitHubClient.for_test("acme", "9", "app-jwt")

    result = await client.put_file(
        "acme/repo",
        "docs/a.txt",
        b"hello",
        "create document",
        author_name="Ada",
        author_email="ada@example.com",
    )

    assert lookup.called
    assert put.calls.last.request.content == (
        b'{"message":"create document","content":"aGVsbG8=",'
        b'"author":{"name":"Ada","email":"ada@example.com"},'
        b'"committer":{"name":"Ada","email":"ada@example.com"}}'
    )
    assert result.commit_sha == "commit-new"
    assert result.content_sha == "content-new"


@respx.mock
async def test_put_file_includes_sha_for_existing_file() -> None:
    respx.post(TOKEN_URL).mock(return_value=token_response())
    contents_url = "https://api.github.com/repos/acme/repo/contents/docs/a.txt"
    respx.get(contents_url).mock(
        return_value=httpx.Response(200, json={"sha": "old-content"})
    )
    put = respx.put(contents_url).mock(
        return_value=httpx.Response(
            200,
            json={
                "commit": {"sha": "commit-updated"},
                "content": {"sha": "content-updated"},
            },
        )
    )
    client = GitHubClient.for_test("acme", "9", "app-jwt")

    result = await client.put_file(
        "acme/repo",
        "docs/a.txt",
        b"updated",
        "update document",
        author_name="Ada",
        author_email="ada@example.com",
    )

    assert put.calls.last.request.content == (
        b'{"message":"update document","content":"dXBkYXRlZA==",'
        b'"author":{"name":"Ada","email":"ada@example.com"},'
        b'"committer":{"name":"Ada","email":"ada@example.com"},'
        b'"sha":"old-content"}'
    )
    assert result.commit_sha == "commit-updated"


@respx.mock
async def test_get_file_downloads_raw_content_at_ref() -> None:
    respx.post(TOKEN_URL).mock(return_value=token_response())
    download = respx.get(
        "https://api.github.com/repos/acme/repo/contents/docs/a.txt",
        params={"ref": "commit-sha"},
    ).mock(return_value=httpx.Response(200, content=b"raw bytes"))
    client = GitHubClient.for_test("acme", "9", "app-jwt")

    content = await client.get_file(
        "acme/repo",
        "docs/a.txt",
        "commit-sha",
    )

    assert content == b"raw bytes"
    assert download.calls.last.request.headers["Accept"] == (
        "application/vnd.github.raw+json"
    )


class ChunkStream(httpx.AsyncByteStream):
    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield b"first"
        yield b"-second"


@respx.mock
async def test_stream_file_yields_raw_chunks_at_ref() -> None:
    respx.post(TOKEN_URL).mock(return_value=token_response())
    download = respx.get(
        "https://api.github.com/repos/acme/repo/contents/docs/a.txt",
        params={"ref": "commit-sha"},
    ).mock(return_value=httpx.Response(200, stream=ChunkStream()))
    client = GitHubClient.for_test("acme", "9", "app-jwt")

    body = await client.stream_file(
        "acme/repo",
        "docs/a.txt",
        "commit-sha",
    )
    chunks = [chunk async for chunk in body]

    assert chunks == [b"first", b"-second"]
    assert download.calls.last.request.headers["Accept"] == (
        "application/vnd.github.raw+json"
    )


class ExplodingStream(httpx.AsyncByteStream):
    async def __aiter__(self) -> AsyncIterator[bytes]:
        raise AssertionError("should not iterate body on 404")
        if False:
            yield b""


@respx.mock
async def test_stream_file_404_raises_without_iterating_chunks() -> None:
    respx.post(TOKEN_URL).mock(return_value=token_response())
    respx.get(
        "https://api.github.com/repos/acme/repo/contents/docs/a.txt",
        params={"ref": "commit-sha"},
    ).mock(return_value=httpx.Response(404, stream=ExplodingStream()))
    client = GitHubClient.for_test("acme", "9", "app-jwt")

    with pytest.raises(GitHubNotFoundError):
        await client.stream_file("acme/repo", "docs/a.txt", "commit-sha")


@respx.mock
async def test_list_directory_returns_entries_and_empty_on_404() -> None:
    respx.post(TOKEN_URL).mock(return_value=token_response())
    respx.get("https://api.github.com/repos/acme/docs/contents/").mock(
        return_value=httpx.Response(
            200,
            json=[
                {"name": "PAC-001", "path": "PAC-001", "type": "dir", "size": 0},
                {"name": "README.md", "path": "README.md", "type": "file", "size": 12},
            ],
        )
    )
    respx.get("https://api.github.com/repos/acme/docs/contents/missing").mock(
        return_value=httpx.Response(404)
    )
    client = GitHubClient.for_test("acme", "9", "app-jwt")

    entries = await client.list_directory("acme/docs", "")
    assert [item.name for item in entries if item.type == "dir"] == ["PAC-001"]
    assert await client.list_directory("acme/docs", "missing") == []


@respx.mock
async def test_create_tag_and_list_matching_tags() -> None:
    respx.post(TOKEN_URL).mock(return_value=token_response())
    create = respx.post("https://api.github.com/repos/acme/docs/git/refs").mock(
        return_value=httpx.Response(201, json={})
    )
    respx.get(
        "https://api.github.com/repos/acme/docs/git/matching-refs/tags/PAC-001/modelo.ifc/"
    ).mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "ref": "refs/tags/PAC-001/modelo.ifc/v1",
                    "object": {"sha": "aaa", "type": "commit"},
                },
                {
                    "ref": "refs/tags/PAC-001/modelo.ifc/v2",
                    "object": {"sha": "bbb", "type": "commit"},
                },
            ],
        )
    )
    client = GitHubClient.for_test("acme", "9", "app-jwt")

    await client.create_tag("acme/docs", "PAC-001/modelo.ifc/v1", "aaa")
    tags = await client.list_matching_tags("acme/docs", "PAC-001/modelo.ifc/")

    assert create.calls.last.request.content == (
        b'{"ref":"refs/tags/PAC-001/modelo.ifc/v1","sha":"aaa"}'
    )
    assert [tag.name for tag in tags] == [
        "PAC-001/modelo.ifc/v1",
        "PAC-001/modelo.ifc/v2",
    ]
    assert tags[1].commit_sha == "bbb"


@pytest.mark.parametrize(
    ("status_code", "error_type"),
    [
        (401, GitHubConfigurationError),
        (403, GitHubConfigurationError),
        (404, GitHubNotFoundError),
        (409, GitHubConflictError),
        (422, GitHubRequestRejectedError),
        (500, GitHubUncertainError),
    ],
)
@respx.mock
async def test_classifies_github_http_errors(
    status_code: int,
    error_type: type[Exception],
) -> None:
    respx.post(TOKEN_URL).mock(return_value=token_response())
    respx.get(REPO_URL).mock(return_value=httpx.Response(status_code))
    client = GitHubClient.for_test("acme", "9", "app-jwt")

    with pytest.raises(error_type):
        await client.get_repository("acme/docs")


@pytest.mark.parametrize(
    "transport_error",
    [
        httpx.ReadTimeout("timed out"),
        httpx.ConnectError("disconnected"),
    ],
)
@respx.mock
async def test_timeout_and_disconnect_have_uncertain_result(
    transport_error: httpx.RequestError,
) -> None:
    respx.post(TOKEN_URL).mock(return_value=token_response())
    respx.get(REPO_URL).mock(side_effect=transport_error)
    client = GitHubClient.for_test("acme", "9", "app-jwt")

    with pytest.raises(GitHubUncertainError):
        await client.get_repository("acme/docs")


async def test_missing_private_key_raises_configuration_error() -> None:
    client = GitHubClient(
        Settings(
            github_org="acme",
            github_app_id="123",
            github_installation_id="9",
            github_private_key="",
        )
    )

    with pytest.raises(GitHubConfigurationError):
        await client.get_repository("acme/docs")


async def test_invalid_private_key_raises_configuration_error() -> None:
    client = GitHubClient(
        Settings(
            github_org="acme",
            github_app_id="123",
            github_installation_id="9",
            github_private_key="not-a-valid-pem-key",
        )
    )

    with pytest.raises(GitHubConfigurationError):
        await client.get_repository("acme/docs")
