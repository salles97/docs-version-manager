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
