# doc-version-manager Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Entregar uma API Python que versiona documentos pequenos em um repositório GitHub privado por condomínio e permite consulta e download sem expor o GitHub.

**Architecture:** FastAPI concentra autenticação, regras de negócio e streaming. PostgreSQL guarda o índice de condomínios, pacotes, documentos e versões, enquanto um gateway HTTP sem clone local cria repositórios e commits pela API do GitHub. O mesmo código roda em Docker Compose completo ou localmente com apenas o PostgreSQL em container.

**Tech Stack:** Python 3.12, FastAPI, Pydantic Settings, SQLAlchemy 2 assíncrono, psycopg 3, Alembic, HTTPX, PyJWT, pwdlib/Argon2, PostgreSQL 16, pytest, pytest-asyncio, respx, Ruff, mypy, Docker Compose e HTML/CSS/JavaScript sem framework.

## Global Constraints

- Cada condomínio tem exatamente um repositório privado na organização corporativa.
- Arquivos ficam na raiz no formato `{pacote_codigo}--{documento_codigo}.{extensao}`.
- Arquivos são pequenos e Git LFS não faz parte do MVP.
- C é a única aplicação com credenciais do GitHub.
- A integração usa GitHub App e API REST; nenhum clone Git é mantido.
- Cada publicação envia um arquivo e cria um commit pela Contents API.
- Downloads passam por C e não expõem URL nem credencial privada.
- PostgreSQL permanece em container quando o backend roda localmente.
- Cache de download e SSO corporativo não fazem parte do MVP.
- Segredos nunca entram no repositório.

---

## Mapa de arquivos

```text
.
├── .dockerignore
├── .env.example
├── .gitignore
├── Dockerfile
├── README.md
├── compose.yaml
├── pyproject.toml
├── alembic.ini
├── migrations/
│   ├── env.py
│   └── versions/0001_initial_schema.py
├── src/doc_version_manager/
│   ├── __init__.py
│   ├── main.py
│   ├── config.py
│   ├── database.py
│   ├── errors.py
│   ├── auth/
│   │   ├── bootstrap.py
│   │   ├── dependencies.py
│   │   ├── models.py
│   │   ├── router.py
│   │   ├── schemas.py
│   │   └── service.py
│   ├── github/
│   │   ├── client.py
│   │   ├── models.py
│   │   └── protocol.py
│   ├── condominiums/
│   │   ├── models.py
│   │   ├── router.py
│   │   ├── schemas.py
│   │   └── service.py
│   ├── documents/
│   │   ├── models.py
│   │   ├── naming.py
│   │   ├── router.py
│   │   ├── schemas.py
│   │   └── service.py
│   └── reconciliation/
│       └── service.py
├── web/
│   ├── index.html
│   ├── app.js
│   ├── nginx.conf
│   └── styles.css
└── tests/
    ├── conftest.py
    ├── unit/
    │   ├── test_auth.py
    │   ├── test_document_naming.py
    │   └── test_github_client.py
    └── integration/
        ├── test_condominiums.py
        ├── test_documents.py
        ├── test_reconciliation.py
        └── test_versions.py
```

`auth` controla identidades; `condominiums` controla repositório e pacote;
`documents` controla documento, publicação e leitura; `github` é o único
módulo que conhece a API externa; `reconciliation` resolve operações
incompletas.

---

### Task 1: Base executável, configuração e health checks

**Files:**
- Create: `pyproject.toml`
- Create: `.gitignore`
- Create: `.dockerignore`
- Create: `.env.example`
- Create: `src/doc_version_manager/__init__.py`
- Create: `src/doc_version_manager/config.py`
- Create: `src/doc_version_manager/database.py`
- Create: `src/doc_version_manager/main.py`
- Create: `tests/conftest.py`
- Create: `tests/integration/test_health.py`

**Interfaces:**
- Produces: `Settings`, `get_settings()`, `get_session()` e `create_app() -> FastAPI`.
- Produces: `GET /health` sem dependências e `GET /ready` validando PostgreSQL.

- [ ] **Step 1: Criar o teste de health e readiness**

```python
# tests/integration/test_health.py
import pytest
from httpx import ASGITransport, AsyncClient

from doc_version_manager.main import create_app


@pytest.mark.asyncio
async def test_health_returns_ok() -> None:
    async with AsyncClient(
        transport=ASGITransport(app=create_app()),
        base_url="http://test",
    ) as client:
        response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
```

- [ ] **Step 2: Criar metadados e instalar o ambiente**

```toml
# pyproject.toml
[project]
name = "doc-version-manager"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
  "alembic",
  "fastapi",
  "httpx",
  "psycopg[binary,pool]",
  "pwdlib[argon2]",
  "pydantic-settings",
  "pyjwt[crypto]",
  "python-multipart",
  "sqlalchemy[asyncio]",
  "uvicorn[standard]",
]

[dependency-groups]
dev = [
  "mypy",
  "pytest",
  "pytest-asyncio",
  "respx",
  "ruff",
]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/doc_version_manager"]

[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]

[tool.ruff]
line-length = 88
target-version = "py312"

[tool.mypy]
python_version = "3.12"
strict = true
packages = ["doc_version_manager"]
```

