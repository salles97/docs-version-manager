# GitHub-native document versioning Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Transformar a API existente em um gateway que versiona arquivos em um único repositório GitHub via pastas, commits e tags, sem PostgreSQL e sem condomínio.

**Architecture:** FastAPI autentica com uma API key de ambiente e fala só com o GitHub. Pastas na raiz são pacotes; cada publish grava um arquivo pela Contents API e cria a tag `{pacote}/{arquivo}/vN`. Listagens e downloads leem o GitHub. Um `asyncio.Lock` mais retries de 409/422 cobrem corrida na branch.

**Tech Stack:** Python 3.12, FastAPI, Pydantic Settings, HTTPX, PyJWT (GitHub App), pytest, pytest-asyncio, respx, Ruff, mypy, Docker Compose. Sem SQLAlchemy, Alembic, psycopg ou pwdlib.

## Global Constraints

- Ponto de partida: branch `feature/implement-doc-version-manager` (código em `.worktrees/feature-implement-doc-version-manager` ou checkout equivalente). Copie este plano e o spec `docs/superpowers/specs/2026-08-19-github-native-versioning-design.md` para essa árvore se ainda não estiverem lá.
- Spec de referência: `docs/superpowers/specs/2026-08-19-github-native-versioning-design.md`. O spec de 2026-08-18 está supersedido.
- Repositório GitHub único: `GITHUB_ORG` + `GITHUB_REPOSITORY`.
- Header de autenticação: `X-Api-Key`, comparado com `API_KEY` em tempo constante.
- Caminho do arquivo: `{pacote}/{arquivo}`. Tag: `{pacote}/{arquivo}/vN`.
- Um arquivo por request, um commit, uma tag. Cliente não envia código de versão.
- `authorName` e `authorEmail` obrigatórios no POST.
- Sem PostgreSQL, sem clone local, sem restore, sem delete, sem criar repositório, sem HTML operacional.
- Python `>=3.12`. Extensões padrão: `ifc,json,pdf,txt,doc,docx,xls,xlsx`. Limite padrão: 10485760 bytes.
- Respostas de erro no formato `{"error": {"code": "...", "message": "..."}}`.
- Commits frequentes; não usar `--no-verify`.

---

## Mapa de arquivos

```text
.
├── .env.example
├── .gitignore
├── Dockerfile
├── README.md
├── compose.yaml
├── pyproject.toml
├── src/doc_version_manager/
│   ├── __init__.py
│   ├── main.py
│   ├── config.py
│   ├── errors.py
│   ├── auth/
│   │   └── api_key.py
│   ├── github/
│   │   ├── __init__.py
│   │   ├── client.py
│   │   ├── dependencies.py
│   │   ├── errors.py
│   │   ├── models.py
│   │   └── protocol.py
│   └── packages/
│       ├── naming.py
│       ├── router.py
│       ├── schemas.py
│       └── service.py
├── tests/
│   ├── conftest.py
│   ├── fakes.py
│   ├── unit/
│   │   ├── test_api_key.py
│   │   ├── test_config.py
│   │   ├── test_github_client.py
│   │   └── test_package_naming.py
│   └── integration/
│       ├── test_health.py
│       ├── test_packages.py
│       ├── test_publish.py
│       ├── test_runtime_config.py
│       └── test_versions.py
└── docs/superpowers/specs/2026-08-19-github-native-versioning-design.md
```

Remover ao final: `database.py`, `alembic.ini`, `migrations/`, `condominiums/`, `documents/`, `reconciliation/`, `auth/` antigo (models, router, service, bootstrap, schemas, dependencies), `web/`, testes de condomínio/auth JWT/reconciliação/e2e antigos.

`auth/api_key.py` autentica. `packages/` é o domínio. `github/` é o único cliente HTTP externo.

---

### Task 1: Nomes, caminhos, tags e próximo vN

**Files:**
- Create: `src/doc_version_manager/packages/__init__.py`
- Create: `src/doc_version_manager/packages/naming.py`
- Create: `tests/unit/test_package_naming.py`

**Interfaces:**
- Consumes: nada.
- Produces: `normalize_package_code(value: str) -> str`, `validate_filename(value: str) -> str`, `build_git_path(package_code: str, filename: str) -> str`, `build_tag_name(package_code: str, filename: str, version: int) -> str`, `tag_prefix(package_code: str, filename: str) -> str`, `parse_version_number(tag_name: str) -> int | None`, `next_version_number(tag_names: list[str]) -> int`, `validate_author(name: str, email: str) -> tuple[str, str]`.

- [ ] **Step 1: Escrever os testes que falham**

