# Postman — doc-version-manager

Minimal collection to exercise the local API with the `X-Api-Key` header.

## Files

| File | Description |
|------|-------------|
| `doc-version-manager.postman_collection.json` | Collection v2.1 with current routes |
| `doc-version-manager.postman_environment.json` | Local environment (`baseUrl`, `apiKey`) |

## Import

1. Open Postman.
2. **Import** → both JSON files.
3. Select the **doc-version-manager Local** environment.
4. Set `apiKey` to the same value as `API_KEY` in `.env`.

## Prerequisites

- API at `http://localhost:8000` (`docker compose up --build` or `uv run fastapi dev src/doc_version_manager/main.py`)
- GitHub App and repository configured in `.env` to publish and list

There is no JWT, login, users, or condominiums.

## Suggested order

| # | Request | Saves variable |
|---|---------|----------------|
| 1 | Health Check | — |
| 2 | Readiness Check | — |
| 3 | List Packages | `packageCode` *(if empty)* |
| 4 | Publish File | `packageCode`, `filename`, `version` |
| 5 | List Files | `filename` *(if empty)* |
| 6 | List Versions | `version` |
| 7 | Version Detail | — |
| 8 | Download Version | — |

> **Publish File:** select a local file in the `file` field (allowed extension, e.g. `.ifc` or `.txt`) before sending.

## Endpoints

| Method | Path | Auth |
|--------|------|------|
| GET | `/health` | no |
| GET | `/ready` | no |
| GET | `/packages` | `X-Api-Key` |
| GET | `/packages/{code}/files` | `X-Api-Key` |
| POST | `/packages/{code}/files` | `X-Api-Key` |
| GET | `/packages/{code}/files/{name}/versions` | `X-Api-Key` |
| GET | `/packages/{code}/files/{name}/versions/{version}` | `X-Api-Key` |
| GET | `/packages/{code}/files/{name}/versions/{version}/download` | `X-Api-Key` |
