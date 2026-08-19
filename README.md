# Doc Version Manager

API para versionamento de documentos em repositórios privados do GitHub.

## Pré-requisitos

- Docker Desktop com Docker Compose;
- Python 3.12;
- `uv`.

## Configuração

Copie `.env.example` para `.env` e preencha:

- `API_KEY` — valor comparado com o header `X-Api-Key` em cada requisição autenticada;
- `GITHUB_ORG` e `GITHUB_REPOSITORY` — organização e repositório privado onde as versões são gravadas;
- `GITHUB_APP_ID`, `GITHUB_INSTALLATION_ID` e `GITHUB_PRIVATE_KEY` — credenciais da GitHub App.

## Configurar a GitHub App

1. Em uma organização do GitHub, acesse **Settings > Developer settings >
   GitHub Apps > New GitHub App**.
2. Em **Repository permissions**, habilite apenas:
   - **Contents: Read and write**.
   A App não cria repositórios; não habilite Administration.
3. Crie a App, anote o **App ID** e gere uma chave privada.
4. Instale a App na organização e anote o **Installation ID** exibido na URL da
   instalação.
5. Preencha `GITHUB_ORG`, `GITHUB_REPOSITORY`, `GITHUB_APP_ID` e
   `GITHUB_INSTALLATION_ID` no `.env`.
6. Forneça a chave privada por um secret do ambiente de execução no campo
   `GITHUB_PRIVATE_KEY`. Nunca versione a chave. Em `.env`, represente as
   quebras de linha como `\n` e mantenha o valor entre aspas.

## Ambiente com Docker Compose

O Compose sobe apenas a API. Não há serviço de banco.

No PowerShell:

```powershell
Copy-Item .env.example .env
docker compose up --build
```

A API fica disponível em `http://localhost:8000`.

Para encerrar:

```powershell
docker compose down
```

## Backend local no Windows

Para hot reload no Windows:

```powershell
Copy-Item .env.example .env
uv sync
uv run fastapi dev src/doc_version_manager/main.py
```

A API fica disponível em `http://localhost:8000`.

## Verificação

```powershell
docker compose config
uv run pytest
docker compose up --build -d
Invoke-RestMethod http://localhost:8000/ready
```

A última chamada deve retornar `{"status":"ready"}`.