```python
# tests/unit/test_package_naming.py
import pytest

from doc_version_manager.packages.naming import (
    build_git_path,
    build_tag_name,
    next_version_number,
    normalize_package_code,
    parse_version_number,
    tag_prefix,
    validate_author,
    validate_filename,
)


def test_normalize_package_code_uppercases_and_hyphenates() -> None:
    assert normalize_package_code("pac 001") == "PAC-001"


def test_normalize_package_code_rejects_traversal() -> None:
    with pytest.raises(ValueError, match="Código de pacote inválido"):
        normalize_package_code("../secret")


def test_validate_filename_keeps_name_and_extension() -> None:
    assert validate_filename("modelo.ifc") == "modelo.ifc"


def test_validate_filename_rejects_path_separator() -> None:
    with pytest.raises(ValueError, match="Nome de arquivo inválido"):
        validate_filename("a/b.ifc")


def test_build_git_path_and_tag() -> None:
    assert build_git_path("pac-001", "modelo.ifc") == "PAC-001/modelo.ifc"
    assert build_tag_name("pac-001", "modelo.ifc", 3) == "PAC-001/modelo.ifc/v3"
    assert tag_prefix("pac-001", "modelo.ifc") == "PAC-001/modelo.ifc/"


def test_next_version_number_starts_at_one() -> None:
    assert next_version_number([]) == 1
    assert next_version_number(["PAC-001/modelo.ifc/v1", "PAC-001/modelo.ifc/v3"]) == 4
    assert parse_version_number("PAC-001/modelo.ifc/v3") == 3
    assert parse_version_number("PAC-001/modelo.ifc/latest") is None


def test_validate_author_requires_email_shape() -> None:
    assert validate_author("Ada", "ada@example.com") == ("Ada", "ada@example.com")
    with pytest.raises(ValueError, match="Autor inválido"):
        validate_author("Ada", "not-an-email")
```

- [ ] **Step 2: Rodar o teste e confirmar que falha**

Run: `uv run pytest tests/unit/test_package_naming.py -v`

Expected: FAIL com `ModuleNotFoundError` ou import error de `doc_version_manager.packages.naming`.

- [ ] **Step 3: Implementar o mínimo**

```python
# src/doc_version_manager/packages/__init__.py
"""Pacotes e arquivos versionados no GitHub."""
```

```python
# src/doc_version_manager/packages/naming.py
import re

SAFE_PACKAGE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,99}$")
SAFE_FILENAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,199}$")
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_package_code(value: str) -> str:
    if not SAFE_PACKAGE.fullmatch(value):
        raise ValueError("Código de pacote inválido")
    return re.sub(r"[ _]+", "-", value.strip()).upper()


def validate_filename(value: str) -> str:
    name = value.strip()
    if "/" in name or "\\" in name or not SAFE_FILENAME.fullmatch(name):
        raise ValueError("Nome de arquivo inválido")
    if "." not in name or name.startswith("."):
        raise ValueError("Nome de arquivo inválido")
    return name


def build_git_path(package_code: str, filename: str) -> str:
    return f"{normalize_package_code(package_code)}/{validate_filename(filename)}"


def tag_prefix(package_code: str, filename: str) -> str:
    return f"{build_git_path(package_code, filename)}/"


def build_tag_name(package_code: str, filename: str, version: int) -> str:
    if version < 1:
        raise ValueError("Versão inválida")
    return f"{build_git_path(package_code, filename)}/v{version}"


def parse_version_number(tag_name: str) -> int | None:
    suffix = tag_name.rsplit("/", 1)[-1]
    if suffix.startswith("v") and suffix[1:].isdigit():
        return int(suffix[1:])
    return None


def next_version_number(tag_names: list[str]) -> int:
    numbers = [
        parsed
        for name in tag_names
        if (parsed := parse_version_number(name)) is not None
    ]
    return max(numbers, default=0) + 1


def validate_author(name: str, email: str) -> tuple[str, str]:
    cleaned_name = name.strip()
    cleaned_email = email.strip()
    if not cleaned_name or len(cleaned_name) > 100:
        raise ValueError("Autor inválido")
    if not EMAIL.fullmatch(cleaned_email):
        raise ValueError("Autor inválido")
    return cleaned_name, cleaned_email
```

- [ ] **Step 4: Rodar os testes e confirmar que passam**

Run: `uv run pytest tests/unit/test_package_naming.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/doc_version_manager/packages/__init__.py src/doc_version_manager/packages/naming.py tests/unit/test_package_naming.py
git commit -m "feat: define package path and tag naming"
```

---

### Task 2: Configuração sem banco — API key e repositório único

**Files:**
- Modify: `src/doc_version_manager/config.py`
- Modify: `tests/unit/test_config.py`
- Modify: `.env.example`

**Interfaces:**
- Consumes: `normalize_github_private_key` já existente.
- Produces: `Settings` com `api_key: SecretStr`, `github_repository: str`, sem `database_url` e sem `jwt_secret`. Mantém `github_api_url`, `github_org`, `github_app_id`, `github_installation_id`, `github_private_key`, `max_upload_bytes`, `allowed_extensions` (padrão `ifc,json,pdf,txt,doc,docx,xls,xlsx`).

- [ ] **Step 1: Atualizar o teste de config e adicionar o contrato dos novos campos**

Em `tests/unit/test_config.py`, manter os testes da private key e acrescentar:

```python
from pydantic import SecretStr

from doc_version_manager.config import Settings


def test_settings_expose_api_key_and_repository() -> None:
    settings = Settings(
        api_key="secret-key",
        github_org="acme",
        github_repository="docs",
    )
    assert settings.api_key == SecretStr("secret-key")
    assert settings.github_repository == "docs"
    assert "xlsx" in settings.allowed_extensions
```

- [ ] **Step 2: Rodar e ver falha**

Run: `uv run pytest tests/unit/test_config.py -v`

