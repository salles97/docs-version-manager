# Postman — doc-version-manager

Collection mínima para validar a API local com header `X-Api-Key`.

## Arquivos

| Arquivo | Descrição |
|---------|-----------|
| `doc-version-manager.postman_collection.json` | Collection v2.1 com as rotas atuais |
| `doc-version-manager.postman_environment.json` | Environment local (`baseUrl`, `apiKey`) |

## Importação

1. Abra o Postman.
2. **Import** → os dois arquivos JSON.
3. Selecione o environment **doc-version-manager Local**.
4. Preencha `apiKey` com o mesmo valor de `API_KEY` no `.env`.

## Pré-requisitos

- API em `http://localhost:8000` (`docker compose up --build` ou `uv run fastapi dev src/doc_version_manager/main.py`)
- GitHub App e repositório configurados no `.env` para publicar e listar

Não há JWT, login, usuários nem condomínios.

## Ordem sugerida

| # | Request | Salva variável |
|---|---------|----------------|
| 1 | Health Check | — |
| 2 | Readiness Check | — |
| 3 | Listar Pacotes | `packageCode` *(se vazio)* |
| 4 | Publicar Arquivo | `packageCode`, `filename`, `versao` |
| 5 | Listar Arquivos | `filename` *(se vazio)* |
| 6 | Listar Versões | `versao` |
| 7 | Detalhe da Versão | — |
| 8 | Download da Versão | — |

> **Publicar Arquivo:** selecione um arquivo local no campo `arquivo` (extensão permitida, ex. `.ifc` ou `.txt`) antes de enviar.

## Endpoints

| Método | Path | Auth |
|--------|------|------|
| GET | `/health` | não |
| GET | `/ready` | não |
| GET | `/pacotes` | `X-Api-Key` |
| GET | `/pacotes/{codigo}/arquivos` | `X-Api-Key` |
| POST | `/pacotes/{codigo}/arquivos` | `X-Api-Key` |
| GET | `/pacotes/{codigo}/arquivos/{nome}/versoes` | `X-Api-Key` |
| GET | `/pacotes/{codigo}/arquivos/{nome}/versoes/{versao}` | `X-Api-Key` |
| GET | `/pacotes/{codigo}/arquivos/{nome}/versoes/{versao}/download` | `X-Api-Key` |
