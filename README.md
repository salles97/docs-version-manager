# Doc Version Manager

API para versionamento de documentos em repositórios privados do GitHub.

## Pré-requisitos

- Docker Desktop com Docker Compose;
- Python 3.12;
- `uv`.

## Ambiente completo com Docker Compose

No PowerShell:

```powershell
Copy-Item .env.example .env
docker compose up --build
```

O Compose inicia o PostgreSQL, aguarda o banco ficar saudável, executa as
migrações e somente então inicia a API em `http://localhost:8000`. Dentro dos
containers, `DATABASE_URL` é substituída para usar o hostname `postgres`.

Para encerrar:

```powershell
docker compose down
```

Use `docker compose down -v` somente quando também quiser remover os dados do
PostgreSQL.

## Backend local e PostgreSQL em container

Esse modo permite hot reload do backend no Windows enquanto mantém apenas o
banco no Docker:

```powershell
docker compose up -d postgres
Copy-Item .env.example .env
uv sync
uv run alembic upgrade head
uv run fastapi dev src/doc_version_manager/main.py
```

Nesse fluxo, a `DATABASE_URL` de `.env.example` usa `localhost`. A API fica
disponível em `http://localhost:8000`.

## Configurar a GitHub App

1. Em uma organização do GitHub, acesse **Settings > Developer settings >
   GitHub Apps > New GitHub App**.
2. Em **Repository permissions**, habilite:
   - **Administration: Read and write**;
   - **Contents: Read and write**.
3. Crie a App, anote o **App ID** e gere uma chave privada.
4. Instale a App na organização e anote o **Installation ID** exibido na URL da
   instalação.
5. Preencha `GITHUB_ORG`, `GITHUB_APP_ID` e `GITHUB_INSTALLATION_ID` no `.env`.
6. Forneça a chave privada por um secret do ambiente de execução no campo
   `GITHUB_PRIVATE_KEY`. Nunca versione a chave. Em `.env`, represente as
   quebras de linha como `\n` e mantenha o valor entre aspas.

## Verificação

```powershell
docker compose config
docker compose up -d postgres
uv run pytest
docker compose up --build -d
Invoke-RestMethod http://localhost:8000/ready
```

A última chamada deve retornar `{"status":"ready"}`.