Run: `uv sync`

Expected: ambiente criado sem erro e lockfile gerado.

- [ ] **Step 3: Executar o teste para confirmar a falha**

Run: `uv run pytest tests/integration/test_health.py -v`

Expected: FAIL porque `doc_version_manager.main` ainda não existe.

- [ ] **Step 4: Implementar configuração, banco e aplicação**

```python
# src/doc_version_manager/config.py
from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://doc:doc@localhost:5432/doc"
    jwt_secret: SecretStr = SecretStr("development-only-change-me")
    github_api_url: str = "https://api.github.com"
    github_org: str = ""
    github_app_id: str = ""
    github_installation_id: str = ""
    github_private_key: SecretStr = SecretStr("")
    max_upload_bytes: int = 10 * 1024 * 1024
    allowed_extensions: str = "ifc,json,pdf,txt"


@lru_cache
def get_settings() -> Settings:
    return Settings()
```

```python
# src/doc_version_manager/database.py
from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from doc_version_manager.config import get_settings


class Base(DeclarativeBase):
    pass


engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
SessionFactory = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionFactory() as session:
        yield session
```

```python
# src/doc_version_manager/main.py
from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from doc_version_manager.database import get_session


def create_app() -> FastAPI:
    app = FastAPI(title="doc-version-manager", version="0.1.0")

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready")
    async def ready(
        session: AsyncSession = Depends(get_session),
    ) -> dict[str, str]:
        await session.execute(text("SELECT 1"))
        return {"status": "ready"}

    return app


app = create_app()
```

- [ ] **Step 5: Criar arquivos de exclusão e exemplo de ambiente**

```text
# .gitignore
.env
.mypy_cache/
.pytest_cache/
.ruff_cache/
.venv/
__pycache__/
*.pyc
```

```text
# .dockerignore
.env
.git
.mypy_cache
.pytest_cache
.ruff_cache
.venv
__pycache__
docs
tests
```

```text
# .env.example
DATABASE_URL=postgresql+psycopg://doc:doc@localhost:5432/doc
JWT_SECRET=change-me
GITHUB_API_URL=https://api.github.com
GITHUB_ORG=company-org
GITHUB_APP_ID=123456
GITHUB_INSTALLATION_ID=12345678
GITHUB_PRIVATE_KEY=
MAX_UPLOAD_BYTES=10485760
ALLOWED_EXTENSIONS=ifc,json,pdf,txt
```

- [ ] **Step 6: Validar e versionar**

Run: `uv run pytest tests/integration/test_health.py -v`

Expected: PASS.

Run: `uv run ruff check . && uv run mypy src`

Expected: ambos terminam sem erros.

```bash
git add pyproject.toml uv.lock .gitignore .dockerignore .env.example src tests
git commit -m "feat: bootstrap FastAPI service"
```

---

### Task 2: Esquema relacional e migração inicial

**Files:**
- Create: `alembic.ini`
- Create: `migrations/env.py`
- Create: `migrations/versions/0001_initial_schema.py`
- Create: `src/doc_version_manager/auth/models.py`
- Create: `src/doc_version_manager/condominiums/models.py`
- Create: `src/doc_version_manager/documents/models.py`
- Modify: `src/doc_version_manager/database.py`
- Create: `tests/integration/test_schema.py`

**Interfaces:**
- Produces: modelos `User`, `ServiceCredential`, `Condominium`,
  `AccessGrant`, `Package`, `Document` e `DocumentVersion`.
- Produces: enums `VersionStatus` e `PrincipalType`.

- [ ] **Step 1: Escrever teste da migração**

```python
# tests/integration/test_schema.py
from sqlalchemy import inspect

from doc_version_manager.database import engine


async def test_initial_schema_contains_core_tables() -> None:
    async with engine.begin() as connection:
        tables = await connection.run_sync(
            lambda sync_connection: inspect(sync_connection).get_table_names()
        )

    assert {
        "users",
        "service_credentials",
        "condominiums",
        "access_grants",
        "packages",
        "documents",
        "document_versions",
    }.issubset(set(tables))
```

- [ ] **Step 2: Criar os modelos com IDs UUID e horários UTC**

