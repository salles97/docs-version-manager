from dataclasses import dataclass

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from doc_version_manager.condominiums.models import Condominium
from doc_version_manager.documents.models import (
    Document,
    DocumentVersion,
    VersionStatus,
)
from doc_version_manager.github.errors import (
    GitHubConfigurationError,
    GitHubConflictError,
    GitHubNotFoundError,
    GitHubRequestRejectedError,
    GitHubUncertainError,
)
from doc_version_manager.github.protocol import GitHubGateway

ADVISORY_LOCK_ID = 847391
MAX_RECONCILIATION_ATTEMPTS = 5
COMMIT_NOT_FOUND_REASON = "Commit não encontrado após cinco reconciliações"
GITHUB_ERRORS = (
    GitHubConfigurationError,
    GitHubConflictError,
    GitHubNotFoundError,
    GitHubRequestRejectedError,
    GitHubUncertainError,
)


@dataclass(frozen=True, slots=True)
class ReconciliationResult:
    available: int = 0
    failed: int = 0


async def reconcile_pending_versions(
    session_factory: async_sessionmaker[AsyncSession],
    github: GitHubGateway,
) -> ReconciliationResult:
    available = 0
    failed = 0
    lock_acquired = False

    async with session_factory() as session:
        try:
            lock_acquired = bool(
                await session.scalar(
                    text(f"SELECT pg_try_advisory_lock({ADVISORY_LOCK_ID})")
                )
            )
            if not lock_acquired:
                return ReconciliationResult()

            rows = (
                await session.execute(
                    select(DocumentVersion, Document, Condominium)
                    .join(Document, Document.id == DocumentVersion.document_id)
                    .join(
                        Condominium,
                        Condominium.id == Document.condominium_id,
                    )
                    .where(DocumentVersion.status == VersionStatus.PENDING)
                    .order_by(DocumentVersion.created_at)
                )
            ).all()
            for version, document, condominium in rows:
                if (
                    condominium.github_owner is None
                    or condominium.github_repository is None
                ):
                    continue
                repository = (
                    f"{condominium.github_owner}/{condominium.github_repository}"
                )
                try:
                    commit_sha = await github.find_commit_by_idempotency(
                        repository,
                        version.idempotency_key,
                    )
                except GITHUB_ERRORS:
                    continue

                if commit_sha is not None:
                    version.commit_sha = commit_sha
                    version.status = VersionStatus.AVAILABLE
                    document.current_version_id = version.id
                    available += 1
                else:
                    version.reconciliation_attempts += 1
                    if (
                        version.reconciliation_attempts
                        >= MAX_RECONCILIATION_ATTEMPTS
                    ):
                        version.status = VersionStatus.FAILED
                        version.failure_reason = COMMIT_NOT_FOUND_REASON
                        failed += 1
                await session.commit()

            return ReconciliationResult(available=available, failed=failed)
        finally:
            if lock_acquired:
                await session.rollback()
                await session.execute(
                    text(f"SELECT pg_advisory_unlock({ADVISORY_LOCK_ID})")
                )
                await session.commit()
