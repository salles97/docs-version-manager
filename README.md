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

OpenAPI/Swagger: `http://localhost:8000/docs`.

## Endpoints

Rotas de negócio exigem o header `X-Api-Key` com o mesmo valor de `API_KEY`.
Não há cadastro de pacote: o primeiro `POST` cria a pasta no repositório.

| Método | Path | Auth | Descrição |
|--------|------|------|-----------|
| GET | `/health` | não | Saúde da aplicação |
| GET | `/ready` | não | Confere o repositório GitHub |
| GET | `/packages` | `X-Api-Key` | Lista pastas (pacotes) na raiz |
| GET | `/packages/{code}/files` | `X-Api-Key` | Lista arquivos do pacote |
| POST | `/packages/{code}/files` | `X-Api-Key` | Publica um arquivo (commit + tag `vN`) |
| GET | `/packages/{code}/files/{name}/versions` | `X-Api-Key` | Lista versões, da mais recente à mais antiga |
| GET | `/packages/{code}/files/{name}/versions/{version}` | `X-Api-Key` | Metadados de uma versão (`v1`, `v2`, …) |
| GET | `/packages/{code}/files/{name}/versions/{version}/download` | `X-Api-Key` | Download do conteúdo nessa versão |

### Publicar arquivo

`POST /packages/{code}/files` — `multipart/form-data`:

| Campo | Tipo | Obrigatório |
|-------|------|-------------|
| `file` | arquivo | sim |
| `authorName` | texto | sim |
| `authorEmail` | texto | sim |

Resposta `201`:

```json
{
  "package": "PAC-001",
  "filename": "modelo.ifc",
  "version": "v1",
  "commitSha": "...",
  "path": "PAC-001/modelo.ifc"
}
```

### Listagens

`GET /packages` → `[{"code":"PAC-001"}]`

`GET /packages/{code}/files` → `[{"name":"modelo.ifc","path":"PAC-001/modelo.ifc","size":7}]`

`GET /packages/{code}/files/{name}/versions` → `[{"version":"v2","commitSha":"...","tag":"PAC-001/modelo.ifc/v2"}]`

## Verificação

```powershell
docker compose config
uv run pytest
docker compose up --build -d
Invoke-RestMethod http://localhost:8000/ready
```

A última chamada deve retornar `{"status":"ready"}`.