```python
# src/doc_version_manager/documents/models.py
import enum
import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Enum, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from doc_version_manager.database import Base


class VersionStatus(str, enum.Enum):
    PENDING = "PENDING"
    AVAILABLE = "AVAILABLE"
    FAILED = "FAILED"


class Package(Base):
    __tablename__ = "packages"
    __table_args__ = (UniqueConstraint("condominium_id", "code"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    condominium_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("condominiums.id", ondelete="CASCADE")
    )
    code: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("package_id", "code"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    package_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("packages.id", ondelete="CASCADE")
    )
    code: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(255))
    extension: Mapped[str] = mapped_column(String(20))
    git_path: Mapped[str] = mapped_column(String(300), unique=True)
    current_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("document_versions.id", use_alter=True),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DocumentVersion(Base):
    __tablename__ = "document_versions"
    __table_args__ = (UniqueConstraint("document_id", "idempotency_key"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE")
    )
    number: Mapped[int] = mapped_column()
    status: Mapped[VersionStatus] = mapped_column(Enum(VersionStatus))
    commit_sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    content_sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(BigInteger)
    source_revision: Mapped[str] = mapped_column(String(100))
    idempotency_key: Mapped[str] = mapped_column(String(100))
    created_by: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    failure_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    reconciliation_attempts: Mapped[int] = mapped_column(default=0)
```

Implementar os modelos de autenticação e condomínio com o mesmo padrão:

```python
# src/doc_version_manager/auth/models.py
import uuid
from datetime import datetime

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from doc_version_manager.database import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    is_admin: Mapped[bool] = mapped_column(default=False)
    status: Mapped[str] = mapped_column(String(30), default="ACTIVE")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ServiceCredential(Base):
    __tablename__ = "service_credentials"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    api_key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    status: Mapped[str] = mapped_column(String(30), default="ACTIVE")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
```

```python
# src/doc_version_manager/condominiums/models.py
import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from doc_version_manager.database import Base


class PrincipalType(str, enum.Enum):
    USER = "USER"
    SERVICE = "SERVICE"


class Condominium(Base):
    __tablename__ = "condominiums"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255), unique=True)
    github_owner: Mapped[str] = mapped_column(String(100))
    github_repository: Mapped[str] = mapped_column(String(100), unique=True)
    status: Mapped[str] = mapped_column(String(30), default="ACTIVE")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AccessGrant(Base):
    __tablename__ = "access_grants"
    __table_args__ = (
        UniqueConstraint("principal_type", "principal_id", "condominium_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    principal_type: Mapped[PrincipalType] = mapped_column(Enum(PrincipalType))
    principal_id: Mapped[uuid.UUID] = mapped_column()
    condominium_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("condominiums.id", ondelete="CASCADE")
    )
```

- [ ] **Step 3: Configurar Alembic e gerar uma migração explícita**

A migração `0001_initial_schema.py` deve criar as sete tabelas, constraints e
índices usados pelos modelos. Não usar `Base.metadata.create_all()` na
aplicação.

Run: `uv run alembic revision --autogenerate -m "initial schema"`

Expected: arquivo de revisão criado sem operações `drop`.

Run: `uv run alembic upgrade head`

Expected: revisão `0001` aplicada.

- [ ] **Step 4: Executar teste e versionar**

Run: `uv run pytest tests/integration/test_schema.py -v`

Expected: PASS.

```bash
git add alembic.ini migrations src/doc_version_manager tests/integration/test_schema.py
git commit -m "feat: add document versioning schema"
```

---

### Task 3: Autenticação de usuários e serviços

**Files:**
- Create: `src/doc_version_manager/auth/schemas.py`
- Create: `src/doc_version_manager/auth/service.py`
- Create: `src/doc_version_manager/auth/dependencies.py`
- Create: `src/doc_version_manager/auth/router.py`
- Create: `src/doc_version_manager/auth/bootstrap.py`
- Create: `src/doc_version_manager/errors.py`
- Modify: `src/doc_version_manager/main.py`
- Create: `tests/unit/test_auth.py`
- Create: `tests/integration/test_auth_api.py`

**Interfaces:**
- Consumes: `User`, `ServiceCredential`, `AccessGrant`.
- Produces: `Identity(id: UUID, kind: PrincipalType, label: str)`.
- Produces: `get_current_identity()` e
  `require_condominium_access(condominium_id, identity, session)`.
- Produces: `POST /auth/token`.
- Produces: `POST /auth/users` para administradores.

- [ ] **Step 1: Testar hash de API key e emissão de JWT**

```python
# tests/unit/test_auth.py
from uuid import uuid4

from doc_version_manager.auth.service import hash_api_key, issue_user_token
from doc_version_manager.config import Settings


def test_api_key_hash_is_deterministic_and_not_plaintext() -> None:
    digest = hash_api_key("service-secret")
    assert digest == hash_api_key("service-secret")
    assert digest != "service-secret"


def test_user_token_contains_subject() -> None:
    user_id = uuid4()
    token = issue_user_token(
        user_id,
        "user@example.com",
        Settings(jwt_secret="test-secret"),
    )
    assert token.count(".") == 2
```

- [ ] **Step 2: Implementar primitivas de autenticação**

```python
# src/doc_version_manager/auth/schemas.py
from dataclasses import dataclass
from uuid import UUID

from doc_version_manager.condominiums.models import PrincipalType


@dataclass(frozen=True)
class Identity:
    id: UUID
    kind: PrincipalType
    label: str
```