Expected: FAIL (`api_key` / `github_repository` extra or missing).

- [ ] **Step 3: Ajustar Settings**

Substituir `database_url` e `jwt_secret` por:

```python
api_key: SecretStr = SecretStr("")
github_repository: str = ""
allowed_extensions: str = "ifc,json,pdf,txt,doc,docx,xls,xlsx"
```

O restante do arquivo permanece. `database.py` ainda importa `database_url` — não rode a suíte inteira nesta task; rode só `tests/unit/test_config.py`. A task 4 remove o banco.

- [ ] **Step 4: Atualizar `.env.example`**

Remover `DATABASE_URL` e `JWT_SECRET`. Incluir:

```text
API_KEY=change-me
GITHUB_API_URL=https://api.github.com
GITHUB_ORG=company-org
GITHUB_REPOSITORY=doc-versions
GITHUB_APP_ID=123456
GITHUB_INSTALLATION_ID=12345678
GITHUB_PRIVATE_KEY=""
MAX_UPLOAD_BYTES=10485760
ALLOWED_EXTENSIONS=ifc,json,pdf,txt,doc,docx,xls,xlsx
```

- [ ] **Step 5: Teste e commit**

Run: `uv run pytest tests/unit/test_config.py tests/unit/test_package_naming.py -v`

Expected: PASS

```bash
git add src/doc_version_manager/config.py tests/unit/test_config.py .env.example
git commit -m "feat: configure API key and single GitHub repository"
```

---

### Task 3: Gateway GitHub — pastas, autor no commit e tags

**Files:**
- Modify: `src/doc_version_manager/github/models.py`
- Modify: `src/doc_version_manager/github/protocol.py`
- Modify: `src/doc_version_manager/github/client.py`
- Modify: `tests/unit/test_github_client.py`

**Interfaces:**
- Consumes: `GitHubClient._request`, `_get_installation_token`, erros existentes.
- Produces:
  - `GitHubEntry(name: str, path: str, type: str, size: int)`
  - `GitHubTag(name: str, commit_sha: str)`
  - `CommitResult` inalterado
  - `async def get_repository(self, repository: str) -> None`
  - `async def list_directory(self, repository: str, path: str) -> list[GitHubEntry]`
  - `put_file(..., *, author_name: str, author_email: str) -> CommitResult`
  - `async def create_tag(self, repository: str, tag: str, commit_sha: str) -> None`
  - `async def list_matching_tags(self, repository: str, prefix: str) -> list[GitHubTag]`
  - `get_file` e `stream_file` inalterados
  - Remove `create_private_repository` e `find_commit_by_idempotency` do protocol e do client.

- [ ] **Step 1: Reescrever testes do cliente que dependem de create_repo / idempotency e adicionar os novos**

Em `tests/unit/test_github_client.py`:

1. Trocar todo uso de `create_private_repository("condo-a")` (token cache, JWT RS256, erros HTTP, timeout, private key) por `await client.get_repository("acme/docs")` mockando `GET https://api.github.com/repos/acme/docs` com 200 `{}` ou o `status_code` parametrizado.
2. Apagar `test_create_repository_is_private`, `test_finds_first_commit_with_exact_idempotency_trailer_line` e `test_returns_none_without_exact_idempotency_trailer_line`.
3. Atualizar `test_put_file_omits_sha_for_new_file` e `test_put_file_includes_sha_for_existing_file` para passar `author_name="Ada"` e `author_email="ada@example.com"` e assertar esses campos no JSON do PUT.
4. Acrescentar:

```python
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
```

- [ ] **Step 2: Rodar e confirmar falha**

Run: `uv run pytest tests/unit/test_github_client.py -v`

Expected: FAIL (métodos inexistentes / `put_file` sem autor).

- [ ] **Step 3: Implementar models, protocol e client**

```python
# src/doc_version_manager/github/models.py
from pydantic import BaseModel


class GitHubEntry(BaseModel):
    name: str
    path: str
    type: str
    size: int = 0


class GitHubTag(BaseModel):
    name: str
    commit_sha: str


class CommitResult(BaseModel):
    commit_sha: str
    content_sha: str
```

Apague `Repository`. Protocol:

```python
# src/doc_version_manager/github/protocol.py
from collections.abc import AsyncIterator
from typing import Protocol

from doc_version_manager.github.models import CommitResult, GitHubEntry, GitHubTag


class GitHubGateway(Protocol):
    async def get_repository(self, repository: str) -> None:
        raise NotImplementedError

    async def list_directory(
        self,
        repository: str,
        path: str,
    ) -> list[GitHubEntry]:
        raise NotImplementedError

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
        raise NotImplementedError

    async def create_tag(
        self,
        repository: str,
        tag: str,
        commit_sha: str,
    ) -> None:
        raise NotImplementedError

    async def list_matching_tags(
        self,
        repository: str,
        prefix: str,
    ) -> list[GitHubTag]:
        raise NotImplementedError

    async def get_file(self, repository: str, path: str, ref: str) -> bytes:
        raise NotImplementedError

    def stream_file(
        self,
        repository: str,
        path: str,
        ref: str,
    ) -> AsyncIterator[bytes]:
        raise NotImplementedError
```

No client:

