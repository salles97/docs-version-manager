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


def test_removed_persistence_modules_are_gone() -> None:
    src = PROJECT_ROOT / "src" / "doc_version_manager"
    assert not (src / "database.py").exists()
    assert not (src / "condominiums").exists()
    assert not (PROJECT_ROOT / "alembic.ini").exists()
    assert not (PROJECT_ROOT / "web").exists()