```python
# src/doc_version_manager/auth/service.py
import hashlib
from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt

from doc_version_manager.config import Settings


def hash_api_key(api_key: str) -> str:
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


def issue_user_token(user_id: UUID, email: str, settings: Settings) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "sub": str(user_id),
            "email": email,
            "kind": "USER",
            "iat": now,
            "exp": now + timedelta(hours=1),
        },
        settings.jwt_secret.get_secret_value(),
        algorithm="HS256",
    )
```

`get_current_identity()` deve aceitar `Authorization: Bearer <jwt>` para
usuários e `X-API-Key` para serviços. Ausência, token inválido ou credencial
inativa retorna 401. Falta de `AccessGrant` retorna 403.

- [ ] **Step 3: Criar endpoint de login**

`POST /auth/token` recebe `email` e `password`, verifica o hash Argon2 com
`pwdlib.PasswordHash.recommended()` e retorna:

```json
{"access_token": "<jwt>", "token_type": "bearer", "expires_in": 3600}
```

`POST /auth/users` exige `is_admin=true`, recebe email e senha inicial e
armazena somente o hash Argon2.

- [ ] **Step 4: Registrar router e handlers de erro**

`create_app()` inclui `auth.router` e handlers para 401, 403, 404, 409, 422,
502 e 503 no formato:

```json
{"error": {"code": "forbidden", "message": "Acesso negado"}}
```

- [ ] **Step 5: Criar bootstrap explícito**

`python -m doc_version_manager.auth.bootstrap create-admin` recebe
`--email` e `--password`. O subcomando `create-service` recebe `--name` e
`--api-key`. Ambos recusam duplicatas, armazenam apenas hashes e nunca imprimem
senha ou API key. Executar `create-service` separadamente para A e B.

- [ ] **Step 6: Rodar testes e versionar**

Run: `uv run pytest tests/unit/test_auth.py tests/integration/test_auth_api.py -v`

Expected: PASS, incluindo login válido, senha inválida e API key inválida.

```bash
git add src/doc_version_manager/auth src/doc_version_manager/errors.py src/doc_version_manager/main.py tests
git commit -m "feat: authenticate users and service clients"
```

---

### Task 4: Gateway GitHub App

**Files:**
- Create: `src/doc_version_manager/github/models.py`
- Create: `src/doc_version_manager/github/protocol.py`
- Create: `src/doc_version_manager/github/client.py`
- Create: `tests/unit/test_github_client.py`

**Interfaces:**
- Produces: `GitHubGateway.create_private_repository(name: str) -> Repository`.
- Produces: `GitHubGateway.put_file(repository, path, content, message) -> CommitResult`.
- Produces: `GitHubGateway.get_file(repository, path, ref) -> bytes`.
- Produces: `GitHubGateway.stream_file(repository, path, ref) -> AsyncIterator[bytes]`.
- Produces: `GitHubGateway.find_commit_by_idempotency(repository, key) -> str | None`.

- [ ] **Step 1: Testar criação de repositório privado**

```python
# tests/unit/test_github_client.py
import httpx
import respx

from doc_version_manager.github.client import GitHubClient


@respx.mock
async def test_create_repository_is_private() -> None:
    respx.post("https://api.github.com/app/installations/9/access_tokens").mock(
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
```

- [ ] **Step 2: Criar modelos e protocolo**

```python
# src/doc_version_manager/github/models.py
from pydantic import BaseModel


class Repository(BaseModel):
    name: str
    full_name: str


class CommitResult(BaseModel):
    commit_sha: str
    content_sha: str
```

```python
# src/doc_version_manager/github/protocol.py
from collections.abc import AsyncIterator
from typing import Protocol

from doc_version_manager.github.models import CommitResult, Repository


class GitHubGateway(Protocol):
    async def create_private_repository(self, name: str) -> Repository:
        raise NotImplementedError

    async def put_file(
        self,
        repository: str,
        path: str,
        content: bytes,
        message: str,
    ) -> CommitResult:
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

    async def find_commit_by_idempotency(
        self,
        repository: str,
        key: str,
    ) -> str | None:
        raise NotImplementedError
```

- [ ] **Step 3: Implementar autenticação da GitHub App**

`GitHubClient` cria um JWT RS256 de dez minutos com `iss=GITHUB_APP_ID`, troca
o JWT por installation token em
`POST /app/installations/{installation_id}/access_tokens` e mantém o token em
memória até sessenta segundos antes do vencimento.

Toda chamada usa:

```python
headers = {
    "Accept": "application/vnd.github+json",
    "Authorization": f"Bearer {installation_token}",
    "X-GitHub-Api-Version": "2022-11-28",
}
```

- [ ] **Step 4: Implementar repositório, commit e leitura**

`create_private_repository()` envia `private=true` e `auto_init=true`.
`put_file()` consulta o SHA atual do caminho; inclui `sha` no PUT quando o
arquivo já existe e omite quando é novo. O conteúdo usa Base64. O retorno
normaliza `commit.sha` e `content.sha`.

