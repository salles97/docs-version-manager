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
        "message": "Falha de configuração do GitHub",
    }
    assert vars(GitHubNotFoundError()) == {
        "status_code": 404,
        "code": "github_not_found",
        "message": "Recurso não encontrado no GitHub",
    }
    assert vars(GitHubConflictError()) == {
        "status_code": 409,
        "code": "github_conflict",
        "message": "Conflito ao atualizar o GitHub",
    }
    assert vars(GitHubUncertainError()) == {
        "status_code": 503,
        "code": "github_result_unknown",
        "message": "Resultado da operação no GitHub é incerto",
    }
    assert vars(GitHubRequestRejectedError()) == {
        "status_code": 502,
        "code": "github_request_rejected",
        "message": "GitHub rejeitou a operação",
    }


@respx.mock
async def test_exchanges_app_jwt_and_caches_installation_token() -> None:
    token = respx.post(TOKEN_URL).mock(return_value=token_response())
    create = respx.post("https://api.github.com/orgs/acme/repos").mock(
        side_effect=[
            httpx.Response(201, json={"name": "one", "full_name": "acme/one"}),
            httpx.Response(201, json={"name": "two", "full_name": "acme/two"}),
        ]
    )
    client = GitHubClient.for_test(
        organization="acme",
        installation_id="9",
        app_jwt="app-jwt",
    )

    await client.create_private_repository("one")
    await client.create_private_repository("two")

    assert token.call_count == 1
    token_request = token.calls.last.request
    assert token_request.headers["Authorization"] == "Bearer app-jwt"
    assert token_request.headers["Accept"] == "application/vnd.github+json"
    assert token_request.headers["X-GitHub-Api-Version"] == "2022-11-28"
    assert all(
        call.request.headers["Authorization"] == "Bearer installation-token"
        for call in create.calls
    )


@respx.mock
async def test_does_not_cache_token_without_expiration() -> None:
    token = respx.post(TOKEN_URL).mock(
        side_effect=[
            httpx.Response(201, json={"token": "token-one"}),
            httpx.Response(201, json={"token": "token-two"}),
        ]
    )
    respx.post("https://api.github.com/orgs/acme/repos").mock(
        side_effect=[
            httpx.Response(201, json={"name": "one", "full_name": "acme/one"}),
            httpx.Response(201, json={"name": "two", "full_name": "acme/two"}),
        ]
    )
    client = GitHubClient.for_test("acme", "9", "app-jwt")

    await client.create_private_repository("one")
    await client.create_private_repository("two")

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
    respx.post("https://api.github.com/orgs/acme/repos").mock(
        return_value=httpx.Response(
            201,
            json={"name": "condo-a", "full_name": "acme/condo-a"},
        )
    )
    client = GitHubClient(
        Settings(
            github_org="acme",
            github_app_id="123",
            github_installation_id="9",
            github_private_key=private_pem,
        )
    )

    await client.create_private_repository("condo-a")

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
async def test_create_repository_is_private() -> None:
    respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(201, json={"token": "installation-token"})
    )
    create = respx.post("https://api.github.com/orgs/acme/repos").mock(
        return_value=httpx.Response(
            201,
            json={"name": "condo-a", "full_name": "acme/condo-a"},
        )
    )
    client = GitHubClient.for_test(
        organization="acme",
        installation_id="9",
        app_jwt="app-jwt",
    )

    repository = await client.create_private_repository("condo-a")

    assert repository.full_name == "acme/condo-a"
    assert create.calls.last.request.content == (
        b'{"name":"condo-a","private":true,"auto_init":true}'
    )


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
    )

    assert lookup.called
    assert put.calls.last.request.content == (
        b'{"message":"create document","content":"aGVsbG8="}'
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
    )

    assert put.calls.last.request.content == (
        b'{"message":"update document","content":"dXBkYXRlZA==","sha":"old-content"}'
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

    chunks = [
        chunk
        async for chunk in client.stream_file(
            "acme/repo",
            "docs/a.txt",
            "commit-sha",
        )
    ]

    assert chunks == [b"first", b"-second"]
    assert download.calls.last.request.headers["Accept"] == (
        "application/vnd.github.raw+json"
    )


@respx.mock
async def test_finds_first_commit_with_exact_idempotency_trailer_line() -> None:
    respx.post(TOKEN_URL).mock(return_value=token_response())
    commits = respx.get(
        "https://api.github.com/repos/acme/repo/commits",
        params={"per_page": "100"},
    ).mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "sha": "partial",
                    "commit": {
                        "message": "Update\n\nX-Idempotency-Key: operation-1"
                    },
                },
                {
                    "sha": "first-exact",
                    "commit": {
                        "message": "Update\n\nIdempotency-Key: operation-1"
                    },
                },
                {
                    "sha": "second-exact",
                    "commit": {
                        "message": "Update\nIdempotency-Key: operation-1"
                    },
                },
            ],
        )
    )
    client = GitHubClient.for_test("acme", "9", "app-jwt")

    result = await client.find_commit_by_idempotency(
        "acme/repo",
        "operation-1",
    )

    assert result == "first-exact"
    assert commits.called


@respx.mock
async def test_returns_none_without_exact_idempotency_trailer_line() -> None:
    respx.post(TOKEN_URL).mock(return_value=token_response())
    respx.get(
        "https://api.github.com/repos/acme/repo/commits",
        params={"per_page": "100"},
    ).mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "sha": "partial",
                    "commit": {
                        "message": "Idempotency-Key: operation-10"
                    },
                }
            ],
        )
    )
    client = GitHubClient.for_test("acme", "9", "app-jwt")

    result = await client.find_commit_by_idempotency(
        "acme/repo",
        "operation-1",
    )

    assert result is None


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
    respx.post("https://api.github.com/orgs/acme/repos").mock(
        return_value=httpx.Response(status_code)
    )
    client = GitHubClient.for_test("acme", "9", "app-jwt")

    with pytest.raises(error_type):
        await client.create_private_repository("condo-a")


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
    respx.post("https://api.github.com/orgs/acme/repos").mock(
        side_effect=transport_error
    )
    client = GitHubClient.for_test("acme", "9", "app-jwt")

    with pytest.raises(GitHubUncertainError):
        await client.create_private_repository("condo-a")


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
        await client.create_private_repository("condo-a")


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
        await client.create_private_repository("condo-a")
