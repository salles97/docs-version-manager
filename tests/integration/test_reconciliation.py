import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import delete, update

from doc_version_manager.condominiums.models import Condominium
from doc_version_manager.database import SessionFactory
from doc_version_manager.documents.models import (
    Document,
    DocumentVersion,
    Package,
    VersionStatus,
)
from doc_version_manager.github.errors import GitHubUncertainError
from doc_version_manager.github.models import CommitResult, Repository
from doc_version_manager.main import create_app
from doc_version_manager.reconciliation.service import reconcile_pending_versions


class FakeGitHubGateway:
    def __init__(self) -> None:
        self.found_commit: str | None = None
        self.error: Exception | None = None
        self.calls = 0
        self.entered = asyncio.Event()
        self.release: asyncio.Event | None = None
        self.cancelled = False

    async def create_private_repository(self, name: str) -> Repository:
        return Repository(name=name, full_name=f"example-org/{name}")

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

    async def find_commit_by_idempotency(
        self,
        repository: str,
        key: str,
    ) -> str | None:
        self.calls += 1
        self.entered.set()
        try:
            if self.release is not None:
                await self.release.wait()
            if self.error is not None:
                raise self.error
            return self.found_commit
        except asyncio.CancelledError:
            self.cancelled = True
            raise


@pytest.fixture(autouse=True)
async def clean_data() -> AsyncIterator[None]:
    await _clean_data()
    yield
    await _clean_data()


async def _clean_data() -> None:
    async with SessionFactory() as session:
        await session.execute(update(Document).values(current_version_id=None))
        await session.execute(delete(DocumentVersion))
        await session.execute(delete(Document))
        await session.execute(delete(Package))
        await session.execute(delete(Condominium))
        await session.commit()


@pytest.fixture
async def pending_version() -> tuple[DocumentVersion, Document]:
    async with SessionFactory() as session:
        condominium = Condominium(
            name="Residencial",
            github_owner="example-org",
            github_repository="residencial",
            status="ACTIVE",
            failure_reason=None,
            created_at=datetime.now(UTC),
        )
        session.add(condominium)
        await session.flush()
        package = Package(
            condominium_id=condominium.id,
            code="PACOTE-001",
            description="Modelo",
            created_at=datetime.now(UTC),
        )
        session.add(package)
        await session.flush()
        document = Document(
            condominium_id=condominium.id,
            package_id=package.id,
            code="MODELO",
            name="Modelo",
            extension="ifc",
            git_path="PACOTE-001--MODELO.ifc",
            current_version_id=None,
            created_at=datetime.now(UTC),
        )
        session.add(document)
        await session.flush()
        version = DocumentVersion(
            document_id=document.id,
            number=1,
            status=VersionStatus.PENDING,
            commit_sha=None,
            content_sha256="0" * 64,
            size=10,
            source_revision="7",
            idempotency_key="request-123",
            created_by="admin@example.com",
            created_at=datetime.now(UTC),
            failure_reason=None,
            reconciliation_attempts=0,
        )
        session.add(version)
        await session.commit()
        return version, document


async def test_reconciliation_completes_pending_version(
    pending_version: tuple[DocumentVersion, Document],
) -> None:
    version, document = pending_version
    github = FakeGitHubGateway()
    github.found_commit = "a" * 40

    result = await reconcile_pending_versions(SessionFactory, github)

    assert result.available == 1
    assert result.failed == 0
    async with SessionFactory() as session:
        persisted_version = await session.get(DocumentVersion, version.id)
        persisted_document = await session.get(Document, document.id)
    assert persisted_version is not None
    assert persisted_document is not None
    assert persisted_version.status is VersionStatus.AVAILABLE
    assert persisted_version.commit_sha == "a" * 40
    assert persisted_document.current_version_id == version.id


async def test_fifth_absence_marks_pending_version_failed(
    pending_version: tuple[DocumentVersion, Document],
) -> None:
    version, _document = pending_version
    github = FakeGitHubGateway()

    for _ in range(4):
        result = await reconcile_pending_versions(SessionFactory, github)
        assert result.failed == 0
    result = await reconcile_pending_versions(SessionFactory, github)

    assert result.available == 0
    assert result.failed == 1
    async with SessionFactory() as session:
        persisted = await session.get(DocumentVersion, version.id)
    assert persisted is not None
    assert persisted.status is VersionStatus.FAILED
    assert persisted.reconciliation_attempts == 5
    assert (
        persisted.failure_reason
        == "Commit não encontrado após cinco reconciliações"
    )


async def test_github_error_does_not_increment_attempts(
    pending_version: tuple[DocumentVersion, Document],
) -> None:
    version, _document = pending_version
    github = FakeGitHubGateway()
    github.error = GitHubUncertainError()

    result = await reconcile_pending_versions(SessionFactory, github)

    assert result.available == 0
    assert result.failed == 0
    async with SessionFactory() as session:
        persisted = await session.get(DocumentVersion, version.id)
    assert persisted is not None
    assert persisted.status is VersionStatus.PENDING
    assert persisted.reconciliation_attempts == 0


async def test_only_one_instance_reconciles_at_a_time(
    pending_version: tuple[DocumentVersion, Document],
) -> None:
    _version, _document = pending_version
    github = FakeGitHubGateway()
    github.found_commit = "b" * 40
    github.release = asyncio.Event()

    first = asyncio.create_task(reconcile_pending_versions(SessionFactory, github))
    await asyncio.wait_for(github.entered.wait(), timeout=1)
    second = await reconcile_pending_versions(SessionFactory, github)
    github.release.set()
    first_result = await first

    assert first_result.available == 1
    assert second.available == 0
    assert second.failed == 0
    assert github.calls == 1


async def test_lifespan_runs_immediately_and_every_interval(
    pending_version: tuple[DocumentVersion, Document],
) -> None:
    _version, _document = pending_version
    github = FakeGitHubGateway()
    app = create_app(
        reconciliation_session_factory=SessionFactory,
        reconciliation_github=github,
        reconciliation_interval=0.01,
    )

    async with app.router.lifespan_context(app):
        async with asyncio.timeout(1):
            while github.calls < 2:
                await asyncio.sleep(0.01)

    assert github.calls >= 2


async def test_lifespan_cancels_reconciliation_gracefully(
    pending_version: tuple[DocumentVersion, Document],
) -> None:
    _version, _document = pending_version
    github = FakeGitHubGateway()
    github.release = asyncio.Event()
    app = create_app(
        reconciliation_session_factory=SessionFactory,
        reconciliation_github=github,
        reconciliation_interval=60,
    )

    async with app.router.lifespan_context(app):
        await asyncio.wait_for(github.entered.wait(), timeout=1)

    assert github.cancelled