`stream_file()` usa `GET /repos/{repository}/contents/{path}?ref={commit}` com
`Accept: application/vnd.github.raw+json` e `httpx.AsyncClient.stream()`.

Erros 401/403 viram falha de configuração, 404 vira recurso ausente, 409 vira
conflito e 5xx/timeout vira indisponibilidade com resultado incerto.

- [ ] **Step 5: Rodar contrato simulado e versionar**

Run: `uv run pytest tests/unit/test_github_client.py -v`

Expected: PASS para token, repositório privado, arquivo novo, atualização,
download raw, conflito e timeout.

```bash
git add src/doc_version_manager/github tests/unit/test_github_client.py
git commit -m "feat: integrate GitHub App gateway"
```

---

### Task 5: Condomínios, pacotes e documentos

**Files:**
- Create: `src/doc_version_manager/condominiums/schemas.py`
- Create: `src/doc_version_manager/condominiums/service.py`
- Create: `src/doc_version_manager/condominiums/router.py`
- Create: `src/doc_version_manager/documents/naming.py`
- Create: `src/doc_version_manager/documents/schemas.py`
- Create: `src/doc_version_manager/documents/router.py`
- Modify: `src/doc_version_manager/main.py`
- Create: `tests/unit/test_document_naming.py`
- Create: `tests/integration/test_condominiums.py`
- Create: `tests/integration/test_documents.py`

**Interfaces:**
- Consumes: autenticação, modelos SQLAlchemy e `GitHubGateway`.
- Produces: endpoints de condomínios, pacotes e documentos.
- Produces: `POST /condominios/{id}/acessos` para administradores.
- Produces: `build_git_path(package_code, document_code, extension) -> str`.

- [ ] **Step 1: Testar normalização segura**

```python
# tests/unit/test_document_naming.py
import pytest

from doc_version_manager.documents.naming import build_git_path


def test_build_git_path_normalizes_codes() -> None:
    assert build_git_path("Pacote 001", "Modelo Geral", "IFC") == (
        "PACOTE-001--MODELO-GERAL.ifc"
    )


def test_build_git_path_rejects_traversal() -> None:
    with pytest.raises(ValueError, match="Código inválido"):
        build_git_path("../secret", "modelo", "ifc")
```

- [ ] **Step 2: Implementar nomes**

```python
# src/doc_version_manager/documents/naming.py
import re

SAFE_CODE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,99}$")


def _normalize_code(value: str) -> str:
    if not SAFE_CODE.fullmatch(value):
        raise ValueError("Código inválido")
    return re.sub(r"[ _]+", "-", value.strip()).upper()


def build_git_path(package_code: str, document_code: str, extension: str) -> str:
    normalized_extension = extension.lower().lstrip(".")
    if not re.fullmatch(r"[a-z0-9]{1,20}", normalized_extension):
        raise ValueError("Extensão inválida")
    return (
        f"{_normalize_code(package_code)}--"
        f"{_normalize_code(document_code)}.{normalized_extension}"
    )
```

- [ ] **Step 3: Implementar criação de condomínio**

`POST /condominios` exige identidade administrativa, normaliza o slug do nome,
chama `create_private_repository()`, grava `github_owner` e
`github_repository` e responde 201. Nome ou repositório duplicado responde
409. Falha do GitHub não cria o condomínio. O administrador criador recebe um
`AccessGrant` automaticamente. As listagens retornam apenas condomínios
permitidos para a identidade atual.

- [ ] **Step 4: Implementar concessão de acesso**

`POST /condominios/{id}/acessos` exige administrador e recebe:

```json
{"principalType": "SERVICE", "principalId": "<uuid>"}
```

O endpoint valida que o usuário ou serviço existe, cria `AccessGrant` e
responde 409 quando a concessão já existe.

- [ ] **Step 5: Implementar pacotes e documentos**

`POST /condominios/{id}/pacotes` recebe:

```json
{"codigo": "PACOTE-001", "descricao": "Modelo arquitetônico"}
```

`POST /pacotes/{id}/documentos` recebe:

```json
{"codigo": "MODELO", "nome": "Modelo geral", "extensao": "ifc"}
```

O serviço verifica `ALLOWED_EXTENSIONS`, cria o `git_path` estável e devolve
409 para código ou caminho repetido.

- [ ] **Step 6: Registrar routers, testar e versionar**

Run: `uv run pytest tests/unit/test_document_naming.py tests/integration/test_condominiums.py tests/integration/test_documents.py -v`

Expected: PASS para criação, listagem, duplicidade, autorização e extensão
negada.

```bash
git add src/doc_version_manager/condominiums src/doc_version_manager/documents src/doc_version_manager/main.py tests
git commit -m "feat: manage condominiums packages and documents"
```

---

### Task 6: Publicação idempotente de versões