- Remover `create_private_repository` e `find_commit_by_idempotency`.
- `get_repository`: `GET /repos/{repository}`.
- `list_directory`: `GET /repos/{repository}/contents/{path}` com `path` vazio mapeado para `contents/` (barra final). `allow_not_found=True`; se `None`, devolver `[]`. Se o JSON for `dict` (arquivo), devolver `[]`. Mapear listas para `GitHubEntry`.
- `put_file`: incluir `"author"` e `"committer"` com `name`/`email`.
- `create_tag`: `POST /repos/{repository}/git/refs` com `{"ref": f"refs/tags/{tag}", "sha": commit_sha}`.
- `list_matching_tags`: `GET /repos/{repository}/git/matching-refs/tags/{prefix}`. Cada item vira `GitHubTag(name=ref.removeprefix("refs/tags/"), commit_sha=object.sha)`.

Atualize `GitHubClient.for_test` para também aceitar `github_repository="docs"` se o Settings exigir o campo; o default `""` basta.

Quem ainda chama `create_private_repository` (condominiums/service.py) quebra até a task 4. Rode só unitários do github nesta task.

- [ ] **Step 4: Testes unitários do github**

Run: `uv run pytest tests/unit/test_github_client.py tests/unit/test_config.py tests/unit/test_package_naming.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/doc_version_manager/github tests/unit/test_github_client.py
git commit -m "feat: add GitHub directory, tag, and authored commit APIs"
```

---

### Task 4: App sem Postgres — health, ready e API key

**Files:**
- Create: `src/doc_version_manager/github/dependencies.py`
- Create: `src/doc_version_manager/auth/api_key.py`
- Create: `tests/unit/test_api_key.py`
- Create: `tests/fakes.py`
- Modify: `src/doc_version_manager/main.py`
- Modify: `tests/integration/test_health.py`
- Delete (esta task, para a suíte ficar verde): testes de integração/e2e/unitários que importam banco, JWT, condomínio ou reconciliação:
  - `tests/integration/test_auth_api.py`
  - `tests/integration/test_condominiums.py`
  - `tests/integration/test_documents.py`
  - `tests/integration/test_downloads.py`
  - `tests/integration/test_reconciliation.py`
  - `tests/integration/test_schema.py`
  - `tests/integration/test_versions.py`
  - `tests/unit/test_auth.py`
  - `tests/unit/test_document_naming.py`
  - `tests/e2e/test_document_flow.py`
  - `tests/integration/test_runtime_config.py` (volta na task 8)

**Interfaces:**
- Consumes: `Settings.api_key`, `GitHubGateway.get_repository`, `errors.register_error_handlers`.
- Produces: `require_api_key(api_key: str | None, settings: Settings) -> None`, `get_github() -> GitHubGateway`, `create_app() -> FastAPI` sem lifespan de reconciliação e sem SQLAlchemy. `GET /health` público. `GET /ready` público, chama `get_repository(f"{org}/{repo}")`.

- [ ] **Step 1: Testes de API key e health/ready**

```python
# tests/unit/test_api_key.py
import pytest
from pydantic import SecretStr

from doc_version_manager.auth.api_key import require_api_key
from doc_version_manager.config import Settings
from doc_version_manager.errors import AppError


def test_require_api_key_accepts_matching_secret() -> None:
    require_api_key("secret-key", Settings(api_key="secret-key"))


@pytest.mark.parametrize("provided", [None, "", "wrong"])
def test_require_api_key_rejects_missing_or_wrong(provided: str | None) -> None:
    with pytest.raises(AppError) as exc:
        require_api_key(provided, Settings(api_key="secret-key"))
    assert exc.value.status_code == 401
```

```python
# tests/fakes.py
from collections.abc import AsyncIterator

from doc_version_manager.github.errors import GitHubConflictError, GitHubNotFoundError
from doc_version_manager.github.models import CommitResult, GitHubEntry, GitHubTag


class FakeGitHub:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.file_sha: dict[str, str] = {}
        self.tags: dict[str, str] = {}
        self.commits = 0
        self.fail_put_with_conflict = 0
        self.unavailable = False

    async def get_repository(self, repository: str) -> None:
        if self.unavailable:
            raise GitHubNotFoundError()

    async def list_directory(self, repository: str, path: str) -> list[GitHubEntry]:
        prefix = f"{path}/" if path else ""
        if path and not any(
            stored == path or stored.startswith(prefix) for stored in self.files
        ):
            return []
        names: dict[str, GitHubEntry] = {}
        for stored, content in self.files.items():
            relative = stored[len(prefix) :] if prefix else stored
            if prefix and not stored.startswith(prefix):
                continue
            head = relative.split("/", 1)[0]
            if "/" in relative:
                names[head] = GitHubEntry(
                    name=head, path=f"{prefix}{head}".rstrip("/"), type="dir"
                )
            else:
                names[head] = GitHubEntry(
                    name=head,
                    path=stored,
                    type="file",
                    size=len(content),
                )
        return list(names.values())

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
        if self.fail_put_with_conflict > 0:
            self.fail_put_with_conflict -= 1
            raise GitHubConflictError()
        self.commits += 1
        sha = f"commit-{self.commits}"
        self.files[path] = content
        self.file_sha[path] = f"blob-{self.commits}"
        return CommitResult(commit_sha=sha, content_sha=self.file_sha[path])

    async def create_tag(self, repository: str, tag: str, commit_sha: str) -> None:
        from doc_version_manager.github.errors import GitHubRequestRejectedError

        if tag in self.tags and self.tags[tag] != commit_sha:
            raise GitHubRequestRejectedError()
        self.tags[tag] = commit_sha

    async def list_matching_tags(
        self,
        repository: str,
        prefix: str,
    ) -> list[GitHubTag]:
        return [
            GitHubTag(name=name, commit_sha=sha)
            for name, sha in sorted(self.tags.items())
            if name.startswith(prefix)
        ]

    async def get_file(self, repository: str, path: str, ref: str) -> bytes:
        for tag, sha in self.tags.items():
            if tag == ref or sha == ref:
                return self.files[path]
        if ref in self.files or path in self.files:
            return self.files[path]
        raise GitHubNotFoundError()

    def stream_file(
        self,
        repository: str,
        path: str,
        ref: str,
    ) -> AsyncIterator[bytes]:
        async def iterator() -> AsyncIterator[bytes]:
            yield await self.get_file(repository, path, ref)

        return iterator()
```

