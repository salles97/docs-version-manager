from pathlib import Path


PROJECT_ROOT = Path(__file__).parents[2]


def test_container_runtime_uses_reproducible_production_dependencies() -> None:
    dockerfile = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert "FROM python:3.12-slim AS builder" in dockerfile
    assert "uv sync --frozen --no-dev --no-install-project" in dockerfile
    assert "COPY --from=builder /app/.venv /app/.venv" in dockerfile
    assert 'CMD ["uvicorn", "doc_version_manager.main:app"' in dockerfile


def test_compose_orders_database_migration_and_api_startup() -> None:
    compose = (PROJECT_ROOT / "compose.yaml").read_text(encoding="utf-8")

    assert "postgres:" in compose
    assert "migrate:" in compose
    assert "api:" in compose
    assert compose.count("required: false") == 2
    assert "condition: service_healthy" in compose
    assert "condition: service_completed_successfully" in compose
    assert "postgresql+psycopg://doc:doc@postgres:5432/doc" in compose


def test_documentation_covers_full_and_hybrid_windows_workflows() -> None:
    readme = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")

    assert "docker compose up --build" in readme
    assert "docker compose up -d postgres" in readme
    assert "uv run alembic upgrade head" in readme
    assert "uv run fastapi dev src/doc_version_manager/main.py" in readme