**Files:**
- Create: `src/doc_version_manager/documents/service.py`
- Modify: `src/doc_version_manager/documents/router.py`
- Modify: `src/doc_version_manager/documents/schemas.py`
- Create: `tests/integration/test_versions.py`

**Interfaces:**
- Produces: `publish_version(document_id, upload, source_revision, idempotency_key, identity, session, github) -> VersionRead`.
- Produces: `POST /documentos/{id}/versoes`.

- [ ] **Step 1: Testar criação e repetição**

```python
# tests/integration/test_versions.py
async def test_repeated_idempotency_key_returns_same_version(
    authorized_client,
    seeded_document,
    fake_github,
) -> None:
    files = {"file": ("model.ifc", b"ISO-10303-21;", "application/octet-stream")}
    data = {"sourceRevision": "7", "idempotencyKey": "request-123"}

    first = await authorized_client.post(
        f"/documentos/{seeded_document.id}/versoes",
        files=files,
        data=data,
    )
    second = await authorized_client.post(
        f"/documentos/{seeded_document.id}/versoes",
        files=files,
        data=data,
    )

    assert first.status_code == 201
    assert second.status_code == 200
    assert first.json()["id"] == second.json()["id"]
    assert fake_github.put_file_calls == 1
```

- [ ] **Step 2: Implementar validação do upload**

Ler o upload em blocos, rejeitar `Content-Length` ou conteúdo acima de
`MAX_UPLOAD_BYTES`, calcular SHA-256 e conferir a extensão do nome com a
extensão registrada. Upload vazio responde 422.

- [ ] **Step 3: Persistir PENDING antes do GitHub**

Dentro de uma transação curta:

1. Buscar `(document_id, idempotency_key)`.
2. Retornar a versão existente quando encontrada.
3. Calcular `numero = max(numero) + 1` sob lock da linha do documento.
4. Inserir `DocumentVersion(status=PENDING)`.
5. Commitar antes da chamada externa.

- [ ] **Step 4: Serializar e publicar**

Adquirir:

```python
await session.execute(
    text(
        "SELECT pg_advisory_xact_lock("
        "hashtextextended(CAST(:condominium_id AS text), 0))"
    ),
    {"condominium_id": str(condominium_id)},
)
```

Criar a mensagem:

```text
Publica PACOTE-001--MODELO.ifc

Condominio: <uuid>
Pacote: PACOTE-001
Documento: <uuid>
Source-Revision: 7
Idempotency-Key: request-123
```

Após `put_file()`, preencher `commit_sha`, marcar `AVAILABLE` e atualizar
`Document.current_version_id` na mesma transação.

Erro 4xx confirmado antes do commit marca `FAILED`. Timeout, desconexão ou 5xx
mantém `PENDING` para reconciliação.

- [ ] **Step 5: Testar concorrência, limite e falhas**

Run: `uv run pytest tests/integration/test_versions.py -v`

Expected: PASS para criação, idempotência, SHA-256, tamanho máximo, extensão,
dois uploads concorrentes e erro incerto.

- [ ] **Step 6: Versionar**

```bash
git add src/doc_version_manager/documents tests/integration/test_versions.py
git commit -m "feat: publish idempotent document versions"
```

---

### Task 7: Histórico, streaming e restauração

**Files:**
- Modify: `src/doc_version_manager/documents/router.py`
- Modify: `src/doc_version_manager/documents/service.py`
- Modify: `src/doc_version_manager/documents/schemas.py`
- Create: `tests/integration/test_downloads.py`

**Interfaces:**
- Produces: listagem e detalhe de versões.
- Produces: download raw com `Content-Disposition: attachment`.
- Produces: restauração como uma nova versão.

- [ ] **Step 1: Testar que o download usa o commit selecionado**

```python
# tests/integration/test_downloads.py
async def test_download_streams_selected_commit(
    authorized_client,
    available_version,
    fake_github,
) -> None:
    response = await authorized_client.get(
        f"/documentos/{available_version.document_id}"
        f"/versoes/{available_version.number}/download"
    )

    assert response.status_code == 200
    assert response.content == b"ISO-10303-21;"
    assert fake_github.last_stream_ref == available_version.commit_sha
    assert "attachment" in response.headers["content-disposition"]
```

- [ ] **Step 2: Implementar consultas**

`GET /documentos/{id}/versoes` ordena por número decrescente e pagina com
`limit` entre 1 e 100 e cursor por número. O detalhe devolve metadados, nunca
conteúdo ou credencial.

- [ ] **Step 3: Implementar streaming**

Somente `AVAILABLE` pode ser baixada. O router cria `StreamingResponse` usando
diretamente `github.stream_file(repository, git_path, commit_sha)` e define:

```python
headers = {
    "Content-Disposition": f'attachment; filename="{safe_filename}"',
    "X-Content-SHA256": version.content_sha256,
}
```

- [ ] **Step 4: Implementar restauração**

`POST /documentos/{id}/versoes/{numero}/restaurar`:

