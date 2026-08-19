"""Scope document paths and track condominium provisioning."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("condominiums", "github_owner", nullable=True)
    op.alter_column("condominiums", "github_repository", nullable=True)
    op.add_column(
        "condominiums",
        sa.Column("failure_reason", sa.String(length=500), nullable=True),
    )

    op.drop_constraint("documents_git_path_key", "documents", type_="unique")
    op.add_column(
        "documents",
        sa.Column("condominium_id", sa.Uuid(), nullable=True),
    )
    op.execute(
        """
        UPDATE documents
        SET condominium_id = packages.condominium_id
        FROM packages
        WHERE documents.package_id = packages.id
        """
    )
    op.alter_column("documents", "condominium_id", nullable=False)
    op.create_foreign_key(
        "fk_documents_condominium_id_condominiums",
        "documents",
        "condominiums",
        ["condominium_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_unique_constraint(
        "uq_documents_condominium_git_path",
        "documents",
        ["condominium_id", "git_path"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_documents_condominium_git_path",
        "documents",
        type_="unique",
    )
    op.drop_constraint(
        "fk_documents_condominium_id_condominiums",
        "documents",
        type_="foreignkey",
    )
    op.drop_column("documents", "condominium_id")
    op.create_unique_constraint(
        "documents_git_path_key",
        "documents",
        ["git_path"],
    )

    op.drop_column("condominiums", "failure_reason")
    op.execute(
        """
        UPDATE condominiums
        SET github_owner = COALESCE(github_owner, 'unknown'),
            github_repository = COALESCE(github_repository, id::text)
        """
    )
    op.alter_column("condominiums", "github_repository", nullable=False)
    op.alter_column("condominiums", "github_owner", nullable=False)