Substitua `tests/integration/test_health.py` por:

```python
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
```

- [ ] **Step 2: Rodar e confirmar falha**

Run: `uv run pytest tests/unit/test_api_key.py tests/integration/test_health.py -v`

Expected: FAIL (`auth.api_key` / `get_github` / ready ainda usa SQLAlchemy).

- [ ] **Step 3: Implementar auth, dependency e main**

```python
# src/doc_version_manager/auth/api_key.py
import secrets
from typing import Annotated

from fastapi import Depends
from fastapi.security import APIKeyHeader

from doc_version_manager.config import Settings, get_settings
from doc_version_manager.errors import AppError

api_key_header = APIKeyHeader(
    name="X-Api-Key",
    auto_error=False,
    scheme_name="ApiKeyAuth",
)


def require_api_key(provided: str | None, settings: Settings) -> None:
    expected = settings.api_key.get_secret_value()
    if not expected or not provided or not secrets.compare_digest(provided, expected):
        raise AppError(401, "unauthorized", "Não autenticado")


async def require_api_key_header(
    settings: Annotated[Settings, Depends(get_settings)],
    api_key: Annotated[str | None, Depends(api_key_header)] = None,
) -> None:
    require_api_key(api_key, settings)
```

```python
# src/doc_version_manager/github/dependencies.py
from typing import Annotated

from fastapi import Depends

from doc_version_manager.config import Settings, get_settings
from doc_version_manager.github.client import GitHubClient
from doc_version_manager.github.protocol import GitHubGateway


def get_github(
    settings: Annotated[Settings, Depends(get_settings)],
) -> GitHubGateway:
    return GitHubClient(settings)
```

Substitua `src/doc_version_manager/main.py` por:

```python
from typing import Annotated

from fastapi import Depends, FastAPI

from doc_version_manager.config import Settings, get_settings
from doc_version_manager.errors import register_error_handlers
from doc_version_manager.github.dependencies import get_github
from doc_version_manager.github.protocol import GitHubGateway


def create_app() -> FastAPI:
    app = FastAPI(title="doc-version-manager", version="0.1.0")
    register_error_handlers(app)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready")
    async def ready(
        settings: Annotated[Settings, Depends(get_settings)],
        github: Annotated[GitHubGateway, Depends(get_github)],
    ) -> dict[str, str]:
        await github.get_repository(
            f"{settings.github_org}/{settings.github_repository}"
        )
        return {"status": "ready"}

    return app


app = create_app()
```

Não importe `packages.router` ainda. Apague os testes listados em Files. Não apague o código morto de `condominiums/` nesta task (fica na task 9); só os testes que quebram a suíte.

Se `create_app()` antigo ainda for importado por algo restante, ajuste.

`get_settings` é `lru_cache`. Nos testes de health, `Settings()` lerá `.env` se existir. Para ready, o FakeGitHub ignora org/repo. Se um teste carregar `.env` com `API_KEY` vazio, health continua público.

- [ ] **Step 4: Rodar unitários + health**

Run: `uv run pytest tests/unit tests/integration/test_health.py -v`

Expected: PASS. Se `database.py` ainda é importado indiretamente e quebra na coleta, remova os imports de `doc_version_manager.database` dos módulos que `main.py` deixou de usar; não importe `condominiums` nem `documents` em `main.py`.

- [ ] **Step 5: Commit**

```bash
git add src/doc_version_manager/main.py src/doc_version_manager/auth/api_key.py src/doc_version_manager/github/dependencies.py tests/fakes.py tests/unit/test_api_key.py tests/integration/test_health.py
git rm -f tests/integration/test_auth_api.py tests/integration/test_condominiums.py tests/integration/test_documents.py tests/integration/test_downloads.py tests/integration/test_reconciliation.py tests/integration/test_schema.py tests/integration/test_versions.py tests/unit/test_auth.py tests/unit/test_document_naming.py tests/e2e/test_document_flow.py tests/integration/test_runtime_config.py
git commit -m "feat: authenticate with env API key and drop database readiness"
```

---

### Task 5: Publicar arquivo (commit + tag vN)

