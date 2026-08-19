import base64
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import httpx
import jwt

from doc_version_manager.config import Settings
from doc_version_manager.github.errors import (
    GitHubConfigurationError,
    GitHubConflictError,
    GitHubNotFoundError,
    GitHubRequestRejectedError,
    GitHubUncertainError,
)
from doc_version_manager.github.models import CommitResult, GitHubEntry, GitHubTag

JSON_HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}
RAW_ACCEPT = "application/vnd.github.raw+json"
TOKEN_EXPIRY_MARGIN = timedelta(seconds=60)


class GitHubClient:
    def __init__(self, settings: Settings) -> None:
        self._api_url = settings.github_api_url.rstrip("/")
        self._organization = settings.github_org
        self._app_id = settings.github_app_id
        self._installation_id = settings.github_installation_id
        self._private_key = settings.github_private_key.get_secret_value()
        self._app_jwt_override: str | None = None
        self._installation_token: str | None = None
        self._installation_token_expires_at = datetime.min.replace(tzinfo=UTC)

    @classmethod
    def for_test(
        cls,
        organization: str,
        installation_id: str,
        app_jwt: str,
    ) -> "GitHubClient":
        client = cls(
            Settings(
                github_org=organization,
                github_installation_id=installation_id,
            )
        )
        client._app_jwt_override = app_jwt
        return client

    async def get_repository(self, repository: str) -> None:
        await self._request("GET", f"/repos/{repository}")

    async def list_directory(
        self,
        repository: str,
        path: str,
    ) -> list[GitHubEntry]:
        response = await self._request(
            "GET",
            f"/repos/{repository}/contents/{path}",
            allow_not_found=True,
        )
        if response is None:
            return []
        data = response.json()
        if isinstance(data, dict):
            return []
        return [GitHubEntry.model_validate(item) for item in data]

    async def put_file(
        self,
        repository: str,
        path: str,
        content: bytes,
        message: str,
        *,
        author_name: str,
        author_email: str,
    ) -> CommitResult:
        endpoint = f"/repos/{repository}/contents/{path}"
        current = await self._request("GET", endpoint, allow_not_found=True)
        author = {"name": author_name, "email": author_email}
        payload: dict[str, object] = {
            "message": message,
            "content": base64.b64encode(content).decode("ascii"),
            "author": author,
            "committer": author,
        }
        if current is not None:
            current_data = cast(dict[str, Any], current.json())
            payload["sha"] = str(current_data["sha"])

        response = await self._request("PUT", endpoint, json=payload)
        assert response is not None
        data = cast(dict[str, Any], response.json())
        commit = cast(dict[str, Any], data["commit"])
        stored_content = cast(dict[str, Any], data["content"])
        return CommitResult(
            commit_sha=str(commit["sha"]),
            content_sha=str(stored_content["sha"]),
        )

    async def get_file(self, repository: str, path: str, ref: str) -> bytes:
        response = await self._request(
            "GET",
            f"/repos/{repository}/contents/{path}",
            params={"ref": ref},
            accept=RAW_ACCEPT,
        )
        assert response is not None
        return response.content

    async def stream_file(
        self,
        repository: str,
        path: str,
        ref: str,
    ) -> AsyncIterator[bytes]:
        token = await self._get_installation_token()
        headers = self._headers(token, accept=RAW_ACCEPT)
        client = httpx.AsyncClient(base_url=self._api_url)
        try:
            request = client.build_request(
                "GET",
                f"/repos/{repository}/contents/{path}",
                params={"ref": ref},
                headers=headers,
            )
            response = await client.send(request, stream=True)
        except httpx.RequestError as exc:
            await client.aclose()
            raise GitHubUncertainError from exc

        try:
            self._raise_for_status(response)
        except Exception:
            await response.aclose()
            await client.aclose()
            raise

        async def chunks() -> AsyncIterator[bytes]:
            try:
                async for chunk in response.aiter_bytes():
                    yield chunk
            except httpx.RequestError as exc:
                raise GitHubUncertainError from exc
            finally:
                await response.aclose()
                await client.aclose()

        return chunks()

    async def create_tag(
        self,
        repository: str,
        tag: str,
        commit_sha: str,
    ) -> None:
        await self._request(
            "POST",
            f"/repos/{repository}/git/refs",
            json={"ref": f"refs/tags/{tag}", "sha": commit_sha},
        )

    async def list_matching_tags(
        self,
        repository: str,
        prefix: str,
    ) -> list[GitHubTag]:
        response = await self._request(
            "GET",
            f"/repos/{repository}/git/matching-refs/tags/{prefix}",
        )
        assert response is not None
        items = cast(list[dict[str, Any]], response.json())
        tags: list[GitHubTag] = []
        for item in items:
            obj = cast(dict[str, Any], item["object"])
            tags.append(
                GitHubTag(
                    name=str(item["ref"]).removeprefix("refs/tags/"),
                    commit_sha=str(obj["sha"]),
                )
            )
        return tags

    def _build_app_jwt(self) -> str:
        if self._app_jwt_override is not None:
            return self._app_jwt_override
        if not self._private_key.strip():
            raise GitHubConfigurationError
        now = datetime.now(UTC)
        try:
            return jwt.encode(
                {
                    "iat": now,
                    "exp": now + timedelta(minutes=10),
                    "iss": self._app_id,
                },
                self._private_key,
                algorithm="RS256",
            )
        except jwt.InvalidKeyError as exc:
            raise GitHubConfigurationError from exc

    async def _get_installation_token(self) -> str:
        now = datetime.now(UTC)
        if (
            self._installation_token is not None
            and now < self._installation_token_expires_at - TOKEN_EXPIRY_MARGIN
        ):
            return self._installation_token

        headers = self._headers(self._build_app_jwt())
        try:
            async with httpx.AsyncClient(base_url=self._api_url) as client:
                response = await client.post(
                    f"/app/installations/{self._installation_id}/access_tokens",
                    headers=headers,
                )
        except httpx.RequestError as exc:
            raise GitHubUncertainError from exc
        self._raise_for_status(response)

        data = cast(dict[str, Any], response.json())
        self._installation_token = str(data["token"])
        expires_at = data.get("expires_at")
        self._installation_token_expires_at = (
            self._parse_github_datetime(str(expires_at))
            if expires_at is not None
            else now
        )
        return self._installation_token

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        json: dict[str, object] | None = None,
        accept: str = JSON_HEADERS["Accept"],
        allow_not_found: bool = False,
    ) -> httpx.Response | None:
        token = await self._get_installation_token()
        try:
            async with httpx.AsyncClient(base_url=self._api_url) as client:
                response = await client.request(
                    method,
                    path,
                    params=params,
                    json=json,
                    headers=self._headers(token, accept=accept),
                )
        except httpx.RequestError as exc:
            raise GitHubUncertainError from exc

        if allow_not_found and response.status_code == 404:
            return None
        self._raise_for_status(response)
        return response

    @staticmethod
    def _headers(token: str, *, accept: str = JSON_HEADERS["Accept"]) -> dict[str, str]:
        return {
            "Accept": accept,
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": JSON_HEADERS["X-GitHub-Api-Version"],
        }

    @staticmethod
    def _raise_for_status(response: httpx.Response) -> None:
        status = response.status_code
        if 200 <= status < 300:
            return
        if status in {401, 403}:
            raise GitHubConfigurationError
        if status == 404:
            raise GitHubNotFoundError
        if status == 409:
            raise GitHubConflictError
        if status >= 500:
            raise GitHubUncertainError
        if 400 <= status < 500:
            raise GitHubRequestRejectedError
        raise GitHubUncertainError

    @staticmethod
    def _parse_github_datetime(value: str) -> datetime:
        return datetime.fromisoformat(value)
