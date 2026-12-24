"""coverage reports"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    op.create_table(
        "coverage_reports",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("org_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("repository_id", sa.Integer(), sa.ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False),
        sa.Column("commit_sha", sa.String(64), nullable=False),
        sa.Column("files", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("repository_id", "commit_sha"),
    )
    op.add_column("repositories", sa.Column("coverage_token_hash", sa.String(64), nullable=True))
    op.create_index("ix_repositories_coverage_token_hash", "repositories", ["coverage_token_hash"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_repositories_coverage_token_hash", "repositories")
    op.drop_column("repositories", "coverage_token_hash")
    op.drop_table("coverage_reports")