**Files:**
- Create: `src/doc_version_manager/packages/schemas.py`
- Create: `src/doc_version_manager/packages/service.py`
- Create: `src/doc_version_manager/packages/router.py`
- Create: `tests/integration/test_publish.py`
- Modify: `src/doc_version_manager/main.py` (include_router)
- Modify: `tests/fakes.py` se o FakeGitHub precisar gravar conteúdo por commit para o download futuro (`contents_by_commit: dict[tuple[str, str], bytes]`). Faça isso agora: em `put_file`, `self.contents_by_commit[(path, sha)] = content`. Em `get_file`, se `ref` for tag, use `self.tags[ref]`; se for sha, use o mapa. Assim a task 7 não muda o fake.

**Interfaces:**
- Consumes: `naming.*`, `GitHubGateway.put_file/create_tag/list_matching_tags`, `require_api_key_header`, `Settings.max_upload_bytes`, `Settings.allowed_extensions`.
- Produces: `POST /pacotes/{codigo}/arquivos` multipart (`arquivo`, `authorName`, `authorEmail`). Resposta 201:

```json
{"pacote":"PAC-001","arquivo":"modelo.ifc","versao":"v1","commitSha":"commit-1","caminho":"PAC-001/modelo.ifc"}
```

Lock `asyncio.Lock` no service (módulo) envolvendo cálculo de versão + put + tag. Até 5 tentativas em `GitHubConflictError` no put e em `GitHubRequestRejectedError` na tag (se o SHA já tiver tag, devolver essa versão; senão `N = next_version_number` de novo).

- [ ] **Step 1: Teste de publish**

```python
# tests/integration/test_publish.py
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
```

Estes testes precisam de `API_KEY=test-key` no ambiente do pytest. Em `tests/conftest.py` acrescente:

```python
import os

os.environ.setdefault("API_KEY", "test-key")
os.environ.setdefault("GITHUB_ORG", "acme")
os.environ.setdefault("GITHUB_REPOSITORY", "docs")
```

Chame `get_settings.cache_clear()` no início de `_app`. Use `AsyncClient` + `ASGITransport` em todos os testes HTTP deste plano.

- [ ] **Step 2: Rodar e confirmar falha**

Run: `uv run pytest tests/integration/test_publish.py -v`

Expected: FAIL 404 (rota inexistente).

- [ ] **Step 3: Implementar schemas, service, router**

`packages/schemas.py`:

```python
from pydantic import BaseModel, ConfigDict, Field


class PublishedFile(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    package: str = Field(alias="pacote")
    filename: str = Field(alias="arquivo")
    version: str = Field(alias="versao")
    commit_sha: str = Field(alias="commitSha")
    path: str = Field(alias="caminho")
```

`packages/service.py`: função `async def publish_file(github, settings, package_code, upload, author_name, author_email) -> PublishedFile`.

- Validar pacote/filename/autor via `naming`.
- Extensão = sufixo depois do último ponto, lower, deve estar em `settings.allowed_extensions.split(",")`.
- Ler o upload em chunks de 64 KiB; vazio ou acima de `max_upload_bytes` → `AppError(422, "validation_error", ...)`.
- `repository = f"{settings.github_org}/{settings.github_repository}"`.
- `async with PUBLISH_LOCK:`; loop 5x:
  - `tags = await github.list_matching_tags(repository, tag_prefix(...))`
  - `version = next_version_number([t.name for t in tags])`
  - `put_file` com message `Publish {path} v{version}\n\nAuthor: {name} <{email}>`
  - `create_tag`; em `GitHubRequestRejectedError`, relistar tags; se algum tag tem o mesmo `commit_sha`, use esse nome; senão continue o loop.
  - em `GitHubConflictError` no put, continue.
- Traduza `ValueError` de naming para `AppError(422, "validation_error", str(exc))`.

`packages/router.py`: `APIRouter(tags=["pacotes"])`, `Depends(require_api_key_header)` no router via `dependencies=[Depends(require_api_key_header)]`.

```python
@router.post("/pacotes/{codigo}/arquivos", response_model=PublishedFile, status_code=201)
async def publish(... codigo: str, arquivo: UploadFile, authorName: str = Form(...), authorEmail: str = Form(...), ...)
```

`main.py`: `app.include_router(packages_router)`.

- [ ] **Step 4: Testes**

Run: `uv run pytest tests/integration/test_publish.py tests/integration/test_health.py tests/unit -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/doc_version_manager/packages src/doc_version_manager/main.py tests/integration/test_publish.py tests/conftest.py tests/fakes.py
git commit -m "feat: publish package files as GitHub commits and version tags"
```

---

### Task 6: Listar pacotes e arquivos

**Files:**
- Modify: `src/doc_version_manager/packages/schemas.py`
- Modify: `src/doc_version_manager/packages/service.py`
- Modify: `src/doc_version_manager/packages/router.py`
- Create: `tests/integration/test_packages.py`

**Interfaces:**
- Consumes: `GitHubGateway.list_directory`.
- Produces: `GET /pacotes` → `[{"codigo":"PAC-001"}]` (só `type==dir` na raiz). `GET /pacotes/{codigo}/arquivos` → `[{"nome":"modelo.ifc","caminho":"PAC-001/modelo.ifc","tamanho":7}]`. Pasta sem entradas após normalizar o código → 404 se nenhum arquivo com prefixo `{codigo}/`; raiz vazia → `[]`.