1. Valida autorização e status `AVAILABLE`.
2. Lê os bytes pelo commit histórico.
3. Chama o mesmo fluxo de publicação com
   `source_revision="restore:<numero>"`.
4. Exige `Idempotency-Key` no header.
5. Cria novo commit e novo número; nunca move ou apaga commit antigo.

- [ ] **Step 5: Testar e versionar**

Run: `uv run pytest tests/integration/test_downloads.py tests/integration/test_versions.py -v`

Expected: PASS para histórico, versão ausente, versão FAILED, download,
isolamento entre condomínios e restauração.

```bash
git add src/doc_version_manager/documents tests/integration
git commit -m "feat: browse download and restore versions"
```

---

### Task 8: Reconciliação de publicações incertas

**Files:**
- Create: `src/doc_version_manager/reconciliation/service.py`
- Modify: `src/doc_version_manager/main.py`
- Create: `tests/integration/test_reconciliation.py`

**Interfaces:**
- Produces: `reconcile_pending_versions(session_factory, github) -> ReconciliationResult`.
- Produces: rotina na inicialização e a cada sessenta segundos.

- [ ] **Step 1: Testar recuperação de commit**

```python
# tests/integration/test_reconciliation.py
async def test_reconciliation_completes_pending_version(
    pending_version,
    fake_github,
    session_factory,
) -> None:
    fake_github.found_commit = "a" * 40

    result = await reconcile_pending_versions(session_factory, fake_github)

    assert result.available == 1
    assert result.failed == 0
```

- [ ] **Step 2: Implementar reconciliação exclusiva**

A rotina adquire `pg_try_advisory_lock(847391)`; se receber `false`, encerra
sem trabalho. Para cada versão `PENDING`, consulta
`find_commit_by_idempotency()`.

- [ ] **Step 3: Implementar limite de tentativas**

- Commit encontrado: preencher SHA, marcar `AVAILABLE` e atualizar
  `current_version_id`.
- Não encontrado: incrementar `reconciliation_attempts`.
- Quinta consulta sem commit: marcar `FAILED` com
  `failure_reason="Commit não encontrado após cinco reconciliações"`.
- Erro do GitHub: não incrementar, pois a consulta não foi conclusiva.

O advisory lock global sempre é liberado em `finally`.

- [ ] **Step 4: Agendar no lifespan**

Usar `asyncio.TaskGroup` ou task explícita no lifespan do FastAPI. Executar uma
vez ao iniciar, aguardar sessenta segundos entre ciclos e cancelar
graciosamente no shutdown.

- [ ] **Step 5: Testar e versionar**

Run: `uv run pytest tests/integration/test_reconciliation.py -v`

Expected: PASS para commit encontrado, cinco ausências, erro GitHub, duas
instâncias e cancelamento.

```bash
git add src/doc_version_manager/reconciliation src/doc_version_manager/main.py tests/integration/test_reconciliation.py
git commit -m "feat: reconcile uncertain GitHub commits"
```

---

### Task 9: Docker Compose e desenvolvimento híbrido

**Files:**
- Create: `Dockerfile`
- Create: `compose.yaml`
- Modify: `.dockerignore`
- Modify: `.env.example`
- Create: `README.md`
- Create: `tests/integration/test_runtime_config.py`

**Interfaces:**
- Produces: `docker compose up --build`.
- Produces: `docker compose up postgres` seguido de
  `uv run fastapi dev src/doc_version_manager/main.py`.

- [ ] **Step 1: Criar Dockerfile em dois estágios**

```dockerfile
# Dockerfile
FROM python:3.12-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

FROM python:3.12-slim
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY src ./src
COPY migrations ./migrations
COPY alembic.ini ./
ENV PATH="/app/.venv/bin:$PATH"
ENV PYTHONPATH="/app/src"
EXPOSE 8000
CMD ["uvicorn", "doc_version_manager.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

- [ ] **Step 2: Criar Compose**

```yaml
# compose.yaml
services:
  postgres:
    image: postgres:16-alpine
    environment:
      POSTGRES_DB: doc
      POSTGRES_USER: doc
      POSTGRES_PASSWORD: doc
    ports:
      - "5432:5432"
    volumes:
      - postgres_data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U doc -d doc"]
      interval: 5s
      timeout: 3s
      retries: 10

  migrate:
    build: .
    command: ["alembic", "upgrade", "head"]
    env_file: .env
    environment:
      DATABASE_URL: postgresql+psycopg://doc:doc@postgres:5432/doc
    depends_on:
      postgres:
        condition: service_healthy

  api:
    build: .
    env_file: .env
    environment:
      DATABASE_URL: postgresql+psycopg://doc:doc@postgres:5432/doc
    ports:
      - "8000:8000"
    depends_on:
      migrate:
        condition: service_completed_successfully

volumes:
  postgres_data:
```

O `.env` usado no Compose define hostname `postgres`; `.env.local` usa
`localhost`. Somente `.env.example` é versionado.

- [ ] **Step 3: Documentar comandos exatos**

O README deve conter:

```powershell
# Ambiente completo
Copy-Item .env.example .env
docker compose up --build