- [ ] **Step 1: Teste**

```python
# tests/integration/test_packages.py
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
            "/pacotes/PAC-001/arquivos",
            files={"arquivo": ("modelo.ifc", b"hello", "application/octet-stream")},
            data={"authorName": "Ada", "authorEmail": "ada@example.com"},
            headers=headers,
        )
        packages = await client.get("/pacotes", headers=headers)
        files = await client.get("/pacotes/PAC-001/arquivos", headers=headers)
        missing = await client.get("/pacotes/NOPE/arquivos", headers=headers)
    assert packages.json() == [{"codigo": "PAC-001"}]
    assert files.json()[0]["nome"] == "modelo.ifc"
    assert missing.status_code == 404


async def test_list_packages_requires_api_key() -> None:
    get_settings.cache_clear()
    application = create_app()
    application.dependency_overrides[get_github] = lambda: FakeGitHub()
    async with AsyncClient(
        transport=ASGITransport(app=application),
        base_url="http://test",
    ) as client:
        response = await client.get("/pacotes")
    assert response.status_code == 401
```

- [ ] **Step 2: Rodar e ver falha**

Run: `uv run pytest tests/integration/test_packages.py -v`

Expected: FAIL 404 nas rotas GET.

- [ ] **Step 3: Implementar listagens**

`list_packages`: `list_directory(repo, "")`, filtrar `type == "dir"`, ordenar por nome.

`list_files`: `list_directory(repo, normalize_package_code(codigo))`, filtrar `type == "file"`. Se a lista for vazia → `AppError(404, "not_found", "Pacote não encontrado")`.

Schemas `PackageRead` (`codigo`) e `FileRead` (`nome`, `caminho`, `tamanho`).

- [ ] **Step 4: Testes**

Run: `uv run pytest tests/integration/test_packages.py tests/integration/test_publish.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/doc_version_manager/packages tests/integration/test_packages.py
git commit -m "feat: list GitHub package folders and files"
```

---

### Task 7: Listar versões, metadados e download

**Files:**
- Modify: `src/doc_version_manager/packages/schemas.py`
- Modify: `src/doc_version_manager/packages/service.py`
- Modify: `src/doc_version_manager/packages/router.py`
- Create: `tests/integration/test_versions.py`
- Modify: `tests/fakes.py` se `get_file` ainda não isola conteúdo por tag/commit — corrija o fake para `contents_by_commit[(path, commit_sha)] = content` no `put_file` e resolva tag→sha no `get_file`/`stream_file`. Sem isso o teste de download de `v1` após `v2` falha.

**Interfaces:**
- Consumes: `list_matching_tags`, `stream_file`.
- Produces:
  - `GET .../versoes` → lista decrescente `[{"versao":"v2","commitSha":"...","tag":"PAC-001/modelo.ifc/v2"}, ...]`
  - `GET .../versoes/{versao}` → o mesmo objeto de um item; 404 se a tag não existe
  - `GET .../versoes/{versao}/download` → streaming, `Content-Disposition: attachment; filename="{nome}"`. 404 se tag/arquivo não existe.

- [ ] **Step 1: Teste**

```python
# tests/integration/test_versions.py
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
```

- [ ] **Step 2: Rodar e ver falha**

Run: `uv run pytest tests/integration/test_versions.py -v`

Expected: FAIL 404.

- [ ] **Step 3: Implementar**

Service: localizar tag cujo nome é `build_tag_name(...)` ou cujo sufixo é `{versao}` já normalizado (`v1`). `{versao}` na URL deve casar `^v[0-9]+$`; senão 422.

Download: `StreamingResponse(github.stream_file(repo, path, tag_name), media_type="application/octet-stream")`.

- [ ] **Step 4: Testes**

Run: `uv run pytest tests/integration tests/unit -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/doc_version_manager/packages tests/integration/test_versions.py tests/fakes.py
git commit -m "feat: list version tags and stream historical file downloads"
```

---

### Task 8: Runtime sem PostgreSQL

**Files:**
- Modify: `compose.yaml`
- Modify: `Dockerfile`
- Modify: `pyproject.toml`
- Modify: `README.md`
- Create: `tests/integration/test_runtime_config.py`

**Interfaces:**
- Consumes: spec de execução.
- Produces: Compose só com serviço `api`; Dockerfile sem `migrations/` nem `alembic.ini`; dependências de runtime sem alembic/psycopg/pwdlib/sqlalchemy; README com `docker compose up --build` e `uv run fastapi dev` sem Postgres.

- [ ] **Step 1: Teste de runtime**