# Backend local e PostgreSQL em container
docker compose up -d postgres
Copy-Item .env.example .env
uv sync
uv run alembic upgrade head
uv run fastapi dev src/doc_version_manager/main.py
```

Incluir instruções para gerar uma GitHub App com permissões de administração
e conteúdo em leitura/escrita, instalar na organização e fornecer App ID,
Installation ID e chave privada por secret.

- [ ] **Step 4: Validar os dois modos**

Run: `docker compose config`

Expected: configuração válida sem interpolação ausente.

Run: `docker compose up -d postgres && uv run pytest`

Expected: todos os testes passam com backend local.

Run: `docker compose up --build -d && Invoke-RestMethod http://localhost:8000/ready`

Expected:

```json
{"status":"ready"}
```

- [ ] **Step 5: Versionar**

```bash
git add Dockerfile compose.yaml .dockerignore .env.example README.md tests/integration/test_runtime_config.py
git commit -m "build: support compose and local backend workflows"
```

---

### Task 10: Cliente HTML mínimo e verificação ponta a ponta

**Files:**
- Create: `web/index.html`
- Create: `web/app.js`
- Create: `web/styles.css`
- Modify: `compose.yaml`
- Create: `tests/e2e/test_document_flow.py`

**Interfaces:**
- Consumes: API pública já definida.
- Produces: listagem de condomínios, pacotes, documentos e versões, além de
  botão de download.

- [ ] **Step 1: Criar HTML acessível sem lógica de negócio**

`index.html` deve conter formulário de login, seletores de condomínio e
pacote, tabela de documentos e painel de versões. O JavaScript guarda o JWT
somente em memória e usa `Authorization: Bearer`.

- [ ] **Step 2: Implementar navegação e download**

```javascript
// web/app.js
let accessToken = "";

async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  const response = await fetch(`/api${path}`, {...options, headers});
  if (!response.ok) {
    const body = await response.json();
    throw new Error(body.error?.message || "Falha na requisição");
  }
  return response;
}

async function downloadVersion(documentId, versionNumber, filename) {
  const response = await api(
    `/documentos/${documentId}/versoes/${versionNumber}/download`
  );
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}
```

O frontend nunca recebe `github_repository`, `commit_sha` completo, token ou
URL direta do GitHub.

- [ ] **Step 3: Servir o HTML isoladamente**

Adicionar serviço Nginx no Compose que serve `web/` e encaminha `/api/` para
`api:8000`. O HTML permanece substituível por qualquer frontend futuro.

```nginx
# web/nginx.conf
server {
    listen 80;
    root /usr/share/nginx/html;
    index index.html;

    location / {
        try_files $uri /index.html;
    }

    location /api/ {
        proxy_pass http://api:8000/;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

Adicionar ao Compose:

```yaml
  web:
    image: nginx:1.27-alpine
    ports:
      - "8080:80"
    volumes:
      - ./web:/usr/share/nginx/html:ro
      - ./web/nginx.conf:/etc/nginx/conf.d/default.conf:ro
    depends_on:
      - api
```

- [ ] **Step 4: Criar teste ponta a ponta do fluxo principal**

O teste deve:

1. Autenticar serviço.
2. Criar condomínio e confirmar repositório privado no fake GitHub.
3. Criar pacote e documento.
4. Publicar versão 1.
5. Publicar versão 2.
6. Listar duas versões.
7. Baixar a versão 1 e conferir SHA-256.
8. Restaurar a versão 1.
9. Confirmar versão 3 como atual.
10. Repetir idempotency key e confirmar ausência de quarto commit.

Run: `uv run pytest tests/e2e/test_document_flow.py -v`

Expected: PASS.

- [ ] **Step 5: Executar a verificação final**

Run: `uv run ruff check . && uv run mypy src && uv run pytest`

Expected: lint, tipos e todos os testes passam.

Run: `docker compose up --build -d`

Expected: `postgres`, `api` e `web` ficam healthy; migração termina com código
zero.

- [ ] **Step 6: Versionar**

```bash
git add web compose.yaml tests/e2e
git commit -m "feat: add minimal document management client"
```

---

## Checklist de conclusão

- [ ] Repositório privado criado automaticamente por condomínio.
- [ ] Autenticação GitHub App sem token pessoal.
- [ ] API keys distintas para A e B.
- [ ] Login JWT e autorização por condomínio.
- [ ] Pacotes e documentos com caminho seguro e estável.
- [ ] Commit idempotente por publicação.
- [ ] Concorrência serializada por condomínio.
- [ ] Histórico, download privado por streaming e restauração.
- [ ] Reconciliação após falhas incertas.
- [ ] Compose completo e backend local com PostgreSQL em container.
- [ ] HTML isolado sem credenciais GitHub.
- [ ] Unitários, integração, concorrência, falhas e ponta a ponta aprovados.