```python
# tests/integration/test_runtime_config.py
from pathlib import Path

PROJECT_ROOT = Path(__file__).parents[2]


def test_container_runtime_uses_reproducible_production_dependencies() -> None:
    dockerfile = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "FROM python:3.12-slim AS builder" in dockerfile
    assert "uv sync --frozen --no-dev --no-install-project" in dockerfile
    assert "COPY migrations" not in dockerfile
    assert "alembic.ini" not in dockerfile
    assert 'CMD ["uvicorn", "doc_version_manager.main:app"' in dockerfile


def test_compose_runs_api_without_postgres() -> None:
    compose = (PROJECT_ROOT / "compose.yaml").read_text(encoding="utf-8")
    assert "postgres:" not in compose
    assert "migrate:" not in compose
    assert "api:" in compose
    assert "web:" not in compose


def test_documentation_covers_compose_and_local_windows_dev() -> None:
    readme = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
    assert "docker compose up --build" in readme
    assert "uv run fastapi dev src/doc_version_manager/main.py" in readme
    assert "alembic" not in readme.lower()
    assert "postgres" not in readme.lower()
```

- [ ] **Step 2: Rodar e ver falha**

Run: `uv run pytest tests/integration/test_runtime_config.py -v`

Expected: FAIL (compose ainda tem postgres).

- [ ] **Step 3: Ajustar artefatos**

`compose.yaml`:

```yaml
services:
  api:
    build: .
    env_file:
      - path: .env
        required: false
    ports:
      - "8000:8000"
    healthcheck:
      test:
        [
          "CMD",
          "python",
          "-c",
          "import urllib.request; urllib.request.urlopen('http://localhost:8000/ready')",
        ]
      interval: 5s
      timeout: 3s
      retries: 10
```

Dockerfile: remover `COPY migrations` e `COPY alembic.ini`.

`pyproject.toml` dependencies:

```toml
dependencies = [
  "fastapi",
  "httpx",
  "pydantic-settings",
  "pyjwt[crypto]",
  "python-multipart",
  "uvicorn[standard]",
]
```

README: documentar API key, GitHub App, `GITHUB_REPOSITORY`, compose sem banco, e `uv run fastapi dev`. Rodar `uv lock` depois de mudar o pyproject.

- [ ] **Step 4: Testes + lock**

Run: `uv lock`

Run: `uv run pytest tests -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add compose.yaml Dockerfile pyproject.toml uv.lock README.md tests/integration/test_runtime_config.py
git commit -m "build: run the API without PostgreSQL"
```

---

### Task 9: Remover código morto de condomínio, banco e HTML

**Files:**
- Delete: `src/doc_version_manager/database.py`
- Delete: `alembic.ini`
- Delete: `migrations/` (árvore)
- Delete: `src/doc_version_manager/condominiums/`
- Delete: `src/doc_version_manager/documents/`
- Delete: `src/doc_version_manager/reconciliation/`
- Delete: `src/doc_version_manager/auth/models.py`, `router.py`, `service.py`, `bootstrap.py`, `schemas.py`, `dependencies.py` (manter `api_key.py`)
- Delete: `web/`
- Modify: qualquer `__init__.py` ou import residual

**Interfaces:**
- Consumes: nada.
- Produces: árvore igual ao mapa de arquivos deste plano. `uv run pytest tests -v` e `uv run ruff check src tests` e `uv run mypy` passam.

- [ ] **Step 1: Escrever um teste de ausência (opcional mas útil)**

Acrescente em `tests/integration/test_runtime_config.py`:

```python
def test_removed_persistence_modules_are_gone() -> None:
    src = PROJECT_ROOT / "src" / "doc_version_manager"
    assert not (src / "database.py").exists()
    assert not (src / "condominiums").exists()
    assert not (PROJECT_ROOT / "alembic.ini").exists()
    assert not (PROJECT_ROOT / "web").exists()
```

- [ ] **Step 2: Rodar e ver falha**

Run: `uv run pytest tests/integration/test_runtime_config.py::test_removed_persistence_modules_are_gone -v`

Expected: FAIL (arquivos ainda existem).

- [ ] **Step 3: Apagar os arquivos e corrigir imports**

`git rm` nos caminhos listados. Grep por `database`, `Condominium`, `alembic`, `jwt_secret` em `src/` e `tests/` e elimine leftovers. Não deixe `auth/__init__.py` importando models apagados; se existir, deixe vazio ou delete.

- [ ] **Step 4: Verificar**

Run: `uv run pytest tests -v`

Run: `uv run ruff check src tests`

Run: `uv run mypy`

Expected: PASS nos três.

- [ ] **Step 5: Commit**

```bash
git add -A
git commit -m "refactor: remove condominium, database, and unused auth surfaces"
```

---

## Self-review (plano × spec)

| Requisito do spec | Task |
|---|---|
| API key única `X-Api-Key` | 2, 4 |
| Repo único env, sem create-repo | 2, 3, 9 |
| Pasta = pacote implícito | 5, 6 |
| Um commit por arquivo + tag `vN` automática | 1, 3, 5 |
| Autor nome/e-mail no commit | 3, 5 |
| Listar pacotes/arquivos/versões e download | 6, 7 |
| Sem restore/delete/HTML | 8, 9 (não implementados) |
| Sem PostgreSQL / ready no GitHub | 4, 8, 9 |
| Lock + retry 409/422 | 5 |
| Extensões ifc/pdf/xlsx etc. | 2, 5 |
| Testes sem Postgres | 4–8 |

Sem placeholders. Assinaturas `put_file`/`create_tag`/`list_matching_tags` são as mesmas nas tasks 3, 5 e 7. `FakeGitHub` precisa guardar conteúdo por commit na task 5 para o download histórico da task 7.
